#!/usr/bin/env python3
"""skill-runner config: 额外技能目录 CRUD（list / add / remove / show）。

配置文件: <数据根>/config.json（默认 <skill-runner 安装目录>/data/config.json）
字段: lib_dirs —— 额外技能目录列表（build 时并入扫描范围）

用法:
    python config.py list                 # 列出额外技能目录
    python config.py add /path/to/dir     # 追加（自动转绝对路径，去重）
    python config.py remove /path/to/dir  # 删除（支持绝对路径或原名）
    python config.py show                 # 显示数据根 + 全部配置
"""

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import get_config_path, get_data_root, load_config, save_config


def _normalize(p: str) -> str:
    return str(Path(p).expanduser().resolve())


def cmd_list() -> int:
    dirs = load_config().get("lib_dirs", [])
    if not dirs:
        print("(空) 暂无额外技能目录")
        return 0
    for d in dirs:
        print(d)
    return 0


def cmd_add(path: str) -> int:
    norm = _normalize(path)
    if not Path(norm).is_dir():
        print(f"[error] 目录不存在: {norm}")
        return 1
    cfg = load_config()
    dirs = list(cfg.get("lib_dirs", []))
    if norm in dirs:
        print(f"已存在（跳过）: {norm}")
        return 0
    dirs.append(norm)
    cfg["lib_dirs"] = dirs
    save_config(cfg)
    print(f"已添加: {norm}")
    return 0


def cmd_remove(path: str) -> int:
    norm = _normalize(path)
    cfg = load_config()
    dirs = list(cfg.get("lib_dirs", []))
    # 支持绝对路径或原名匹配
    matched = [d for d in dirs if _normalize(d) == norm]
    if not matched:
        print(f"[error] 未找到: {norm}")
        print("当前列表:")
        for d in dirs:
            print(f"  {d}")
        return 1
    for d in matched:
        dirs.remove(d)
    cfg["lib_dirs"] = dirs
    save_config(cfg)
    print(f"已移除: {matched[0]}")
    return 0


def cmd_show() -> int:
    cfg = load_config()
    print(f"数据根: {get_data_root()}")
    print(f"配置文件: {get_config_path()}")
    print(f"额外技能目录 ({len(cfg.get('lib_dirs', []))}):")
    for d in cfg.get("lib_dirs", []):
        print(f"  {d}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="skill-runner 配置管理")
    sub = ap.add_subparsers(dest="cmd", required=True)

    sub.add_parser("list", help="列出额外技能目录")
    sub.add_parser("show", help="显示数据根与全部配置")

    add_p = sub.add_parser("add", help="追加额外技能目录")
    add_p.add_argument("dir", help="目录路径")

    rm_p = sub.add_parser("remove", help="删除额外技能目录")
    rm_p.add_argument("dir", help="目录路径（绝对路径或原名）")

    args = ap.parse_args()

    if args.cmd == "list":
        return cmd_list()
    if args.cmd == "show":
        return cmd_show()
    if args.cmd == "add":
        return cmd_add(args.dir)
    if args.cmd == "remove":
        return cmd_remove(args.dir)
    ap.error(f"未知子命令: {args.cmd}")
    return 2


if __name__ == "__main__":
    sys.exit(main())
