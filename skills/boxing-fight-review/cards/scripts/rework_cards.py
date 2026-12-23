#!/usr/bin/env python3
"""
rework_cards.py — 返工闭环入口（方向甲：固定清单 + 命令拾取，浏览器不直连、不起服务）。

流程：
  1. 读取批次目录下的 rework-list.json（工作台导出的不合格清单）；
  2. 备份现有不合格成卡到 rework-backup/round-<n>/（可回退，不覆盖删除原卡）；
  3. 在现有帧池（frames/detail、frames/overview）按视频号分组重选候选帧；
  4. 复用 detect_subjects 规则主干打分（清晰度 / 主体占比 / 绳压 / 贴边），同视频时间相近优先；
  5. 输出 rework-result.json：每卡动作 resampled / kept / blocked、推荐帧、评分与理由。

边界（不削弱标准）：
  - 不重抽原片，只在已有帧池内重选；帧池无达标帧 → blocked / 受限，不硬造清晰画面；
  - 本脚本只做选帧推荐与备份，不直接覆盖成卡；成卡重绘仍走 annotate_cards 既有流程；
  - 纯静态规则判定，不接模型视觉结论；最终以人工复核为准。

用法：
  python3 rework_cards.py <批次目录> [--round N] [--apply]
    --round N   指定返工轮次（缺省按备份目录现有轮次 +1）
    --apply     把推荐帧暂存到 rework-stage/（缺省仅分析出结果，不动成卡）
"""
import argparse
import glob
import json
import os
import re
import shutil
import sys
from datetime import datetime

_HERE = os.path.dirname(os.path.abspath(__file__))
_COMMON_SCRIPTS = os.path.normpath(os.path.join(_HERE, "..", "..", "common", "scripts"))
sys.path.insert(0, _COMMON_SCRIPTS)
sys.path.insert(0, _HERE)
from detect_subjects import analyze_image, SsdDetector  # noqa: E402

# 精读帧：v1_13s.jpg / V1_13s_full.jpg；概览帧：f_001.jpg（视频号取父目录 V1）
FRAME_RE = re.compile(r"[vV](\d+)_(\d+)s(?:_full)?\.jpg")
OVERVIEW_RE = re.compile(r"f_(\d+)\.jpg")
CARD_DIR = "标注截图"
FRAME_DIRS = ["frames/detail", "frames/overview"]
REWORK_LIST = "rework-list.json"
RESULT_FILE = "rework-result.json"

# 达标硬约束（与闸门口径一致，仅作脚本侧初筛，不替代人工复核）
FILTER = {
    "min_sharpness": 60,
    "min_height_ratio": 0.40,
    "block_heavy_rope": True,
}


def classify_frame(path):
    """按文件名/父目录归类帧，返回 (key, sec, kind)；无法归类返回 (None, None, None)。

    精读帧 v1_13s.jpg / V1_13s_full.jpg → (V1, 13, detail)；
    概览帧 f_001.jpg → 视频号取父目录名（overview/V1），秒数缺失 → (V1, None, overview)。
    """
    name = os.path.basename(path)
    m = FRAME_RE.match(name)
    if m:
        return f"V{m.group(1)}", int(m.group(2)), "detail"
    if OVERVIEW_RE.match(name):
        parent = os.path.basename(os.path.dirname(path))
        pm = re.match(r"[vV](\d+)", parent)
        key = f"V{pm.group(1)}" if pm else "__all__"
        return key, None, "overview"
    return None, None, None


def video_key(video, frame_name, parent_dir=""):
    """清单 video（视频1）与帧文件名（V1）/概览帧父目录（V1）统一成 V1..V4 键。"""
    m = re.search(r"视频?(\d+)", str(video))
    if m:
        return f"V{m.group(1)}"
    m = FRAME_RE.match(os.path.basename(str(frame_name or "")))
    if m:
        return f"V{m.group(1)}"
    pm = re.match(r"[vV](\d+)", str(parent_dir or ""))
    if pm:
        return f"V{pm.group(1)}"
    return ""


def frame_sec(name):
    m = FRAME_RE.match(os.path.basename(str(name or "")))
    return int(m.group(2)) if m else None


def index_frames(batch_dir):
    """扫描现有帧池，按视频号分组（精读帧带秒、概览帧秒数缺失），秒数升序。"""
    pool = {}
    for rel in FRAME_DIRS:
        d = os.path.join(batch_dir, rel)
        if not os.path.isdir(d):
            continue
        for p in sorted(glob.glob(os.path.join(d, "**", "*.jpg"), recursive=True)):
            key, sec, kind = classify_frame(p)
            if not key:
                continue
            pool.setdefault(key, []).append((sec, p, kind))
    for key in pool:
        pool[key].sort(key=lambda x: (x[0] is None, x[0] if x[0] is not None else 0))
    return pool


def score_frame(res):
    """返回 (总分, 候选框, 达标说明)；读图失败总分 -1。

    达标口径：仅真实检出（source=ssd）且满足硬约束才算达标；规则 ROI 兜底帧
    （roi-fallback）主体框不可信，一律标待复核，脚本不越权下视觉结论。
    """
    if not res or "error" in res:
        return -1.0, None, "读图失败", "roi-fallback"
    c = (res.get("candidates") or [{}])[0]
    sharp = res.get("sharpness", 0)
    hr = c.get("height_ratio", 0)
    rope = c.get("rope_grade", "none")
    margin = c.get("edge_margin", 0)
    source = c.get("source", "roi-fallback")
    score = 0.0
    score += min(sharp / 200, 1) * 40          # 清晰度 40
    score += min(hr / 0.5, 1) * 30             # 主体占比 30（≥0.5 满分）
    rope_pen = {"none": 0, "light": 10, "heavy": 30}.get(rope, 10)
    score += 20 - rope_pen                     # 绳压 20
    score += max(0, 10 - margin)               # 贴边余量 10
    hard_ok = (sharp >= FILTER["min_sharpness"]
               and hr >= FILTER["min_height_ratio"]
               and not (FILTER["block_heavy_rope"] and rope == "heavy"))
    if source == "roi-fallback":
        note = "规则ROI兜底，主体框待人工复核"
        qualified = False
    elif hard_ok:
        note = "达标"
        qualified = True
    else:
        note = f"未达标(sharp={sharp},占比={hr},绳={rope})"
        qualified = False
    return round(score, 1), c, note, source, qualified


def load_rework_list(batch_dir):
    path = os.path.join(batch_dir, REWORK_LIST)
    if not os.path.exists(path):
        return None, path
    with open(path, encoding="utf-8") as f:
        return json.load(f), path


def next_round(backup_root, explicit):
    if explicit is not None:
        return explicit
    existing = [int(re.sub(r"^round-", "", d)) for d in os.listdir(backup_root)
                if os.path.isdir(os.path.join(backup_root, d)) and re.match(r"round-\d+", d)] \
        if os.path.isdir(backup_root) else []
    return (max(existing) + 1) if existing else 1


def main():
    ap = argparse.ArgumentParser(description="返工闭环：清单拾取 → 备份 → 帧池重选 → 结果回写")
    ap.add_argument("batch_dir")
    ap.add_argument("--round", type=int, default=None, help="返工轮次（缺省自动 +1）")
    ap.add_argument("--apply", action="store_true", help="把推荐帧暂存到 rework-stage/")
    args = ap.parse_args()

    batch_dir = os.path.abspath(args.batch_dir)
    if not os.path.isdir(batch_dir):
        print(f"[error] 批次目录不存在: {batch_dir}", file=sys.stderr)
        sys.exit(2)

    payload, list_path = load_rework_list(batch_dir)
    if payload is None:
        print(f"[error] 未找到返工清单 {REWORK_LIST}（请先在工作台导出不合格清单）: {list_path}",
              file=sys.stderr)
        sys.exit(2)

    rework = payload.get("rework") or []
    if not rework:
        print("[warn] 返工清单为空，无需返工。")
        json.dump({"schema_version": "1.0", "batch": os.path.basename(batch_dir),
                   "generated_at": datetime.now().isoformat(), "count": 0, "results": []},
                  open(os.path.join(batch_dir, RESULT_FILE), "w", encoding="utf-8"),
                  ensure_ascii=False, indent=1)
        return

    det = SsdDetector(None, None)
    pool = index_frames(batch_dir)

    backup_root = os.path.join(batch_dir, "rework-backup")
    rnd = next_round(backup_root, args.round)
    backup_dir = os.path.join(backup_root, f"round-{rnd}")
    stage_dir = os.path.join(batch_dir, "rework-stage")
    os.makedirs(backup_dir, exist_ok=True)

    results = []
    for item in rework:
        card = item.get("file", "")
        video = item.get("video", "")
        cur_frame = item.get("frame", "")
        key = video_key(video, cur_frame)
        cur_sec = frame_sec(cur_frame)
        entry = {
            "file": card, "video": video, "dimension": item.get("dimension", ""),
            "current_frame": cur_frame, "reason": item.get("reason", ""),
            "note": item.get("note", ""),
        }

        # 备份现有成卡（不删除原卡）
        card_src = os.path.join(batch_dir, CARD_DIR, card)
        if os.path.exists(card_src):
            shutil.copy2(card_src, os.path.join(backup_dir, card))
        else:
            entry["backup_warning"] = "成卡文件未找到，跳过备份"

        candidates = pool.get(key, []) or pool.get("__all__", [])
        if not candidates:
            entry.update(action="blocked", recommended_frame="", reason="帧池无该视频候选帧",
                         scores=[])
            results.append(entry)
            continue

        # 逐候选打分；当前帧也参与比较
        scored = []
        for sec, path, kind in candidates:
            res = analyze_image(path, det)
            sc, box, note, source, qualified = score_frame(res)
            scored.append({"sec": sec, "frame": os.path.basename(path), "path": path,
                            "kind": kind, "score": sc, "qualified": qualified,
                            "source": source, "note": note,
                            "sharp": round(res.get("sharpness", 0), 1) if res else None,
                            "height_ratio": round((box.get("height_ratio") or 0), 3) if box else None})
        # 时间相近作为次优排序：同分时按 |秒数差| 靠前；概览帧秒数缺失不参与相近排序
        def closeness(x):
            if x["sec"] is None or cur_sec is None:
                return 10 ** 6
            return abs(x["sec"] - cur_sec)
        scored.sort(key=lambda x: (-x["score"], closeness(x)))

        qualified = [s for s in scored if s["qualified"]]
        cur_scored = next((s for s in scored if s["frame"] == os.path.basename(cur_frame)), None)
        best = qualified[0] if qualified else scored[0]

        if not qualified:
            entry["action"] = "blocked"
            entry["recommended_frame"] = best["frame"]
            entry["reason"] = "帧池内无达标帧，保留受限，不硬造画面"
        elif cur_frame and best["frame"] == os.path.basename(cur_frame):
            entry["action"] = "kept"
            entry["recommended_frame"] = best["frame"]
            entry["reason"] = "当前帧已是帧池最优"
        else:
            entry["action"] = "resampled"
            entry["recommended_frame"] = best["frame"]
            entry["reason"] = f"换用更优帧（{best['note']}）"

        entry["scores"] = scored[:5]
        entry["current_score"] = cur_scored["score"] if cur_scored else None
        entry["current_metrics"] = ({"sharp": cur_scored["sharp"], "height_ratio": cur_scored["height_ratio"]}
                                    if cur_scored else None)
        entry["recommended_metrics"] = {"sharp": best["sharp"], "height_ratio": best["height_ratio"]}

        if args.apply and entry["action"] in ("resampled", "kept"):
            stage_card = os.path.join(stage_dir, os.path.splitext(card)[0])
            os.makedirs(stage_card, exist_ok=True)
            shutil.copy2(best["path"], os.path.join(stage_card, best["frame"]))

        results.append(entry)

    out = {
        "schema_version": "1.0",
        "batch": os.path.basename(batch_dir),
        "round": rnd,
        "generated_at": datetime.now().isoformat(),
        "source": os.path.basename(list_path),
        "count": len(results),
        "summary": {
            "resampled": sum(r["action"] == "resampled" for r in results),
            "kept": sum(r["action"] == "kept" for r in results),
            "blocked": sum(r["action"] == "blocked" for r in results),
        },
        "results": results,
    }
    with open(os.path.join(batch_dir, RESULT_FILE), "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
    print(json.dumps({"batch": out["batch"], "round": rnd, "count": out["count"],
                      "summary": out["summary"]}, ensure_ascii=False))
    print(f"[ok] 结果已写入 {os.path.join(batch_dir, RESULT_FILE)}")


if __name__ == "__main__":
    main()
