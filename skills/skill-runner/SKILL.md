---
name: skill-runner
description: 技能组合语言解释器——把用户需求路由到正确的 skill 并驱动执行；维护技能程序（构成/创建/重构/复盘）
type: business
accepts: 任意需要组合多个技能完成的任务描述；也可接收"找技能/建技能/重构技能"类维护请求
produces: 路由结果（直接命中 skill 或推荐列表）；执行指导；构成/创建、重构建议（均需用户确认后落盘）
requires_skills: []
tags: [技能, skill, 路由, 组合, 编排, 检索]
---

# skill-runner

技能组合语言的解释器：把用户需求路由到正确的 skill 并驱动执行。

## 日常执行流程

### 步骤1：检索路由

调用 `scripts/lookup.py` 得到 direct（直接命中）+ recommended（推荐列表）（参数与匹配优先级见 `references/USAGE.md`「lookup.py」）：

```bash
python scripts/lookup.py "<任务描述>" --top 5
```

### 步骤2：决策

- 有 direct → 直接用该 skill（内部如何组织子 skill 是它自己的事，不展开）
- 无 direct → 从 recommended 选，或请用户拍板
- 都不合适 / 想全局看一遍 → 兜底浏览 `scripts/browse.py`（层级概览 / `--level` 横向 / `--walk` 纵向，`--lang zh|en` 切换语言；用法见 `references/USAGE.md`「browse.py」）
- 仍无合适 → 走下方"维护功能"（发现候选 / 构成或创建技能），**须用户同意**

### 步骤3：执行

加载被调 skill 并按其 SKILL.md 说明执行：

- 已安装 → Skill 工具按名加载
- 未安装 / 路径外 → `read_file` 读其 SKILL.md 按其说明执行

使用后写回（评价 = 分数 + 简要说明；**带 --model 记录当前模型**，区分不同模型对同一技能的判断；字段说明见 `references/USAGE.md`「record.py」）：

```bash
python scripts/record.py <技能名> --rating 4 --note "中文检索命中，图表生成顺利" --model <当前模型名>
```

### 步骤4：复盘（可选，轻量）

- 触发信号：符号表未命中 → 建议构成或创建；调用序列与既往重复 → 建议抽取模块；能力缺口 → 建议发现/构成/创建；evaluate.py 报告出现模型评分差异/低分/从未使用 → caller 自行评判（脚本不给建议）
- 输出一行技能建议（不自动执行）

## 维护功能（单独调用，非日常流程）

| 功能 | 操作 |
|---|---|
| 构建 / 更新索引 | `python scripts/build.py`（符号表 + dag.yaml + 校验报告） |
| 发现候选 | 加载 find-skills（库技能）→ 候选列表（只给建议，不自动安装） |
| 构成 / 创建技能 | **先查现成积木：能组合就构成**（业务 skill=复用已有 skills 编排，核心是查重 + 声明 requires_skills + 编排步骤）；**没有积木才创建**（specialized=造不存在的原子能力）。流程按 `references/skill-creation.md` 工作规则（查重 → 模板草案 → 沉淀三类要点 → **展示清单用户确认**（名称/描述/依赖含内置/要点/tags/type/场景）→ build 校验 → **独立性检查**（不依赖环境文件、依赖经 requires_skills 声明）→ **通用性检查**（少混项目内容，除非项目专用）→ **简洁检查**（细则入自身 references/）→ **用户确认保存** → 重跑 build）；保存到 generated 目录（`<数据根>/skills/<name>/` 即 data 实例内，**不安装**，build 自动发现） |
| 维护检索元数据 | 编辑 `<数据根>/metadata.extra.json`（aliases/tags/description_zh，不改原技能）→ 重跑 build |
| 清理自生成技能 | `python scripts/clean.py --dry-run` 审阅候选 → `--yes` 确认（移入 trash，不永久删除）→ 重跑 build |
| 重构 | `python scripts/patterns.py`（L1 依赖路径 + L2 步骤模式候选 → LLM 判断 → 用户拍板 → 抽取） |
| 质量 / 能力评估 | `python scripts/evaluate.py`（客观统计 + 检测信号，只出报告；处置由 caller 评判，用户拍板） |

> 各脚本详细用法（build.py / config.py / clean.py / patterns.py 等的参数、示例、候选条件）见 `references/USAGE.md`「脚本详细用法」各节。

## 安装 / 接入

- 把整个 `skill-runner/` 目录放到目标 agent 的技能目录（如 QwenPaw `skills/`、Claude `.claude/skills/`、Codex `.codex/skills/`），与其它技能同级
- 首次使用前先 `python scripts/build.py` 生成符号表（扫描本技能父目录下的其它技能）
- 自定义扫描范围：`python scripts/config.py add <目录>` 持久登记（add/remove 自动重新 build），或 `--lib-dir` 临时追加；`order` 可重排扫描源顺序（同名后者覆盖前者；用法见 `references/USAGE.md`「config.py」）
- 接入 caller 工作纪律（拷到目标 agent 的 AGENTS.md / 规则文件）：

> 执行任务前，先使用 skill-runner 技能查询可用技能

## 快速开始

1. 生成符号表：`python scripts/build.py`
2. 测试检索：`python scripts/lookup.py "你的任务描述"`
3. 正常使用：接到任务 → 检索路由 → 决策 → 执行

## 注意事项（硬规则）

- **确认硬规则**：发现候选、安装、构成/创建、重构抽取，一律先出建议/草案，**用户拍板才执行**——绝不自动落盘
- **不背库**：元技能不含任何技能内容；库（专精/业务 skill）都在旁边的技能目录，按需加载
- **直接命中不展开**：命中业务 skill 直接调用，不替它编排内部子 skill
- **依赖缺失仅提醒**：requires_skills 引用的技能不存在时 build 只给提醒（不阻塞）
- **安装 / 新增 / 修改技能后重跑 build**：符号表会过期，重跑 `python scripts/build.py` 更新

> 详细用法、路径约定、概念模型见 `references/USAGE.md`（设计见 `references/DESIGN.md`）
