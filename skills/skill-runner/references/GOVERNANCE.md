# skill 声明式治理设计文档（skill-governance）

> 状态：方案设计（2026-12-09 讨论定稿），待实施
> 位置：work-skills 仓库 `skills/skill-runner/references/GOVERNANCE.md`
> 前置：`references/DESIGN.md`（skill-runner 整体设计）

## 1. 背景与问题

### 1.1 技能 + CLI 方案带来的审批颗粒度退化

skill-runner 能力分层的既定方向是：**常驻通用工具 + 能力层（skill + CLI/脚本）**——低频/领域能力封装为 skill（指令块常驻，几 KB）+ CLI（如 himalaya 邮件、tencent-docs、mcporter），用通用执行器 `execute_shell_command` 跑。

该方案省上下文（不常驻大量工具 schema），但有一个真实短板：**审批控制从"工具语义级"退化为"命令模式级"**。

| 维度 | 工具注册（如 MCP `send_message`） | skill+CLI（`execute_shell_command`） |
|---|---|---|
| 审批粒度 | 工具名精确匹配：list allow / send deny | 命令模式匹配：`Bash(himalaya *)` 一个 pattern 盖住全部子命令 |
| 语义区分 | send 与 list 天然分开 | send/list 混在一个 pattern，无法靠工具名区分 |
| 危险检测 | 工具即边界 | 内置只挡极端命令（rm -rf /），领域服务的危险操作需自己写规则 |
| 绕过面 | 无（工具名固定） | fnmatch 脆弱：引号、参数顺序、`bash -c`、脚本包装都能绕 |

### 1.2 核心洞察：审批不是没有，是规则从哪来

QwenPaw 的 `execute_shell_command`（Bash）**本身就在治理体系内**（`governance/policy.py`）：

- **glob 规则匹配**：`Bash(sudo *)` → ASK、`Bash(rm * -rf *//*)` → DENY、`Bash(git *)` → ALLOW（内置 ask 表 + deny 表）
- **regex 危险关键词检测**：`_SHELL_DANGER_PATTERNS`——rm -rf /、fork bomb、dd 直写磁盘、mkfs，补 fnmatch 抓不住的变体
- **敏感路径保护**：`DEFAULT_SANDBOX_DENY_PATHS`（~/.ssh、~/.aws、shell rc/history 等）
- **泛化机制**：shell 类工具 LLM 泛化成功才 `isGeneralized`，可"始终允许(similar, session)"记忆；**危险命令/内置保护不泛化**，每次必弹

所以缺的不是审批引擎，而是**领域规则从哪来、怎么统一维护**。本方案：**声明式治理随 skill 分发**——每个 skill 自带一份治理声明 yaml，build skill DAG 时统一解析、写入对应 agent 的 policy.yaml。

## 2. 方案概述

```
skill 目录
├── SKILL.md            # 能力说明书（指令块，进上下文）——不改，只读
└── governance.yaml     # 治理声明（规则清单）——新增约定文件
```

- **声明**：每个 skill 目录约定 `governance.yaml`，写清本技能涉及的命令哪些 allow / 哪些 ask / 哪些 deny
- **落盘**：skill-runner `build`（扫描 SKILL.md → 符号表 + dag.yaml）时，同时解析所有 governance.yaml，汇总规则 → 写入对应 agent 的 `policy.yaml`（幂等）
- **生效**：QwenPaw policy 在 agent 会话启动时加载一次；**build 后需重启对应 agent 进程才生效**（源码确认无热加载）

**与 DESIGN.md 的关系**：这是 skill-runner 编译链路的扩展——`build.py` 的产物从 `symbols.json + dag.yaml` 增加一份 `policy_rules.json`（或直接写 policy.yaml），治理声明是"源"，policy.yaml 是"编译产物"。

## 3. 治理声明格式（governance.yaml）

### 3.1 文件约定

- 位置：`skills/<name>/governance.yaml`（与 SKILL.md 同级）
- 命名：固定 `governance.yaml`，build 按此名扫描
- **不进 SKILL.md**：SKILL.md 的 frontmatter 被各平台（agentscope 等）解析，自定义字段有干扰风险；独立 yaml 零侵入、可 lint、可版本化

### 3.2 格式草案

```yaml
# skills/himalaya/governance.yaml
version: 1
source: himalaya          # 来源 skill 名，build 写入 policy 时作注释追踪
scope: workspace          # workspace | global（默认 workspace，global 需人工确认）
rules:
  - action: allow
    match: "Bash(*himalaya message list *)"
    reason: "只读邮件列表"
  - action: allow
    match: "Bash(*himalaya message read *)"
    reason: "只读邮件正文"
  - action: ask
    match: "Bash(*himalaya message send *)"
    reason: "发送邮件需确认"
  - action: deny
    match: "Bash(*himalaya message delete *)"
    reason: "禁止删邮件"
```

字段说明：

| 字段 | 说明 |
|---|---|
| `action` | `allow` / `ask` / `deny`，对齐 QwenPaw `GovernanceAction` |
| `match` | QwenPaw policy 的 `ToolName(pattern)` 写法；Bash 用 **fnmatch 整条命令匹配**，复合命令（`cd ... && himalaya ...`）须写 `Bash(*himalaya *)` 前缀通配形态 |
| `reason` | 写入 policy.yaml 的规则原因，审批弹卡时展示 |
| `source` | 来源 skill，build 写入时以注释 `# from skill: <name>` 追踪，供移除清理 |
| `scope` | `workspace`（默认，写入当前工作区 policy）；`global` 需人工确认才写 |

### 3.3 编写约束（lint 校验项）

- match 必须以 `Bash(*` / `Read(` / `Write(` 等工具前缀 + 通配开头，build lint 校验（如发现裸命令如 `himalaya message list` 则警告提示补 `Bash(*`）
- 同一 action 规则按"严格优先"排序（见 §6），编写时无需关心顺序，build 统一排
- 禁止宽泛 allow（如 `Bash(*)`），lint 对匹配一切的 allow 规则警告

## 4. 解析与写入机制

### 4.1 build 扩展

`skill-runner/scripts/build.py` 增加治理解析步骤（复用现有 `scan_skill_mds()` 的目录遍历）：

```
build.py
  1. 扫描 SKILL.md → symbols.json + dag.yaml（现有逻辑）
  2. 扫描同名目录 governance.yaml → 解析规则清单（新增）
  3. 汇总 → 调 policy writer 写入各 agent policy.yaml（新增）
  4. 输出提示："N 个 agent 的 policy 已更新，需重启生效：[agent 列表]"
```

### 4.2 policy writer（泛化 setup_policy.py）

现有 `himalaya/scripts/setup_policy.py`（659 行）已是幂等多端安装器：精确哈希定位 policy、批量写所有 agent、返回实际新增 match 列表、`--dry-run` / `--reorder` / ORDER 校验。**抽取核心逻辑泛化**为 skill-runner 的 policy writer：

- 输入：规则清单（来自 governance.yaml 解析结果）
- 功能：幂等写入（重复 build 不产生重复规则）、`--dry-run`、`--reorder`（顺序校验）、来源注释
- 输出：实际新增/删除的 match 列表 + 需重启的 agent 清单

### 4.3 关键机制事实（已源码核实）

- **policy 加载**：`ResourceGovernor.start()`（agent 会话启动时）`load_governance_policy()` 读一次 policy.yaml，之后 `self._policy` 缓存在内存（`resource_governor.py:168-195`）→ **改文件必须重启 agent 进程才生效**
- **匹配语义**：match 为 `ToolName(pattern)`，fnmatch 匹配整条命令；user_rules **first-match-wins**
- **内置规则不回写**：`builtin_rules` 始终来自代码（`.env`/`.ssh` 保护等），YAML 覆盖无效（安全设计）

## 5. 必须处理的四个坑

| # | 坑 | 缓解 |
|---|---|---|
| 1 | **重启生效**（最硬约束）：skill 可运行时按需加载，policy 改后不重启不生效 | build 完输出"待重启 agent 清单"；接受"装/改 skill 后重启一次"成本 |
| 2 | **排序**：first-match-wins 下 ask/deny 须排到内置宽泛 ALLOW（`*(/tmp/**)` 等）之前，否则被吞 | writer 保留 `--reorder`/ORDER 校验；排序策略 = **deny > ask > allow**（严格优先） |
| 3 | **fnmatch 整条匹配**：作者易被 substring 直觉骗到 | 声明示例按 `Bash(*himalaya *)` 形态教；lint 校验 match 前缀 |
| 4 | **幂等与移除**：重复 build 不重复写；skill 禁用/删除时对应规则要清理 | 来源注释（`# from skill: <name>`）追踪；build 时 diff 出"该删的规则" |

## 6. 排序策略（deny > ask > allow）

QwenPaw user_rules **first-match-wins**，规则顺序即优先级。治理声明汇总后按严格优先排序写入：

```
DENY 规则（先于一切）
ASK 规则（次之）
显式 ALLOW（最后；宽泛内置 ALLOW 之后、特定规则之前的位置由 reorder 校验保证）
```

内置宽泛 ALLOW（如 `*(/tmp/**)`）在代码里定义，skill 的 ask/deny 规则必须在写入时排到其前面才有效——这正是 `setup_policy.py` 现有 `--reorder` 的职责，泛化时保留。

## 7. 冲突与信任模型

### 7.1 冲突策略

同一 match 被多个 skill 声明不同 action：

- **默认取严格**：deny > ask > allow
- build 输出冲突警告（`himalaya.yaml 与 tencent-docs.yaml 冲突：match=... 已按更严格处理`）
- 严重冲突（deny vs ask 这种影响可用性）建议人工确认

### 7.2 信任模型（skill 来源分级）

自动写入 governance 规则 = **让 skill 作者改你的安全策略**，须按来源分级：

| 来源 | 信任级别 | 处理 |
|---|---|---|
| 本工作区 skills/ | 高（用户自建） | 自动写入 |
| work-skills 共享池（自维护仓库） | 高 | 自动写入 |
| 第三方 pool / ClawHub | 低 | **默认不自动写**；build 标黄提示人工确认 |

第一版只自动处理本工作区 + 共享池来源；第三方来源的 governance.yaml 解析后标记 `pending_confirmation`，人工确认才写入。

## 8. 实施步骤（渐进，可试点）

1. **定声明格式**（本 §3 草案，用 himalaya skill 现有 setup_policy.py 规则对照验证）
2. **抽 setup_policy.py 核心 → 泛化 writer**（输入规则清单 → 幂等写 policy + reorder + lint + 来源注释）
3. **build.py 加 governance 解析步骤** + 调 writer
4. **试点 himalaya skill**：声明 4 条规则（list/read allow、send ask、delete deny）→ build → 重启 → 实测 allow/ask/deny 命中
5. **后续迭代**：冲突策略、移除清理、第三方信任标记、lint 完善

## 9. 与相关设计的关系

- **DESIGN.md**（skill-runner 整体设计）：本方案是编译链路扩展，治理声明 = 源，policy.yaml = 编译产物；不改变 DESIGN.md 的核心模型
- **cli-governance-policy-patterns**（himalaya runbook）：治理 pattern 写法经验（复合命令前缀通配、重启生效、reorder）直接复用
- **工具加载优化**（skill+CLI 按需加载）：本方案是其审批侧配套；工具加载优化本身**暂缓**（当前上下文主要占用是历史消息，非工具 schema）

## 10. 待拍板项

- [ ] 声明文件名固定 `governance.yaml`（还是 `policy.yaml` / `rules.yaml`？建议 `governance.yaml` 避免与目标 policy.yaml 混淆）
- [ ] `scope: global` 是否需要（默认只做 workspace 级）
- [ ] 冲突默认取严格 vs 人工确认（第一版建议默认取严格 + 警告）
- [ ] 第三方来源的治理声明默认不写 vs 默认写但标黄（第一版建议不写）
