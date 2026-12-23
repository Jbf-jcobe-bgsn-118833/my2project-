#!/usr/bin/env python3
"""
config_loader.py — 集中配置读取（JSON，零新依赖）。

配置文件：common/config/skill-config.json
读取失败 / 缺文件时返回空字典，调用方须用脚本内默认阈值兜底，保证向后兼容旧批次。
"""
import json
import os


def skill_root(here=None):
    """本脚本位于 common/scripts/，skill 根为上两级。"""
    here = here or os.path.dirname(os.path.abspath(__file__))
    return os.path.normpath(os.path.join(here, "..", ".."))


def load_config(root=None):
    """返回配置 dict；缺失 / 解析失败返回 {}（调用方走默认兜底，不崩）。"""
    root = root or skill_root()
    path = os.path.join(root, "common", "config", "skill-config.json")
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def section(cfg, name, default=None):
    """取配置段 dict；缺段返回 default（默认 {}）。"""
    if not cfg:
        return default if default is not None else {}
    val = cfg.get(name)
    return val if isinstance(val, dict) else (default if default is not None else {})
