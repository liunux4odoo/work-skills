#!/usr/bin/env python3
"""skill-runner 技能路由规则同步：生成/检查/写入 AGENTS.md 接入块。

规则块由 <!-- skill-runner-rule:start/end --> 标记包裹，可安全重复写入/更新。
触发条件（中文 tags）由 build 后从符号表动态生成，不硬编码。

状态（data/config.json 的 rule_sync 字段）:
  mode: ask(默认,每次提示) / auto(自动写入) / off(不更新)
  file: 目标规则文件（相对 cwd 或绝对），默认 AGENTS.md
"""

import json
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import get_data_root, get_skill_dir, has_cjk, load_config

RULE_START = "<!-- skill-runner-rule:start -->"
RULE_END = "<!-- skill-runner-rule:end -->"
DEFAULT_FILE = "AGENTS.md"
DEFAULT_MODE = "ask"
MAX_TRIGGER_LEN = 60  # 触发词列表最长字符数（过长截断 + "等"）


def load_symbols() -> dict:
    p = get_data_root() / "symbols.json"
    if not p.exists():
        return {}
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return {}


def collect_trigger_words(symbols: dict) -> list[str]:
    """收集全部技能的中文 tags，去重保序。"""
    words: list[str] = []
    seen: set[str] = set()
    for name, meta in symbols.items():
        if name == "_meta":
            continue
        for t in meta.get("tags", []) or []:
            if has_cjk(t) and t not in seen:
                seen.add(t)
                words.append(t)
    return words


def _shorten(words: list[str]) -> str:
    """触发词列表太长时截断，末尾加 '等'。"""
    joined = "、".join(words)
    if len(joined) <= MAX_TRIGGER_LEN:
        return joined
    acc = ""
    for w in words:
        if acc and len(acc) + 1 + len(w) > MAX_TRIGGER_LEN:
            break
        acc = f"{acc}、{w}" if acc else w
    return acc + "等"


def build_rule_text(symbols: dict) -> str:
    """生成完整规则块（含标记）。触发词从符号表动态生成。"""
    skill_dir = get_skill_dir()
    words = collect_trigger_words(symbols)
    triggers = _shorten(words) if words else "画图/文档/PDF/OCR/记忆检索/多智能体编排等"
    lines = [
        RULE_START,
        "## 技能路由（skill-runner）",
        "",
        f"收到任务后先判断：是否需要专业能力支持（{triggers}）？",
        f"- 需要 → 加载 skill-runner（Skill 工具按 skill-runner 加载；不在技能列表则 read_file {skill_dir}/SKILL.md）→ 运行 lookup（python {skill_dir}/scripts/lookup.py \"任务描述\"）检索 → 命中按该技能执行；未命中按常规方式或询问用户是否创建",
        "- 不需要 → 直接执行，不强行加载",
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
    """build 结束后调用：按 mode 检查/写入/提示。"""
    cfg = (load_config().get("rule_sync") or {})
    mode = cfg.get("mode") or DEFAULT_MODE
    if mode == "off":
        return
    symbols = load_symbols()
    if not symbols:
        return
    new_block = build_rule_text(symbols)
    target = target_path()
    exists = target.exists()
    old_text = target.read_text(encoding="utf-8") if exists else ""
    old_block = current_rule_block(old_text)
    if old_block.strip() == new_block.strip():
        return  # 已是最新，静默（strip 消除尾部换行差异）
    if mode == "auto":
        _write(target, old_text, old_block, new_block, exists)
        print(f"[rule] 已自动{'更新' if old_block else '写入'}技能路由规则: {target}")
    else:  # ask
        if old_block:
            print(f"[rule] 技能路由规则可更新（技能/触发词变化）: {target}")
        else:
            print(f"[rule] {target} 未接入技能路由规则。运行 `python {Path(__file__).resolve().parent / 'config.py'} rule --apply` 写入（或设 --mode auto/off）")
        for line in new_block.splitlines():
            print(f"    | {line}")


def apply_rule() -> int:
    """强制写入/更新规则文件（用户确认后调用）。"""
    symbols = load_symbols()
    if not symbols:
        print("[error] 符号表不存在，请先运行 build.py")
        return 1
    new_block = build_rule_text(symbols)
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
    s = load_symbols()
    if s:
        print(build_rule_text(s))
    sys.exit(0)
