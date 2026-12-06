#!/usr/bin/env python3
"""skill-runner config: 扫描源顺序管理（list / add / remove / order / show）。

配置文件: <数据根>/config.json（默认 <skill-runner 安装目录>/data/config.json）
字段: scan_order —— 完整有序扫描源列表：
  "."（技能根，本技能安装目录）| "generated"（生成目录）| 绝对路径（用户目录）
  顺序即同名覆盖优先级：同名技能后者覆盖前者。
  默认: [".", "generated", <用户目录...>]；用户可用 `order` 重排（如共享池前移让单 agent 覆盖）。
  旧 lib_dirs 字段首次读取时自动迁移。

用法:
    python config.py list                  # 列出用户配置的额外目录
    python config.py add /path/to/dir      # 追加（自动转绝对路径，去重，自动 rebuild）
    python config.py remove /path/to/dir   # 删除（支持绝对路径或原名，自动 rebuild）
    python config.py order                 # 查看完整扫描顺序
    python config.py order . pool generated  # 重排（须包含全部现有项）
    python config.py show                  # 显示数据根 + 全部配置
"""

import argparse
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import (
    get_config_path,
    get_data_root,
    get_generated_skills_dir,
    get_scan_order,
    get_scan_roots,
    get_skill_root,
    load_config,
    save_config,
)

SPECIAL = (".", "generated")


def _normalize(p: str) -> str:
    return str(Path(p).expanduser().resolve())


def _user_dirs(order: list[str]) -> list[str]:
    return [x for x in order if x not in SPECIAL]


def _load_order() -> list[str]:
    return list(get_scan_order())


def _save_order(order: list[str]) -> None:
    cfg = load_config()
    cfg["scan_order"] = order
    cfg.pop("lib_dirs", None)
    save_config(cfg)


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
    """加减目录/重排后自动重新 build。返回 0 = 自动完成；1 = 需要 caller 配合（提示用户重跑）。"""
    script = Path(__file__).resolve().parent / "build.py"
    print("\n自动重新 build ...")
    try:
        result = subprocess.run(
            [sys.executable, str(script)],
            cwd=Path(__file__).resolve().parent.parent,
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
    dirs = _user_dirs(_load_order())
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
    order = _load_order()
    dirs = _user_dirs(order)
    if norm in dirs:
        print(f"已存在（跳过）: {norm}")
        return 0
    # 去重 2：包含/被包含关系（scan 只扫一层直接子目录，仅检查直接父子）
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
    _save_order([x for x in order if x in SPECIAL] + dirs)
    print(f"已添加: {norm}")
    return _auto_build()


def cmd_remove(path: str) -> int:
    norm = _normalize(path)
    order = _load_order()
    dirs = _user_dirs(order)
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
    _save_order([x for x in order if x in SPECIAL] + dirs)
    print(f"已移除: {matched[0]}")
    return _auto_build()


def cmd_order(*items: str) -> int:
    """查看或重排扫描源顺序（同名技能后者覆盖前者）。"""
    order = _load_order()
    if not items:
        print("当前扫描源顺序（同名技能后者覆盖前者）:")
        for i, item in enumerate(order, 1):
            label = item if item in SPECIAL else _normalize(item)
            print(f"  {i}. {label}")
        print("\n重排: python config.py order <item1> <item2> ...（须包含全部现有项）")
        print('  "." = 技能根（单 agent 专用），generated = 生成目录，其余为用户目录（共享池等）')
        return 0
    # 重排：归一化后必须与现有集合一致
    new_items = [x if x in SPECIAL else _normalize(x) for x in items]
    existing = set(order)
    if set(new_items) != existing:
        print("[error] 重排必须包含全部现有扫描源，且不能新增/删除项")
        print(f"现有: {order}")
        return 1
    _save_order(new_items)
    print(f"已更新扫描源顺序: {' → '.join(new_items)}")
    return _auto_build()


def cmd_show() -> int:
    print(f"数据根: {get_data_root()}")
    print(f"配置文件: {get_config_path()}")
    order = _load_order()
    print("扫描源顺序（同名技能后者覆盖前者）:")
    for i, item in enumerate(order, 1):
        if item == ".":
            print(f"  {i}. .（技能根，单 agent 专用）  {get_skill_root()}")
        elif item == "generated":
            print(f"  {i}. generated（生成目录）    {get_generated_skills_dir()}")
        else:
            print(f"  {i}. 用户配置                {_normalize(item)}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="skill-runner 配置管理")
    sub = ap.add_subparsers(dest="cmd", required=True)

    sub.add_parser("list", help="列出用户配置的额外技能目录")
    sub.add_parser("show", help="显示数据根与扫描源顺序")

    add_p = sub.add_parser("add", help="追加额外技能目录")
    add_p.add_argument("dir", help="目录路径")

    rm_p = sub.add_parser("remove", help="删除额外技能目录")
    rm_p.add_argument("dir", help="目录路径（绝对路径或原名）")

    order_p = sub.add_parser("order", help="查看或重排扫描源顺序")
    order_p.add_argument("items", nargs="*", help="新顺序（. / generated / 用户目录路径），须包含全部现有项")

    args = ap.parse_args()

    if args.cmd == "list":
        return cmd_list()
    if args.cmd == "show":
        return cmd_show()
    if args.cmd == "add":
        return cmd_add(args.dir)
    if args.cmd == "remove":
        return cmd_remove(args.dir)
    if args.cmd == "order":
        return cmd_order(*args.items)
    ap.error(f"未知子命令: {args.cmd}")
    return 2


if __name__ == "__main__":
    sys.exit(main())
