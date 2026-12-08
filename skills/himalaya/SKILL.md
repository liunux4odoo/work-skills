---
name: himalaya
description: "CLI to manage emails via IMAP/SMTP. Use `himalaya` to list, read, write, reply, forward, search, organize emails and save drafts with attachments from the terminal. Supports multiple accounts (IMAP/SMTP)."
homepage: https://github.com/pimalaya/himalaya
type: specialized
accepts: 任意需要收发邮件、检索邮件、整理邮件、保存草稿（含附件）的任务；多账户邮箱操作
produces: 邮件列表/内容（JSON 或文本）；已发送邮件；已保存草稿（含附件）；邮件移动/删除/标记结果
requires_skills: []
tags: [邮件, email, himalaya, imap, smtp, 收发, 草稿, 附件, 邮箱]
---

# Himalaya Email CLI（v2.2.1 适配版）

Himalaya 是一个终端邮件客户端，通过 IMAP/SMTP 管理邮件。本技能适配 **himalaya v2.x**（本机已装 v2.2.1，命令结构与 v1 差异大，勿套用 v1 语法）。

> **命令路径**：直接使用 `himalaya`（已安装于 `/data/apps/bin/himalaya`，在 PATH 中）。不要使用 `/tmp/himalaya`（临时下载产物，重启可能被清理）。不确定时先 `which himalaya` 确认。

## References

- `references/configuration.md`（config.toml 配置 + 网易企业邮箱适配 + 凭据安全）
- `scripts/setup_policy.py`（审批策略安装器：多端支持 QwenPaw / Claude Code / Codex，见下「审批策略安装器」节）

## Prerequisites

1. **himalaya CLI v2.x** 已在 PATH（`himalaya --version` 验证）。
2. 配置文件 `~/.config/himalaya/config.toml`（见 references/configuration.md）。
3. IMAP/SMTP 凭据已配置（建议 auth.cmd 从密码管理读取，或 600 权限 TOML）。

## 常用操作（v2 语法）

### 账户与文件夹

```bash
himalaya account list                         # 列出所有账户
himalaya mailboxes list                       # 列出文件夹（v1 是 folder list）
himalaya --account <name> <命令>              # 切换账户
```

### 列邮件 / 搜索

```bash
himalaya envelope list                        # INBOX 默认
himalaya envelope list --folder "Sent"        # 指定文件夹
himalaya envelope list --page 1 --page-size 20
himalaya envelope list --output json          # JSON 输出（脚本友好）
himalaya envelope list from john@example.com subject meeting   # 关键字搜索
```

### 读邮件 / 附件

```bash
himalaya message read 42                      # 读邮件（纯文本）
himalaya message read 42 --mailbox "草稿箱"    # 指定文件夹（中文名直接可用）
himalaya attachment list 42                   # 列出附件（顶层 attachment 命令，非 message 子命令）
himalaya attachment download 42 --dir ~/Downloads   # 下载附件（顶层 attachment 命令）
```

### 写邮件 / 回复 / 转发（v2 推荐：message compose 原生支持附件）

**直接发送：**

```bash
himalaya message compose \
  --from you@example.com \
  --to recipient@example.com \
  --subject "主题" \
  --body "正文" \
  --attach /path/to/file.pdf \
  --send
```

**保存草稿（含附件，写入网页端"草稿"= IMAP `Drafts`）：**

```bash
himalaya message compose \
  --from you@example.com \
  --to recipient@example.com \
  --subject "主题" \
  --body "正文" \
  --attach /path/to/file.pdf \
  --save "Drafts"        # ⚠️ 必须用 Drafts（网易网页端"草稿"），不要用"草稿箱"
```

`--send` 与 `--save` 可同时用（发送并留副本）。`--cc`/`--bcc`/`--body-file`/`--signature` 等见 `message compose --help`。

> **⚠️ 网易判据是文件夹，不是 `\Draft` flag（实测 2026-12-08）**：网易网页端的"草稿"文件夹 = IMAP 字面 **`Drafts`**（英文，无 `\Drafts` 特殊角色标记）；而 IMAP 里带 `\Drafts` 角色标记的 **"草稿箱"**（`&g0l6P3ux-`）在网页端只是**普通文件夹**——同一封带 `\Draft` flag 的邮件，放"草稿箱"显示为普通邮件，移到 `Drafts` 才变成可编辑草稿。所以：
> - **保存草稿必须 `--save "Drafts"`**（himalaya 的 `mailbox.alias.drafts` 已配置为 `Drafts`，`--save drafts`/`--save "Drafts"` 均可）；
> - 不要存到"草稿箱"（那是普通文件夹，网页端不认）；
> - **保险起见 `\Draft` flag 照常加**（用户决定 2026-12-08）：虽然网易判据是文件夹不是 flag，但补 flag 符合 IMAP 惯例、对客户端/其他工具无害，且万一网易改判定逻辑仍安全。保存草稿后补标记：
>
> ```bash
> # 1) 找刚保存的草稿 ID（Drafts 里最新一封）
> himalaya envelope list --mailbox "Drafts" -p 1
> # 2) 补 \Draft flag（保险步骤，触发 ask 审批属正常）
> himalaya imap store <id> --mailbox "Drafts" --flag "\\Draft" --action add
> ```

**回复邮件（必须用 `message reply` 针对原邮件构造，不得凭空新写）：**

```bash
# 回复原邮件 ID 42（自动填 In-Reply-To / References / Re: 主题 / 收件人 / 引用正文）
himalaya message reply 42 \
  --from "小堆联盟事务 <gnsi_caea@snstc.org>" \
  --body "回复正文" \
  --save "Drafts"        # 存草稿：--save Drafts；直接发送：--send

# 也可在回复基础上调整收件人/主题/附件/引用位置
himalaya message reply 42 --to other@example.com --cc x@y.com \
  --subject "Re: 自定义主题" --attach /path/to/file.pdf \
  --posting-style top --save "Drafts"
```

> **⚠️ 回复构造规则（强制）**：凡是撰写**回复邮件**（对方来信 → 我方回信），一律用 `himalaya message reply <原邮件ID>` 构造，**禁止**用 `message compose` 新写一封"看起来像回复"的邮件。理由：`reply` 会自动补 `In-Reply-To`/`References` 头、生成 `Re:` 主题、按 Reply-To/From 推导收件人、引用原正文——保证回复关系在邮件头层面成立（收件人客户端能正确串起会话线程）。用 `compose` 手写会丢失这些头，收件方看到的是孤立新邮件而非"回复"。
> - 原邮件 ID 从 `envelope list`（含目标邮箱如"收到各国回信/42多哥"）获取；
> - 若收件人/主题需要调整，在 `reply` 参数里显式覆盖（`--to`/`--subject`），不要退回到 compose；
> - 转发用 `message forward`（同理自动带 References）。

**复杂邮件（MML 多部件/HTML/签名）：** 需要链式独立 composer（如 `mml`）经临时文件或进程替换喂给 `message send`，见 `message compose --help` 说明。

### 移动 / 复制 / 删除 / 标记

```bash
himalaya message move 42 "已删除" --mailbox "Inbox"    # v2 无 --folder，用 --mailbox
himalaya message copy 42 "已删除" --mailbox "Inbox"
# 删除：v2 无 message delete，用 IMAP 标记 + expunge（需先选文件夹）
himalaya imap store 42 --mailbox "Inbox" --flag "\\Deleted" --action add
himalaya imap expunge "Inbox"
himalaya flag add 42 --flag seen
himalaya flag remove 42 --flag seen
```

## 审批纪律（重要）

邮件操作默认受 agent 框架 governance 门控（规则由 `scripts/setup_policy.py` 安装）：

- **只读命令**（account/mailboxes/envelope list、message read/export/attachment download、flag 查询）→ 默认 allow，直接执行
- **发送 / 回复 / 转发 / 删除 / 移动类命令**（message compose --send、message send、message move、message copy、imap store + expunge 删除）→ 触发 ask 审批卡片，**等用户批准后再执行**，不得跳过

> 审批规则在各 agent 的 `policy.yaml` / `settings.json` 中配置。若某 agent 未配置规则，执行写操作前主动询问用户。

## 审批策略安装器（多端）

`scripts/setup_policy.py` 一键把 himalaya 审批策略写入当前 agent 框架配置，**支持 QwenPaw / Claude Code / OpenAI Codex**：

```bash
python scripts/setup_policy.py                  # 自动检测平台（QwenPaw 优先）
python scripts/setup_policy.py --platform qwenpaw --policy-dir <governance目录>  # 指定
python scripts/setup_policy.py --dry-run        # 只预览不改文件
python scripts/setup_policy.py --write-mode deny  # 写操作改为 deny（默认 ask）
python scripts/setup_policy.py --check          # 校验规则是否齐全（哈希变了也能发现）
python scripts/setup_policy.py --all-agents --read-mode allow  # 批量：所有 agent 读 allow/写 ask（生产推荐）
python scripts/setup_policy.py --all-agents --check  # 批量校验所有 agent
python scripts/setup_policy.py --reorder  # 把已有 himalaya 规则重排到 *(/tmp/**) 之前（修复被 /tmp 放行规则抢先匹配的问题）
```

策略（生产推荐）：
- **allow**：account / mailboxes / envelope / message read / message export / attachment / flag（只读，默认放行）
- **ask**：message compose / message send / message move / message copy / imap store / imap expunge / mailboxes create（写操作）
- `--read-mode ask`：读命令也 ask（**仅测试用**，验证审批路径后应恢复 allow）

要点：
- **幂等 + 自校正**：已存在的规则不重复写入；若已有规则 action 与期望不符（如测试时改成 ask），重跑会自动修正回 allow/ask
- **QwenPaw 规则形态**：`Bash(*himalaya ... *)`——**必须带 `*` 前缀**。QwenPaw 的 Bash 规则匹配是 `fnmatch(整条命令)` 非 substring，不带前缀的 `Bash(himalaya *)` 匹配不了 `cd /tmp && timeout 60 himalaya ...` 这类复合命令（曾实测未拦截）
- **QwenPaw 改 policy.yaml 后需重启服务生效**（policy 启动时加载）
- **QwenPaw policy 目录带哈希**（`<WORKING_DIR>/governance/<agent>_<hash>/`），哈希随 workspace 路径变化。脚本按源码同款算法（sha256(workspace_dir)[:12]）自动定位当前生效目录，**哈希变了也能找到**；`--check` 模式可随时校验规则完整性
- **`--all-agents` 批量**：遍历所有 agent workspace，只写哈希匹配的正确 policy（跳过残留目录），未启动过的 agent 自动跳过。**himalaya 配置与技能是全 agent 共享的，因此所有 agent 的 policy 都应加规则**——新增 agent 后重跑一次即可
- **每日自动检查（可选）**：QwenPaw cron 已配置「himalaya 审批策略每日检查」（每天 9:00，agent 型，tool_safety 关闭），自动跑 `--all-agents --check` 并在缺失时补写。cron 任务 id：`e30255d8`
- Claude Code / Codex 写 `permissions.allow/ask`（`Bash(himalaya ... *)` 前缀匹配即可，无需 `*` 前缀）

## 多账户

```bash
himalaya --account work envelope list
himalaya --account personal message compose --send ...
```

账户在 config.toml 的 `[accounts.<name>]` 定义，一个配置支持 N 个邮箱。

## 输出格式

```bash
himalaya envelope list --output json   # JSON（脚本友好）
himalaya envelope list --output plain  # 纯文本
```

## 调试

```bash
RUST_LOG=debug himalaya envelope list
RUST_LOG=trace RUST_BACKTRACE=1 himalaya envelope list
```

## 注意事项（硬规则）

- **v2 语法**：本机 himalaya 是 v2.2.1，`folder`/`template`/`message export`/`message attachment`/`message delete` 等 v1/v3 子命令已不存在；用 `mailboxes`/`message compose`/`attachment`（顶层）/`imap store + expunge`（删除）
- **非交互**：自动化环境无 TTY，不要跑 `himalaya account configure`（会进 wizard 卡住）；直接改 config.toml
- **草稿+附件**：v2 的 `message compose --attach --save Drafts` 原生支持（实测通过），**不需要** Python smtplib 变通
- **草稿文件夹判据（网易）**：网页端"草稿" = IMAP 字面 `Drafts`（无 `\Drafts` 角色标记）；"草稿箱"（&g0l6P3ux-，带 `\Drafts` 角色标记）在网页端是**普通文件夹**。存草稿必须 `--save "Drafts"`（config 里 `mailbox.alias.drafts = "Drafts"`），存"草稿箱"网页端不认。`\Draft` flag 不影响网易端显示（判据是文件夹不是 flag）
- **163 邮件**：必须配置 `imap.id.auto = true` 与 `message.send.save-copy = "已发送"`（见 references/configuration.md），否则发信失败/无法存已发送
- **文件夹名**：网易企业邮箱实际文件夹是**中文**（草稿箱/已发送/已删除/垃圾邮件），直接传中文名即可；`mailbox.alias` 建议映射：`sent = "已发送"`、`drafts = "草稿箱"`、`trash = "已删除"`
- **删除邮件**：v2 无 `message delete`，用 `imap store <id> --mailbox <文件夹> --flag "\\Deleted" --action add` + `imap expunge <文件夹>`（两步，expunge 是位置参数）
- **凭据安全**：授权码等敏感信息不进对话、不落明文日志；config.toml 权限 600
