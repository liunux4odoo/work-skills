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
    """从 config.json 读取额外技能目录列表。"""
    return list(load_config().get("lib_dirs", []) or [])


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


def scan_skill_mds(extra_dirs: list[str] | None = None) -> dict[str, Path]:
    """扫描全部技能根（原位 + XDG 生成 + 额外库目录），排除自身。

    返回 {技能名: SKILL.md 路径}。供 build.py / patterns.py 共享，保证扫描范围一致。
    """
    skill_dir = get_skill_dir()
    found: dict[str, Path] = {}
    for root in [get_skill_root(), get_generated_skills_dir()]:
        if not root.is_dir():
            continue
        for child in sorted(root.iterdir()):
            if not child.is_dir() or child.name.startswith("."):
                continue
            if child.resolve() == skill_dir.resolve():
                continue
            sk = child / "SKILL.md"
            if sk.exists():
                found[child.name] = sk
    for d in (extra_dirs or []):
        root = Path(d)
        if not root.is_dir():
            continue
        # 目录本身是技能（含 SKILL.md）→ 直接收录；否则按技能根扫描其子目录
        if (root / "SKILL.md").exists():
            if root.name not in found:
                found[root.name] = root / "SKILL.md"
            continue
        for child in sorted(root.iterdir()):
            if child.is_dir() and (child / "SKILL.md").exists() and child.name not in found:
                found[child.name] = child / "SKILL.md"
    return found
