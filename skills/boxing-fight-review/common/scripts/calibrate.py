#!/usr/bin/env python3
"""
黄金样例集双向校准框架（P1-3，零新依赖）。

用途：登记 examples 样例集的人工真值分组（good 合格 / bad 反例 / placeholders 受限 /
reference 待改进对照），绑定样例集版本与阈值版本，预留误杀率 / 漏放率指标位，输出
`common/examples/calibration_log.json`，供回归参考与阈值回溯。

指标定义（待单图 L1 判定链路接入后回填）：
  - 误杀率 false_kill_rate：good 样例被判 WARN / FAIL 的比例（合格被误伤）；
  - 漏放率 miss_rate：bad 样例被判 PASS 的比例（反例被放行）；优先保漏放率趋近 0。

边界（诚实口径）：
  - 当前 L1 判定基于批次 issue-batch.json 的几何框与台账，尚无对单张样例图自动判
    PASS/WARN/FAIL 的链路；在该链路接入前，两项指标记 `null`，不编造百分比、不记 0；
  - 脚本只扫描目录与登记真值分组，不接视觉模型、不改闸门判定；
  - 阈值未标 `calibrated` 前，闸门给"未校准" WARN 提示（不阻断交付）；本脚本独立运行。

用法:
    python3 calibrate.py [--examples 样例集目录]

自检: python3 -m py_compile calibrate.py
"""
import argparse
import json
import os
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_EXAMPLES = os.path.join(HERE, "..", "examples")
DEFAULT_CONFIG = os.path.join(HERE, "..", "config", "skill-config.json")
GROUPS = ["good", "bad", "placeholders", "reference"]
LOG_NAME = "calibration_log.json"
VERSION_NAME = "examples-version.json"
BASELINE_NAME = "regression-baseline.json"
IMG_EXT = (".jpg", ".jpeg", ".png", ".webp")


def load_json(path, default=None):
    if not os.path.exists(path):
        return default
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (json.JSONDecodeError, OSError, UnicodeDecodeError, ValueError):
        return default


def scan_group(examples_dir, group):
    """扫描分组目录，返回样例文件名列表（仅图片）。"""
    d = os.path.join(examples_dir, group)
    if not os.path.isdir(d):
        return []
    out = []
    for name in sorted(os.listdir(d)):
        if name.lower().endswith(IMG_EXT):
            out.append(name)
    return out


def main():
    ap = argparse.ArgumentParser(description="样例集双向校准登记（误杀率 / 漏放率预留）")
    ap.add_argument("--examples", default=DEFAULT_EXAMPLES, help="examples 样例集目录")
    args = ap.parse_args()

    examples_dir = os.path.abspath(args.examples)
    if not os.path.isdir(examples_dir):
        print(f"[FAIL] 样例集目录不存在: {examples_dir}")
        return 2

    config = load_json(DEFAULT_CONFIG, {}) or {}
    gate = config.get("gate", {}) or {}

    files = {g: scan_group(examples_dir, g) for g in GROUPS}
    counts = {g: len(files[g]) for g in GROUPS}

    version_doc = load_json(os.path.join(examples_dir, VERSION_NAME), {}) or {}
    baseline = load_json(os.path.join(examples_dir, BASELINE_NAME), {}) or {}

    # 单图 L1 判定链路未接入：两项指标留 null，待接入后回填；不编造数值。
    log = {
        "schema_version": "1.0",
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "examples_version": version_doc.get("version", "unversioned"),
        "examples_updated_at": version_doc.get("updated_at", ""),
        "threshold_version": gate.get("calibration_version", "1.0"),
        "calibrated": bool(gate.get("calibrated", False)),
        "counts": counts,
        "files": files,
        "metrics": {
            "false_kill_rate": None,
            "miss_rate": None,
            "note": "单图 L1 判定链路未接入，误杀率 / 漏放率待回归样例集回填；当前仅登记真值分组与基线挂钩，不编造百分比。",
        },
        "baseline": {
            "reference_batch": baseline.get("reference_batch", ""),
            "warn_ids": baseline.get("baseline_warn_ids", []),
            "fail_ids": baseline.get("baseline_fail_ids", []),
        },
    }

    out_path = os.path.join(examples_dir, LOG_NAME)
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(log, f, ensure_ascii=False, indent=2)

    print(f"校准登记：good {counts['good']} / bad {counts['bad']} / "
          f"placeholders {counts['placeholders']} / reference {counts['reference']}；"
          f"样例集版本 {log['examples_version']}；阈值版本 {log['threshold_version']}；"
          f"calibrated={log['calibrated']}")
    print(f"[ok] 已写入 {LOG_NAME}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
