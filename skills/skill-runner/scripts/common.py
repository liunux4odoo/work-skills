#!/usr/bin/env python3
"""skill-runner 公共路径与工具函数（跨平台）。"""

import os
import re
import sys
from pathlib import Path

import yaml

FRONTMATTER_RE = re.compile(r"^---\s*\n(.*?)\n---", re.DOTALL)


def get_data_root() -> Path:
    """skill-runner 数据根（跨平台目录自动获取）。

    优先环境变量 SKILL_RUNNER_DATA_ROOT（多 agent 实例隔离用，如 work 与 QA 分开）；
    POSIX: $XDG_DATA_HOME/skill-runner/，默认 ~/.local/share/skill-runner/
    Windows: %APPDATA%/skill-runner/（Roaming AppData）
    编译产物（symbols.json / dag.yaml / usage.jsonl）、自动生成技能、trash 都在此。
    """
    override = os.environ.get("SKILL_RUNNER_DATA_ROOT")
    if override:
        return Path(override)
    if sys.platform == "win32":
        base = os.environ.get("APPDATA") or str(Path.home() / "AppData" / "Roaming")
    else:
        base = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
    return Path(base) / "skill-runner"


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
    """检索元数据补充表（caller 维护，不改原技能）。随技能走，默认在 skill-runner 目录下。"""
    return get_skill_dir() / "metadata.extra.json"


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
        for child in sorted(root.iterdir()):
            if child.is_dir() and (child / "SKILL.md").exists() and child.name not in found:
                found[child.name] = child / "SKILL.md"
    return found
