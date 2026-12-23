#!/usr/bin/env python3
"""
锁定配图池上传清单 + 云端调用 / 成本台账汇总（P1-2，零新依赖）。

用途：批次配图池锁定后，读 `issue-batch.json`、`card-review.json`、
`rework-stage/cloud-manifest.jsonl`（上云打码清单）与 `rework-stage/cloud-cost.jsonl`
（云端调用台账），汇总为一份 `upload_manifest_<批次>.json`，供送云记录与交付核对：
  - 段数、成卡数、占位卡数、受限 / 风险补图数；
  - 打码（blurred）计数与送云决策分布；
  - 云端调用次数、输入 / 输出尺寸汇总、request_id 列表；
  - 成本字段：接口未返回 Token / 金额时如实记 "未返回"，只记次数与尺寸，不编造。

边界：
  - 只做聚合与留痕，不触发返工、不上云、不改成卡；
  - 清单只存帧名 / 状态 / 尺寸 / request_id，不存面部截图或可识别位置描述；
  - 凭证不在本脚本读取与落盘；缺文件按空结构兼容，旧批次不崩。

用法:
    python3 lock_manifest.py <批次目录>

自检: python3 -m py_compile lock_manifest.py
"""
import argparse
import json
import os
from datetime import datetime

MANIFEST_NAME = "cloud-manifest.jsonl"
COST_LOG_NAME = "cloud-cost.jsonl"
REVIEW_NAME = "card-review.json"
ISSUE_NAME = "issue-batch.json"


def load_json(path, default=None):
    if not os.path.exists(path):
        return default
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (json.JSONDecodeError, OSError, UnicodeDecodeError, ValueError):
        return default


def read_jsonl(path):
    """逐行读 jsonl；坏行跳过，返回记录列表。"""
    rows = []
    if not os.path.exists(path):
        return rows
    try:
        with open(path, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    rows.append(json.loads(line))
                except ValueError:
                    continue
    except OSError:
        pass
    return rows


def collect_cards(data):
    """归集结论卡与占位卡文件名。返回 (conclusion_files, placeholder_files, restricted_files)。"""
    conclusion, placeholders, restricted = [], [], []
    for it in (data or {}).get("issues", []):
        cf = (it.get("card") or {}).get("file")
        if cf:
            conclusion.append(cf)
    for ph in (data or {}).get("placeholders", []):
        cf = ph.get("file")
        if cf:
            placeholders.append(cf)
            if ph.get("restricted"):
                restricted.append(cf)
    return list(dict.fromkeys(conclusion)), list(dict.fromkeys(placeholders)), list(dict.fromkeys(restricted))


def summarize_dimensions(rows, key_w, key_h):
    """从调用记录汇总尺寸：去重宽高列表 + 最小 / 最大。"""
    ws, hs = [], []
    for r in rows:
        w, h = r.get(key_w), r.get(key_h)
        if isinstance(w, (int, float)):
            ws.append(w)
        if isinstance(h, (int, float)):
            hs.append(h)
    return {
        "widths": sorted(set(ws)),
        "heights": sorted(set(hs)),
        "min_width": min(ws) if ws else None,
        "max_width": max(ws) if ws else None,
        "min_height": min(hs) if hs else None,
        "max_height": max(hs) if hs else None,
    }


def main():
    ap = argparse.ArgumentParser(description="锁定上传清单 + 云端调用 / 成本台账汇总")
    ap.add_argument("batch_dir")
    args = ap.parse_args()

    batch_dir = os.path.abspath(args.batch_dir)
    if not os.path.isdir(batch_dir):
        print(f"[FAIL] 批次目录不存在: {batch_dir}")
        return 1

    data = load_json(os.path.join(batch_dir, ISSUE_NAME), {}) or {}
    review = load_json(os.path.join(batch_dir, REVIEW_NAME), {}) or {}
    conclusion, placeholders, restricted = collect_cards(data)

    manifest = read_jsonl(os.path.join(batch_dir, "rework-stage", MANIFEST_NAME))
    cost_rows = read_jsonl(os.path.join(batch_dir, "rework-stage", COST_LOG_NAME))

    # 送云决策分布：manifest 如实归类；无决策字段的本地优先 / 不上云帧不臆断归类。
    decision_dist = {"mosaic_then_send": 0, "local_first": 0, "hold": 0}
    blurred = 0
    for rec in manifest:
        if rec.get("status") == "blurred":
            blurred += 1
        decision = rec.get("decision") or ("mosaic_then_send" if rec.get("status") == "blurred" else "")
        if decision in decision_dist:
            decision_dist[decision] += 1

    request_ids = [r.get("request_id", "") for r in cost_rows if r.get("request_id")]
    tokens = [r.get("token") for r in cost_rows if r.get("token")]
    token_value = "未返回" if not tokens else sorted(set(tokens))
    cost_value = "未返回" if not any(r.get("cost") not in (None, "未返回") for r in cost_rows) else \
        sorted({str(r.get("cost")) for r in cost_rows if r.get("cost") not in (None, "未返回")})

    review_cards = (review or {}).get("cards", {})
    manifest_doc = {
        "schema_version": "1.0",
        "batch": os.path.basename(batch_dir),
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "cards": {
            "conclusion_count": len(conclusion),
            "placeholder_count": len(placeholders),
            "restricted_count": len(restricted),
            "review_registered": len(review_cards),
            "conclusion_files": conclusion,
            "placeholder_files": placeholders,
            "restricted_files": restricted,
        },
        "videos": {"count": len((data.get("meta") or {}).get("videos", []))},
        "privacy": {
            "blurred_count": blurred,
            "decision_distribution": decision_dist,
            "decision_note": "local_first / hold 由本地清单人工留痕，未上 jsonl；本分布只统计已落清单记录，不臆断归类。",
        },
        "cloud_calls": {
            "count": len(cost_rows),
            "status_distribution": {s: sum(1 for r in cost_rows if r.get("status") == s)
                                    for s in sorted({r.get("status") for r in cost_rows})},
            "request_ids": list(dict.fromkeys(request_ids)),
            "input_size": summarize_dimensions(cost_rows, "in_width", "in_height"),
            "output_size": summarize_dimensions(cost_rows, "out_width", "out_height"),
            "token": token_value,
            "cost": cost_value,
            "cost_note": "接口未返回 Token / 金额时记\"未返回\"；只记调用次数与尺寸，不编造成本数字。",
        },
    }

    out_name = f"upload_manifest_{manifest_doc['batch']}.json"
    out_path = os.path.join(batch_dir, out_name)
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(manifest_doc, f, ensure_ascii=False, indent=2)

    c = manifest_doc["cloud_calls"]
    print(f"上传清单：成卡 {len(conclusion)} / 占位 {len(placeholders)} / 受限 {len(restricted)}；"
          f"云端调用 {c['count']} 次；Token={token_value}")
    print(f"[ok] 已写入 {out_name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
