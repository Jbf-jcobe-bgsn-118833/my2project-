#!/usr/bin/env python3
"""
交付集混包校验脚本（阶段 C，交付前硬核对）。

用途：报告插图 / 交付包只应包含已登记、已采纳的结论卡与占位卡；
返工换帧后旧卡、草稿、备份、stage 图不得混进交付集。本脚本只做客观目录 / 清单核对，
不改判读口径、不接模型；问题清单供 L2 复核。

核对口径：
  - 交付集 = `标注截图/` 现存成卡 ∩ 已采纳清单（card-review.json 的 approved；无清单时取 issue-batch 登记集）；
  - 排除来源：`rework-backup/`、`rework-stage/`、`analyze-backup-*`、`reset-backup-*`；
  - 缺卡（清单登记、成卡缺失）= FAIL；
  - 游离卡（成卡存在、清单未登记，多为旧卡未撤出 / 草稿残留）= WARN；
  - 与备份 / stage 目录同名且未登记的成卡，判“疑似备份 / 草稿混入”= FAIL。

用法:
    python3 check_delivery_package.py <批次目录>

退出码：混入旧卡 / 备份 / 草稿或缺卡为 1；仅 WARN 或干净为 0；缺 issue-batch.json 为 2。
"""
import argparse
import json
import os
from datetime import datetime

CARD_DIR = "标注截图"
JSON_NAME = "issue-batch.json"
STATE_NAME = "card-review.json"
REPORT_JSON = "delivery-check.json"
REPORT_MD = "delivery-check.md"
IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp"}
# 排除来源目录名（固定名）与前缀（时间戳备份目录）
EXCLUDE_DIRS = {"rework-backup", "rework-stage"}
EXCLUDE_PREFIXES = ("analyze-backup-", "reset-backup-")


def collect_images(root):
    """返回目录内图片文件名集合（不递归子目录；成卡平铺在标注截图下）。"""
    names = set()
    if os.path.isdir(root):
        for fn in os.listdir(root):
            if os.path.splitext(fn)[1].lower() in IMAGE_EXTS:
                names.add(fn)
    return names


def collect_exclude_names(batch_dir):
    """递归收集排除来源目录内图片文件名（用于同名混入判定；备份按 round-N 子目录存放）。"""
    names = set()
    for entry in os.listdir(batch_dir):
        p = os.path.join(batch_dir, entry)
        if not os.path.isdir(p):
            continue
        if entry in EXCLUDE_DIRS or entry.startswith(EXCLUDE_PREFIXES):
            for dirpath, _, files in os.walk(p):
                for fn in files:
                    if os.path.splitext(fn)[1].lower() in IMAGE_EXTS:
                        names.add(fn)
    return names


def read_json(path, default):
    if not os.path.exists(path):
        return default
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return json.load(f)
    except (json.JSONDecodeError, OSError, UnicodeDecodeError, ValueError):
        return default


def main():
    ap = argparse.ArgumentParser(description="交付集混包校验（旧卡 / 草稿 / 备份不得混入交付集）")
    ap.add_argument("batch_dir", help="批次产物目录")
    args = ap.parse_args()

    batch_dir = os.path.abspath(args.batch_dir)
    json_path = os.path.join(batch_dir, JSON_NAME)
    if not os.path.exists(json_path):
        print(f"[FAIL] 未找到 {JSON_NAME}，无法做交付集核对")
        return 2

    data = read_json(json_path, {})
    state = read_json(os.path.join(batch_dir, STATE_NAME), {})

    # 登记卡集：结论卡 + 占位卡
    registered = set()
    for it in data.get("issues", []):
        cf = (it.get("card") or {}).get("file")
        if cf:
            registered.add(os.path.basename(str(cf)))
    for ph in data.get("placeholders", []):
        cf = ph.get("file")
        if cf:
            registered.add(os.path.basename(str(cf)))

    approved = [os.path.basename(str(f)) for f in (state.get("approved") or [])]
    approved_set = set(approved)

    extant = collect_images(os.path.join(batch_dir, CARD_DIR))
    exclude_names = collect_exclude_names(batch_dir)

    problems = []  # {kind, level, ref, detail}

    def add(kind, level, ref, detail):
        problems.append({"kind": kind, "level": level, "ref": ref, "detail": detail})

    # 1. 缺卡：登记集里有、成卡目录缺失
    for cf in sorted(registered - extant):
        add("缺卡", "FAIL", cf, "清单已登记但标注截图目录缺失")

    # 2. 游离卡：成卡存在、清单未登记（旧卡未撤出 / 草稿残留）
    orphans = sorted(extant - registered)
    for cf in orphans:
        if cf in exclude_names:
            add("备份/草稿混入", "FAIL", cf, "与返工备份 / stage 目录同名且未登记，疑似残留混入交付集")
        else:
            add("游离卡", "WARN", cf, "成卡存在但 issue-batch 未登记，核对是否为旧卡未撤出或草稿残留")

    # 3. approved 清单一致性：已采纳卡必须在册且成卡存在
    for cf in sorted(approved_set):
        if cf not in registered:
            add("清单未在册", "WARN", cf, "card-review approved 但 issue-batch 未登记")
        if cf not in extant:
            add("已采纳缺失", "FAIL", cf, "approved 清单已采纳但标注截图缺失")

    # 交付集口径：有 approved 用 approved，否则用登记集
    delivery_set = approved_set & extant if approved_set else registered & extant

    fail_count = sum(1 for p in problems if p["level"] == "FAIL")
    warn_count = sum(1 for p in problems if p["level"] == "WARN")

    report = {
        "batch": os.path.basename(batch_dir),
        "checked_at": datetime.now().isoformat(timespec="seconds"),
        "registered": len(registered),
        "existing_cards": len(extant),
        "approved": len(approved_set),
        "delivery_set": sorted(delivery_set),
        "problem_count": len(problems),
        "fail": fail_count,
        "warn": warn_count,
        "problems": problems,
    }
    with open(os.path.join(batch_dir, REPORT_JSON), "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)

    lines = [f"# 交付集混包校验 · {os.path.basename(batch_dir)}", ""]
    lines.append(f"- 登记卡 {len(registered)}；现存成卡 {len(extant)}；已采纳 {len(approved_set)}；"
                 f"交付集 {len(delivery_set)}；FAIL {fail_count} / WARN {warn_count}")
    if problems:
        lines.append("")
        lines.append("| 级别 | 类型 | 引用 | 说明 |")
        lines.append("|---|---|---|---|")
        for p in problems:
            lines.append(f"| {p['level']} | {p['kind']} | {p['ref']} | {p['detail']} |")
    else:
        lines.append("- 交付集干净：无旧卡 / 草稿 / 备份混入，登记与成卡一致。")
    with open(os.path.join(batch_dir, REPORT_MD), "w", encoding="utf-8") as f:
        f.write("\n".join(lines))

    print(f"交付集校验：登记 {len(registered)} / 现存 {len(extant)} / 交付 {len(delivery_set)} "
          f"/ FAIL {fail_count} / WARN {warn_count}")
    for p in problems[:20]:
        print(f"  [{p['level']}] {p['kind']} {p['ref']}: {p['detail']}")
    print("报告：delivery-check.md, delivery-check.json")
    return 1 if fail_count else 0


if __name__ == "__main__":
    raise SystemExit(main())
