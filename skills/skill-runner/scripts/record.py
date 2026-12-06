#!/usr/bin/env python3
"""skill-runner record: agent 实际使用技能后写回使用情况（含评价）。

lookup 只自动记录"命中"（kind=hit）；本脚本记录"实际使用"（kind=used），
由执行 agent 在任务完成后写回，供 clean.py 判断真实使用情况。

用法:
    python scripts/record.py <skill-name>
    python scripts/record.py <skill-name> --rating 4
    python scripts/record.py <skill-name> --rating success --note "中文检索终于命中了"
"""

import argparse
import json
import os
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import get_data_root


def main() -> int:
    ap = argparse.ArgumentParser(description="skill-runner record")
    ap.add_argument("skill", help="实际使用的技能名")
    ap.add_argument("--rating", default="", help="评价：1-5 分数 或 success/partial/failed（可选）")
    ap.add_argument("--note", default="", help="备注（可选）")
    ap.add_argument("--model", default=os.environ.get("SKILL_RUNNER_MODEL", ""),
                    help="执行 agent 的模型名（区分不同模型对同一技能的判断；建议填写）")
    args = ap.parse_args()

    record = {
        "ts": datetime.now().isoformat(timespec="seconds"),
        "kind": "used",
        "skill": args.skill,
        "rating": args.rating,
        "note": args.note,
        "model": args.model,
    }
    usage_path = get_data_root() / "usage.jsonl"
    usage_path.parent.mkdir(parents=True, exist_ok=True)
    with usage_path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(record, ensure_ascii=False) + "\n")
    out = f"已记录: {args.skill} (rating={args.rating or '无'}"
    if args.model:
        out += f", model={args.model}"
    out += ")"
    if args.note:
        out += f" | 说明: {args.note}"
    print(out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
