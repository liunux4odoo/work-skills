# skill-runner 开发设计文档

> 状态：v0.1 设计定稿（2026-12-06），开工实施
> 位置：work-skills 仓库 `skills/skill-runner/references/`

## 1. 定位与目标

**skill-runner 是一门"以 skill 为积木的组合语言"的解释器。** 它把用户需求翻译成可执行的 skill 调用序列，让 agent 像 vibe coding 一样维护一个"技能程序"：专精工具 skill 是库（积木），业务过程 skill 是模块化函数（搭出的模块），元技能负责路由、执行、构成/创建与重构。

**核心设计原则（对标 pi-agent）：元技能只维护最小运行核心，其它能力全部复用外部 agent 环境。**

- 元技能 = 解释器：协议 + 脚本 + 模板资源，**零预装库、零内置工具技能**
- 库（专精/业务 skill）、工具（find-skills / skill-hub）都是"旁边的技能"，按需加载
- 执行 = 原 agent 用 Skill 工具 / read_file 兜底
- 构成 = 复用已有 skills 编排（business skill 的默认路径）；创建 = agent 写文件能力 + skill-template 骨架（specialized 原子能力）——**先组合、组合不了才创建**

**跨平台通用**：不只针对 QwenPaw，适用于所有支持 SKILL.md 约定的 agent（QwenPaw / Claude Code / Codex / Gemimi CLI 等）。脚本层纯文件系统操作，零平台依赖；执行层通过通用协议 + read_file 通道适配。

## 2. 核心概念模型

| 编程语言类比 | 本系统设计 | 载体 |
|---|---|---|
| 内置库 / 第三方库 | 专精工具 skill（原子能力） | `skills/<name>/SKILL.md`，叶子节点 |
| 模块化函数 | 业务过程 skill（流程编排） | `skills/<name>/SKILL.md`，组合节点 |
| 函数名 / docstring | name / description / 契约声明 | frontmatter |
| 函数调用 | 加载被调 skill 的 SKILL.md 并按说明执行 | Skill 工具 / read_file |
| AST（源码） | 业务 skill 的 SKILL.md 正文（调用序列） | 唯一事实来源 |
| DAG（编译产物） | dag.yaml（依赖拓扑视图） | 脚本生成，非手写 |
| 符号表（编译产物） | 全部 skill 的 frontmatter 索引 | 脚本生成，服务检索 |
| 解释器 | skill-runner 元技能本体 | SKILL.md + scripts + templates |
| 编译器优化 | 结构优化（重复模式检测 → 抽取模块） | patterns.py + LLM 决策 |

**AST vs DAG 关系**：AST 是源码/执行视图（每个业务 skill 的 SKILL.md 正文 = 它的调用树）；DAG 是校验/安装视图（所有 AST 展开去重后的依赖拓扑）。二者是同一结构的两种投影。

**编译产物模型**：源码（各 SKILL.md）是唯一事实；dag.yaml + 符号表 = 编译生成的"pyc"，skill 树变化时重跑 build.py 更新一次即可。

## 3. 架构总览

```
skills-root/                      ← 技能根目录（用户主动安装/维护的技能）
├── skill-runner/                 ← 元技能 = 最小运行核心
│   ├── SKILL.md                  ← 执行协议 + 构成/创建指导 + 确认硬规则 + 复盘信号
│   ├── scripts/
│   │   ├── common.py             ← 公共路径/工具（数据根解析 + PyYAML frontmatter 解析 + config 读写）
│   │   ├── build.py              ← 扫描 → 符号表 + dag.yaml + 校验（编译组件）
│   │   ├── config.py             ← 额外技能目录 CRUD（list/add/remove/show）（维护组件）
│   │   ├── lookup.py             ← 关键字检索：direct(1) + recommended(top-N)（路由组件）
│   │   ├── browse.py             ← DAG 层级分页浏览：兜底检索，成本重（路由组件）
│   │   ├── patterns.py           ← L1 依赖路径 + L2 关键字重复检测（优化组件）
│   │   ├── record.py             ← agent 实际使用后写回（分数+简要说明+模型名）（统计组件）
│   │   ├── evaluate.py           ← 质量/能力评估报告（自动信号+按模型评分差异）（进化组件）
│   │   └── clean.py              ← 清理自生成技能（维护组件）
│   ├── references/
│   │   └── DESIGN.md             ← 本文档（开发设计文档）
│   └── templates/
│       ├── skill-template.md     ← 构成/创建新 skill 的骨架（自定义字段版）
│       └── metadata.extra.example.json ← 检索元数据模板（首次 build 初始化用）
├── <专精 skill>/                 ← 库：原子能力（叶子）
├── <业务 skill>/                 ← 库：流程编排（组合节点）
└── ...

<skill-runner 安装目录>/data/     ← 数据根（每个副本自带，多实例天然隔离；SKILL_RUNNER_DATA_ROOT 可覆盖）
├── config.json                   ← 扫描配置（lib_dirs 额外技能目录，config.py 管理）
├── metadata.extra.json           ← 检索元数据补充表（实例配置，首次 build 从模板初始化）
├── skills/                       ← 自动生成技能（用户无明确指定时默认落盘位置）
├── symbols.json                  ← 编译产物：符号表（build.py 输出，lookup 读取）
├── dag.yaml                      ← 编译产物：依赖视图
├── usage.jsonl                   ← 使用记录（lookup hit + record used，含 rating/note/model，evaluate 依据）
└── trash/                        ← clean 回收站（不永久删除）
```

**复用边界**：
- skill-runner 自身只含 3 个脚本 + 1 个模板 + SKILL.md——无任何被调技能的内容拷贝
- find-skills（发现）、skill-hub（安装维护）是**库成员**，不是元技能内置部分，按需加载调用
- 构成/创建新 skill 不单独建技能：先复用现有 skills 编排（business），没有积木才由协议指导 + agent 写文件能力 + skill-template 骨架生成（specialized）

## 4. SKILL.md 约定（自定义 frontmatter）

所有被管理技能统一使用以下 frontmatter 结构（兼容通用 SKILL.md，额外扩展字段）：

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

**协商式契约**：输入输出不是编译器静态决定的，而是声明式的宽范围能力描述。实际调用时由智能 agent 读契约 + 当前上下文自主决定怎么传参、怎么用输出。字段名 `accepts`/`produces` 定稿。

**正文步骤格式约定**（供 patterns.py L2 检测用）：
- 业务 skill 正文用 `## 步骤` 分节，每步以 `### 步骤N：<动词开头的短语>` 组织
- 每步内写明：调用哪个 skill（或执行什么动作）、输入来源、输出去向
- 示例：
  ```markdown
  ## 步骤
  ### 步骤1：检索素材
  - 调用: research
  - 输入: 主题（来自用户需求）
  - 输出: 检索材料 → 写入工作目录
  ```

## 5. 脚本设计

### 5.1 build.py（编译组件）

```
用法: python build.py [--lib-dir DIR]...
默认: 扫描本脚本父目录的父目录（即 skill-runner 所在技能根）下所有含 SKILL.md 的子目录
      排除: 自身、隐藏目录、非目录项
--lib-dir: 显式追加其它库目录（如远程库仓库），合并扫描
```

动作（一次跑完）：
1. 扫描全部 SKILL.md，解析 frontmatter（PyYAML，支持多行/复杂结构）
2. 合并 caller 维护的检索元数据补充表（metadata.extra.json：aliases/tags/description_zh）
3. 生成符号表 `symbols.json`（name/description/description_zh/aliases/type/accepts/produces/requires_skills/tags/generated/created 索引）——服务 lookup 检索
4. 生成 `dag.yaml`（依赖拓扑视图）
5. 校验：环检测（硬错误）/ requires_skills 完整性（缺失仅提醒）/ frontmatter 格式
6. 输出报告（成功/警告/错误）

**依赖完整性语义**（v0.2 修正）：requires_skills 引用不存在的技能 → **仅提醒，不阻塞**（skill 是帮助 caller 更高效完成任务的指南，不是强制依赖；agent 可能临时补能力或先建依赖）；**依赖环检测仍为硬错误**（结构性矛盾）。

**零配置原则**：默认扫描本技能所在目录（父目录）——大部分情况 skill-runner 与其它技能装在同一技能根，无需任何配置；额外技能目录用 `config.py add` 持久登记（config.json），`--lib-dir` 临时追加。

**输出与路径**（v0.3，数据根入副本 + 配置化）：
- 数据根默认 = `<skill-runner 安装目录>/data/`（每个副本自带，多实例天然隔离；`SKILL_RUNNER_DATA_ROOT` 可显式覆盖，极少场景）
- 编译产物默认输出到数据根（`--out` 可覆盖）
- 数据根自动创建；检索元数据 `metadata.extra.json` 首次 build 从 `templates/metadata.extra.example.json` 初始化
- 自动生成技能默认落盘 `<数据根>/skills/<name>/`（用户明确指定时放指定处）
- 符号表带 `generated`（frontmatter 有 `generated_by`）/ `created` 字段，区分用户主动安装 vs 自动生成

**检索元数据补充表**（v0.2，不改原技能）：
- 现有技能缺中英文 tags/描述时，不修改原 SKILL.md——在 `skill-runner/metadata.extra.json`（caller 维护）补充 `aliases`（中英文名称别名）/ `tags`（中英文触发词）/ `description_zh`（中文描述）
- build.py 合并进符号表；lookup 评分使用合并后的 tags + aliases + description_zh
- 中文检索：tags 子串 + 字符集模糊（"画图"命中"画个架构图"）；中文 desc 用 2-gram 匹配

### 5.2 lookup.py（路由组件，关键字检索）

```
用法: python lookup.py "<任务描述>" [--top N]   # N 默认 5
输出:
  direct:       直接命中（tags/name/aliases 精确匹配），最多 1 个
  recommended:  推荐列表（description/description_zh/tags 相关度 top-N）
决策: caller 自己决定
  有 direct → 直接用该 skill（内部组织由它自己负责，不展开函数体）
  无 direct → 从 recommended 选（或让用户选）
  都不合适 → browse 兜底浏览 / find-skills 发现 / 构成或创建 skill（须用户同意）
```

匹配优先级：tags 精确（中英文，含字符集模糊）> name/aliases 精确 > description/description_zh/tags 关键词（英文 token + 中文 2-gram）。

覆盖约八九成场景；未命中/不自信时由 browse.py 兜底。

### 5.3 browse.py（路由组件，DAG 层级兜底）

```
用法: python browse.py [--level N] [--from X --to Y]        # 横向
      python browse.py --walk <name> [--dir down|up|both] [--depth N]   # 纵向
      python browse.py [--lang zh|en]
```

当关键字检索不够用时，按依赖拓扑游走浏览全部技能，加快 caller 定位：

- **横向走**：按层级从上到下分页列出技能。层级定义：叶子（无 requires_skills）= L0；依赖链每长一层 +1（业务/组合技能在高 L，专精/原子技能在低 L）。默认优先"更高级"技能；`--level N` 只看第 N 层，`--from X --to Y` 截取该层第 X~Y 个（1-based）
- **纵向走**：从某个技能出发沿依赖边上下游游走——`--dir down` 看它依赖谁（requires_skills 链），`--dir up` 看谁依赖它（被引用链），`--depth` 限深（防环 visited 截断）；每节点显示 名称 + L + type + 单语言描述
- **单语言输出**：`--lang zh`（默认，中文优先，缺失回退英文）/ `--lang en`；aliases/tags 按语言过滤（zh 保留含中文项，en 保留无中文项），避免双语并列增加信息量
- 无 `--level` 且无 `--walk` 时输出层级概览（每层技能数与名单），供先看全局再深入

设计取舍：这是**成本重**的兜底路径（信息量大），不是常规检索路径；"按层级优先更高级技能"只是用户方案的一种——也可按 name/type 排序扩展，当前实现保持简单。

### 5.3 patterns.py（优化组件）

```
用法: python patterns.py [--lib-dir DIR]...
```

两层检测（caller-first：脚本先筛结构，LLM 后判语义）：
- **L1 路径检测**：遍历所有 business skill 的 requires_skills 序列，做公共子序列检测（n-gram 计数 / 最长公共子序列）→ 输出重复调用路径候选
- **L2 关键字检测**：解析正文步骤的关键词序列（步骤标题动词 + 调用 skill 名），做同样的子序列检测 → 输出语义重复但依赖不同的步骤模式候选

输出候选（重复模式 + 出现的 skill 列表），交 LLM 判断值不值得抽取、怎么命名，用户拍板后走构成/创建流程。

### 5.4 patterns.py（优化组件）

```
用法: python patterns.py [--lib-dir DIR]...
```

两层检测（caller-first：脚本先筛结构，LLM 后判语义）：
- **L1 路径检测**：遍历所有 business skill 的 requires_skills 序列，做公共子序列检测（n-gram 计数 / 最长公共子序列）→ 输出重复调用路径候选
- **L2 关键字检测**：解析正文步骤的关键词序列（步骤标题动词 + 调用 skill 名），做同样的子序列检测 → 输出语义重复但依赖不同的步骤模式候选

输出候选（重复模式 + 出现的 skill 列表），交 LLM 判断值不值得抽取、怎么命名，用户拍板后走构成/创建流程。

### 5.5 record.py（统计组件）

```
用法: python scripts/record.py <skill-name> [--rating 4] [--note "简要说明"] [--model <当前模型名>]
```

agent **实际使用技能后**写回使用情况（lookup 只自动记"命中" kind=hit，record 记"实际使用" kind=used）。**评价 = 分数 + 简要说明**（`--rating` 给分，`--note` 给一句话说明为什么这么评价）：

```json
{"ts": "...", "kind": "used", "skill": "drawio", "rating": "4", "note": "中文检索命中，图表生成顺利", "model": "deepseek-v4-flash"}
```

- `rating` 评价字段：1-5 分数或 success/partial/failed 文本（可选）
- `note` 简要说明：推荐每次评价都带
- `model`：执行 agent 的模型名（`--model` 或环境变量 `SKILL_RUNNER_MODEL`）——**同一技能会被不同模型使用/评价，记录模型才能区分"弱模型觉得好用" vs "强模型觉得可被内置能力替代"的差异**（v0.6）
- clean.py 依据：最近阈值天数内有 hit 或 used 任一记录 → 视为"仍在考虑/使用"，不清理（保守）

### 5.5b evaluate.py（进化组件）

```
用法: python evaluate.py [--days 90] [--out <报告文件>] [--model <评估模型>]
```

技能树进化的**评估环**：脚本给客观统计与检测信号 → caller 评判 → 用户拍板 → 重构/清理/退役。**只给信号、不给建议，只出报告、不自动执行**——脚本不解读（"该退役/该重构/已被内置能力覆盖"由 caller 结合上下文判断），与 lookup/patterns 的 caller-first 一致。

数据来源：symbols.json（技能清单+frontmatter）+ usage.jsonl（hit/used 记录含 rating/note/model）+ 各 SKILL.md（路径引用检查）。

报告结构：
1. **使用统计**：每技能 hit/used 次数、最近使用、评分按模型分组（核心视角：区分不同模型对同一技能的判断）
2. **质量信号（自动）**：frontmatter 缺字段 / 缺中文检索元信息 / SKILL.md 引用的本地路径不存在（scripts/references/templates）/ requires_skills 引用缺失
3. **能力信号（自动，仅客观事实）**：从未使用（含生成时间）；**模型评分差异 ≥2**（≥2 模型评分均值差，客观事实——是否意味着"已被强模型内置能力覆盖"由 caller 判断）；低分/失败计数（≤2 或 failed）
4. **汇总**：有信号的技能数；处置判断交 caller（LLM 结合上下文 → 用户拍板）

设计取舍：
- **不追求显式 benchmark**——模型能力连续变化，一次性打分迅速过时；用运行时隐式信号（是否使用、评分、失败）持续采集，模型升级后重跑 evaluate 即可
- **脚本不评判**——客观统计与信号（v0.6.1 修正：去掉建议清单与"→ 处置动作"解读，避免脚本越俎代庖、编码可能过时的处置启发式）
- 评估与 patterns.py 互补：patterns 抓"存量结构重复"，evaluate 抓"使用与能力匹配"（含跨模型差异）

### 5.6 clean.py（维护组件）

```
用法: python clean.py --dry-run [--days 90]   # 审阅候选
      python clean.py --yes [--days 90]       # 确认执行（移入 trash，不永久删除）
```

清理自生成技能（用户无明确指定位置时产生的）：

候选条件（全部满足）：
1. 位于生成目录 `<数据根>/skills/`（或 frontmatter 有 `generated_by: skill-runner`）
2. 无其它技能 `requires_skills` 引用它（不破坏依赖）
3. `created` 早于阈值（默认 90 天）
4. 最近阈值天数内未被 lookup direct 命中（读 `usage.jsonl`）

删除方式：移到 `<数据根>/trash/`（可恢复）；两步确认（dry-run 审阅 → yes 执行）；清理后提示重跑 build.py。

## 6. 执行协议（SKILL.md 核心内容）

**日常执行流程**（任务驱动的线性路径）：

```
需求 → lookup.py（direct + recommended）→ 不中 → browse.py（层级兜底）→ 仍无 → find-skills / 构成 / 创建
  → direct 命中 → 直接用该 skill（内部组织由它自己负责）
  → 无 direct → caller 从 recommended 选 / 用户拍板
  → 都不合适 → 维护功能：find-skills 发现 / 构成或创建 skill（须用户同意）
执行时加载被调 skill 的优先级：
  已安装 → Skill 工具按名加载
  未安装/路径外 → read_file 读 SKILL.md → 按其说明执行（脚本用 SKILL.md 给的路径）
```

**维护功能**（独立调用，不属于日常执行流程）：
- build（更新符号表 + dag.yaml + 校验）
- find-skills（发现候选）
- 构成/创建新技能（先组合现有 skills 编排 business；没有积木才创建 specialized，默认落盘 `<数据根>/skills/`）
- clean（清理自生成技能，两步确认移入 trash）
- 重构（patterns.py 检测 → LLM 判断 → 用户拍板 → 抽取）

**read_file 是通用加载通道**：所有 agent 平台都有文件读取能力，读任意路径的 SKILL.md（内含脚本路径和步骤说明）后按说明执行。解决"路径外的 skill 无法正常加载"的问题。

**直接命中不展开函数体**：命中业务 skill 就直接调用它，内部如何组织子 skill 是它自己 SKILL.md 里写好的（AST 源码），caller 不需要干预。

## 7. 构成 / 创建流程（skill-creator 的协议化）

**先组合、组合不了才创建**：业务 skill 的默认路径是"构成"——复用已有 skills 编排（查重 + 声明 requires_skills + 编排步骤）；只有 specialized（不存在的原子能力）才需要真正"创建"。不单独建技能，构成 = 编排现有 skills + 声明依赖；创建 = 协议 + 模板 + agent 能力：

```
1. 需求来源：用户/agent 要求，或历史会话复盘信号
2. 查重：lookup 检查是否已有类似技能 / find-skills 检查生态是否有现成（能组合就先组合）
3. 用 skill-template.md 骨架生成 SKILL.md（含自定义字段；自动填 generated_by/created）
4. 校验：build.py 跑一遍（frontmatter 格式 / 依赖完整）
5. 用户审阅确认 → 落盘到默认位置 `<数据根>/skills/<name>/`（用户明确指定时放指定处）
6. 重跑 build.py 更新符号表
```

**skill-creator vs find-skills 边界**：
- find-skills = 发现 + 安装**现成**技能（回答"有没有现成的"）
- 构成 = 复用**现有** skills 编排成新业务技能（回答"把已有的接起来"）
- 创建 = 生成**不存在**的 SKILL.md（回答"没有现成的，造一个"），主要指 specialized 原子能力
- 三者互补不重叠。生态现成的 creator 技能大概率不支持自定义 frontmatter，所以主路径是协议 + 模板。

## 8. 确认硬规则（不可违反）

- find-skills：只给候选建议，不自动安装
- skill-hub：安装/卸载前列出目标 + 依赖链，用户确认后执行
- 构成/创建/重构抽取：只出建议/草案，用户拍板才落盘
- 复盘建议：只提一行建议，不自动执行

## 9. 任务后复盘（自学习信号）

轻量、可选，满足任一信号才提建议：

| 信号 | 含义 | 建议动作 |
|---|---|---|
| 符号表未命中 | 任务靠临时拼凑完成 | 构成新业务 skill（组合现有 skills 编排） |
| 重复模式 | 本次调用序列与既往任务高度相似 | 抽取模块 |
| 能力缺口 | 某步无现成 skill、用了笨办法 | find-skills 找候选 / 构成 / 创建 |

与 patterns.py 静态检测互补：静态抓"存量里的重复"，运行时抓"实际发生的重复"。

## 10. 跨平台适配

- 脚本层：纯文件系统操作，任何支持 SKILL.md 的 agent 通用
- 执行层：通用协议（读符号表 → 匹配 → 按调用序加载执行），加载方式因平台而异
  - QwenPaw：Skill 工具按名加载 / read_file / skill_paths
  - Claude Code / Codex / Gemimi CLI：读各自 skills 目录
  - 通用兜底：read_file + shell
- 适配说明可逐步沉淀为 `adapters/<平台>.md`（当前版本暂不内置，需要时补）

## 11. 实施里程碑

- [x] 阶段 0：设计定稿（本文档）
- [x] 阶段 1：骨架落地——skill-template.md + build.py + lookup.py + patterns.py + SKILL.md
- [x] 阶段 2：试跑验证——对 work-skills 现有 8 个自建 skill 生成符号表 + dag.yaml，验证自定义 frontmatter 兼容性
- [x] 阶段 2.5：数据根化 + clean——编译产物/自动生成技能集中管理，新增 clean.py + usage 记录（v0.2，当时用 XDG 根）
- [x] 阶段 2.7：数据根入副本 + 额外目录配置——数据根默认 `<安装目录>/data/`（多实例天然隔离，替代 SKILL_RUNNER_DATA_ROOT 约定），新增 config.py（lib_dirs CRUD）+ config.json，metadata.extra.json 移入数据根并从模板初始化（v0.3）
- [x] 阶段 2.6：检索元数据补充表 + record——metadata.extra.json（caller 维护中英文 tags/aliases/description_zh，不改原技能）、PyYAML frontmatter 解析、跨平台数据根、依赖缺失降级提醒、record.py 写回（含评价字段）
- [x] 阶段 2.8：质量/能力评估 + 模型维度——evaluate.py（客观统计+检测信号，脚本不评判）、record.py/lookup.py 记录模型名（--model / SKILL_RUNNER_MODEL）（v0.6 → v0.6.1）
- [ ] 阶段 3：试点——用一条真实业务（如调研→报告→docx）跑通全链路
- [ ] 阶段 4：推广与迭代——跨平台适配、patterns 重构落地、复盘信号沉淀

## 12. 待拍板 / 后续项

- 命名已定：**skill-runner**（目录 `skills/skill-runner/`）
- 库的示例条目（research / report-writing / docx-generation / file-ops）放库仓库，不内置
- 现有 8 个自建 skill 的中文检索元数据已由 metadata.extra.json 提供（不改原技能）；内容可随时调整
- **多实例隔离**：同一用户下多个 agent（work / QA）共享默认数据根 `~/.local/share/skill-runner/`，会互相覆盖符号表——已支持 `SKILL_RUNNER_DATA_ROOT` 环境变量优先；work 副本 SKILL.md 已标注专用数据根 `/data/ai_work/qwenpaw-data/workspaces/work/.skill-runner`，且各实例各自维护自己的 metadata.extra.json
- 首批业务 skill 由试点阶段从真实任务沉淀
- **质量/能力评估已落地**（v0.6.1）：evaluate.py 定期跑（如每月一次或模型升级后），只给客观统计与检测信号、不给处置建议（脚本不评判，caller 负责）；usage 记录带模型名（--model / SKILL_RUNNER_MODEL），区分不同模型对同一技能的判断；"模型评分差异 ≥2"是客观事实信号，是否意味着"已被强模型内置能力覆盖"由 caller 判断
- git commit 时机：skill-runner 已提交（1064976 + 2e1a8f9），遗留未提交改动（qwenpaw-multiagent-team/SKILL.md、md-for-ppt/）不动
- 平台兼容：数据根用 common.py 跨平台获取（Windows APPDATA），frontmatter 用 PyYAML 解析；整体目标平台未验证 Windows
- 旧编译产物（skills/symbols.json、skills/dag.yaml）已删除（曾移入 .trash-skill-runner/ 后按用户要求直接删除）
