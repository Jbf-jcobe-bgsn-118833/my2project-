#!/usr/bin/env python3
"""
detect_subjects.py — 复盘帧主体 / 绳压 / 清晰度识别模块（规则主干 + 可选 SSD 检测）。

无 GPU 环境设计：
- 规则主干（确定性）：HSV 绳柱分割、拉普拉斯清晰度、框占比、贴边余量、标签避让。
- 可选增强：cv2.dnn 加载 MobileNet-SSD(VOC, person=15)；模型缺失 / 无检出 / 低置信返回空，
  调用方回退规则 ROI 或人工落框。通用人像分割在小目标护具帧上已实测不可靠，不作主路径。

输出 JSON：每帧候选框、绳压分级、清晰度、占比、贴边、处置建议。

用法:
    python3 detect_subjects.py <img_dir|img> [--json out.json] [--ssd-prototxt P --ssd-model M]
"""
import argparse, json, os, sys, glob
import numpy as np
import cv2

# ===== 规则阈值（随素材校准）=====
CFG = {
    "rope_s_min": 70, "rope_v_min": 60,
    "blue_h": (95, 135),
    "red_h": [(0, 8), (172, 179)],
    "rope_heavy": 0.10,      # 框内绳色像素占比 ≥ 此值 → 重绳压
    "rope_light": 0.03,      # ≥ 此值 → 轻绳压；以下 → 无
    "ssd_conf": 0.30,
    "ssd_nms": 0.35,
    "ssd_person": 15,
    "edge_margin": 8,        # 主体框距画面四边最小余量 px
    "min_area_frac": 0.01,
}

# HSV 绳色掩膜 ---------------------------------------------------------------
def rope_masks(bgr):
    """返回 (blue_mask, red_mask)。前景压人绳以蓝柱/蓝横绳为主；红绳多在身后背景层。"""
    hsv = cv2.cvtColor(bgr, cv2.COLOR_BGR2HSV)
    H, S, V = hsv[:, :, 0], hsv[:, :, 1], hsv[:, :, 2]
    blue = ((H >= CFG["blue_h"][0]) & (H <= CFG["blue_h"][1]) &
            (S >= CFG["rope_s_min"]) & (V >= CFG["rope_v_min"]))
    red = np.zeros(H.shape, bool)
    for lo, hi in CFG["red_h"]:
        red |= (H >= lo) & (H <= hi) & (S >= CFG["rope_s_min"]) & (V >= CFG["rope_v_min"])
    k = np.ones((3, 3), np.uint8)
    blue_m = cv2.morphologyEx(blue.astype(np.uint8) * 255, cv2.MORPH_OPEN, k)
    red_m = cv2.morphologyEx(red.astype(np.uint8) * 255, cv2.MORPH_OPEN, k)
    return blue_m, red_m


def _frac(box, mask):
    if box is None:
        return 0.0, 0
    x1, y1, x2, y2 = [int(v) for v in box]
    H, W = mask.shape
    x1, y1 = max(0, x1), max(0, y1)
    x2, y2 = min(W, x2), min(H, y2)
    if x2 <= x1 or y2 <= y1:
        return 0.0, 0
    sub = mask[y1:y2, x1:x2]
    return float((sub > 0).mean()), int((sub > 0).sum())


def rope_pressure(box, blue_m, red_m):
    """压人绳分级按蓝色掩膜；红色为背景绳残留，单独占比，不抬压人等级。"""
    bfrac, bn = _frac(box, blue_m)
    rfrac, rn = _frac(box, red_m)
    grade = "heavy" if bfrac >= CFG["rope_heavy"] else ("light" if bfrac >= CFG["rope_light"] else "none")
    return bfrac, grade, bn, rfrac, rn


def sharpness(bgr):
    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
    return float(cv2.Laplacian(gray, cv2.CV_64F).var())


def edge_margin(box, W, H):
    if box is None:
        return None
    x1, y1, x2, y2 = box
    return min(x1, y1, W - x2, H - y2)


# ===== 可选 SSD 检测 =====
class SsdDetector:
    def __init__(self, prototxt, model):
        self.net = None
        if prototxt and model and os.path.exists(prototxt) and os.path.exists(model):
            try:
                self.net = cv2.dnn.readNetFromCaffe(prototxt, model)
            except Exception as e:
                print(f"[warn] SSD 加载失败: {e}", file=sys.stderr)

    def detect(self, bgr):
        if self.net is None:
            return []
        H, W = bgr.shape[:2]
        blob = cv2.dnn.blobFromImage(cv2.resize(bgr, (300, 300)), 0.007843, (300, 300), 127.5)
        self.net.setInput(blob)
        det = self.net.forward()
        boxes, confs = [], []
        for i in range(det.shape[2]):
            conf = float(det[0, 0, i, 2])
            cls = int(det[0, 0, i, 1])
            if cls != CFG["ssd_person"] or conf < CFG["ssd_conf"]:
                continue
            x1 = int(det[0, 0, i, 3] * W); y1 = int(det[0, 0, i, 4] * H)
            x2 = int(det[0, 0, i, 5] * W); y2 = int(det[0, 0, i, 6] * H)
            boxes.append([x1, y1, x2, y2]); confs.append(conf)
        if not boxes:
            return []
        idxs = cv2.dnn.NMSBoxes(boxes, confs, CFG["ssd_conf"], CFG["ssd_nms"])
        out = []
        for i in np.array(idxs).reshape(-1):
            b = boxes[int(i)]
            out.append({"box": b, "conf": round(confs[int(i)], 3), "source": "ssd"})
        return out


def analyze_image(path, det):
    bgr = cv2.imread(path)
    if bgr is None:
        return {"file": os.path.basename(path), "error": "读图失败"}
    H, W = bgr.shape[:2]
    blue_m, red_m = rope_masks(bgr)
    sharp = sharpness(bgr)
    cands = det.detect(bgr)
    # 无模型框时，整图擂台中部 ROI 作为规则兜底框（供绳压 / 占比粗判）
    if not cands:
        rx1, ry1 = int(W * 0.18), int(H * 0.25)
        rx2, ry2 = int(W * 0.95), int(H * 0.98)
        cands = [{"box": [rx1, ry1, rx2, ry2], "conf": 0.0, "source": "roi-fallback"}]
    res = {"file": os.path.basename(path), "size": [W, H], "sharpness": round(sharp, 1),
           "candidates": []}
    for c in cands:
        bfrac, grade, bn, rfrac, rn = rope_pressure(c["box"], blue_m, red_m)
        em = edge_margin(c["box"], W, H)
        h = c["box"][3] - c["box"][1]
        res["candidates"].append({
            "box": c["box"], "conf": c["conf"], "source": c["source"],
            "blue_frac": round(bfrac, 3), "rope_grade": grade, "blue_px": bn,
            "red_frac": round(rfrac, 3), "red_px": rn,
            "edge_margin": em, "height_ratio": round(h / H, 3),
        })
    # 处置建议（规则）
    grades = [c["rope_grade"] for c in res["candidates"]]
    if "heavy" in grades:
        res["suggest"] = "重绳压：优先换相邻干净帧；换不到再送云端去绳补全"
    elif "light" in grades:
        res["suggest"] = "轻绳压：可送云端清理；复核绳残留"
    else:
        res["suggest"] = "绳压轻：取景后主体增强即可"
    if sharp < 60:
        res["suggest"] += "；清晰度低，疑运动模糊，优先换帧"
    return res


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("target")
    ap.add_argument("--json", default=None)
    ap.add_argument("--ssd-prototxt", default=None)
    ap.add_argument("--ssd-model", default=None)
    args = ap.parse_args()

    if os.path.isdir(args.target):
        imgs = sorted(glob.glob(os.path.join(args.target, "*.jpg")) +
                      glob.glob(os.path.join(args.target, "*.png")))
    else:
        imgs = [args.target]
    det = SsdDetector(args.ssd_prototxt, args.ssd_model)
    results = [analyze_image(p, det) for p in imgs]
    out = {"count": len(results), "frames": results}
    text = json.dumps(out, ensure_ascii=False, indent=1)
    if args.json:
        os.makedirs(os.path.dirname(args.json) or ".", exist_ok=True)
        with open(args.json, "w", encoding="utf-8") as f:
            f.write(text)
    print(text)


if __name__ == "__main__":
    main()
