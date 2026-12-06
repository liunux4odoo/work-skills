#!/usr/bin/env python3
"""skill-runner lookup: 检索技能，输出 direct(1) + recommended(top-N)。

输入任务描述，匹配优先级:
    tags 精确（中英文，含字符集模糊）> name/aliases 精确 > description/description_zh/tags 关键词

direct 命中时追加一条 kind=hit 的 usage 记录（<数据根>/usage.jsonl），
实际使用后的写回请用 record.py（kind=used，含评价）。

用法:
    python lookup.py "调研小堆联盟最新动态，出份 docx 报告"
    python lookup.py "写个文档" --top 3
    python lookup.py "调研" --symbols /path/to/symbols.json
"""

import argparse
import json
import os
import re
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import get_data_root

WEIGHT_TRIGGER_EXACT = 100
WEIGHT_NAME_EXACT = 90
WEIGHT_NAME_PART = 60
WEIGHT_TAG = 40
WEIGHT_DESC = 20

TOKEN_RE = re.compile(r"[\w\u4e00-\u9fff]+")
CJK_RE = re.compile(r"[\u4e00-\u9fff]")


def load_symbols() -> dict:
    symbols_path = get_data_root() / "symbols.json"
    if not symbols_path.exists():
        return {}
    return json.loads(symbols_path.read_text(encoding="utf-8"))


def tokenize(text: str) -> set[str]:
    return set(TOKEN_RE.findall(text.lower()))


def zh_bigrams(text: str) -> set[str]:
    """中文文本 2-gram 集合（无分词环境下做模糊匹配，如"调研"命中"调研/检索材料"）。"""
    grams: set[str] = set()
    for seg in re.findall(r"[\u4e00-\u9fff]+", text):
        for i in range(len(seg) - 1):
            grams.add(seg[i : i + 2])
    return grams


def tag_in_query(tag: str, query: str) -> bool:
    """tag 是否命中查询。

    英文/数字：子串匹配；中文：子串匹配 + 字符集模糊（"画图" 命中 "画个架构图"）。
    """
    if not tag:
        return False
    if tag in query:
        return True
    if CJK_RE.search(tag):
        return len(tag) >= 2 and set(tag) <= set(query)
    return False


def score(skill_name: str, meta: dict, query_tokens: set[str], raw_query: str) -> int:
    score_val = 0
    # tags 精确（中英文）
    for t in meta.get("tags", []):
        if tag_in_query(t, raw_query):
            score_val += WEIGHT_TRIGGER_EXACT
    # name / aliases
    names = [skill_name] + list(meta.get("aliases", []) or [])
    lowered = [n.lower() for n in names if n]
    if raw_query.strip().lower() in lowered:
        score_val += WEIGHT_NAME_EXACT
    elif any(n and n in raw_query for n in names):
        score_val += WEIGHT_NAME_PART
    # tags token
    tag_tokens = set(meta.get("tags", []))
    score_val += WEIGHT_TAG * len(tag_tokens & query_tokens)
    # description + description_zh（英文 token + 中文 2-gram）
    desc_tokens = tokenize(meta.get("description", "")) | tokenize(meta.get("description_zh", ""))
    desc_grams = zh_bigrams(meta.get("description_zh", ""))
    score_val += WEIGHT_DESC * (len(desc_tokens & query_tokens) + len(desc_grams & zh_bigrams(raw_query)))
    return score_val


def record_usage(name: str, model: str = "") -> None:
    """direct 命中时追加 kind=hit 记录（带模型名，供评估区分不同模型视角）。"""
    try:
        usage_path = get_data_root() / "usage.jsonl"
        usage_path.parent.mkdir(parents=True, exist_ok=True)
        line = json.dumps({"ts": datetime.now().isoformat(timespec="seconds"),
                           "kind": "hit", "skill": name, "model": model}, ensure_ascii=False)
        with usage_path.open("a", encoding="utf-8") as f:
            f.write(line + "\n")
    except OSError:
        pass  # usage 记录失败不影响检索


def main() -> int:
    ap = argparse.ArgumentParser(description="skill-runner lookup")
    ap.add_argument("query", help="任务描述")
    ap.add_argument("--top", type=int, default=5, help="推荐数量（默认 5）")
    ap.add_argument("--symbols", default=None, help="symbols.json 路径（默认 <数据根>/symbols.json）")
    ap.add_argument("--model", default=os.environ.get("SKILL_RUNNER_MODEL", ""),
                    help="执行 agent 的模型名（记录命中来源，区分不同模型视角；可选）")
    args = ap.parse_args()

    raw_query = args.query
    query_tokens = tokenize(raw_query)

    if args.symbols:
        symbols = json.loads(Path(args.symbols).read_text(encoding="utf-8"))
    else:
        symbols = load_symbols()

    if not symbols:
        print("符号表为空：先运行 build.py 生成（python scripts/build.py）")
        return 1

    meta = symbols.pop("_meta", {})
    generated_at = meta.get("generated_at", "")
    if generated_at:
        print(f"符号表生成时间: {generated_at}")
    scored = [(n, score(n, m, query_tokens, raw_query)) for n, m in symbols.items()]
    scored.sort(key=lambda x: (-x[1], x[0]))

    direct = None
    recommended = []
    for name, s in scored:
        if s <= 0:
            continue
        # direct 判定: tags 命中(>=100) 或 name/aliases 精确匹配(>=90)
        if direct is None and s >= WEIGHT_NAME_EXACT:
            direct = name
        else:
            recommended.append(name)

    print(f"查询: {raw_query}")
    if direct:
        m = symbols[direct]
        print(f"直接命中: {direct} (generated={m.get('generated', False)})")
        print(f"  desc: {m.get('description', '')}")
        if m.get("description_zh"):
            print(f"  desc_zh: {m['description_zh']}")
        if m.get("aliases"):
            print(f"  aliases: {', '.join(m['aliases'])}")
        if m.get("requires_skills"):
            print(f"  requires: {', '.join(m['requires_skills'])}")
        record_usage(direct, args.model)
    print(f"推荐 (top {args.top}):")
    for name in recommended[: args.top]:
        m = symbols[name]
        print(f"  - {name}: {m.get('description', '')}")
        if m.get("description_zh"):
            print(f"    zh: {m['description_zh']}")
    if not direct and not recommended:
        print("未命中。建议: find-skills 找候选 / 创建新 skill（须用户同意）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
