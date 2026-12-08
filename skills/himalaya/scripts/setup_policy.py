#!/usr/bin/env python3
"""himalaya 技能 · 审批策略安装器（多端支持）

把 himalaya 邮件 CLI 的审批策略写入当前 agent 框架的配置：

- QwenPaw   : governance/policy.yaml  user_rules（Bash(*himalaya *) 前缀通配，兼容复合命令）
- Claude Code: ~/.claude/settings.json 或 .claude/settings.json  permissions.allow/ask
- OpenAI Codex: ~/.codex/settings.json 或 .codex/settings.json  permissions.allow/ask

策略（默认）：
- 只读命令（account/mailboxes/envelope/message read/attachment/flag）→ allow
- 写操作（compose/send/delete/move/copy/mailboxes create）→ ask

用法：
  python setup_policy.py [--platform auto|qwenpaw|claude|codex] [--scope user|project|local]
                         [--dry-run] [--quiet] [--write-mode ask|deny] [--policy-dir PATH]

说明：
- 幂等：已存在的规则不重复写入；重复运行安全。
- --dry-run：只打印将要写入的内容，不改文件。
- QwenPaw 的 policy.yaml 修改后需重启 QwenPaw 服务才生效。
"""

import argparse
import json
import os
import sys
from pathlib import Path

# ---------------------------------------------------------------------------
# 规则定义
# ---------------------------------------------------------------------------
# 只读命令 → allow
READ_RULES = [
    "himalaya account",
    "himalaya mailboxes",
    "himalaya envelope",
    "himalaya message read",
    "himalaya message export",
    "himalaya attachment",
    "himalaya flag",
]
# 写操作 → ask
WRITE_RULES = [
    "himalaya message compose",
    "himalaya message send",
    "himalaya message move",
    "himalaya message copy",
    "himalaya imap store",
    "himalaya imap expunge",
    "himalaya mailboxes create",
]

QWENPAW_REASONS = {
    "himalaya account": "himalaya 账户查询（只读）",
    "himalaya mailboxes": "himalaya 文件夹查询（只读）",
    "himalaya envelope": "himalaya 邮件列表/搜索（只读）",
    "himalaya message read": "himalaya 读邮件（只读）",
    "himalaya message export": "himalaya 导出邮件（只读）",
    "himalaya attachment": "himalaya 附件下载（只读）",
    "himalaya flag": "himalaya 标记查询/修改（无破坏性）",
    "himalaya message compose": "himalaya 写邮件/保存草稿/发送，需确认",
    "himalaya message send": "himalaya 发送邮件，需确认",
    "himalaya message move": "himalaya 移动邮件，需确认",
    "himalaya message copy": "himalaya 复制邮件，需确认",
    "himalaya imap store": "himalaya 删除邮件标记（\\Deleted），需确认",
    "himalaya imap expunge": "himalaya 清除已删除邮件，需确认",
    "himalaya mailboxes create": "himalaya 创建文件夹，需确认",
}


def qwenpaw_rule(cmd: str, action: str) -> dict:
    """QwenPaw policy.yaml user_rules 条目。Bash 规则用 * 前缀兼容复合命令。"""
    return {
        "match": f"Bash(*{cmd} *)",
        "action": action,
        "reason": QWENPAW_REASONS[cmd],
    }


def claude_rule(cmd: str) -> str:
    """Claude Code / Codex settings.json 权限规则字符串。"""
    return f"Bash({cmd} *)"


# ---------------------------------------------------------------------------
# QwenPaw policy.yaml
# ---------------------------------------------------------------------------
def find_qwenpaw_policy() -> Path | None:
    """定位 QwenPaw policy.yaml。优先按源码同款算法精确匹配，其次 fallback。"""
    return find_qwenpaw_policy_exact() or find_qwenpaw_policy_fallback()


def qwenpaw_working_dir() -> Path | None:
    """QwenPaw WORKING_DIR：QWENPAW_WORKING_DIR / COPAW_WORKING_DIR / 默认 ~/.qwenpaw。"""
    wd = os.environ.get("QWENPAW_WORKING_DIR") or os.environ.get("COPAW_WORKING_DIR")
    if wd:
        return Path(wd)
    home = Path.home()
    if (home / ".copaw").exists():
        return home / ".copaw"
    return home / ".qwenpaw"


def find_qwenpaw_policy_exact() -> Path | None:
    """按 QwenPaw 源码同款算法定位当前 agent 的 policy.yaml。

    源码逻辑（resource_governor.py）::
        ws_resolved = str(workspace_dir.resolve())
        ws_hash = sha256(ws_resolved)[:12]
        policy_dir = governance_dir / f"{workspace_dir.name}_{ws_hash}"

    workspace_dir 为 agent workspace（<WORKING_DIR>/workspaces/<agent_id>）。
    定位优先级：
    1. 当前进程 PWD 若在 <WORKING_DIR>/workspaces/<agent> 内 → 用它推导（脚本通常在 agent workspace 运行）
    2. QWENPAW_AGENT_ID / COPAW_AGENT_ID 环境变量
    3. 遍历 workspaces 下所有目录（按 policy mtime 最近优先）
    """
    import hashlib

    wd = qwenpaw_working_dir()
    if not wd:
        return None
    gov = wd / "governance"
    if not gov.is_dir():
        return None
    ws_root = wd / "workspaces"

    def policy_for(ws: Path) -> Path | None:
        if not ws.is_dir():
            return None
        ws_resolved = str(ws.resolve())
        ws_hash = hashlib.sha256(ws_resolved.encode("utf-8")).hexdigest()[:12]
        p = gov / f"{ws.name}_{ws_hash}" / "policy.yaml"
        return p if p.is_file() else None

    # 1. PWD 推导（当前进程工作目录在 agent workspace 内）
    try:
        cwd = Path.cwd().resolve()
        for parent in [cwd, *cwd.parents]:
            if ws_root.resolve() == parent.parent:
                p = policy_for(parent)
                if p:
                    return p
    except OSError:
        pass

    # 2. 环境变量指定 agent id
    agent_id = os.environ.get("QWENPAW_AGENT_ID") or os.environ.get("COPAW_AGENT_ID")
    if agent_id:
        p = policy_for(ws_root / agent_id)
        if p:
            return p

    # 3. 遍历（按 mtime 最近的 policy 优先，活跃 agent 通常最近写入）
    best: tuple[float, Path] | None = None
    if ws_root.is_dir():
        for d in ws_root.iterdir():
            if not d.is_dir():
                continue
            p = policy_for(d)
            if p:
                try:
                    mtime = p.stat().st_mtime
                except OSError:
                    mtime = 0
                if best is None or mtime > best[0]:
                    best = (mtime, p)
    return best[1] if best else None


def find_qwenpaw_policy_fallback() -> Path | None:
    """fallback：当前目录向上找 governance/<agent>_<hash>/policy.yaml（排除明显的旧目录）。"""
    cwd = Path.cwd()
    for parent in [cwd, *cwd.parents]:
        gov = parent / "governance"
        if gov.is_dir():
            for d in gov.iterdir():
                p = d / "policy.yaml"
                if p.is_file():
                    return p
    return None


def find_qwenpaw_policy_all() -> list[tuple[str, Path, bool]]:
    """遍历所有 agent workspace，返回 (agent_id, 哈希匹配的 policy 路径, 是否已存在)。

    只返回哈希匹配的正确目录；残留目录（哈希不匹配的历史遗留）不返回。
    """
    import hashlib

    wd = qwenpaw_working_dir()
    if not wd:
        return []
    gov = wd / "governance"
    ws_root = wd / "workspaces"
    if not gov.is_dir() or not ws_root.is_dir():
        return []
    results: list[tuple[str, Path, bool]] = []
    for ws in sorted(ws_root.iterdir()):
        if not ws.is_dir() or ws.name.startswith("."):
            continue
        ws_resolved = str(ws.resolve())
        ws_hash = hashlib.sha256(ws_resolved.encode("utf-8")).hexdigest()[:12]
        p = gov / f"{ws.name}_{ws_hash}" / "policy.yaml"
        results.append((ws.name, p, p.is_file()))
    return results


def update_qwenpaw_all(dry_run: bool, write_mode: str, read_mode: str = "allow") -> list[str]:
    """批量：对所有有 policy 的 agent 写入 himalaya 规则。返回实际新增的 match 列表。"""
    import yaml

    added_all: list[str] = []
    for agent_id, policy_path, exists in find_qwenpaw_policy_all():
        if not exists:
            print(f"[SKIP] {agent_id}: policy 未生成（agent 尚未启动过），跳过")
            continue
        # 无论规则是否齐全，都先确保 himalaya 规则排在 *(/tmp/**) 之前（顺序修复，幂等）
        reorder_qwenpaw(policy_path, dry_run)
        # 检查是否已有规则且 action 正确（幂等；action 不符也需修正）
        try:
            doc = yaml.safe_load(policy_path.read_text())
            rules = doc.get("user_rules") or []
            existing = {r.get("match") for r in rules if isinstance(r, dict)}
            read_action = "allow" if read_mode == "allow" else "ask"
            expected: dict[str, str] = {
                qwenpaw_rule(c, read_action)["match"]: read_action for c in READ_RULES
            }
            expected.update({
                qwenpaw_rule(c, "ask")["match"]: "ask" for c in WRITE_RULES
            })
            need = set(expected.keys())
            if need.issubset(existing):
                # 全部存在还要检查 action 是否都正确
                action_ok = all(
                    r.get("action") == expected.get(r.get("match"), r.get("action"))
                    for r in rules if isinstance(r, dict)
                )
                if action_ok:
                    print(f"[SKIP] {agent_id}: 规则已齐全（{policy_path.parent.name}）")
                    continue
            # 有缺失或 action 不符 → 交给 update_qwenpaw 处理
        except Exception as e:
            print(f"[WARN] {agent_id}: 读取 policy 失败 {e}")
            continue
        n = len(update_qwenpaw(policy_path, dry_run, write_mode, read_mode))
        if n:
            added_all.append(f"{agent_id}(+{n})")
    return added_all


def check_qwenpaw_all() -> tuple[int, int]:
    """批量校验：返回 (agent总数, 缺失规则的agent数)。"""
    missing_agents: list[str] = []
    total = 0
    for agent_id, policy_path, exists in find_qwenpaw_policy_all():
        if not exists:
            continue
        total += 1
        print(f"--- {agent_id} ---")
        miss = check_qwenpaw(policy_path)
        if miss:
            missing_agents.append(agent_id)
    print(f"\n批量校验: {total} 个 agent，{len(missing_agents)} 个缺失")
    if missing_agents:
        print("缺失 agent: " + ", ".join(missing_agents))
    return total, len(missing_agents)


def update_qwenpaw(policy_path: Path, dry_run: bool, write_mode: str, read_mode: str = "allow") -> list[str]:
    """向 policy.yaml 的 user_rules 追加 himalaya 规则。返回新增条数。"""
    import yaml

    text = policy_path.read_text()
    try:
        doc = yaml.safe_load(text)
    except Exception as e:
        print(f"[ERROR] 解析 {policy_path} 失败: {e}", file=sys.stderr)
        return []

    rules = doc.get("user_rules") or []
    if not isinstance(rules, list):
        rules = []

    new_rules = []
    fixed_rules = []
    # 幂等检查：已存在的 match 不重复；但 action 与期望不符时记录待修正
    existing = {r.get("match") for r in rules if isinstance(r, dict)}
    # match -> 期望 action 的映射（用于修正已有规则）
    expected: dict[str, str] = {}
    for cmd in READ_RULES:
        action = "allow" if read_mode == "allow" else "ask"
        expected[qwenpaw_rule(cmd, action)["match"]] = action
    for cmd in WRITE_RULES:
        action = "ask" if write_mode == "ask" else "deny"
        expected[qwenpaw_rule(cmd, action)["match"]] = action

    for r in rules:
        if not isinstance(r, dict):
            continue
        m = r.get("match", "")
        if m in expected and r.get("action") != expected[m]:
            fixed_rules.append((m, r.get("action"), expected[m]))

    for cmd in READ_RULES:
        action = "allow" if read_mode == "allow" else "ask"
        r = qwenpaw_rule(cmd, action)
        if r["match"] not in existing:
            new_rules.append(r)
            existing.add(r["match"])
    for cmd in WRITE_RULES:
        action = "ask" if write_mode == "ask" else "deny"
        r = qwenpaw_rule(cmd, action)
        if r["match"] not in existing:
            new_rules.append(r)
            existing.add(r["match"])

    if not new_rules and not fixed_rules:
        print(f"[SKIP] {policy_path}: himalaya 规则已全部存在且 action 正确")
        return []

    if dry_run:
        if new_rules:
            print(f"[DRY-RUN] 将向 {policy_path} 追加 {len(new_rules)} 条规则:")
            for r in new_rules:
                print(f"  - match: {r['match']}  action: {r['action']}  reason: {r['reason']}")
        if fixed_rules:
            print(f"[DRY-RUN] 将修正 {len(fixed_rules)} 条规则 action:")
            for m, old, new in fixed_rules:
                print(f"  - {m}: {old} -> {new}")
        return [r["match"] for r in new_rules] + [m for m, _, _ in fixed_rules]

    # 修正已有规则的 action（文本级替换，保持格式）
    if fixed_rules:
        text = policy_path.read_text()
        for m, old, new in fixed_rules:
            # 找到该规则块中 action 行（match 行之后最近的 action: 行）
            import re as _re
            pattern = _re.compile(
                rf"(- match: {_re.escape(m)}\n(?:[^\n]*\n)*?)(\s+action: ){old}\n"
            )
            text, n = pattern.subn(rf"\1\2{new}\n", text)
            if n == 0:
                print(f"[WARN] {policy_path}: 未能修正 {m} 的 action")
        policy_path.write_text(text)
        print(f"[OK] {policy_path}: 已修正 {len(fixed_rules)} 条规则 action")
        # 修正完成即返回（可能无新增规则）
        if not new_rules:
            return [m for m, _, _ in fixed_rules]

    # 追加新规则（保持原格式）。插入位置：`*(/tmp/**)` 规则之前（若存在），否则 user_rules 末尾。
    # 原因：内置默认规则 *(/tmp/**) ALLOW 用 substring 匹配，会抢先放行 `/tmp/himalaya ...` 命令，
    # 导致后面的 himalaya ask 规则失效（Phase 2 first-match-wins）。
    if new_rules:
        text = policy_path.read_text()
        lines = text.splitlines()
        # 找 user_rules: 行和第一个列表项（- match:）的行号
        idx = next(i for i, l in enumerate(lines) if l.strip().startswith("user_rules:"))
        # 找该列表最后一项（下一个顶层键或文件末尾）
        end = len(lines)
        for j in range(idx + 1, len(lines)):
            line = lines[j]
            if line and not line.startswith((" ", "-", "\t")) and not line.strip() == "":
                end = j
                break
        # 插入点：`*(/tmp/**)` 规则块起始行（若存在），否则末尾
        insert_at = end
        for j in range(idx + 1, end):
            if lines[j].strip() in ("- match: '*(/tmp/**)'", '- match: "*(/tmp/**)"', "- '*(/tmp/**)'"):
                insert_at = j
                break
        # QwenPaw policy.yaml 的 user_rules 列表项是 0 缩进（顶层列表）
        indent = ""  # user_rules 项缩进 0 空格（顶层列表）
        block = "\n".join(
            f"{indent}- match: {r['match']}\n"
            f"{indent}  action: {r['action']}\n"
            f"{indent}  reason: {r['reason']}"
            for r in new_rules
        )
        new_lines = lines[:insert_at] + block.splitlines() + lines[insert_at:]
        policy_path.write_text("\n".join(new_lines) + "\n")
        print(f"[OK] {policy_path}: 已插入 {len(new_rules)} 条 himalaya 规则到 *(/tmp/**) 之前（需重启 QwenPaw 生效）")
        return [r["match"] for r in new_rules] + [m for m, _, _ in fixed_rules]


def reorder_qwenpaw(policy_path: Path, dry_run: bool = False) -> list[str]:
    """把 himalaya 规则重排到 `*(/tmp/**)` 规则之前（修复被 /tmp 放行规则抢先的问题）。

    背景：内置默认规则 `*(/tmp/**)`（ALLOW，substring 匹配）若排在 himalaya 规则之前，
    则 `himalaya ... /tmp/...` 或 `/tmp/himalaya ...` 命令会先被 /tmp 规则放行，
    绕过后面的 himalaya ask 规则（Phase 2 first-match-wins）。

    返回实际移动的 himalaya match 列表；已在 /tmp 规则之前的返回 []。
    """
    import re as _re

    text = policy_path.read_text(encoding="utf-8")
    lines = text.splitlines(keepends=True)

    # 定位 user_rules 区块
    start = next((i for i, l in enumerate(lines) if l.strip().startswith("user_rules:")), None)
    if start is None:
        return []
    end = len(lines)
    for j in range(start + 1, len(lines)):
        if lines[j].strip() and not lines[j].startswith((" ", "-", "\t")):
            end = j
            break

    # 解析规则块（- match: 起始，后续缩进行归属）
    blocks: list[tuple[int, int, str]] = []
    i = start + 1
    while i < end:
        m = _re.match(r"\s*- match:\s*(.*)", lines[i])
        if m:
            bstart = i
            match = m.group(1).strip().strip("'\"")
            i += 1
            while i < end and (lines[i].startswith(" ") or lines[i].startswith("\t")):
                i += 1
            blocks.append((bstart, i, match))
        else:
            i += 1

    himalaya_blocks = [b for b in blocks if "himalaya" in b[2]]
    tmp_blocks = [b for b in blocks if b[2] == "*(/tmp/**)"]
    if not himalaya_blocks or not tmp_blocks:
        return []
    # 是否已全部在 tmp 之前？
    tmp_start = tmp_blocks[0][0]
    himalaya_starts = [b[0] for b in himalaya_blocks]
    if all(h < tmp_start for h in himalaya_starts):
        return []  # 已正确

    if dry_run:
        print(f"[DRY-RUN] {policy_path}: 需重排 {len(himalaya_blocks)} 条 himalaya 规则到 *(/tmp/**) 之前")
        return [b[2] for b in himalaya_blocks]

    # 剪切 himalaya 块（保持相对顺序），插入到 tmp 块起始行之前
    himalaya_text = "".join("".join(lines[b[0]:b[1]]) for b in himalaya_blocks)
    remaining = [l for i, l in enumerate(lines) if not any(b[0] <= i < b[1] for b in himalaya_blocks)]
    # 在 remaining 中找到 tmp 块起始行
    tmp_idx = next(i for i, l in enumerate(remaining) if l.strip().strip("'\"") == "*(/tmp/**)" or "- match: '*(/tmp/**)'" in l or "- match: \"*(/tmp/**)\"" in l or l.strip() == "- '*(/tmp/**)'")
    new_lines = remaining[:tmp_idx] + [himalaya_text] + remaining[tmp_idx:]
    policy_path.write_text("".join(new_lines), encoding="utf-8")
    print(f"[OK] {policy_path}: 已重排 {len(himalaya_blocks)} 条 himalaya 规则到 *(/tmp/**) 之前（需重启 QwenPaw 生效）")
    return [b[2] for b in himalaya_blocks]


# ---------------------------------------------------------------------------
# Claude Code / Codex settings.json
# ---------------------------------------------------------------------------
def claude_settings_paths(scope: str) -> list[Path]:
    home = Path.home()
    cwd = Path.cwd()
    if scope == "user":
        return [home / ".claude" / "settings.json", home / ".codex" / "settings.json"]
    if scope == "local":
        return [cwd / ".claude" / "settings.local.json", cwd / ".codex" / "settings.local.json"]
    return [cwd / ".claude" / "settings.json", cwd / ".codex" / "settings.json"]


def update_settings_json(
    path: Path, dry_run: bool, write_mode: str
) -> list[str]:
    """向 Claude/Codex settings.json 追加 permissions.allow/ask。"""
    if not path.exists():
        data: dict = {"permissions": {"allow": [], "ask": [], "deny": []}}
    else:
        try:
            data = json.loads(path.read_text())
        except Exception as e:
            print(f"[ERROR] 解析 {path} 失败: {e}", file=sys.stderr)
            return []
        data.setdefault("permissions", {})
        perms = data["permissions"]
        perms.setdefault("allow", [])
        perms.setdefault("ask", [])
        perms.setdefault("deny", [])

    perms = data["permissions"]
    allow_list = perms["allow"]
    ask_list = perms["ask"]

    new_rules = []
    for cmd in READ_RULES:
        rule = claude_rule(cmd)
        if rule not in allow_list:
            allow_list.append(rule)
            new_rules.append(f"allow: {rule}")
    for cmd in WRITE_RULES:
        rule = claude_rule(cmd)
        target = ask_list if write_mode == "ask" else perms["deny"]
        if rule not in target and rule not in allow_list:
            target.append(rule)
            new_rules.append(f"{'ask' if write_mode == 'ask' else 'deny'}: {rule}")

    if not new_rules:
        print(f"[SKIP] {path}: himalaya 规则已全部存在")
        return []

    if dry_run:
        print(f"[DRY-RUN] 将写入 {path}:")
        for r in new_rules:
            print(f"  {r}")
        return new_rules

    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n")
    print(f"[OK] {path}: 已写入 {len(new_rules)} 条 himalaya 权限规则")
    return new_rules


# ---------------------------------------------------------------------------
# 主流程
# ---------------------------------------------------------------------------
def detect_platform() -> str:
    """自动检测当前 agent 框架。"""
    if os.environ.get("QWENPAW_WORKING_DIR") or os.environ.get("QWENPAW_AGENT_ID"):
        return "qwenpaw"
    if Path.home().joinpath(".claude").exists():
        return "claude"
    if Path.home().joinpath(".codex").exists():
        return "codex"
    return "qwenpaw"  # 默认 QwenPaw


# ---------------------------------------------------------------------------
# 校验
# ---------------------------------------------------------------------------
def check_qwenpaw(policy_path: Path) -> int:
    """校验 QwenPaw policy.yaml 中 himalaya 规则完整性。返回缺失数。"""
    import yaml

    try:
        doc = yaml.safe_load(policy_path.read_text())
    except Exception as e:
        print(f"[ERROR] 解析 {policy_path} 失败: {e}", file=sys.stderr)
        return len(READ_RULES) + len(WRITE_RULES)

    rules = doc.get("user_rules") or []
    existing = {r.get("match") for r in rules if isinstance(r, dict)}
    print(f"policy: {policy_path}")
    print(f"  user_rules 总数: {len(rules)}")

    # 顺序检查：himalaya 规则必须在 *(/tmp/**) 之前（否则会被 substring 匹配的 /tmp ALLOW 抢先放行）
    order_issues = 0
    himalaya_first = next((i for i, r in enumerate(rules) if isinstance(r, dict) and "himalaya" in (r.get("match") or "")), None)
    tmp_first = next((i for i, r in enumerate(rules) if isinstance(r, dict) and (r.get("match") or "") == "*(/tmp/**)"), None)
    if himalaya_first is not None and tmp_first is not None and tmp_first < himalaya_first:
        order_issues = 1
        print("  [ORDER] ⚠️ *(/tmp/**) 规则排在 himalaya 规则之前，会抢先放行 /tmp/himalaya ... 命令；"
              "运行 setup_policy.py --reorder 修复")

    missing = []
    for cmd in READ_RULES:
        m = qwenpaw_rule(cmd, "allow")["match"]
        if m not in existing:
            missing.append((m, "allow"))
    for cmd in WRITE_RULES:
        m = qwenpaw_rule(cmd, "ask")["match"]
        if m not in existing:
            missing.append((m, "ask"))

    if missing:
        print(f"  [MISSING] {len(missing)} 条 himalaya 规则缺失：")
        for m, a in missing:
            print(f"    {m} -> {a}")
    else:
        print("  [OK] himalaya 审批规则齐全")
    return len(missing) + order_issues


def main() -> int:
    ap = argparse.ArgumentParser(description="himalaya 审批策略安装器（多端）")
    ap.add_argument("--platform", choices=["auto", "qwenpaw", "claude", "codex"], default="auto")
    ap.add_argument("--scope", choices=["user", "project", "local"], default="project")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--write-mode", choices=["ask", "deny"], default="ask",
                    help="写操作策略：ask=需审批（默认）、deny=禁止")
    ap.add_argument("--policy-dir", help="QwenPaw governance 目录（覆盖自动检测）")
    ap.add_argument("--check", action="store_true",
                    help="只校验规则完整性（不修改文件），哈希变了也能发现")
    ap.add_argument("--all-agents", action="store_true",
                    help="QwenPaw：批量处理所有 agent（跳过残留目录，只写哈希匹配的）")
    ap.add_argument("--read-mode", choices=["allow", "ask"], default="allow",
                    help="读命令策略：allow=直接放行（默认）、ask=也需审批")
    ap.add_argument("--reorder", action="store_true",
                    help="QwenPaw：把已有 himalaya 规则重排到 *(/tmp/**) 之前（修复被 /tmp 规则抢先放行的顺序问题）")
    args = ap.parse_args()

    platform = args.platform
    if platform == "auto":
        platform = detect_platform()
    print(f"目标平台: {platform} | scope={args.scope} | write-mode={args.write_mode} | read-mode={args.read_mode}")

    if args.all_agents and platform == "qwenpaw":
        if args.check:
            total, missing = check_qwenpaw_all()
            return 0 if missing == 0 else 2
        added = update_qwenpaw_all(args.dry_run, args.write_mode, args.read_mode)
        if args.dry_run:
            print(f"\n共 {len(added)} 个 agent 待更新（dry-run，未改动文件）")
        else:
            print(f"\n完成：{len(added)} 个 agent 新增了规则；其余已齐全或未生成 policy")
        return 0

    if args.check and platform == "qwenpaw":
        policy = None
        if args.policy_dir:
            p = Path(args.policy_dir) / "policy.yaml"
            if p.is_file():
                policy = p
        else:
            policy = find_qwenpaw_policy()
        if not policy:
            print("[ERROR] 未找到 QwenPaw policy.yaml。可用 --policy-dir 指定。", file=sys.stderr)
            return 1
        missing = check_qwenpaw(policy)
        print(f"\n校验结果: {'通过' if missing == 0 else f'缺失 {missing} 条'}（缺失时运行 setup_policy.py 自动补写）")
        return 0 if missing == 0 else 2

    added = []
    if platform == "qwenpaw":
        policy = None
        if args.policy_dir:
            p = Path(args.policy_dir) / "policy.yaml"
            if p.is_file():
                policy = p
        else:
            policy = find_qwenpaw_policy()
        if not policy:
            print("[ERROR] 未找到 QwenPaw policy.yaml。可用 --policy-dir 指定。", file=sys.stderr)
            return 1
        print(f"使用 policy: {policy}")
        added = update_qwenpaw(policy, args.dry_run, args.write_mode, args.read_mode)
        if args.reorder:
            reorder_qwenpaw(policy, args.dry_run)
    elif platform in ("claude", "codex"):
        # 目标文件：claude 用 .claude，codex 用 .codex；自动模式下两个都写
        paths = claude_settings_paths(args.scope)
        for p in paths:
            if platform == "claude" and ".codex" in str(p):
                continue
            if platform == "codex" and ".claude" in str(p):
                continue
            added += update_settings_json(p, args.dry_run, args.write_mode)
    else:
        print(f"[ERROR] 不支持的平台: {platform}", file=sys.stderr)
        return 1

    if args.dry_run:
        print(f"\n共 {len(added)} 条规则待写入（dry-run，未改动文件）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
