#!/usr/bin/env python3
"""skill-runner 技能路由规则同步：生成/检查/写入 AGENTS.md 接入块。

规则为静态 lookup-first 协议（先查询可用技能再决定），不含触发词示例——
覆盖范围由查询机制保证（实时反映全部技能），无需动态维护。

状态（data/config.json 的 rule_sync 字段）:
  mode: ask(默认,每次提示) / auto(自动写入) / off(不更新)
  file: 目标规则文件（相对 cwd 或绝对），默认 AGENTS.md
"""

import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import load_config

RULE_START = "<!-- skill-runner-rule:start -->"
RULE_END = "<!-- skill-runner-rule:end -->"
DEFAULT_FILE = "AGENTS.md"
DEFAULT_MODE = "ask"


def build_rule_text() -> str:
    """生成静态接入规则块（含标记）。极简：只要求先查询，细节在 SKILL.md 由 caller 自行掌握。"""
    lines = [
        RULE_START,
        "## 技能路由（skill-runner）",
        "",
        "执行任务前，先使用 skill-runner 技能查询可用技能；如何查询、如何选择以该技能说明为准。",
        RULE_END,
    ]
    return "\n".join(lines) + "\n"


def target_path() -> Path:
    """目标规则文件：rule_sync.file 指定（相对 cwd 或绝对），默认 cwd/AGENTS.md。"""
    cfg = (load_config().get("rule_sync") or {})
    f = cfg.get("file") or DEFAULT_FILE
    p = Path(f)
    if not p.is_absolute():
        p = Path.cwd() / p
    return p


def current_rule_block(text: str) -> str:
    """提取文件中已存在的规则块（含标记），无则返回空串。"""
    if RULE_START not in text or RULE_END not in text:
        return ""
    start = text.index(RULE_START)
    end = text.index(RULE_END) + len(RULE_END)
    return text[start:end]


def _write(target: Path, old_text: str, old_block: str, new_block: str, exists: bool) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    if exists:
        shutil.copy2(target, str(target) + ".bak")  # 备份（保留最近一份，可回滚）
    if old_block:
        new_text = old_text.replace(old_block, new_block.rstrip("\n"))
    else:
        sep = "\n\n" if old_text.rstrip("\n") else ""
        new_text = old_text.rstrip("\n") + sep + new_block
    target.write_text(new_text, encoding="utf-8")


def check_and_sync() -> None:
    """build 结束后调用：按 mode 检查/写入/提示。规则为静态文本，接入后永久静默。"""
    cfg = (load_config().get("rule_sync") or {})
    mode = cfg.get("mode") or DEFAULT_MODE
    if mode == "off":
        return
    new_block = build_rule_text()
    target = target_path()
    exists = target.exists()
    old_text = target.read_text(encoding="utf-8") if exists else ""
    old_block = current_rule_block(old_text)
    if old_block.strip() == new_block.strip():
        return  # 已接入且为最新版本，静默
    if mode == "auto":
        _write(target, old_text, old_block, new_block, exists)
        print(f"[rule] 已自动{'更新' if old_block else '写入'}技能路由规则: {target}")
    else:  # ask
        if old_block:
            print(f"[rule] 技能路由规则可更新（skill-runner 版本变化）: {target}")
        else:
            print(f"[rule] {target} 未接入技能路由规则。运行 `python {Path(__file__).resolve().parent / 'config.py'} rule --apply` 写入（或设 --mode auto/off）")
        for line in new_block.splitlines():
            print(f"    | {line}")


def apply_rule() -> int:
    """强制写入/更新规则文件（用户确认后调用）。"""
    new_block = build_rule_text()
    target = target_path()
    exists = target.exists()
    old_text = target.read_text(encoding="utf-8") if exists else ""
    old_block = current_rule_block(old_text)
    _write(target, old_text, old_block, new_block, exists)
    print(f"[rule] 已写入技能路由规则: {target}")
    print(f"[rule] 备份: {target}.bak")
    return 0


if __name__ == "__main__":
    # 手动查看当前生成的规则文本（不写入）
    print(build_rule_text())
    sys.exit(0)
