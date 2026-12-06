#!/usr/bin/env python3
"""skill-runner patterns: 重复模式检测（结构优化组件）。

caller-first: 脚本先筛结构（L1 路径 / L2 关键字），LLM 后判语义。

L1 路径检测: 遍历 business skill 的 requires_skills 序列，找公共子序列（n-gram 计数）
L2 关键字检测: 解析正文"步骤N：xxx"的步骤名关键词，找重复步骤模式

扫描范围: 原位技能根 + XDG 生成目录 + --lib-dir（与 build.py 共享 common.scan_skill_mds）

用法:
    python patterns.py
    python patterns.py --lib-dir /path/to/lib
"""

import argparse
import re
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import parse_frontmatter, scan_skill_mds

STEP_RE = re.compile(r"^#{3,4}\s*步骤\d*\s*[:：]\s*(.+)$", re.MULTILINE)


def extract_requires(text: str) -> list[str]:
    """用 PyYAML 解析 frontmatter 取 requires_skills（支持多行/复杂 YAML）。"""
    fm = parse_frontmatter(text)
    reqs = fm.get("requires_skills", []) or []
    if isinstance(reqs, str):
        reqs = [r.strip() for r in reqs.split(",") if r.strip()]
    return reqs


def extract_steps(text: str) -> list[str]:
    steps = []
    for m in STEP_RE.finditer(text):
        title = m.group(1).strip()
        tokens = re.findall(r"[\u4e00-\u9fff]{2,}|[a-zA-Z][a-zA-Z0-9-]*", title)
        if tokens:
            steps.append("|".join(tokens[:2]))
    return steps


def find_repeated_sequences(seqs: dict[str, list[str]], min_len: int = 2) -> list[dict]:
    counter: Counter = Counter()
    owner: dict[str, list[str]] = {}
    for name, seq in seqs.items():
        for i in range(len(seq) - min_len + 1):
            for L in range(min_len, min(4, len(seq) - i + 1) + 1):
                gram = tuple(seq[i : i + L])
                counter[gram] += 1
                owner.setdefault(gram, []).append(name)
    results = []
    for gram, count in counter.items():
        if count >= 2:
            owners = sorted(set(owner[gram]))
            results.append({"pattern": " -> ".join(gram), "count": count, "skills": owners})
    results.sort(key=lambda r: (-r["count"], -len(r["pattern"])))
    dedup: list[dict] = []
    for r in results:
        if not any(
            r["pattern"].startswith(p["pattern"]) and set(r["skills"]) == set(p["skills"])
            for p in dedup
        ):
            dedup.append(r)
    return dedup


def main() -> int:
    ap = argparse.ArgumentParser(description="skill-runner patterns")
    ap.add_argument("--lib-dir", nargs="*", default=[], help="额外库目录")
    args = ap.parse_args()

    skill_mds = scan_skill_mds(args.lib_dir)

    if not skill_mds:
        print("未发现技能")
        return 0

    requires_seqs: dict[str, list[str]] = {}
    step_seqs: dict[str, list[str]] = {}
    for name, sk in skill_mds.items():
        text = sk.read_text(encoding="utf-8")
        reqs = extract_requires(text)
        if reqs:
            requires_seqs[name] = reqs
        steps = extract_steps(text)
        if steps:
            step_seqs[name] = steps

    print("=== L1: 依赖路径重复 ===")
    l1 = find_repeated_sequences(requires_seqs)
    if l1:
        for r in l1:
            print(f"  [{r['count']}x] {r['pattern']}  (出现于: {', '.join(r['skills'])})")
    else:
        print("  无")

    print("=== L2: 步骤模式重复 ===")
    l2 = find_repeated_sequences(step_seqs)
    if l2:
        for r in l2:
            print(f"  [{r['count']}x] {r['pattern']}  (出现于: {', '.join(r['skills'])})")
    else:
        print("  无")

    print("\n提示: 候选交 LLM 判断值不值得抽取，用户拍板后走创建流程")
    return 0


if __name__ == "__main__":
    sys.exit(main())
