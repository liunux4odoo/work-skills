#!/usr/bin/env python3
"""skill-runner evaluate: 技能质量 + 能力评估（进化循环组件）。

只给客观统计与检测信号，**不给处置建议**——脚本不解读（"该退役/该重构/已被内置能力覆盖"
这类判断由 caller 结合上下文负责，最终用户拍板）。与 lookup/patterns 的 caller-first 一致。

数据来源:
  - symbols.json（技能清单 + frontmatter 元信息）
  - usage.jsonl（lookup hit + record used，含 rating/note/model）
  - 各技能 SKILL.md（路径引用检查）

核心视角: 同一技能会被不同模型使用/评价——模型名记录在 usage 里，
评估按模型分组展示评分，差异是客观事实，是否意味着"已被强模型内置能力覆盖"由 caller 判断。

用法:
    python scripts/evaluate.py
    python scripts/evaluate.py --days 90 --out /tmp/evaluate.md
"""

import argparse
import json
import os
import re
import sys
from collections import defaultdict
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import get_data_root, has_cjk

PATH_REF_RE = re.compile(r"(?:python\s+)?(?:scripts|references|templates)/[\w.\-]+")
RATING_MAP = {
    "5": 5, "4": 4, "3": 3, "2": 2, "1": 1,
    "success": 4, "partial": 3, "failed": 1,
}


def norm_rating(r) -> float | None:
    """把 1-5 分数 / success/partial/failed 归一化成 1-5 数值（无法识别返回 None）。"""
    key = str(r).strip().lower()
    return RATING_MAP.get(key)


def load_symbols() -> dict:
    symbols_path = get_data_root() / "symbols.json"
    if not symbols_path.exists():
        print("符号表不存在：先运行 build.py 生成（python scripts/build.py）")
        return {}
    return json.loads(symbols_path.read_text(encoding="utf-8"))


def load_usage() -> list[dict]:
    """读 usage.jsonl，容忍坏行。"""
    usage_path = get_data_root() / "usage.jsonl"
    if not usage_path.exists():
        return []
    records: list[dict] = []
    for line in usage_path.read_text(encoding="utf-8").splitlines():
        try:
            rec = json.loads(line)
            if isinstance(rec, dict):
                records.append(rec)
        except json.JSONDecodeError:
            continue
    return records


def skill_stats(records: list[dict], name: str) -> dict:
    """聚合单个技能的使用统计（按模型分组）。"""
    hits = [r for r in records if r.get("kind") == "hit" and r.get("skill") == name]
    used = [r for r in records if r.get("kind") == "used" and r.get("skill") == name]
    # 旧格式记录无 kind 字段（kind 字段引入前写入）——仍视为一次活动，但不计入 hit/used 明细
    legacy = [r for r in records if not r.get("kind") and r.get("skill") == name]
    ts_list = [r.get("ts", "") for r in hits + used + legacy]
    latest = max(ts_list) if ts_list else ""
    # 按模型分组评分（rating 带 model）
    ratings_by_model: dict[str, list[str]] = defaultdict(list)
    for r in used:
        if not r.get("rating"):
            continue
        model = r.get("model") or "(未记录模型)"
        ratings_by_model[model].append(str(r["rating"]))
    # 归一化评分做差异比较
    norm_by_model: dict[str, list[float]] = defaultdict(list)
    for r in used:
        n = norm_rating(r.get("rating"))
        if n is not None:
            model = r.get("model") or "(未记录模型)"
            norm_by_model[model].append(n)
    failed = [r for r in used if norm_rating(r.get("rating")) == 1]
    return {
        "hits": hits,
        "used": used,
        "legacy": legacy,
        "latest": latest,
        "ratings_by_model": dict(ratings_by_model),
        "norm_by_model": dict(norm_by_model),
        "failed": failed,
    }


def check_frontmatter(name: str, meta: dict, sk_path: Path, warnings: list[str]) -> None:
    """质量信号 1: frontmatter 完整性 + 中文检索元信息。"""
    if not meta.get("description"):
        warnings.append("缺 description（检索无法匹配）")
    stype = meta.get("type", "")
    if stype not in ("specialized", "business"):
        warnings.append(f"type 非法 '{stype}'（应为 specialized/business）")
    reqs = meta.get("requires_skills", []) or []
    if stype == "business" and not reqs:
        warnings.append("type=business 但无 requires_skills（业务技能应声明依赖）")
    if stype == "specialized" and reqs:
        warnings.append("type=specialized 但有 requires_skills（专精技能应为叶子）")
    tags = meta.get("tags", []) or []
    if not tags:
        warnings.append("无 tags（检索触发词缺失）")
    zh_tags = [t for t in tags if has_cjk(t)]
    zh_aliases = [a for a in meta.get("aliases", []) or [] if has_cjk(a)]
    zh_desc = meta.get("description_zh", "") or ""
    if not zh_tags and not zh_aliases and not zh_desc:
        warnings.append("缺中文检索元信息（中文检索可能 miss）——在 metadata.extra.json 补充")


def check_path_refs(name: str, meta: dict, sk_path: Path, warnings: list[str]) -> None:
    """质量信号 2: SKILL.md 引用的本地脚本/文档/模板路径是否存在（启发式）。"""
    if not sk_path or not sk_path.exists() or not sk_path.is_file():
        warnings.append("符号表 path 指向不可读位置（技能可能已移动/删除）")
        return
    text = sk_path.read_text(encoding="utf-8")
    skill_dir = sk_path.parent
    missing: list[str] = []
    for m in PATH_REF_RE.finditer(text):
        rel = m.group(0)
        # 去掉 python 前缀（python scripts/x.py → scripts/x.py）
        rel = re.sub(r"^python\s+", "", rel)
        if not (skill_dir / rel).exists():
            if rel not in missing:
                missing.append(rel)
    if missing:
        warnings.append("引用的本地路径不存在（可能未安装/已移动，人工确认）: " + ", ".join(missing[:5]))


def check_deps(name: str, meta: dict, symbols: dict, warnings: list[str]) -> None:
    """质量信号 3: requires_skills 引用缺失。"""
    for dep in meta.get("requires_skills", []) or []:
        if dep not in symbols:
            warnings.append(f"requires_skills 引用不存在的技能 '{dep}'")


def main() -> int:
    ap = argparse.ArgumentParser(description="skill-runner evaluate")
    ap.add_argument("--days", type=int, default=90, help="闲置阈值天数（默认 90）")
    ap.add_argument("--out", default=None, help="报告输出文件（默认只打印到 stdout）")
    ap.add_argument("--model", default=os.environ.get("SKILL_RUNNER_MODEL", ""),
                    help="评估者模型名（写入报告头部；可选）")
    args = ap.parse_args()

    symbols = load_symbols()
    if not symbols:
        return 1
    symbols.pop("_meta", None)
    records = load_usage()

    lines: list[str] = []
    add = lines.append
    add("=== skill-runner 评估报告 ===")
    add(f"时间: {datetime.now().isoformat(timespec='seconds')}"
        + (f" | 评估模型: {args.model}" if args.model else ""))
    add(f"技能总数: {len(symbols)} | usage 记录: {len(records)}"
        f"（hit {sum(1 for r in records if r.get('kind') == 'hit')} / "
        f"used {sum(1 for r in records if r.get('kind') == 'used')}）| 闲置阈值: {args.days} 天")
    add("")

    # usage 中指向不存在技能的记录（技能已删除，记录成为噪音）
    known = set(symbols)
    orphan_skills = {r.get("skill") for r in records if r.get("skill") and r.get("skill") not in known}
    if orphan_skills:
        add(f"[注] usage.jsonl 有 {len(orphan_skills)} 个已不存在的技能记录: {', '.join(sorted(orphan_skills))}")
        add("")

    all_flags = 0

    for i, (name, meta) in enumerate(sorted(symbols.items()), 1):
        sk_path = Path(meta.get("path", ""))
        st = skill_stats(records, name)
        n_hit, n_used = len(st["hits"]), len(st["used"])

        add(f"[{i}] {name} ({meta.get('type', '?')}"
            f", generated={str(meta.get('generated', False)).lower()})")
        add(f"    使用: hit={n_hit} used={n_used} | 最近: {st['latest'] or '从未使用'}")

        # 评分按模型分组（用户核心视角：区分不同模型对同一技能的判断）
        if st["ratings_by_model"]:
            add("    评分（按模型）:")
            for model, ratings in sorted(st["ratings_by_model"].items()):
                add(f"      - {model}: {', '.join(ratings)} ({len(ratings)}次)")
        else:
            add("    评分: 无")

        # 质量信号（脚本自动）
        warnings: list[str] = []
        check_frontmatter(name, meta, sk_path, warnings)
        check_path_refs(name, meta, sk_path, warnings)
        check_deps(name, meta, symbols, warnings)
        if warnings:
            add("    质量信号:")
            for w in warnings:
                add(f"      ⚠ {w}")

        # 能力信号（脚本自动，仅客观事实，不做处置解读）
        caps: list[str] = []
        used_ever = n_hit + n_used + len(st["legacy"]) > 0
        if not used_ever:
            caps.append(f"从未使用（hit/used 均为 0）")
            if meta.get("generated"):
                created = meta.get("created", "")
                if created:
                    try:
                        age = (datetime.now().date() - datetime.strptime(str(created), "%Y-%m-%d").date()).days
                        caps.append(f"生成于 {created}（{age} 天）")
                    except ValueError:
                        pass
        # 模型评分差异（客观事实：同一技能不同模型的评分均值差）
        if len(st["norm_by_model"]) >= 2:
            model_avgs = {m: sum(v) / len(v) for m, v in st["norm_by_model"].items()}
            spread = max(model_avgs.values()) - min(model_avgs.values())
            if spread >= 2:
                detail = "; ".join(f"{m}={avg:.1f}" for m, avg in sorted(model_avgs.items()))
                caps.append(f"模型评分差异 ≥2（{detail}）")
        # 低分 / 失败（客观计数）
        if st["failed"]:
            caps.append(f"失败/1 分评价 {len(st['failed'])} 次")
        else:
            low = [r for r in st["used"] if norm_rating(r.get("rating")) is not None
                   and norm_rating(r.get("rating")) <= 2]
            if low:
                caps.append(f"低分评价 {len(low)} 次（≤2）")

        if caps:
            add("    能力信号:")
            for c in caps:
                add(f"      ⚠ {c}")
        add("")

        if caps or warnings:
            all_flags += 1

    add("=== 汇总 ===")
    add(f"{all_flags}/{len(symbols)} 个技能有检测信号。")
    add("以上为客观统计与检测信号，处置判断（保留/重构/清理/退役等）由 caller 结合上下文负责，最终用户拍板。")

    report = "\n".join(lines)
    print(report)
    if args.out:
        out_path = Path(args.out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(report + "\n", encoding="utf-8")
        print(f"\n报告已保存: {out_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
