#!/usr/bin/env python3
"""
回归基线对比脚本（可选，L1 护栏辅助）。

用途：把当前批次的闸门结果（gate-report.json）与 examples/regression-baseline.json
基线快照对比，找出**基线之外新增**的 FAIL / WARN；基线已有 WARN 属既定受限转人工项，
复现不算回退。本脚本只做集合对比，不替代 check_gate.py 的客观校验，也不接视觉模型。

用法:
    python3 regression_baseline.py <批次目录> [--baseline 基线.json]
    python3 regression_baseline.py ./batch-xxxx

前置：先跑 `python3 check_gate.py <批次目录> --stage all` 生成 gate-report.json。

退出码:
    0  无新增 FAIL（可能有新增 WARN，留痕转 L2）
    1  存在新增 FAIL
    2  缺少 gate-report.json 或基线文件，无法对比
"""
import argparse
import json
import os
from collections import defaultdict

STATUS_RANK = {"FAIL": 3, "WARN": 2, "SKIP": 1, "PASS": 0}
HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_BASELINE = os.path.join(HERE, "..", "examples", "regression-baseline.json")


def load_json(path):
    if not os.path.exists(path):
        return None
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except json.JSONDecodeError:
        return None


def worst_status(checks):
    """按闸门 id 聚合，取最差状态。check_gate 的 id 已含编号（如 2-3），不再拼 stage。"""
    agg = {}
    for c in checks:
        key = c.get("id", "?")
        st = c.get("status", "PASS")
        if key not in agg or STATUS_RANK.get(st, 0) > STATUS_RANK.get(agg[key], 0):
            agg[key] = st
    return agg


def main():
    ap = argparse.ArgumentParser(description="回归基线对比：新增 FAIL/WARN 检测")
    ap.add_argument("batch_dir", help="批次产物目录")
    ap.add_argument("--baseline", default=DEFAULT_BASELINE, help="基线快照 JSON 路径")
    args = ap.parse_args()

    batch_dir = os.path.abspath(args.batch_dir)
    gate_path = os.path.join(batch_dir, "gate-report.json")
    base = load_json(args.baseline)
    if base is None:
        print(f"[FAIL] 基线文件不可读: {args.baseline}")
        return 2
    if not os.path.exists(gate_path):
        print(f"[FAIL] 未找到 gate-report.json: {gate_path}")
        print("       请先跑: python3 check_gate.py <批次目录> --stage all")
        return 2

    report = load_json(gate_path)
    if report is None:
        print("[FAIL] gate-report.json 解析失败")
        return 2

    cur = worst_status(report.get("checks", []))
    base_warn = set(base.get("baseline_warn_ids", []))
    base_fail = set(base.get("baseline_fail_ids", []))

    new_fail, new_warn, resolved = [], [], []
    for key, st in sorted(cur.items()):
        if st == "FAIL" and key not in base_fail:
            new_fail.append((key, cur_detail(report, key)))
        elif st == "WARN" and key not in base_warn:
            new_warn.append((key, cur_detail(report, key)))
    for key in sorted(base_warn - set(cur)):
        resolved.append(key)

    summary = {
        "reference_batch": base.get("reference_batch", "?"),
        "baseline_config_version": base.get("config_version", "未标注"),
        "current_batch": os.path.basename(batch_dir),
        "new_fail": new_fail,
        "new_warn": new_warn,
        "resolved_baseline_warn": resolved,
    }

    lines = ["# 回归基线对比", ""]
    lines.append(f"- 基线批次：{base.get('reference_batch', '?')}")
    lines.append(f"- 基线规则版本：{base.get('config_version', '未标注')}")
    lines.append(f"- 当前批次：{os.path.basename(batch_dir)}")
    lines.append(f"- 基线 WARN 集合：{', '.join(sorted(base_warn)) or '（空）'}")
    lines.append("")
    lines.append(f"## 新增 FAIL（{len(new_fail)}）")
    if new_fail:
        for key, detail in new_fail:
            lines.append(f"- **{key}**：{detail}")
    else:
        lines.append("- 无")
    lines.append("")
    lines.append(f"## 新增 WARN（{len(new_warn)}，基线之外）")
    if new_warn:
        for key, detail in new_warn:
            lines.append(f"- {key}：{detail}")
    else:
        lines.append("- 无")
    lines.append("")
    lines.append(f"## 基线 WARN 已消除（{len(resolved)}，改善项）")
    lines.append(", ".join(resolved) if resolved else "无")

    out_md = os.path.join(batch_dir, "regression-report.md")
    with open(out_md, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))

    print(f"回归对比：新增 FAIL {len(new_fail)} / 新增 WARN {len(new_warn)} / 消除基线 WARN {len(resolved)}")
    if new_fail:
        print("新增 FAIL 项：")
        for key, detail in new_fail:
            print(f"  - {key}: {detail}")
    if new_warn:
        print("新增 WARN（留痕转 L2）：")
        for key, detail in new_warn:
            print(f"  - {key}: {detail}")
    print(f"报告：{out_md}")
    return 1 if new_fail else 0


def cur_detail(report, key):
    """取当前 id 对应 check 的 detail（多条拼接）。"""
    parts = []
    for c in report.get("checks", []):
        if c.get("id") == key:
            parts.append(c.get("detail", ""))
    return "；".join(p for p in parts if p)


if __name__ == "__main__":
    raise SystemExit(main())
