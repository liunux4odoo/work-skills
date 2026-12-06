---
name: skill-runner
description: 技能组合语言解释器——把用户需求路由到正确的 skill 并驱动执行；维护技能程序（创建/重构/复盘）
type: business
accepts: 任意需要组合多个技能完成的任务描述；也可接收"找技能/建技能/重构技能"类维护请求
produces: 路由结果（直接命中 skill 或推荐列表）；执行指导；创建/重构建议（均需用户确认后落盘）
requires_skills: []
tags: [技能, skill, 路由, 组合, 编排, 检索]
---

# skill-runner

技能组合语言的解释器。以专精工具 skill 为积木（库），以业务过程 skill 为模块化函数，把用户需求翻译成可执行的 skill 调用序列。只维护最小运行核心，其它能力全部复用外部 agent 环境。

## 适用场景

- 任务需要组合多个技能完成（如"调研→报告→docx"一条龙）
- 需要查找/推荐完成某任务的技能
- 需要创建新技能（用户要求，或复盘信号触发）
- 需要检测重复模式、重构技能结构

## 输入 / 输出（协商式契约）

- 输入：任务描述（自然语言）；维护请求（发现/创建/重构）
- 输出：路由结果 + 执行指导；候选/草案建议（确认后才落盘）

> 契约是协商式的：由执行 agent 结合上下文自主决定。

## 日常执行流程

### 步骤1：检索路由

- 调用: scripts/lookup.py
- 输入: 用户任务描述
- 输出: direct（直接命中）+ recommended（推荐列表）

```bash
python scripts/lookup.py "<任务描述>" --top 5
```

### 步骤2：决策

- 调用: 无（caller 决策）
- 输入: lookup 结果
- 输出: 执行路径选择

- 有 direct → 直接用该 skill（内部如何组织子 skill 是它自己的事，不展开函数体）
- 无 direct → 从 recommended 选，或请用户拍板
- 都不合适 / 想全局看一遍 → **兜底浏览**（scripts/browse.py 按 DAG 层级游走，名称+单语言描述+元信息，agent 自行挑选）

```bash
python scripts/browse.py                                    # 层级概览
python scripts/browse.py --level 2 --from 1 --to 3          # 横向：第 2 层第 1~3 个
python scripts/browse.py --walk drawio --dir up             # 纵向：谁依赖 drawio
python scripts/browse.py --walk demo-l1 --dir down --depth 3   # 纵向：依赖链限深
python scripts/browse.py --lang en                          # 英文输出（默认 zh 中文优先）
```

- 仍无合适 → 走下方"维护功能"（发现候选 / 创建新技能），**须用户同意**

### 步骤3：执行

- 调用: 被调 skill（由当前 agent 自行加载）
- 输入: 执行计划
- 输出: 任务结果 + 使用情况写回

加载优先级：已安装 → Skill 工具按名加载；未安装/路径外 → read_file 读其 SKILL.md 按其说明执行（脚本用 SKILL.md 中给出的路径）。

**使用后写回**：实际用了某个技能后，用 scripts/record.py 记录使用情况——**评价 = 分数 + 简要说明**，供 clean.py 判断真实使用：

```bash
python scripts/record.py <技能名> --rating 4 --note "中文检索命中，图表生成顺利"
```

### 步骤4：复盘（可选，轻量）

- 调用: 无
- 输入: 本次任务命中情况与执行情况
- 输出: 一行技能建议（不自动执行）

触发信号：符号表未命中 → 建议创建；调用序列与既往重复 → 建议抽取模块；能力缺口 → 建议发现/创建。

## 维护功能（单独调用，非日常流程）

以下功能按需独立调用，不属于任务执行流程：

### 构建 / 更新索引

- 调用: scripts/build.py
- 输入: 技能目录变化（新增/修改/删除）
- 输出: 符号表 symbols.json + dag.yaml + 校验报告

```bash
python scripts/build.py
```

### 发现候选

- 调用: find-skills（库技能，按需加载）
- 输入: 任务缺口
- 输出: 候选列表（只给建议，不自动安装）

### 创建新技能

- 调用: 无（agent 写文件能力 + templates/skill-template.md 骨架）
- 输入: 需求（用户要求 / 复盘信号）
- 输出: 新 SKILL.md 草案（用户审阅确认后落盘）

流程：查重（lookup + find-skills）→ 用模板生成（自动填 generated_by/created）→ build.py 校验 → 用户确认 → 落盘 → 重跑 build.py

**落盘位置（默认）**：`<数据根>/skills/<技能名>/SKILL.md`（默认 `<skill-runner 安装目录>/data/skills/`）——用户明确指定位置时才放指定处。这样原目录保持"用户主动安装/维护"的精简集，自动生成的技能独立管理、可定期清理。

### 维护检索元数据（不改原技能）

现有技能可能缺中英文 tags / 描述。**不修改原 SKILL.md**，在 `metadata.extra.json`（本技能目录下，caller 维护）中补充，build.py 合并进符号表：

```json
{
  "drawio": {
    "aliases": ["drawio", "画图"],
    "tags": ["画图", "架构图", "流程图", "diagram"],
    "description_zh": "创建、修改、重构 draw.io 图表文件"
  }
}
```

字段：`aliases`=名称别名（中英文）、`tags`=中英文触发词、`description_zh`=中文描述。修改后用 `--extra <path>` 可指定其它表。

### 清理自生成技能

- 调用: scripts/clean.py
- 输入: 全部自生成技能 + usage 记录
- 输出: 闲置候选列表 → 用户确认 → 移入 trash（不永久删除）

```bash
python scripts/clean.py --dry-run          # 审阅候选（默认 90 天阈值）
python scripts/clean.py --yes              # 确认执行（移入 <数据根>/trash/）
```

候选条件：位于生成目录 + 无技能依赖它 + 创建超 90 天 + 最近 90 天未被 lookup 直接命中。清理后重跑 build.py 更新符号表。

### 重构

- 调用: scripts/patterns.py
- 输入: 全部技能
- 输出: L1 依赖路径 + L2 步骤模式重复候选 → LLM 判断 → 用户拍板 → 抽取（走上方"创建新技能"流程）

```bash
python scripts/patterns.py
```

## 安装 / 接入

- 把整个 `skill-runner/` 目录放到目标 agent 的技能目录（如 QwenPaw 的 `skills/`、Claude 的 `.claude/skills/`、Codex 的 `.codex/skills/` 等），与其它技能同级
- 平台扫描器加载 SKILL.md 后即可用；脚本不依赖 QwenPaw 特有机制，跨平台（read_file 为通用加载通道）
- 首次使用前先 `python scripts/build.py` 生成符号表（本技能装在哪里，就扫描它父目录下的其它技能）
- 需要自定义扫描范围时：`python scripts/config.py add <目录>` 持久登记额外技能目录（list/add/remove 管理，**add/remove 会自动重新 build**），或 `--lib-dir` 临时追加
- 自动 build 后若提示"有提醒项需你配合处理"（如依赖缺失、frontmatter 格式问题），请处理后手动重跑 `python scripts/build.py` 更新符号表
- 自动 build 后若提示"部分技能缺少中文检索元信息"：符号表已更新可用，但中文检索可能 miss——可在 `<数据根>/metadata.extra.json` 给对应技能补充中文 `tags`/`aliases`/`description_zh` 后重跑 build 增强检索（不改原技能）

## 接入 agent 工作规则（让每个 agent 自动知道何时用技能）

**目标**：目标 agent 的 `AGENTS.md`（或工作区/项目规则文件）里有一小段路由规则，让它接到任务时先判断"是否需要技能支持"，需要则加载 skill-runner 检索执行。

**手动拷贝模板**（触发词示例为静态版；动态版由 build 自动生成，见下）：

```
<!-- skill-runner-rule:start -->
## 技能路由（skill-runner）

收到任务后先判断：是否需要专业能力支持（画图/文档/PDF/OCR/记忆检索/多智能体编排等）？
- 需要 → 加载 skill-runner（Skill 工具按 skill-runner 加载；不在技能列表则 read_file <skill-runner 安装路径>/SKILL.md）→ 运行 lookup（python <skill-runner 安装路径>/scripts/lookup.py "任务描述"）检索 → 命中按该技能执行；未命中按常规方式或询问用户是否创建
- 不需要 → 直接执行，不强行加载
<!-- skill-runner-rule:end -->
```

**自动生成 + 维护**（触发词根据当前全部技能的中文 tags 去重动态生成，不硬编码）：

- `python scripts/build.py` 结束后自动检查**调用时工作目录**（非技能安装目录）的 `AGENTS.md`：
  - 已接入且最新 → 静默
  - 未接入 / 触发词过期 → 按模式处理（见下）
- 模式与目标文件在 `<数据根>/config.json` 的 `rule_sync` 字段维护（`python scripts/config.py rule` 管理）：
  - `--mode ask`（默认）→ 只提示，用户确认后运行 `python scripts/config.py rule --apply` 写入/更新
  - `--mode auto` → 自动写入/更新（写入前备份为 `<文件>.bak`）
  - `--mode off` → 完全不更新（用户可能已把规则写到了别的位置）
  - `--file <路径>` → 指定要维护的规则文件（相对 cwd 或绝对），默认 `AGENTS.md`
- 规则块由 `<!-- skill-runner-rule:start/end -->` 标记包裹，重复写入不会堆积，更新时原位替换

## 快速开始

1. 生成符号表：`python scripts/build.py`（输出到本技能目录下 `data/`）
2. 测试检索：`python scripts/lookup.py "你的任务描述"`
3. 正常使用：接到任务 → 检索路由 → 决策 → 执行

## 路径约定

| 内容 | 位置 |
|---|---|
| 编译产物（symbols.json / dag.yaml / usage.jsonl） | `<skill-runner 安装目录>/data/`（每个副本自带，多实例天然隔离；`SKILL_RUNNER_DATA_ROOT` 可显式覆盖） |
| 检索元数据（metadata.extra.json）与扫描配置（config.json） | `<skill-runner 安装目录>/data/`（实例配置；首次 build 从 `templates/metadata.extra.example.json` 初始化） |
| 自动生成技能（用户无明确指定时） | `<数据根>/skills/<name>/` |
| 清理回收站 | `<数据根>/trash/` |
| 用户主动安装/维护的技能 | 技能根（skill-runner 所在目录的父目录） |
| 额外技能目录（想用但不常驻上下文的技能） | 任意位置，`python scripts/config.py add <目录>` 登记后 build 会扫描 |

## 注意事项

- **确认硬规则**：发现候选、安装、创建、重构抽取，一律先出建议/草案，用户拍板才执行——绝不自动落盘
- **不背库**：元技能不含任何技能内容；库（专精/业务 skill）都在旁边的技能目录，按需加载
- **直接命中不展开**：命中业务 skill 直接调用，不替它编排内部子 skill
- **依赖缺失仅提醒**：skill 是帮助 caller 更高效完成任务的指南，不是强制依赖——requires_skills 引用的技能不存在时 build 只给提醒，agent 可临时补能力或先建依赖
- **安装新技能后重跑 build**：用 skill-hub 安装/更新技能后，符号表会过期，重跑 `python scripts/build.py` 更新
- **符号表过期**：新增/修改技能后重跑 `python scripts/build.py` 更新符号表 + dag.yaml
- **read_file 兜底**：路径外的 skill 用 read_file 加载，这是跨平台通用通道
