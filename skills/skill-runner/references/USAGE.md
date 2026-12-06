# skill-runner 使用参考（解释性内容）

> 本文件收纳 SKILL.md 的详细用法与背景解释，供需要时查阅；SKILL.md 只保留必要的工作规则与指引。设计原理见 `DESIGN.md`。

## 概念模型

skill-runner 是一门"以 skill 为积木的组合语言"的解释器：

- **专精 skill = 库**（原子能力，叶子节点）
- **业务 skill = 函数**（流程编排，组合节点；SKILL.md 正文 = 调用树源码）
- **元技能（本技能）= 解释器**：只维护最小运行核心（SKILL.md + scripts + templates），零预装库、零内置工具技能
- **dag.yaml + 符号表 = 编译产物**：由 build.py 从各 SKILL.md 自动生成，非手写；SKILL.md 是唯一事实来源
- **执行 = 原 agent 用 Skill 工具 / read_file 兜底加载被调 skill 并按说明执行**
- **结构优化 = 编译器优化**：patterns.py 检测重复模式 → LLM 判断 → 用户拍板 → 抽取模块

详细设计（AST vs DAG、契约模型、架构总览）见 `DESIGN.md`。

## 协商式契约

frontmatter 中 `accepts` / `produces` 是**宽范围能力声明**，不是静态函数签名。实际传参、怎么用输出，由执行 agent 结合当前上下文自主决定。

被管理技能统一 frontmatter（兼容通用 SKILL.md，额外扩展字段）：

```yaml
---
name: <技能名>                    # 函数名
description: <一句话说明>          # docstring 摘要，检索用
type: specialized | business      # 专精（叶子） / 业务（组合）
accepts: <宽范围输入声明>          # 协商式契约：我能接受什么
produces: <宽范围输出声明>         # 协商式契约：我能给出什么
requires_skills: [<依赖技能>]      # 函数调用关系（business 必须有；specialized 留空）
tags: [<触发词>]                  # 检索关键词，业务术语优先
---
```

业务 skill 正文步骤格式约定（供 patterns.py L2 检测用）：用 `## 步骤` 分节，每步以 `### 步骤N：<动词开头的短语>` 组织，写明调用哪个 skill、输入来源、输出去向。

## 路径约定

| 内容 | 位置 |
|---|---|
| 编译产物（symbols.json / dag.yaml / usage.jsonl） | `<skill-runner 安装目录>/data/`（每个副本自带，多实例天然隔离；`SKILL_RUNNER_DATA_ROOT` 可显式覆盖） |
| 检索元数据（metadata.extra.json）与扫描配置（config.json） | `<skill-runner 安装目录>/data/`（实例配置；首次 build 从 `templates/metadata.extra.example.json` 初始化） |
| 自动生成技能（用户无明确指定时） | `<数据根>/skills/<name>/` |
| 清理回收站 | `<数据根>/trash/` |
| 用户主动安装/维护的技能 | 技能根（skill-runner 所在目录的父目录） |
| 额外技能目录（想用但不常驻上下文的技能） | 任意位置，`python scripts/config.py add <目录>` 登记后 build 会扫描 |

## 脚本详细用法

### lookup.py（检索路由）

```
用法: python scripts/lookup.py "<任务描述>" [--top N]   # N 默认 5
      python scripts/lookup.py "<任务描述>" --model <当前模型名>   # 记录命中来源（可选）
输出:
  direct:       直接命中（tags/name/aliases 精确匹配），最多 1 个
  recommended:  推荐列表（description/description_zh/tags 相关度 top-N）
```

匹配优先级：tags 精确（中英文，含字符集模糊）> name/aliases 精确 > description/description_zh/tags 关键词（英文 token + 中文 2-gram）。覆盖约八九成场景；未命中/不自信时由 browse.py 兜底。

- direct 命中自动写一条 kind=hit 记录；`--model` 填当前模型名（也可用环境变量 `SKILL_RUNNER_MODEL`），供 evaluate.py 区分不同模型的检索/使用视角

### browse.py（DAG 层级兜底浏览）

```
用法: python scripts/browse.py                                     # 层级概览（每层技能数与名单）
      python scripts/browse.py --level 2 --from 1 --to 3           # 横向：第 2 层第 1~3 个
      python scripts/browse.py --walk drawio --dir up              # 纵向：谁依赖 drawio
      python scripts/browse.py --walk demo-l1 --dir down --depth 3 # 纵向：依赖链限深
      python scripts/browse.py --lang en                           # 英文输出（默认 zh 中文优先）
```

- **横向**：按依赖拓扑分层（叶子无 requires_skills = L0，依赖链每长一层 +1）；默认优先"更高级"技能，`--level N` 只看第 N 层，`--from X --to Y` 截取该层第 X~Y 个（1-based）
- **纵向**：沿依赖边游走——`--dir down` 看它依赖谁，`--dir up` 看谁依赖它，`--depth` 限深（防环 visited 截断）
- **单语言**：aliases/tags 按语言过滤（zh 保留含中文项，en 保留无中文项），避免双语并列
- 这是**成本重**的兜底路径（信息量大），不是常规检索路径

### build.py（构建 / 更新索引）

```
用法: python scripts/build.py [--lib-dir DIR]...
```

1. 扫描技能根（本脚本父目录的父目录）下所有含 SKILL.md 的子目录；排除自身、隐藏目录、非目录项
2. 解析 frontmatter（PyYAML），合并检索元数据补充表（metadata.extra.json）
3. 生成符号表 symbols.json（name/description/description_zh/aliases/type/accepts/produces/requires_skills/tags/generated/created）
4. 生成 dag.yaml（依赖拓扑视图）
5. 校验：环检测（硬错误）/ requires_skills 完整性（缺失仅提醒）/ frontmatter 格式
6. 输出报告

- **零配置原则**：默认扫描本技能所在目录（父目录）——大部分情况与其它技能装在同一技能根，无需任何配置
- 自动 build 后若提示"有提醒项需你配合处理"（如依赖缺失、frontmatter 格式问题）：处理后手动重跑 `python scripts/build.py` 更新符号表
- 自动 build 后若提示"部分技能缺少中文检索元信息"：符号表已更新可用，但中文检索可能 miss——补充 metadata.extra.json 后重跑 build 增强检索

### config.py（额外技能目录管理）

```
用法: python scripts/config.py list|add|remove|show|order [args...]
```

- `add <目录>` / `remove <目录>`：持久登记额外技能目录（写 data/config.json），**add/remove 后自动重新 build**
- `show` / `order <项1> <项2> ...`：查看 / 重排扫描源顺序。默认 `.`（技能根）→ `generated`（生成目录）→ 用户配置目录；同名技能**后者覆盖前者**，build 发现同名会提醒"已采用哪个源"
- 应用示例：共享池（所有 agent 共用）前移时，单 agent 专用技能可覆盖池内同名技能
- `--lib-dir` 为临时追加（不持久）
- add 去重三层逻辑：精确重复跳过；直接父子目录互斥拒绝；间接子目录放行（scan 只扫一层直接子目录）；目录本身含 SKILL.md 视为单技能直接收录

### record.py（使用写回）

```
用法: python scripts/record.py <技能名> [--rating <1-5 分数或 success/partial/failed>] [--note "<简要说明>"] [--model <当前模型名>]
```

- agent **实际使用技能后**写回（lookup 只自动记"命中" kind=hit，record 记"实际使用" kind=used）
- **评价 = 分数 + 简要说明**，推荐每次评价都带 note
- **`--model` 记录执行 agent 的模型名**（也可用环境变量 `SKILL_RUNNER_MODEL`）——同一技能会被不同模型使用/评价，记录模型才能区分"弱模型觉得好用" vs "强模型觉得可被内置能力替代"的差异，evaluate.py 按模型分组展示
- clean.py 依据：最近阈值天数内有 hit 或 used 任一记录 → 视为"仍在考虑/使用"，不清理（保守）

### evaluate.py（质量 / 能力评估）

```
用法: python scripts/evaluate.py [--days 90] [--out <报告文件>] [--model <评估模型>]
```

进化循环组件，**只给客观统计与检测信号，不给处置建议**——脚本不解读（"该退役/该重构/已被内置能力覆盖"这类判断由 caller 结合上下文负责，最终用户拍板），与 lookup/patterns 的 caller-first 一致。只出报告，不自动执行任何修改。

报告内容：

- **使用统计**：每技能的 hit/used 次数、最近使用时间、评分（**按模型分组**——同一技能不同模型的评分并排展示）
- **质量信号（自动）**：frontmatter 缺字段（description/tags/type/requires_skills）、缺中文检索元信息、SKILL.md 引用的本地脚本/文档/模板路径不存在、requires_skills 引用缺失
- **能力信号（自动，仅客观事实）**：
  - 从未使用（含生成时间）
  - **模型评分差异 ≥2**（同一技能不同模型的评分均值差——客观事实，是否意味着"已被强模型内置能力覆盖"由 caller 判断）
  - 低分/失败计数（rating ≤2 或 failed）
- **汇总**：有信号的技能数；处置判断交 caller（LLM 结合上下文 → 用户拍板）

> usage.jsonl 中指向已删除技能的记录也会提示（噪音清理信号）。

### clean.py（清理自生成技能）

```
用法: python scripts/clean.py --dry-run [--days 90]   # 审阅候选
      python scripts/clean.py --yes [--days 90]       # 确认执行（移入 trash，不永久删除）
```

候选条件（全部满足）：位于生成目录 `<数据根>/skills/`（或 frontmatter 有 `generated_by: skill-runner`）+ 无其它技能 requires_skills 引用它 + created 早于阈值 + 最近阈值天数内未被 lookup direct 命中。

### patterns.py（结构优化检测）

```
用法: python scripts/patterns.py [--lib-dir DIR]...
```

两层检测（caller-first：脚本先筛结构，LLM 后判语义）：
- **L1 路径检测**：遍历所有 business skill 的 requires_skills 序列，做公共子序列检测 → 重复调用路径候选
- **L2 关键字检测**：解析正文步骤的关键词序列（步骤标题动词 + 调用 skill 名）→ 语义重复但依赖不同的步骤模式候选

输出候选交 LLM 判断值不值得抽取、怎么命名，用户拍板后走构成/创建流程。

## 构成 / 创建新技能详细流程

> **先组合、组合不了才创建**：业务 skill = 复用已有 skills 编排构成（核心是查重 + 声明 requires_skills + 编排步骤）；只有 specialized（不存在的原子能力）才需要真正"创建"。创建时的**完整工作规则**（含生成要点）见 `references/skill-creation.md`；下面是最简流程。

```
1. 需求来源：用户/agent 要求，或历史会话复盘信号
2. 查重：lookup 检查是否已有类似技能 / find-skills 检查生态是否有现成（能组合就先组合）
3. 用 templates/skill-template.md 骨架生成 SKILL.md（含自定义字段；自动填 generated_by/created）
   - 生成时向 caller 点出三类要点并沉淀：规则纪律 / 经验教训 / 排除·不复用（见 skill-creation.md）
4. 生成前展示清单确认：名称/描述/依赖（含内置能力，跨平台都要写）/三类知识/tags/type/适用场景 → 用户确认修正
5. 校验：build.py 跑一遍（frontmatter 格式 / 依赖完整）
6. 独立性检查：不依赖 AGENTS.md 等环境文件（可依赖其它技能，经 requires_skills 声明），拷到全新 agent 可直接执行（见 skill-creation.md「独立性要求」）
7. 通用性检查：正文用通用表述、项目细节只作示例、tags 用通用词，除非用户明确定位为项目专用技能（见 skill-creation.md「通用性原则」）
8. 简洁检查：正文只留规则与指引，细则/解释放技能自身 references/，正文保留指针（见 skill-creation.md「简洁原则」）
9. 用户审阅确认整体草案 → 保存到 generated 目录 `<数据根>/skills/<name>/`（即 data 实例内，**不安装**；skill-runner 扫描源自带 generated，重跑 build 后自动发现）
10. 重跑 build.py 更新符号表
```

**skill-creator vs find-skills 边界**：find-skills = 发现 + 安装现成技能（"有没有现成的"）；构成 = 复用现有 skills 编排成新业务技能（"把已有的接起来"）；创建 = 生成不存在的 SKILL.md（"没有现成的，造一个"，主要指 specialized 原子能力）。三者互补不重叠。

## 维护检索元数据（不改原技能）

现有技能可能缺中英文 tags / 描述。**不修改原 SKILL.md**，在 `metadata.extra.json`（实例数据根下，caller 维护）中补充，build.py 合并进符号表：

```json
{
  "drawio": {
    "aliases": ["drawio", "画图"],
    "tags": ["画图", "架构图", "流程图", "diagram"],
    "description_zh": "创建、修改、重构 draw.io 图表文件"
  }
}
```

字段：`aliases`=名称别名（中英文）、`tags`=中英文触发词、`description_zh`=中文描述。`build.py --extra <path>` 可指定其它表。

## 注意事项解释

- **依赖缺失仅提醒的语义**：skill 是帮助 caller 更高效完成任务的指南，不是强制依赖——requires_skills 引用的技能不存在时 build 只给提醒，agent 可临时补能力或先建依赖
- **read_file 兜底原理**：所有 agent 平台都有文件读取能力，读任意路径的 SKILL.md（内含脚本路径和步骤说明）后按说明执行，解决"路径外的 skill 无法正常加载"的问题
- **直接命中不展开函数体**：命中业务 skill 直接调用，内部如何组织子 skill 是它自己 SKILL.md 里写好的（AST 源码），caller 不需要干预
- **符号表过期**：skill-hub 安装/更新技能、或手动新增/修改技能后，符号表会过期，重跑 build.py 更新（自动 rebuild 仅覆盖 config.py 管理的目录增删）

## 任务后复盘信号

轻量、可选，满足任一信号才提一行建议（不自动执行）：

| 信号 | 含义 | 建议动作 |
|---|---|---|
| 符号表未命中 | 任务靠临时拼凑完成 | 构成新业务 skill（组合现有 skills 编排） |
| 重复模式 | 本次调用序列与既往任务高度相似 | 抽取模块 |
| 能力缺口 | 某步无现成 skill、用了笨办法 | find-skills 找候选 / 构成 / 创建 |
