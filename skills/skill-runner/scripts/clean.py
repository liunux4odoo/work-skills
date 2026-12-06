#!/usr/bin/env python3
"""skill-runner clean: 清理自生成技能（维护功能，独立调用）。

候选条件（全部满足）:
  1. 位于 XDG 生成目录（或 frontmatter 有 generated_by: skill-runner）
  2. 无其它技能 requires_skills 引用它
  3. created 早于 --days 天（默认 90）
  4. 最近 --days 天内未被 lookup direct 命中（读 usage.jsonl）

删除方式: 移到 $XDG_DATA_HOME/skill-runner/trash/（不永久删除）
两步确认: 先 --dry-run 审阅，再 --yes 执行

用法:
    python clean.py --dry-run           # 列出候选，不删
    python clean.py --dry-run --days 30 # 按 30 天阈值审阅
    python clean.py --yes               # 执行清理（移入 trash）
"""

import argparse
import json
import re
import sys
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import get_data_root, get_generated_skills_dir, get_trash_dir

GENERATED_RE = re.compile(r"generated_by:\s*skill-runner")


def load_symbols() -> dict:
    symbols_path = get_data_root() / "symbols.json"
    if not symbols_path.exists():
        return {}
    return json.loads(symbols_path.read_text(encoding="utf-8"))


def load_recent_usage(days: int) -> set[str]:
    """返回最近 days 天内被"命中或实际使用"过的技能名集合。

    kind=hit（lookup 命中）与 kind=used（record.py 写回）任一近期存在都视为"仍在考虑/使用"，
    保守不清理。clean.py 依赖的"实际使用"信号主要来自 record.py。
    """
    usage_path = get_data_root() / "usage.jsonl"
    if not usage_path.exists():
        return set()
    cutoff = datetime.now() - timedelta(days=days)
    recent: set[str] = set()
    for line in usage_path.read_text(encoding="utf-8").splitlines():
        try:
            rec = json.loads(line)
            ts = datetime.fromisoformat(rec.get("ts", ""))
            if ts >= cutoff and rec.get("skill"):
                recent.add(rec.get("skill"))
        except (ValueError, KeyError):
            continue
    return recent


def get_created_days(text: str) -> int | None:
    """读取 frontmatter created 字段，返回距今天数；无字段返回 None。"""
    m = re.search(r"created:\s*(\d{4}-\d{2}-\d{2})", text)
    if not m:
        return None
    try:
        created = datetime.strptime(m.group(1), "%Y-%m-%d").date()
        return (datetime.now().date() - created).days
    except ValueError:
        return None


def main() -> int:
    ap = argparse.ArgumentParser(description="skill-runner clean")
    ap.add_argument("--dry-run", action="store_true", help="只列出候选，不删除")
    ap.add_argument("--yes", action="store_true", help="确认执行清理")
    ap.add_argument("--days", type=int, default=90, help="闲置阈值天数（默认 90）")
    args = ap.parse_args()

    gen_dir = get_generated_skills_dir()
    if not gen_dir.is_dir():
        print("生成技能目录不存在，无需清理")
        return 0

    symbols = load_symbols()
    recent = load_recent_usage(args.days)

    candidates: list[tuple[str, Path]] = []
    for child in sorted(gen_dir.iterdir()):
        if not child.is_dir():
            continue
        sk = child / "SKILL.md"
        if not sk.exists():
            continue
        text = sk.read_text(encoding="utf-8")
        # 条件1: 必须是生成的（frontmatter 标记）
        if not GENERATED_RE.search(text):
            continue
        name = child.name
        # 条件2: 无依赖引用（符号表其它技能都不依赖它）
        referenced = any(name in m.get("requires_skills", []) for key, m in symbols.items() if key != name)
        if referenced:
            continue
        # 条件3: 创建超阈值（无 created 字段视为满足，交由用户判断）
        days = get_created_days(text)
        if days is not None and days < args.days:
            continue
        # 条件4: 最近未使用
        if name in recent:
            continue
        candidates.append((name, child))

    if not candidates:
        print(f"无候选（阈值 {args.days} 天）")
        return 0

    print(f"候选自生成技能（{len(candidates)} 个，阈值 {args.days} 天）：")
    for name, child in candidates:
        print(f"  - {name}  ({child})")

    if args.dry_run:
        print("\n[--dry-run] 未执行删除。确认后运行: python clean.py --yes")
        return 0

    if not args.yes:
        print("\n未确认（需 --yes）。先审阅: python clean.py --dry-run")
        return 1

    trash_dir = get_trash_dir()
    trash_dir.mkdir(parents=True, exist_ok=True)
    for name, child in candidates:
        dest = trash_dir / name
        child.rename(dest)
        print(f"  已移入 trash: {name}")
    print(f"\n清理完成（{len(candidates)} 个已移入 {trash_dir}）。")
    print("提示: 请重跑 build.py 更新符号表，并检查 trash 目录是否需清空")
    return 0


if __name__ == "__main__":
    sys.exit(main())
