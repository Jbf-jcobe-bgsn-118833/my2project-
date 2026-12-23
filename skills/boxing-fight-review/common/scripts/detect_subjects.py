#!/usr/bin/env python3
"""
detect_subjects.py — 复盘帧主体 / 绳压 / 清晰度识别模块（规则主干 + 可选 ort 人检）。

无 GPU 环境设计：
- 规则主干（确定性）：HSV 绳柱分割、拉普拉斯清晰度、框占比、贴边余量、标签避让。
- 可选增强：onnxruntime + 打包 YOLOv8n ONNX，输出 person 候选框 / 置信 / 身高占比；
  模型缺失 / 无 ort / 无检出 → 回退规则 ROI 兜底，不崩。
- 能力边界：ort 只给 person 框，不区分敌我，不判身体完整 / 正面遮挡 / 清晰度；
  主角 / 对手归属与六项门禁仍由规则主干 + L2 看图复核。

输出 JSON：每帧候选框、绳压分级、清晰度、占比、贴边、ort 分组（hero / bystanders）、处置建议。

用法:
    python3 detect_subjects.py <img_dir|img> [--json out.json]
"""
import argparse, json, os, sys, glob
import numpy as np
import cv2

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import config_loader  # noqa: E402

# 可选依赖：onnxruntime 缺失时降级为纯规则兜底，不硬失败。
try:
    import onnxruntime as ort_runtime
    _ORT_OK = True
except Exception:
    ort_runtime = None
    _ORT_OK = False

# ===== 规则默认阈值；skill-config.json 的 detect 段覆盖，缺键回退默认 =====
_CFG_DEFAULTS = {
    "rope_s_min": 70, "rope_v_min": 60,
    "blue_h": [95, 135],
    "red_h": [[0, 8], [172, 179]],
    "rope_heavy": 0.10,      # 框内绳色像素占比 ≥ 此值 → 重绳压
    "rope_light": 0.03,      # ≥ 此值 → 轻绳压；以下 → 无
    "edge_margin": 8,        # 主体框距画面四边最小余量 px
    "min_area_frac": 0.01,
    "sharpness_low": 60,
}

_CONFIG = config_loader.load_config()
_CFG_SECTION = config_loader.section(_CONFIG, "detect")
CFG = {**_CFG_DEFAULTS, **{k: v for k, v in _CFG_SECTION.items() if k in _CFG_DEFAULTS}}

# ort 段默认值（与 skill-config.json 的 ort 段对应）
_ORT_DEFAULTS = {
    "enabled": True, "engine": "ort-yolo",
    "model_path": "common/models/yolov8n.onnx",
    "input_size": 640, "person_class": 0,
    "conf_low": 0.30, "conf_hero": 0.60, "nms": 0.45,
    "max_hero": 2, "fallback_on_miss": True,
}
_ORT_SECTION = config_loader.section(_CONFIG, "ort")
ORT_CFG = {**_ORT_DEFAULTS, **{k: v for k, v in _ORT_SECTION.items() if k in _ORT_DEFAULTS}}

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


# ===== 可选 ort 人检（YOLOv8n person）=====
class OrtDetector:
    """onnxruntime YOLOv8n person 检测；不可用时 net=None，detect 返回 []。

    只输出 person 候选框 / 置信 / 身高占比；不区分敌我，不判完整 / 遮挡 / 清晰度。
    """

    def __init__(self, *args, **kwargs):
        # 兼容旧调用 SsdDetector(prototxt, model)：旧位置参数忽略，模型从 config 读。
        self.net = None
        self.engine = "unavailable"
        self.reason = ""
        if not _ORT_OK:
            self.reason = "onnxruntime 未安装"
            return
        if not ORT_CFG.get("enabled", True):
            self.reason = "ort 已在配置禁用"
            return
        root = config_loader.skill_root()
        model_path = os.path.join(root, ORT_CFG.get("model_path", _ORT_DEFAULTS["model_path"]))
        if not os.path.exists(model_path):
            self.reason = f"模型缺失: {os.path.basename(model_path)}"
            return
        try:
            self.net = ort_runtime.InferenceSession(
                model_path, providers=["CPUExecutionProvider"])
            self.inp = self.net.get_inputs()[0].name
            self.engine = ORT_CFG.get("engine", "ort-yolo")
        except Exception as e:
            self.net = None
            self.reason = f"模型加载失败: {e}"

    @staticmethod
    def _letterbox(bgr, size, fill=114):
        h, w = bgr.shape[:2]
        sc = min(size / h, size / w)
        nh, nw = int(round(h * sc)), int(round(w * sc))
        rb = cv2.resize(bgr, (nw, nh))
        canvas = np.full((size, size, 3), fill, np.uint8)
        top = (size - nh) // 2
        left = (size - nw) // 2
        canvas[top:top + nh, left:left + nw] = rb
        return canvas, sc, top, left

    def detect(self, bgr):
        """返回 [{box, conf, height_ratio, source}]；失败 / 无检出返回 []。"""
        if self.net is None:
            return []
        H, W = bgr.shape[:2]
        size = int(ORT_CFG.get("input_size", 640))
        lb, sc, top, left = self._letterbox(bgr, size)
        rgb = cv2.cvtColor(lb, cv2.COLOR_BGR2RGB).astype(np.float32) / 255.0
        blob = rgb.transpose(2, 0, 1)[None]
        out = self.net.run(None, {self.inp: blob})[0]
        pred = out[0].T  # [N, 84]
        box = pred[:, :4]
        cls = pred[:, 4:]
        pid = int(ORT_CFG.get("person_class", 0))
        conf_low = float(ORT_CFG.get("conf_low", 0.30))
        score = cls[:, pid]
        mask = score >= conf_low
        box, score = box[mask], score[mask]
        if len(box) == 0:
            return []
        cx, cy, bw, bh = box[:, 0], box[:, 1], box[:, 2], box[:, 3]
        x1 = ((cx - bw / 2) - left) / sc
        y1 = ((cy - bh / 2) - top) / sc
        x2 = ((cx + bw / 2) - left) / sc
        y2 = ((cy + bh / 2) - top) / sc
        boxes = np.stack([x1, y1, x2 - x1, y2 - y1], 1).astype(float)
        confs = score.astype(float)
        nms = float(ORT_CFG.get("nms", 0.45))
        idxs = cv2.dnn.NMSBoxes(boxes.tolist(), confs.tolist(), conf_low, nms)
        outd = []
        if idxs is not None and len(idxs):
            for i in np.array(idxs).reshape(-1):
                k = int(i)
                b = boxes[k]
                bx = [int(round(b[0])), int(round(b[1])),
                      int(round(b[0] + b[2])), int(round(b[1] + b[3]))]
                outd.append({"box": bx, "conf": round(float(confs[k]), 3),
                             "height_ratio": round(float(b[3] / H), 3),
                             "source": self.engine})
        return outd


# 兼容旧导入名（rework_cards.py 仍 `from detect_subjects import SsdDetector`）。
SsdDetector = OrtDetector


def analyze_image(path, det):
    bgr = cv2.imread(path)
    if bgr is None:
        return {"file": os.path.basename(path), "error": "读图失败"}
    H, W = bgr.shape[:2]
    blue_m, red_m = rope_masks(bgr)
    sharp = sharpness(bgr)
    ort_dets = det.detect(bgr) if det is not None else []

    # ort 分组：高置信列为 hero（双方候选，仅供 L2 落框参考），其余为 bystanders（场边人员旁证）。
    hero_th = float(ORT_CFG.get("conf_hero", 0.60))
    max_hero = int(ORT_CFG.get("max_hero", 2))
    ordered = sorted(ort_dets, key=lambda d: d.get("height_ratio", 0), reverse=True)
    hero = [d for d in ordered if d["conf"] >= hero_th][:max_hero]
    hero_ids = {id(d) for d in hero}
    bystanders = [d for d in ordered if id(d) not in hero_ids]

    # 候选框（绳压 / 占比粗判）：优先 hero；无 hero 取最高 ort 框；全无 → 规则 ROI 兜底。
    if hero:
        cands = hero
    elif ordered:
        cands = [ordered[0]]
    else:
        rx1, ry1 = int(W * 0.18), int(H * 0.25)
        rx2, ry2 = int(W * 0.95), int(H * 0.98)
        cands = [{"box": [rx1, ry1, rx2, ry2], "conf": 0.0, "source": "roi-fallback",
                  "height_ratio": round((ry2 - ry1) / H, 3)}]

    res = {"file": os.path.basename(path), "size": [W, H], "sharpness": round(sharp, 1),
           "ort": {
               "engine": getattr(det, "engine", "unavailable") if det is not None else "unavailable",
               "reason": getattr(det, "reason", "") if det is not None else "",
               "person_count": len(ort_dets),
               "hero": hero,
               "bystanders": bystanders,
           },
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
    if sharp < CFG["sharpness_low"]:
        res["suggest"] += "；清晰度低，疑运动模糊，优先换帧"
    return res


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("target")
    ap.add_argument("--json", default=None)
    args = ap.parse_args()

    if os.path.isdir(args.target):
        imgs = sorted(glob.glob(os.path.join(args.target, "*.jpg")) +
                      glob.glob(os.path.join(args.target, "*.png")))
    else:
        imgs = [args.target]
    det = OrtDetector()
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
