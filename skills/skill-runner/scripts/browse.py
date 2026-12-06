#!/usr/bin/env python3
"""skill-runner browse: 按 DAG 层级浏览技能（兜底检索，成本重）。

lookup 是关键字匹配（快，覆盖约八九成场景）；当它未命中或不够自信时，
browse 提供两种走法帮 caller 定位技能：

- 横向走：按依赖拓扑从上到下逐层列出技能（--level N --from X --to Y）
  层级定义: 叶子（无 requires_skills）为第 0 层；依赖链越长层级越高
  （业务/组合技能在高层，专精/原子技能在低层）。默认优先"更高级"技能。
- 纵向走：从某个技能出发沿依赖边上下游走（--walk <name>）
  向下看它依赖谁（requires_skills 链），向上看谁依赖它（被引用链）。

输出元信息默认单语言（--lang zh 中文优先，缺失回退英文；--lang en 反之），
aliases/tags 按语言过滤，避免双语并列增加信息量。

用法:
    python browse.py                       # 层级概览（每层技能数与名单）
    python browse.py --level 2 --from 1 --to 3    # 横向：第 2 层第 1~3 个
    python browse.py --walk drawio                # 纵向：drawio 上下游全链
    python browse.py --walk drawio --dir up       # 纵向：只看谁依赖 drawio
    python browse.py --walk demo --dir down --depth 3  # 纵向：依赖链限深 3
    python browse.py --lang en             # 英文输出
    python browse.py --symbols /path/to/symbols.json
"""

import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import get_data_root

CJK_RE = re.compile(r"[\u4e00-\u9fff]")


def load_symbols() -> dict:
    symbols_path = get_data_root() / "symbols.json"
    if not symbols_path.exists():
        return {}
    return json.loads(symbols_path.read_text(encoding="utf-8"))


def compute_levels(symbols: dict) -> dict[str, int]:
    """依赖深度分层：叶子=0，依赖链每多一层 +1（缺失依赖按 0 计，仅提醒不阻塞）。"""
    levels = {name: 0 for name in symbols}
    for _ in range(len(symbols) + 1):  # 迭代至稳定，防御环
        changed = False
        for name, meta in symbols.items():
            deps = meta.get("requires_skills", []) or []
            if deps:
                dep_levels = [levels.get(d, 0) for d in deps]
                new_level = max(dep_levels) + 1
                if new_level > levels[name]:
                    levels[name] = new_level
                    changed = True
        if not changed:
            break
    return levels


def filter_by_lang(items: list, lang: str) -> list:
    """按语言过滤列表项：zh 保留含中文的项，en 保留无中文的项。"""
    if not items:
        return []
    if lang == "zh":
        return [i for i in items if CJK_RE.search(i)]
    return [i for i in items if not CJK_RE.search(i)]


def pick_desc(meta: dict, lang: str) -> str:
    """单语言描述：优先目标语言字段，缺失回退另一种。"""
    zh, en = meta.get("description_zh", "") or "", meta.get("description", "") or ""
    if lang == "zh":
        return zh or en
    return en or zh


def print_skill(name: str, meta: dict, level: int | None, lang: str, detail: bool = True) -> None:
    """打印单个技能。detail=False 时只显示名字+type+层级（walk 用）。"""
    tag = f" (L{level}, {meta.get('type', '')}{', generated' if meta.get('generated') else ''})" if level is not None else f" ({meta.get('type', '')}{', generated' if meta.get('generated') else ''})"
    if not detail:
        print(f"  {name}{tag}")
        return
    print(f"[{('L' + str(level) + '-') if level is not None else ''}{name}]{tag}")
    desc = pick_desc(meta, lang)
    if desc:
        print(f"    desc: {desc}")
    aliases = filter_by_lang(meta.get("aliases", []) or [], lang)
    if aliases:
        print(f"    aliases: {', '.join(aliases)}")
    tags = filter_by_lang(meta.get("tags", []) or [], lang)
    if tags:
        print(f"    tags: {', '.join(tags)}")
    reqs = meta.get("requires_skills", []) or []
    if reqs:
        print(f"    requires: [{', '.join(reqs)}]")


def print_deps(name: str, symbols: dict, levels: dict, depth: int | None, lang: str,
               indent: int = 0, visited: set | None = None) -> None:
    """纵向向下：打印依赖链（递归，防环）。"""
    visited = visited or set()
    if depth is not None and depth <= 0:
        return
    if name in visited:
        print("  " * indent + f"└─ {name} (…环，已截断)")
        return
    visited.add(name)
    for d in (symbols.get(name, {}).get("requires_skills", []) or []):
        if d in symbols:
            m = symbols[d]
            lv = levels.get(d, 0)
            desc = pick_desc(m, lang)
            suffix = f": {desc}" if desc else ""
            print("  " * indent + f"└─ {d} (L{lv}, {m.get('type', '')}{', generated' if m.get('generated') else ''}){suffix}")
            print_deps(d, symbols, levels, depth - 1 if depth is not None else None, lang, indent + 1, visited)
        else:
            print("  " * indent + f"└─ {d} (缺失依赖，仅提醒)")


def print_dependents(name: str, symbols: dict, levels: dict, depth: int | None, lang: str,
                     indent: int = 0, visited: set | None = None) -> None:
    """纵向向上：打印被依赖链（递归，防环）。"""
    visited = visited or set()
    if depth is not None and depth <= 0:
        return
    if name in visited:
        print("  " * indent + f"└─ {name} (…环，已截断)")
        return
    visited.add(name)
    for d, m in sorted(symbols.items()):
        if name in (m.get("requires_skills", []) or []):
            lv = levels.get(d, 0)
            desc = pick_desc(m, lang)
            suffix = f": {desc}" if desc else ""
            print("  " * indent + f"└─ {d} (L{lv}, {m.get('type', '')}{', generated' if m.get('generated') else ''}){suffix}")
            print_dependents(d, symbols, levels, depth - 1 if depth is not None else None, lang, indent + 1, visited)


def main() -> int:
    ap = argparse.ArgumentParser(description="skill-runner browse")
    ap.add_argument("--level", type=int, default=None, help="横向：只看第 N 层（0=叶子，越高越高级）")
    ap.add_argument("--from", dest="from_idx", type=int, default=None, help="该层起始序号（1-based）")
    ap.add_argument("--to", type=int, default=None, help="该层结束序号（1-based）")
    ap.add_argument("--walk", default=None, help="纵向：从该技能出发上下游游走")
    ap.add_argument("--dir", choices=["down", "up", "both"], default="both", help="纵向方向（默认 both）")
    ap.add_argument("--depth", type=int, default=None, help="纵向深度限制（默认不限）")
    ap.add_argument("--lang", choices=["zh", "en"], default="zh", help="输出语言（默认 zh，缺失回退另一语言）")
    ap.add_argument("--symbols", default=None, help="symbols.json 路径（默认 <数据根>/symbols.json）")
    args = ap.parse_args()

    if args.symbols:
        symbols = json.loads(Path(args.symbols).read_text(encoding="utf-8"))
    else:
        symbols = load_symbols()
    if not symbols:
        print("符号表为空：先运行 build.py 生成（python scripts/build.py）")
        return 1

    symbols.pop("_meta", None)
    levels = compute_levels(symbols)

    # ---- 纵向游走 ----
    if args.walk:
        if args.walk not in symbols:
            print(f"符号表中没有技能 '{args.walk}'（可用: {', '.join(sorted(symbols))}）")
            return 1
        m = symbols[args.walk]
        print(f"=== 纵向游走: {args.walk} (L{levels[args.walk]}, {m.get('type', '')}{', generated' if m.get('generated') else ''}) ===")
        if args.dir in ("down", "both"):
            print(f"↓ 依赖链（我用谁）:")
            deps = m.get("requires_skills", []) or []
            if not deps:
                print("  （叶子，无依赖）")
            else:
                print_deps(args.walk, symbols, levels, args.depth, args.lang)
        if args.dir in ("up", "both"):
            print(f"↑ 被依赖（谁用我）:")
            dependents = [d for d, mm in symbols.items() if args.walk in (mm.get("requires_skills", []) or [])]
            if not dependents:
                print("  （无）")
            else:
                print_dependents(args.walk, symbols, levels, args.depth, args.lang)
        return 0

    # ---- 横向层级 ----
    buckets: dict[int, list[str]] = {}
    for name in symbols:
        buckets.setdefault(levels[name], []).append(name)
    for lv in buckets:
        buckets[lv].sort()
    ordered_levels = sorted(buckets.keys(), reverse=True)

    if args.level is None:
        print("技能层级概览（从上到下，L 越大越高级/组合性越强）：")
        for lv in ordered_levels:
            names = buckets[lv]
            print(f"  L{lv} ({len(names)} 个): {', '.join(names)}")
        print("\n查看单层: python browse.py --level <N> [--from X --to Y]")
        print("纵向游走: python browse.py --walk <技能名> [--dir down|up|both]")
        print("单语言: python browse.py --lang zh|en")
        return 0

    if args.level not in buckets:
        print(f"没有第 {args.level} 层（可用的层级: {ordered_levels}）")
        return 1

    names = buckets[args.level]
    lo = (args.from_idx or 1) - 1
    hi = args.to if args.to is not None else len(names)
    if lo < 0:
        lo = 0
    if hi > len(names):
        hi = len(names)
    if lo >= hi:
        print(f"第 {args.level} 层共 {len(names)} 个，区间 [{args.from_idx or 1}, {args.to or len(names)}] 为空")
        return 1

    print(f"第 {args.level} 层（共 {len(names)} 个，显示第 {lo + 1}~{hi} 个）：")
    for i in range(lo, hi):
        name = names[i]
        print_skill(name, symbols[name], args.level, args.lang)
    return 0


if __name__ == "__main__":
    sys.exit(main())
