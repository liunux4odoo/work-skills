#!/usr/bin/env python3
"""skill-runner build: 扫描 SKILL.md → 符号表 + dag.yaml + 校验。

扫描范围（默认）:
  1. 原位技能根（skill-runner 所在目录的父目录，用户主动维护的技能）
  2. 数据根生成目录（<数据根>/skills/，自动生成的技能）
  3. 额外技能目录（config.json 的 lib_dirs，可用 config.py 管理；--lib-dir 临时追加）

检索元数据补充: <数据根>/metadata.extra.json（实例配置，--extra 可覆盖）
  caller 维护中英文 tags/aliases/description_zh，build 时合并进符号表——不改原技能。
  首次运行时若无此文件，自动从 templates/metadata.extra.example.json 初始化。

输出（默认）: <数据根>/ 下的 symbols.json + dag.yaml
  数据根默认 <skill-runner 安装目录>/data/（多实例天然隔离）；SKILL_RUNNER_DATA_ROOT 可覆盖
  --out 可覆盖输出位置（此时 lookup 需用 --symbols 指定对应符号表）

用法:
    python build.py
    python config.py add /path/to/lib     # 先登记额外目录
    python build.py --lib-dir /tmp        # 或临时追加
    python build.py --out /tmp
"""

import argparse
import datetime
import json
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import (
    get_config_lib_dirs,
    get_data_root,
    get_extra_meta_path,
    get_generated_skills_dir,
    get_scan_roots,
    get_skill_dir,
    get_skill_root,
    has_cjk,
    parse_frontmatter,
    scan_skill_mds,
)

VALID_TYPES = {"specialized", "business"}


def load_extra_meta(path: Path | None) -> dict:
    """读取检索元数据补充表（caller 维护）。不存在/损坏返回 {}。"""
    if path is None or not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        print(f"[warn] metadata.extra.json 解析失败: {path}")
        return {}
    return data if isinstance(data, dict) else {}


def main() -> int:
    ap = argparse.ArgumentParser(description="skill-runner build")
    ap.add_argument("--lib-dir", nargs="*", default=[], help="额外库目录（临时追加，持久配置用 config.py）")
    ap.add_argument("--out", default=None, help="输出目录（默认 <数据根>/，即安装目录 data/）")
    ap.add_argument("--extra", default=None, help="检索元数据补充表路径（默认 <数据根>/metadata.extra.json）")
    args = ap.parse_args()

    # 确保数据根存在；首次运行时从模板初始化检索元数据
    data_root = get_data_root()
    data_root.mkdir(parents=True, exist_ok=True)
    extra_meta_path = get_extra_meta_path()
    if not extra_meta_path.exists():
        example = get_skill_dir() / "templates" / "metadata.extra.example.json"
        if example.exists():
            shutil.copyfile(example, extra_meta_path)
            print(f"[init] 已从模板初始化检索元数据: {extra_meta_path}")

    # 扫描范围 = config scan_order（. → generated → 用户目录，可重排）+ --lib-dir 临时追加
    lib_dirs = get_config_lib_dirs()
    lib_dirs = list(dict.fromkeys(lib_dirs + list(args.lib_dir or [])))
    skill_mds, sources = scan_skill_mds(list(args.lib_dir or []))
    skill_mds = [(name, path) for name, path in sorted(skill_mds.items())]

    if not skill_mds:
        print("[warn] 未发现任何技能")
        return 0

    # 打印扫描源顺序（同名技能后者覆盖前者）
    roots = get_scan_roots(list(args.lib_dir or []))
    print("扫描源顺序:")
    for i, r in enumerate(roots, 1):
        print(f"  {i}. {r}")

    # 检索元数据 = 实例级（data/metadata.extra.json）+ 各扫描根的配套表（共享池随池走）
    extra_meta = load_extra_meta(Path(args.extra) if args.extra else extra_meta_path)
    for root in get_scan_roots(list(args.lib_dir or [])):
        companion = root / "metadata.extra.json"
        if companion.exists() and companion != extra_meta_path:
            pool_meta = load_extra_meta(companion)
            for k, v in pool_meta.items():
                if k == "_comment":
                    continue
                if k in extra_meta:
                    # 合并：tags/aliases 取并集去重，desc_zh 以池内为准（实例可覆盖）
                    merged = dict(extra_meta[k])
                    for field in ("tags", "aliases"):
                        merged[field] = list(
                            dict.fromkeys(
                                list(merged.get(field, []) or []) + list(v.get(field, []) or [])
                            )
                        )
                    merged["description_zh"] = v.get("description_zh") or merged.get("description_zh", "")
                    extra_meta[k] = merged
                else:
                    extra_meta[k] = v

    symbols: dict[str, dict] = {}
    errors: list[str] = []
    warnings: list[str] = []

    # 同名覆盖提醒：技能同时存在于多个扫描源时，按顺序后者覆盖前者
    for name, srcs in sources.items():
        if len(srcs) > 1:
            warnings.append(
                f"{name}: 同名技能存在于多个扫描源（{'、'.join(str(s) for s in srcs)}），按扫描顺序已采用 {srcs[-1]}"
            )

    for name, sk in skill_mds:
        text = sk.read_text(encoding="utf-8")
        fm = parse_frontmatter(text)
        if not fm:
            warnings.append(f"{name}: 无 frontmatter 或格式错误")
            continue
        if "name" in fm and fm["name"] != name:
            warnings.append(f"{name}: frontmatter name({fm['name']}) 与目录名不一致")
        stype = fm.get("type", "specialized")
        if stype not in VALID_TYPES:
            warnings.append(f"{name}: type 字段非法 '{stype}'（应为 specialized/business）")
        reqs = fm.get("requires_skills", []) or []
        if isinstance(reqs, str):
            reqs = [r.strip() for r in reqs.split(",") if r.strip()]
        if stype == "business" and not reqs:
            warnings.append(f"{name}: type=business 但无 requires_skills（业务 skill 应声明依赖）")
        if stype == "specialized" and reqs:
            warnings.append(f"{name}: type=specialized 但有 requires_skills（专精 skill 应为叶子）")
        tags = fm.get("tags", []) or []
        if isinstance(tags, str):
            tags = [t.strip() for t in tags.split(",") if t.strip()]

        # 合并 caller 维护的检索元数据（不改原技能）
        extra = extra_meta.get(name, {}) or {}
        merged_tags = list(dict.fromkeys(list(tags) + list(extra.get("tags", []) or [])))
        symbols[name] = {
            "path": str(sk),
            "description": fm.get("description", ""),
            "description_zh": extra.get("description_zh", ""),
            "aliases": list(extra.get("aliases", []) or []),
            "type": stype,
            "accepts": fm.get("accepts", ""),
            "produces": fm.get("produces", ""),
            "requires_skills": reqs,
            "tags": merged_tags,
            "generated": bool(fm.get("generated_by")),
            "created": fm.get("created", ""),
        }

    # 校验: 依赖完整（缺失仅提醒——skill 是辅助非强制依赖，agent 可能临时补能力）+ 环检测（硬错误）
    names = set(symbols)
    for name, meta in symbols.items():
        for dep in meta["requires_skills"]:
            if dep not in names:
                warnings.append(f"{name}: requires_skills 引用不存在的技能 '{dep}'（仅提醒）")

    # 校验: 中文检索元信息完整性（合并后无中文 tags/aliases/desc_zh → 中文检索 miss，需 caller 补充）
    for name, meta in symbols.items():
        zh_tags = [t for t in meta.get("tags", []) if has_cjk(t)]
        zh_aliases = [a for a in meta.get("aliases", []) if has_cjk(a)]
        zh_desc = meta.get("description_zh", "") or ""
        if not zh_tags and not zh_aliases and not zh_desc:
            warnings.append(
                f"{name}: 缺少中文检索元信息（中文检索会 miss）——可在 {get_extra_meta_path()} 补充 tags/aliases/description_zh 后重跑 build"
            )

    def detect_cycle() -> str | None:
        visited: set[str] = set()
        stack: set[str] = set()
        for start in names:
            if start in visited:
                continue
            st = [start]
            while st:
                cur = st[-1]
                if cur not in visited:
                    visited.add(cur)
                    stack.add(cur)
                    deps = symbols[cur]["requires_skills"]
                    for d in deps:
                        if d not in symbols:
                            continue
                        if d in stack:
                            return f"依赖环: {' -> '.join(list(stack) + [d])}"
                        if d not in visited:
                            st.append(d)
                            break
                    else:
                        st.pop()
                        stack.discard(cur)
                else:
                    st.pop()
                    stack.discard(cur)
        return None

    cycle = detect_cycle()
    if cycle:
        errors.append(cycle)

    # 输出（默认数据根）
    out_dir = Path(args.out) if args.out else get_data_root()
    out_dir.mkdir(parents=True, exist_ok=True)
    symbols_path = out_dir / "symbols.json"
    payload = {"_meta": {"generated_at": datetime.datetime.now().isoformat(timespec="seconds"),
                         "skill_count": len(symbols),
                         "extra_meta": str(Path(args.extra) if args.extra else get_extra_meta_path())}, **symbols}
    symbols_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    dag_lines = ["# skill-runner 依赖视图（build.py 自动生成，勿手改）", "skills:"]
    for name in sorted(names):
        deps = symbols[name]["requires_skills"]
        dag_lines.append(f"  {name}:")
        dag_lines.append(f"    type: {symbols[name]['type']}")
        dag_lines.append(f"    generated: {str(symbols[name]['generated']).lower()}")
        dag_lines.append(f"    requires: [{', '.join(deps)}]" if deps else "    requires: []")
    dag_path = out_dir / "dag.yaml"
    dag_path.write_text("\n".join(dag_lines) + "\n", encoding="utf-8")

    print(f"扫描技能: {len(symbols)} 个（含生成 {sum(1 for m in symbols.values() if m['generated'])} 个）")
    if extra_meta:
        print(f"检索元数据补充: {extra_meta.keys() if hasattr(extra_meta, 'keys') else '?'} 已合并")
    print(f"符号表: {symbols_path}")
    print(f"dag.yaml: {dag_path}")
    if warnings:
        print("提醒:")
        for w in warnings:
            print(f"  [warn] {w}")
    if errors:
        print("错误:")
        for e in errors:
            print(f"  [err] {e}")
        return 1
    print("校验: 通过 ✅（提醒项不阻塞）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
