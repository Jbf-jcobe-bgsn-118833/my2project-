#!/usr/bin/env python3
"""
证据链回溯核对脚本（节点三交付前必跑，数据层一致性）。

用途：为第三档页面快照打底，核对“条目 ↔ 证据帧 ↔ 成卡 ↔ 时间码”关联是否齐备：
  - issues[].evidence_frames / issues[].card.file 文件存在；
  - placeholders[].frame / placeholders[].file / placeholders[].source_frame（可选）存在；
  - 成卡文件名时间码（视频N-MM-SS）与证据帧帧号（VN_<秒>s）视频号 / 秒数对应；
  - interval / video 字段与成卡视频号一致。

本脚本只做客观存在性与对应核对，不新增分析逻辑、不改判读口径、不接模型；
缺失 / 不一致清单供 L2 复核；节点三成卡回填后、交付前跑一遍。

用法:
    python3 evidence_trace.py <批次目录>

退出码：有缺失 / 不一致为 1；关联齐备为 0；缺 issue-batch.json 为 2。
"""
import argparse
import json
import os
import re
from collections import defaultdict

VIDEO_RE = re.compile(r"视频(\d+)")
# 成卡文件名时间码：视频N-MM-SS
CARD_TC_RE = re.compile(r"视频(\d+)-(\d{2})-(\d{2})")
# 证据帧帧号：VN_<秒>s（秒可带小数）
FRAME_TC_RE = re.compile(r"V(\d+)_(\d+(?:\.\d+)?)s")

CARD_DIR = "标注截图"
FRAMES_DIR = "frames/detail"
JSON_NAME = "issue-batch.json"


def collect_files(root, exts):
    names = set()
    if os.path.isdir(root):
        for _, _, files in os.walk(root):
            for fn in files:
                if os.path.splitext(fn)[1].lower() in exts:
                    names.add(fn)
    return names


def card_timecode(fn):
    """返回 (视频号, 总秒数)；取不到 (None, None)。"""
    m = CARD_TC_RE.search(str(fn or ""))
    if not m:
        return None, None
    v, mm, ss = m.group(1), int(m.group(2)), int(m.group(3))
    return v, mm * 60 + ss


def frame_timecode(fn):
    """返回 (视频号, 秒数)；取不到 (None, None)。"""
    m = FRAME_TC_RE.search(os.path.basename(str(fn or "")))
    if not m:
        return None, None
    return m.group(1), round(float(m.group(2)))


def main():
    ap = argparse.ArgumentParser(description="证据链回溯核对（条目 ↔ 证据帧 ↔ 成卡 ↔ 时间码）")
    ap.add_argument("batch_dir", help="批次产物目录")
    args = ap.parse_args()

    batch_dir = os.path.abspath(args.batch_dir)
    json_path = os.path.join(batch_dir, JSON_NAME)
    if not os.path.exists(json_path):
        print(f"[FAIL] 未找到 {JSON_NAME}，无法做证据链核对")
        return 2

    with open(json_path, "r", encoding="utf-8") as f:
        data = json.load(f)

    cards = collect_files(os.path.join(batch_dir, CARD_DIR), {".png", ".jpg", ".jpeg"})
    frames = collect_files(os.path.join(batch_dir, FRAMES_DIR), {".jpg", ".jpeg", ".png"})

    problems = []          # 缺失 / 不一致
    checked = 0            # 核对条目数

    def add(kind, ref, detail):
        problems.append({"kind": kind, "ref": ref, "detail": detail})

    # 结论条目
    for it in data.get("issues", []):
        iid = it.get("id", "?")
        checked += 1
        for ef in it.get("evidence_frames", []) or []:
            if frames and os.path.basename(str(ef)) not in frames:
                add("证据帧缺失", iid, f"{ef} 不在 {FRAMES_DIR}")
        cf = (it.get("card") or {}).get("file")
        if cf:
            if cards and os.path.basename(str(cf)) not in cards:
                add("成卡缺失", iid, f"{cf} 不在 {CARD_DIR}")
            iv = VIDEO_RE.search(str(it.get("interval", "")))
            cv = VIDEO_RE.search(str(cf))
            if iv and cv and iv.group(1) != cv.group(1):
                add("视频号不一致", iid, f"区间视频{iv.group(1)} / 成卡视频{cv.group(1)}")

    # 占位卡
    for ph in data.get("placeholders", []):
        ref = ph.get("file") or ph.get("video") or "占位卡"
        checked += 1
        cf = ph.get("file")
        if cf and cards and os.path.basename(str(cf)) not in cards:
            add("成卡缺失", ref, f"{cf} 不在 {CARD_DIR}")
        fr = ph.get("frame")
        if fr:
            if frames and os.path.basename(str(fr)) not in frames:
                add("证据帧缺失", ref, f"{fr} 不在 {FRAMES_DIR}")
            fv, fsec = frame_timecode(fr)
            cv_, csec = card_timecode(cf) if cf else (None, None)
            if fv and cv_ and fv != cv_:
                add("帧号视频号不符", ref, f"证据帧 V{fv} / 成卡视频{cv_}")
            if fsec is not None and csec is not None and fsec != csec:
                add("时间码秒不符", ref, f"证据帧 {fsec}s / 成卡 {csec}s（{cf}）")
        sf = ph.get("source_frame")
        if sf and frames and os.path.basename(str(sf)) not in frames:
            add("换帧来源缺失", ref, f"source_frame {sf} 不在 {FRAMES_DIR}")
        vf = ph.get("video")
        if vf and cf:
            mv = VIDEO_RE.search(str(vf))
            cv = VIDEO_RE.search(str(cf))
            if mv and cv and mv.group(1) != cv.group(1):
                add("视频号不一致", ref, f"占位卡 video {vf} / 成卡视频{cv.group(1)}")

    # 落报告
    report = {
        "batch": os.path.basename(batch_dir),
        "checked": checked,
        "cards": len(cards),
        "frames": len(frames),
        "problem_count": len(problems),
        "problems": problems,
    }
    with open(os.path.join(batch_dir, "trace-report.json"), "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)

    lines = [f"# 证据链回溯核对 · {os.path.basename(batch_dir)}", ""]
    lines.append(f"- 核对条目：{checked}；成卡 {len(cards)}；精读帧 {len(frames)}；问题 {len(problems)} 项")
    if problems:
        lines.append("")
        lines.append("| 类型 | 引用 | 说明 |")
        lines.append("|---|---|---|")
        for p in problems:
            lines.append(f"| {p['kind']} | {p['ref']} | {p['detail']} |")
    else:
        lines.append("- 条目 ↔ 证据帧 ↔ 成卡 ↔ 时间码关联齐备，无缺失 / 不一致。")
    with open(os.path.join(batch_dir, "trace-report.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(lines))

    print(f"证据链核对：条目 {checked} / 成卡 {len(cards)} / 精读帧 {len(frames)} / 问题 {len(problems)} 项")
    if problems:
        for p in problems[:20]:
            print(f"  [{p['kind']}] {p['ref']}: {p['detail']}")
    print("报告：trace-report.md, trace-report.json")
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
