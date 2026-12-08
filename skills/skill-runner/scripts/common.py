#!/usr/bin/env python3
"""skill-runner 公共路径与工具函数（跨平台）。"""

import json
import os
import re
import sys
from pathlib import Path

import yaml

FRONTMATTER_RE = re.compile(r"^---\s*\n(.*?)\n---", re.DOTALL)


def get_data_root() -> Path:
    """skill-runner 数据根（默认安装目录下 data/，多实例天然隔离）。

    - 默认：<skill-runner 安装目录>/data/（每个副本自带，复制目录即完整迁移）
    - 环境变量 SKILL_RUNNER_DATA_ROOT 可显式覆盖（极少场景，如共享副本但分开数据）
    编译产物（symbols.json / dag.yaml / usage.jsonl）、自动生成技能、trash 都在此。
    """
    override = os.environ.get("SKILL_RUNNER_DATA_ROOT")
    if override:
        return Path(override)
    return get_skill_dir() / "data"


def get_generated_skills_dir() -> Path:
    """自动生成技能目录（用户无明确指定时默认保存位置）。"""
    return get_data_root() / "skills"


def get_trash_dir() -> Path:
    """清理回收站目录。"""
    return get_data_root() / "trash"


def get_skill_dir() -> Path:
    """skill-runner 技能自身目录（scripts/ 的父目录）。"""
    return Path(__file__).resolve().parent.parent


def get_skill_root() -> Path:
    """原位技能根（skill-runner 所在目录的父目录，用户主动安装/维护的技能）。"""
    return get_skill_dir().parent


def get_symbols_path() -> Path:
    return get_data_root() / "symbols.json"


def get_extra_meta_path() -> Path:
    """检索元数据补充表（实例配置，caller 维护，不改原技能）。在数据根下。"""
    return get_data_root() / "metadata.extra.json"


def get_config_path() -> Path:
    """扫描配置文件（实例配置）。在数据根下。"""
    return get_data_root() / "config.json"


def load_config() -> dict:
    """读取扫描配置（lib_dirs 等）。不存在/损坏返回默认 {}。"""
    cfg_path = get_config_path()
    if not cfg_path.exists():
        return {}
    try:
        data = json.loads(cfg_path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        print(f"[warn] config.json 解析失败: {cfg_path}")
        return {}
    return data if isinstance(data, dict) else {}


def save_config(cfg: dict) -> None:
    """写入扫描配置（确保数据根存在）。"""
    get_data_root().mkdir(parents=True, exist_ok=True)
    get_config_path().write_text(
        json.dumps(cfg, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


def has_cjk(s: str) -> bool:
    """判断字符串是否含中文（CJK 统一表意文字）。"""
    return any("\u4e00" <= ch <= "\u9fff" for ch in s)


def get_config_lib_dirs() -> list[str]:
    """兼容旧调用：返回 scan_order 中的用户目录（非 . / generated）。"""
    return [x for x in get_scan_order() if x not in (".", "generated")]


def get_scan_order() -> list[str]:
    """完整有序扫描源列表（config.json 的 scan_order；旧 lib_dirs 自动迁移）。

    元素: "."（技能根，本技能安装目录）| "generated"（生成目录）| 绝对路径（用户目录）。
    顺序即覆盖优先级：同名技能后者覆盖前者，用户可用 config.py order 重排。
    """
    cfg = load_config()
    order = cfg.get("scan_order")
    if order is not None:
        return [str(x) for x in order]
    # 旧格式迁移: lib_dirs → scan_order（默认 . → generated → 用户目录）
    lib_dirs = list(cfg.get("lib_dirs", []) or [])
    new_order = [".", "generated"] + lib_dirs
    cfg["scan_order"] = new_order
    cfg.pop("lib_dirs", None)
    save_config(cfg)
    return new_order


def get_scan_roots(extra_dirs: list[str] | None = None) -> list[Path]:
    """有序扫描源 Path 列表（含 . / generated 解析）。临时 --lib-dir 追加末尾（最高覆盖优先级）。"""
    roots: list[Path] = []
    for item in get_scan_order():
        if item == ".":
            roots.append(get_skill_root())
        elif item == "generated":
            roots.append(get_generated_skills_dir())
        else:
            roots.append(Path(item))
    for d in (extra_dirs or []):
        p = Path(d)
        if p not in roots:
            roots.append(p)
    return roots


def _yaml_to_basic(v):
    """把 YAML 标量转成 JSON 可序列化的基础类型（date 等转 str）。"""
    if isinstance(v, (dict,)):
        return {str(k): _yaml_to_basic(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [_yaml_to_basic(x) for x in v]
    if hasattr(v, "isoformat"):  # date / datetime
        return v.isoformat()
    return v


def parse_frontmatter(text: str) -> dict:
    """用 PyYAML 解析 SKILL.md frontmatter，失败返回 {}。"""
    m = FRONTMATTER_RE.match(text)
    if not m:
        return {}
    try:
        data = yaml.safe_load(m.group(1))
    except yaml.YAMLError:
        return {}
    if not isinstance(data, dict):
        return {}
    return {str(k).lower(): _yaml_to_basic(v) for k, v in data.items()}


def scan_skill_mds(extra_dirs: list[str] | None = None) -> tuple[dict[str, Path], dict[str, list[Path]]]:
    """扫描全部技能根，同名技能按扫描源顺序逐层覆盖（后源覆盖前源）。

    扫描源顺序（get_scan_roots，config.json scan_order 可重排）：
      默认: 1. 技能根（"."，即 skill-runner 所在目录的父目录，本地安装的专精工具）
            2. 生成技能目录（"generated"，<数据根>/skills/）
            3. 用户配置的额外目录（lib_dirs，如共享池）
    同名时后者覆盖前者——默认 "." 可被用户自定义技能覆盖；也可重排使单 agent 专用技能覆盖共享池。

    返回 (found, sources)：
      found:   {技能名: SKILL.md 路径}（覆盖后最终收录）
      sources: {技能名: [有序来源 SKILL.md 路径...]}（len>1 表示发生过同名覆盖，供 build 提醒）
    """
    skill_dir = get_skill_dir()
    meta_name = skill_dir.name  # 元技能自身名（如 skill-runner）：任何扫描源中的副本一律不收录
    found: dict[str, Path] = {}
    sources: dict[str, list[Path]] = {}
    for root in get_scan_roots(extra_dirs):
        if not root.is_dir():
            continue
        # 目录本身是技能（含 SKILL.md）→ 直接收录（单技能目录语义，适用于任意扫描源）
        if (root / "SKILL.md").exists():
            if root.name == meta_name:
                continue  # 排除元技能自身副本（单技能目录语义）
            found[root.name] = root / "SKILL.md"
            sources.setdefault(root.name, []).append(root / "SKILL.md")
            continue
        for child in sorted(root.iterdir()):
            if not child.is_dir() or child.name.startswith("."):
                continue
            if child.name == meta_name:
                continue  # 排除元技能自身（任何扫描源的副本，如共享仓库里的同名目录）
            sk = child / "SKILL.md"
            if sk.exists():
                found[child.name] = sk  # 后者覆盖前者（用户自定义可覆盖安装的专精工具）
                sources.setdefault(child.name, []).append(sk)
    return found, sources
