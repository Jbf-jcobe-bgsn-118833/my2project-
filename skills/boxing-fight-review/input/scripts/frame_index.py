#!/usr/bin/env python3
"""
frame_index.py — 概览 / 密帧帧级索引：场景帧差 + 近重复去重标注 + frames.json + 候选预算子采样。

定位：纯辅助索引，不改变判读结论、不删除任何帧、不自动打分。
- 1-1 场景切换关键帧：相邻帧灰度直方图 / 像素帧差，尖峰标 scene_cut（只标注，候选不进结论）。
- 1-2 近重复去重：dHash 64bit + Hamming，阈值内标 near_dup（保守宁可保留，不自动删帧）。
- 1-3 frames.json：index / frame / timestamp / path / source_track / near_dup 等帧级元数据。
- 1-4 候选预算：超 budget 均匀子采样 selected；scene_cut 帧强制保留；预算只约束概览候选，不压精读结论帧。

复用：cv2、numpy（与 detect_subjects.py 同一套在位依赖）；JSON 输出风格对齐现有脚本。
检测器不可用 / 序列过短时，scene_cut 全部留空，回退现有限速帧顺序，不阻断。

用法:
    python3 frame_index.py <帧目录|帧文件> [--fps 1] [--track overview] \
        [--budget 24] [--dup-hamming 4] [--json frames.json]
"""
import argparse, glob, json, os, re, sys
import numpy as np
import cv2

# ===== 阈值（随素材校准；保守宁可保留）=====
CFG = {
    "dhash_size": 8,          # dHash 网格，bit = size*size
    "dup_hamming": 4,         # ≤ 此汉明距离视为近重复（64bit 空间，宁宽勿窄）
    "scene_k_std": 3.0,       # 场景尖峰 = 均值 + k*std（自适应，固定机位连续镜头通常不触发）
    "scene_pix_floor": 0.06,  # 像素帧差绝对下限（0~1），低于此值不判场景切换
    "hist_bins": 8,
}

SEQ_RE = re.compile(r"f_(\d+)")


def collect_frames(target):
    """扫描帧目录 / 单帧，按文件名内嵌序号排序；无序号退化为文件名字典序。
    目录递归一层以上（概览帧按视频号分子目录，如 frames/overview/V1/）。"""
    if os.path.isdir(target):
        exts = ("*.jpg", "*.jpeg", "*.png")
        paths = []
        for e in exts:
            paths += glob.glob(os.path.join(target, "**", e), recursive=True)
        paths = sorted(set(paths))
    else:
        paths = [target]

    def seq(p):
        m = SEQ_RE.search(os.path.basename(p))
        return (int(m.group(1)), os.path.basename(p)) if m else (10 ** 9, os.path.basename(p))

    return sorted(paths, key=lambda p: seq(p))


def load_gray(path):
    bgr = cv2.imread(path)
    if bgr is None:
        return None
    return cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)


def dhash(gray, size=CFG["dhash_size"]):
    """差异哈希：缩 size×size，比较左右邻域明暗，返回 64bit 整数。"""
    small = cv2.resize(gray, (size + 1, size))
    bits = (small[:, 1:] > small[:, :-1]).flatten()
    h = 0
    for b in bits:
        h = (h << 1) | int(b)
    return h


def hamming(a, b):
    return int(np.binary_repr(a ^ b).count("1"))


def hist_diff(g1, g2, bins=CFG["hist_bins"]):
    """归一化直方图相关差（0~1，越大越不同）。"""
    h1 = cv2.calcHist([g1], [0], None, [bins], [0, 256]).flatten()
    h2 = cv2.calcHist([g2], [0], None, [bins], [0, 256]).flatten()
    h1 = h1 / (h1.sum() or 1)
    h2 = h2 / (h2.sum() or 1)
    corr = float(np.corrcoef(h1, h2)[0, 1]) if h1.std() > 0 and h2.std() > 0 else 0.0
    corr = max(-1.0, min(1.0, corr))
    return round((1 - corr) / 2, 4)


def pix_diff(g1, g2):
    """相邻帧像素均值绝对差（0~1）。"""
    a = g1.astype(np.float32) / 255.0
    b = g2.astype(np.float32) / 255.0
    return round(float(np.mean(np.abs(a - b))), 4)


def sharpness(gray):
    return float(cv2.Laplacian(gray, cv2.CV_64F).var())


def scene_threshold(diffs):
    """自适应场景尖峰阈值：均值 + k*std；序列过短返回 None（不判场景切换）。"""
    if len(diffs) < 3:
        return None
    arr = np.array(diffs, dtype=np.float64)
    mean, std = float(arr.mean()), float(arr.std())
    return max(mean + CFG["scene_k_std"] * std, CFG["scene_pix_floor"])


def main():
    ap = argparse.ArgumentParser(description="概览/密帧帧级索引（场景帧差 + 近重复标注 + 预算子采样）")
    ap.add_argument("target", help="帧目录或单帧文件")
    ap.add_argument("--fps", type=float, default=None, help="概览帧率，用于推算 timestamp；不传则留空")
    ap.add_argument("--track", default="overview", choices=["overview", "dense", "manual"],
                    help="来源轨：概览 / 换帧密帧 / 人工精读")
    ap.add_argument("--budget", type=int, default=24, help="概览候选帧预算；超预算均匀子采样")
    ap.add_argument("--dup-hamming", type=int, default=CFG["dup_hamming"], help="近重复汉明距离阈值")
    ap.add_argument("--json", default=None, help="输出 frames.json 路径；默认打印到 stdout")
    args = ap.parse_args()

    paths = collect_frames(args.target)
    if not paths:
        print("[warn] 未找到可索引帧", file=sys.stderr)

    # 逐帧读图、算哈希 / 清晰度
    gray_list, hashes, rows = [], [], []
    for p in paths:
        g = load_gray(p)
        if g is None:
            rows.append({"file": os.path.basename(p), "error": "读图失败"})
            gray_list.append(None)
            hashes.append(None)
            continue
        gray_list.append(g)
        hashes.append(dhash(g))
        rows.append({"file": os.path.basename(p), "sharpness": round(sharpness(g), 1)})

    # 相邻帧差序列（index i 对应 i 与 i-1 之间）
    pix = [0.0] * len(gray_list)
    hd = [None] * len(gray_list)
    for i in range(1, len(gray_list)):
        if gray_list[i] is None or gray_list[i - 1] is None:
            continue
        pix[i] = pix_diff(gray_list[i - 1], gray_list[i])
        hd[i] = hamming(hashes[i - 1], hashes[i])

    thresh = scene_threshold([x for x in pix if x > 0])

    frames_out = []
    n = len(paths)
    # 预算子采样：等距选 budget 个位置；scene_cut 帧强制补入
    selected_idx = set()
    if args.budget > 0 and n > args.budget:
        for k in range(args.budget):
            selected_idx.add(round(k * (n - 1) / (args.budget - 1)))
    elif n <= args.budget:
        selected_idx = set(range(n))

    for i, p in enumerate(paths):
        row = rows[i]
        if "error" in row:
            frames_out.append({
                "index": i + 1, "frame": row["file"], "timestamp": None,
                "path": p, "source_track": args.track,
                "near_dup": False, "dup_of": None, "scene_cut": False,
                "sharpness": None, "selected": False, "reason": "读图失败，转人工核对",
            })
            continue

        near_dup = bool(hd[i] is not None and hd[i] <= args.dup_hamming)
        dup_of = os.path.basename(paths[i - 1]) if near_dup else None
        scene_cut = bool(thresh is not None and pix[i] >= thresh)
        if scene_cut:
            selected_idx.add(i)

        ts = round((i) / args.fps, 3) if args.fps else None
        reason = []
        if scene_cut:
            reason.append("场景/姿态转折候选帧")
        if near_dup:
            reason.append("近重复（保守保留，未删除）")
        if i == 0:
            reason.append("序列首帧")

        frames_out.append({
            "index": i + 1,
            "frame": row["file"],
            "timestamp": ts,
            "path": p,
            "source_track": args.track,
            "near_dup": near_dup,
            "dup_of": dup_of,
            "scene_cut": scene_cut,
            "sharpness": row["sharpness"],
            "selected": i in selected_idx,
            "reason": "；".join(reason) if reason else "概览候选",
        })

    out = {
        "meta": {
            "track": args.track,
            "fps": args.fps,
            "total": n,
            "budget": args.budget,
            "selected_count": sum(1 for f in frames_out if f["selected"]),
            "dup_hamming": args.dup_hamming,
            "note": "索引仅作定位辅助；结论以精读帧为准，近重复/场景帧不自动删除、不替代可见证据。",
        },
        "frames": frames_out,
    }

    text = json.dumps(out, ensure_ascii=False, indent=1)
    if args.json:
        os.makedirs(os.path.dirname(args.json) or ".", exist_ok=True)
        with open(args.json, "w", encoding="utf-8") as f:
            f.write(text)
    print(text)


if __name__ == "__main__":
    main()
