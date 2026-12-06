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
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import get_config_path, get_data_root, load_config, save_config


def _normalize(p: str) -> str:
    return str(Path(p).expanduser().resolve())


# 需要 caller 配合的 build 提醒关键字（符号表不完整，需处理后重跑 build）
NEED_CALLER_WARNINGS = (
    "无 frontmatter",
    "requires_skills 引用不存在的技能",
    "frontmatter name",
    "type 字段非法",
)

# 元信息补充类提醒（符号表完整，仅中文检索可能 miss；caller 可补 metadata 后重跑 build）
META_ZH_WARNING = "缺少中文检索元信息"


def _auto_build() -> int:
    """加减目录后自动重新 build。返回 0 = 自动完成；1 = 需要 caller 配合（提示用户重跑）。"""
    script = Path(__file__).resolve().parent / "build.py"
    print("\n自动重新 build ...")
    try:
        result = subprocess.run(
            [sys.executable, str(script)],
            # 继承调用者 cwd：build 的规则同步检查目标 = 调用方工作目录的 AGENTS.md
            capture_output=True,
            text=True,
            encoding="utf-8",
        )
    except OSError as e:
        print(f"[warn] 自动 build 失败: {e}")
        print("请手动运行: python scripts/build.py")
        return 1
    out = (result.stdout or "") + (result.stderr or "")
    sys.stdout.write(result.stdout or "")
    sys.stderr.write(result.stderr or "")

    if result.returncode != 0:
        print("\n⚠️  build 未通过（存在硬错误），符号表未更新。")
        print("   请处理上述错误后重新运行: python scripts/build.py")
        return 1
    # 元信息补充类提醒：符号表完整，仅提示 caller 可补中文检索元信息（不视为失败）
    if META_ZH_WARNING in out:
        print("\n📝 提示: 部分技能缺少中文检索元信息（中文检索可能 miss）。")
        print("   如需补全，编辑 <数据根>/metadata.extra.json 添加 tags/aliases/description_zh 后重跑 build")
    # 符号表不完整类提醒（依赖缺失/frontmatter 错误等）
    if any(kw in out for kw in NEED_CALLER_WARNINGS):
        print("\n⚠️  有提醒项需你配合处理（符号表可能不完整）。")
        print("   处理后可重新运行: python scripts/build.py")
        return 1
    print("\n✅ 符号表已自动更新")
    return 0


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
    # 去重 2：包含/被包含关系（scan_skill_mds 只扫一层直接子目录，仅检查直接父子）
    #   - 新目录是已添加目录的直接子目录 → 会被父目录扫到，无需单独添加
    #   - 新目录是已添加目录的直接父目录 → 会重复扫到已添加的子目录
    norm_p = Path(norm)
    for d in dirs:
        d_p = Path(_normalize(d))
        if norm_p.parent == d_p:
            print(f"[error] 目录 {norm} 已被 {d} 包含（直接子目录），build 会自动扫到，无需单独添加")
            return 1
        if d_p.parent == norm_p:
            print(f"[error] 目录 {norm} 包含已添加的 {d}（直接父目录），build 会重复扫描；如需改为包含目录请先 remove {d}")
            return 1
    dirs.append(norm)
    cfg["lib_dirs"] = dirs
    save_config(cfg)
    print(f"已添加: {norm}")
    return _auto_build()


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
    return _auto_build()


def cmd_show() -> int:
    cfg = load_config()
    print(f"数据根: {get_data_root()}")
    print(f"配置文件: {get_config_path()}")
    print(f"额外技能目录 ({len(cfg.get('lib_dirs', []))}):")
    for d in cfg.get("lib_dirs", []):
        print(f"  {d}")
    rs = cfg.get("rule_sync") or {}
    print(f"技能路由规则同步: mode={rs.get('mode', 'ask')} file={rs.get('file', 'AGENTS.md')}")
    return 0


def cmd_rule(mode=None, file=None, apply=False) -> int:
    """技能路由规则同步管理：查看状态 / 设置 mode・file / 强制写入。"""
    import rule
    cfg = load_config()
    rs = dict(cfg.get("rule_sync") or {})
    changed = False
    if mode is not None:
        rs["mode"] = mode
        changed = True
    if file is not None:
        rs["file"] = file
        changed = True
    if changed:
        cfg["rule_sync"] = rs
        save_config(cfg)
        print(f"已设置 rule_sync: mode={rs.get('mode', 'ask')} file={rs.get('file', 'AGENTS.md')}")
    else:
        print(f"rule_sync: mode={rs.get('mode', 'ask')} file={rs.get('file', 'AGENTS.md')}")
        print(f"目标文件: {rule.target_path()}")
    if apply:
        print()
        return rule.apply_rule()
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

    rule_p = sub.add_parser("rule", help="技能路由规则同步（查看/设置/应用）")
    rule_p.add_argument("--mode", choices=["ask", "auto", "off"], help="设置同步模式（ask=每次提示 / auto=自动写入 / off=不更新）")
    rule_p.add_argument("--file", help="设置规则文件路径（相对 cwd 或绝对）")
    rule_p.add_argument("--apply", action="store_true", help="强制写入/更新规则文件（用户确认后）")

    args = ap.parse_args()

    if args.cmd == "list":
        return cmd_list()
    if args.cmd == "show":
        return cmd_show()
    if args.cmd == "add":
        return cmd_add(args.dir)
    if args.cmd == "remove":
        return cmd_remove(args.dir)
    if args.cmd == "rule":
        return cmd_rule(mode=args.mode, file=args.file, apply=args.apply)
    ap.error(f"未知子命令: {args.cmd}")
    return 2


if __name__ == "__main__":
    sys.exit(main())
