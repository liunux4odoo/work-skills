# Himalaya 配置（网易企业邮箱适配 + 凭据安全）

> **本技能适配 himalaya v2.x**，配置格式与 v1 完全不同（v1 的 `backend.type`/`backend.auth.cmd` 在 v2 不存在）。以下均为 v2 格式。

## 1. 配置文件位置与权限

`~/.config/himalaya/config.toml`（权限 600，含凭据时尤其重要）：

```bash
mkdir -p ~/.config/himalaya
chmod 700 ~/.config/himalaya
```

## 2. 网易企业邮箱（163 qiye）适配说明

**为什么需要 `imap.id.auto`：** 网易 163 系列（含企业邮箱 imap.qiye.163.com）要求 IMAP 登录后发送 ID 命令，否则部分操作被服务器拒绝（QwenPaw 内置 qwenpawmail 的 netease_qiye provider 也设置了 `requires_id_command=True`）。himalaya v2 里对应：

```toml
imap.id.auto = true
```

（v2 官方配置注释点名："send ID once signed in, as 163.com and QQ Mail want"。v1 时代的 `backend.extensions.id.send-after-auth` 已废弃。）

**为什么需要 `message.send.save-copy = "已发送"`：** himalaya 发送后默认要存档已发送副本，若未指定会报错；网易企业邮箱默认文件夹名是中文 **已发送**。实测 `--save 已发送` 与 `save-copy = "已发送"` 均正常。

**服务器参数（官方 qwenpawmail netease_qiye provider 结论 + v2 默认）：**

- IMAP：`imap.qiye.163.com:993`，implicit TLS（himalaya 默认）
- SMTP：`smtp.qiye.163.com:465` implicit TLS（himalaya 默认，实测通过）；若 465 被拒可显式 `smtp://smtp.qiye.163.com:994`（qwenpawmail 用的 994）
- 登录名 = 完整邮箱地址；密码 = **客户端授权码**（非登录密码，需在网易邮箱设置中开启 IMAP/SMTP 并生成）

## 3. 完整配置模板（v2 格式）

```toml
# ~/.config/himalaya/config.toml
[accounts.work]
default = true
email = "gnsi_caea@snstc.org"
display-name = "小堆联盟事务"

# IMAP（implicit TLS 993）
imap.server = "imap.qiye.163.com"
imap.id.auto = true                    # 163.com / QQ Mail 必须
imap.sasl.plain.username = "gnsi_caea@snstc.org"
imap.sasl.plain.password.raw = "你的授权码"   # 测试用；生产建议 password.command

# SMTP（implicit TLS 465；若被拒可试 smtp://smtp.qiye.163.com:994）
smtp.server = "smtp.qiye.163.com"
smtp.sasl.plain.username = "gnsi_caea@snstc.org"
smtp.sasl.plain.password.raw = "你的授权码"
message.send.save-copy = "已发送"      # 发送后存入中文文件夹"已发送"

# 文件夹角色（网易企业邮箱中文文件夹名）
mailbox.alias.inbox = "Inbox"
mailbox.alias.sent = "已发送"
mailbox.alias.drafts = "草稿箱"
mailbox.alias.trash = "已删除"
```

多账户时复制 `[accounts.<name>]` 块，留一个 `default = true`。

**凭据安全：** `password.raw` 是明文；生产环境建议 `password.command`（如 `pass show mail/gnsi_caea`）从密码管理读取，不落明文。若用 raw，config.toml 权限必须 600。

## 4. 审批规则（多端）

**推荐直接用脚本安装**（幂等、多端支持）：

```bash
python scripts/setup_policy.py --platform qwenpaw --policy-dir <governance目录>
```

手动追加到目标 agent 的 `policy.yaml`（`<WORKING_DIR>/governance/<agent_id>_<hash>/policy.yaml`）的 `user_rules`：

```yaml
user_rules:
  # 只读命令默认放行
  - match: Bash(*himalaya account *)
    action: allow
    reason: himalaya 账户查询（只读）
  - match: Bash(*himalaya mailboxes *)
    action: allow
    reason: himalaya 文件夹查询（只读）
  - match: Bash(*himalaya envelope *)
    action: allow
    reason: himalaya 邮件列表/搜索（只读）
  - match: Bash(*himalaya message read *)
    action: allow
    reason: himalaya 读邮件（只读）
  - match: Bash(*himalaya message export *)
    action: allow
    reason: himalaya 导出邮件（只读）
  - match: Bash(*himalaya attachment *)
    action: allow
    reason: himalaya 附件下载（只读）
  - match: Bash(*himalaya flag *)
    action: allow
    reason: himalaya 标记查询/修改（无破坏性）
  - match: Bash(*himalaya mailboxes create *)
    action: ask
    reason: himalaya 创建文件夹，需确认
  # 发送/写邮件/删除/移动/复制 → 审批
  - match: Bash(*himalaya message compose *)
    action: ask
    reason: himalaya 写邮件/保存草稿/发送，需确认
  - match: Bash(*himalaya message send *)
    action: ask
    reason: himalaya 发送邮件，需确认
  - match: Bash(*himalaya message move *)
    action: ask
    reason: himalaya 移动邮件，需确认
  - match: Bash(*himalaya message copy *)
    action: ask
    reason: himalaya 复制邮件，需确认
  # v2 删除 = imap store 标记 \Deleted + imap expunge 清除
  - match: Bash(*himalaya imap store *)
    action: ask
    reason: himalaya 删除邮件标记（\Deleted），需确认
  - match: Bash(*himalaya imap expunge *)
    action: ask
    reason: himalaya 清除已删除邮件，需确认
```

**⚠️ 关键**：
- **必须带 `*` 前缀**（`Bash(*himalaya ... *)`）：QwenPaw 的 Bash 规则匹配是 `fnmatch(整条命令)`，**非 substring**。不带前缀的 `Bash(himalaya *)` 匹配不了 `cd /tmp && timeout 60 himalaya ...` 这类复合命令（agent 常加 cd/timeout 前缀），**实测未拦截**。
- **改 policy.yaml 后需重启 QwenPaw 服务生效**（policy 启动时加载）。
- QwenPaw 的 `user_rules` 是**顶层列表**（`- match:` 0 缩进），不是嵌套在键下。

Claude Code / Codex（settings.json）格式：`Bash(himalaya ... *)` 前缀匹配即可（无需 `*` 前缀），写入 `permissions.allow` / `permissions.ask`。

## 5. 验证

```bash
himalaya account list                       # 账户加载正常（应显示 imap, smtp）
himalaya envelope list --page 1 --page-size 5   # 能列邮件
himalaya message read <id>                  # 能读
himalaya mailboxes list                     # 文件夹正常（含 Sent）
```

无 TTY 环境下不要跑 `himalaya account configure`（会进交互 wizard 卡住）。

