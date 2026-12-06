---
name: <技能名>
description: <一句话说明，检索用（docstring 摘要）>
type: <specialized | business>
accepts: <宽范围输入声明：我能接受什么样的输入>
produces: <宽范围输出声明：我能给出什么样的输出>
requires_skills: [<依赖技能名，business 必填；specialized 留空>]
tags: [<触发词，业务术语优先>]
generated_by: skill-runner
created: <YYYY-MM-DD>
---

# <技能名>

## 用途

<这个技能解决什么问题，什么时候该用它（3~5 句）>

## 适用场景

- <场景1>
- <场景2>

## 输入 / 输出（协商式契约）

- 输入：<宽范围描述，如"任意主题；可带素材或不带">
- 输出：<宽范围描述，如"结构化报告 + 落盘 docx">

> 契约是协商式的：实际调用时由执行 agent 结合当前上下文自主决定怎么传参、怎么用输出，不要求静态精确匹配。

## 步骤

<!-- 业务 skill 用以下格式组织调用序列（供 patterns.py L2 检测使用） -->

### 步骤1：<动词开头的短语>

- 调用: <被调 skill 名或动作>
- 输入: <来源>
- 输出: <去向>

### 步骤2：<动词开头的短语>

- 调用: <被调 skill 名或动作>
- 输入: <来源>
- 输出: <去向>

## 注意事项

- <易错点 / 边界 / 反例>

<!--
说明：
- generated_by / created 仅自动生成时保留；手写技能可删除这两个字段。
- 自动生成技能默认保存到 <数据根>/skills/<name>/（默认 <skill-runner 安装目录>/data/skills/；用户明确指定时放指定位置）。
-->
