#!/usr/bin/env python3
"""
批次留痕汇总脚本（可选，台账辅助）。

用途：读批次 gate-report.json（闸门结果）与 issue-batch.json（清单），汇总各节点
PASS / WARN / FAIL 分布、结论条目 / 占位卡 / 核查维度计数、非 PASS 项清单，
输出一段可直接粘贴进 stage-checklist.md / 成果台账的 markdown 片段。
不改动现有留痕格式，不替代 check_gate.py 与 L2 人工复核。

用法:
    python3 batch_summary.py <批次目录>

前置：先跑 check_gate.py 生成 gate-report.json。
退出码：存在 FAIL 为 1；否则 0；缺 gate-report.json 为 2。
"""
import argparse
import datetime
import json
import os
from collections import defaultdict

STAGE_NAMES = {
    "1": "节点一 · 输入",
    "2": "节点二 · 抽帧分析",
    "3": "节点三 · 图片处理",
    "4": "节点四 · 生成报告",
}
STATUS_ORDER = ["FAIL", "WARN", "SKIP", "PASS"]


def load_json(path):
    if not os.path.exists(path):
        return None
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except json.JSONDecodeError:
        return None


def main():
    ap = argparse.ArgumentParser(description="批次留痕汇总（台账辅助）")
    ap.add_argument("batch_dir", help="批次产物目录")
    args = ap.parse_args()

    batch_dir = os.path.abspath(args.batch_dir)
    gate_path = os.path.join(batch_dir, "gate-report.json")
    if not os.path.exists(gate_path):
        print("[FAIL] 未找到 gate-report.json，请先跑 check_gate.py")
        return 2

    gate = load_json(gate_path)
    data = load_json(os.path.join(batch_dir, "issue-batch.json"))
    checks = gate.get("checks", [])

    by_stage = defaultdict(list)
    for c in checks:
        by_stage[c.get("stage", "?")].append(c)

    lines = [f"# 批次留痕汇总 · {os.path.basename(batch_dir)}", ""]
    lines.append(f"- 生成时间：{datetime.datetime.now().strftime('%Y-%m-%d %H:%M')}")

    # 节点汇总表
    lines.append("## 节点闸门分布")
    lines.append("| 节点 | PASS | WARN | FAIL | 合计 |")
    lines.append("|---|---|---|---|---|")
    total = {"PASS": 0, "WARN": 0, "FAIL": 0, "SKIP": 0}
    for st in ("1", "2", "3", "4"):
        items = by_stage.get(st, [])
        cnt = {s: sum(c["status"] == s for c in items) for s in STATUS_ORDER}
        for s in STATUS_ORDER:
            total[s] += cnt[s]
        lines.append(f"| {STAGE_NAMES.get(st, st)} | {cnt['PASS']} | {cnt['WARN']} | "
                     f"{cnt['FAIL']} | {len(items)} |")
    lines.append(f"| **合计** | **{total['PASS']}** | **{total['WARN']}** | "
                 f"**{total['FAIL']}** | **{len(checks)}** |")
    lines.append("")

    # 条目 / 占位计数
    if data is not None:
        n_issues = len(data.get("issues", []))
        n_ph = len(data.get("placeholders", []))
        n_dim = len(data.get("checklist", []))
        lines.append("## 清单计数")
        lines.append(f"- 结论条目：{n_issues}；占位卡：{n_ph}；核查维度：{n_dim}")
        lines.append("")

    # 非 PASS 清单
    non_pass = [c for c in checks if c["status"] in ("FAIL", "WARN")]
    lines.append(f"## 非 PASS 项（{len(non_pass)}）")
    if non_pass:
        lines.append("| 级别 | 节点 | 编号 | 检查项 | 说明 |")
        lines.append("|---|---|---|---|---|")
        for c in sorted(non_pass, key=lambda x: (STATUS_ORDER.index(x["status"]), x["id"])):
            lines.append(f"| {c['status']} | {STAGE_NAMES.get(c['stage'], c['stage'])} | "
                         f"{c['id']} | {c['label']} | {c.get('detail', '')} |")
    else:
        lines.append("- 无")
    lines.append("")
    lines.append("> 完整度、正面遮挡、背景残留、清晰度等视觉项仍由 L2 逐张复核；本汇总仅整理闸门客观结果。")

    out_md = os.path.join(batch_dir, "batch-summary.md")
    with open(out_md, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))

    print(f"批次汇总：PASS {total['PASS']} / WARN {total['WARN']} / FAIL {total['FAIL']} / 共 {len(checks)} 项")
    if data is not None:
        print(f"结论条目 {len(data.get('issues', []))} / 占位卡 {len(data.get('placeholders', []))}")
    print(f"报告：{out_md}")
    return 1 if total["FAIL"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
