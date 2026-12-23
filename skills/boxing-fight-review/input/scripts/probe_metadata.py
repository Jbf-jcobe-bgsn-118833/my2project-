#!/usr/bin/env python3
"""
probe_metadata.py — 节点一素材元数据归一化（A1 只读辅助，本地 ffprobe 为主）。

定位：只读取数、不改画面、不下技术结论；输出对齐 `issue-schema.md` 的
`meta.videos[]` 字段（id/duration/resolution/fps/scene/helmet），额外把 codec /
container / 音频 / 体积等探测项收进 `probe` 子对象作线索。

口径（对齐融合方案台账 A1）：
- 本地 `ffprobe` 为兜底基准；外部现成 probe 回包 JSON（台账结构
  video_stream_meta / format_meta / audio_stream_meta）存在时并入对齐，字段不臆造。
- `scene`（训练/实战/比赛）与 `helmet`（是否戴头盔）不由本脚本推断，留空 / null，
  由节点一人工登记。
- 工具不可用、字段缺失、损坏时对应字段置 None，不伪造；`probe.source` 标明来源。

复用：仅标准库 + 外部 `ffprobe`（零新增 Python 依赖）。
 ffprobe 缺失 / 退出非零 / JSON 缺段 → 容错不崩，关键元数据缺失按 `--strict` 决定退出码。

用法:
    python3 probe_metadata.py <视频路径> [--id 视频1] [--external probe-result.json] \
        [--out meta-videos.json] [--pretty] [--strict]
    python3 probe_metadata.py --batch <批次目录> [--external-dir probe-json-dir] \
        [--out meta-videos.json] [--pretty]
"""
import argparse
import glob
import json
import os
import subprocess
import sys

VIDEO_EXTS = {".mp4", ".mov", ".m4v", ".avi", ".mkv", ".webm"}


def _parse_ratio(text):
    """'30/1' → 30.0；'29.9/1' → 29.9；空/非法 → None。"""
    if not text or text in ("0/0", "N/A"):
        return None
    try:
        if "/" in text:
            num, den = text.split("/", 1)
            den_f = float(den)
            if den_f == 0:
                return None
            return round(float(num) / den_f, 3)
        return round(float(text), 3)
    except (TypeError, ValueError):
        return None


def _to_float(text):
    if text is None or text == "":
        return None
    try:
        return round(float(text), 3)
    except (TypeError, ValueError):
        return None


def run_ffprobe(path):
    """调 ffprobe 取 JSON；失败返回 (None, 错误说明)。不抛异常。"""
    try:
        proc = subprocess.run(
            ["ffprobe", "-v", "error", "-print_format", "json",
             "-show_format", "-show_streams", path],
            capture_output=True, text=True, timeout=30,
        )
    except FileNotFoundError:
        return None, "ffprobe 未安装"
    except subprocess.TimeoutExpired:
        return None, "ffprobe 超时"
    except OSError as e:
        return None, f"ffprobe 调用失败: {e}"
    if proc.returncode != 0:
        return None, (proc.stderr or "ffprobe 非零退出").strip()[:200]
    try:
        return json.loads(proc.stdout or "{}"), None
    except json.JSONDecodeError as e:
        return None, f"ffprobe 输出解析失败: {e}"


def ffprobe_to_meta(raw, video_id):
    """从 ffprobe JSON 归一化到 schema 对齐对象（本地基准）。"""
    meta = {
        "id": video_id,
        "duration": None,
        "resolution": None,
        "fps": None,
        "scene": "",
        "helmet": None,
        "probe": {
            "codec": None, "container": None, "size_bytes": None,
            "audio": {"codec": None, "sample_rate": None, "channels": None},
            "source": "ffprobe_local", "mismatch": [],
        },
    }
    if not raw:
        meta["probe"]["source"] = "unavailable"
        return meta

    vstream = next((s for s in raw.get("streams", [])
                    if s.get("codec_type") == "video"), None)
    astream = next((s for s in raw.get("streams", [])
                    if s.get("codec_type") == "audio"), None)
    fmt = raw.get("format", {}) or {}

    if vstream:
        w = vstream.get("width")
        h = vstream.get("height")
        if w and h:
            meta["resolution"] = f"{w}x{h}"
        meta["probe"]["codec"] = vstream.get("codec_name")
        fps = _parse_ratio(vstream.get("r_frame_rate"))
        if fps is None:
            fps = _parse_ratio(vstream.get("avg_frame_rate"))
        meta["fps"] = fps
    meta["duration"] = _to_float(fmt.get("duration"))
    meta["probe"]["container"] = fmt.get("format_name")
    size = fmt.get("size")
    meta["probe"]["size_bytes"] = int(size) if str(size or "").isdigit() else None
    if astream:
        meta["probe"]["audio"] = {
            "codec": astream.get("codec_name"),
            "sample_rate": _to_float(astream.get("sample_rate")),
            "channels": astream.get("channels"),
        }
    return meta


def merge_external(meta, ext):
    """并入外部 probe 回包 JSON（台账结构）；同名分歧记 mismatch，不覆盖本地基准取值。"""
    if not isinstance(ext, dict):
        return meta
    vs = ext.get("video_stream_meta", {}) or {}
    fm = ext.get("format_meta", {}) or {}
    am = ext.get("audio_stream_meta", {}) or {}
    probe = meta["probe"]
    probe["source"] = "external_merged"

    # 分辨率 / 帧率 / 编码：外部补齐本地缺失项；双方都有时比对，分歧留痕不臆断取一。
    if vs:
        if not meta["resolution"] and vs.get("width") and vs.get("height"):
            meta["resolution"] = f"{vs['width']}x{vs['height']}"
        if not meta["fps"]:
            meta["fps"] = _to_float(vs.get("fps"))
        if not probe["codec"]:
            probe["codec"] = vs.get("codec")
        # 一致性旁证（仅留痕，不改变本地取值）
        if vs.get("fps") and meta["fps"] is not None:
            try:
                if abs(float(vs["fps"]) - meta["fps"]) > 0.5:
                    probe["mismatch"].append(
                        f"fps 本地 {meta['fps']} / 外部 {vs['fps']}")
            except (TypeError, ValueError):
                pass
    if fm:
        if meta["duration"] is None:
            meta["duration"] = _to_float(fm.get("duration"))
        elif fm.get("duration"):
            try:
                if abs(float(fm["duration"]) - meta["duration"]) > 0.5:
                    probe["mismatch"].append(
                        f"duration 本地 {meta['duration']} / 外部 {fm['duration']}")
            except (TypeError, ValueError):
                pass
        if not probe["container"]:
            probe["container"] = fm.get("container")
        if probe["size_bytes"] is None:
            probe["size_bytes"] = fm.get("size")
    if am and am.get("codec"):
        if not probe["audio"]["codec"]:
            probe["audio"]["codec"] = am.get("codec")
        if probe["audio"]["sample_rate"] is None:
            probe["audio"]["sample_rate"] = _to_float(am.get("sample_rate"))
        if probe["audio"]["channels"] is None:
            probe["audio"]["channels"] = am.get("channels")
    return meta


def probe_one(path, video_id, ext_path=None, strict=False):
    raw, err = run_ffprobe(path)
    meta = ffprobe_to_meta(raw, video_id)
    if err:
        meta["probe"]["source"] = "unavailable"
        meta["probe"]["error"] = err
    if ext_path and os.path.exists(ext_path):
        try:
            with open(ext_path, encoding="utf-8") as f:
                merge_external(meta, json.load(f))
        except (OSError, json.JSONDecodeError) as e:
            meta["probe"]["mismatch"].append(f"外部 probe 回包读取失败: {e}")
    missing = [k for k in ("duration", "resolution", "fps") if meta[k] is None]
    meta["probe"]["missing"] = missing
    if strict and missing:
        meta["probe"]["strict_block"] = True
    return meta


def collect_inputs(batch_dir):
    """扫描批次 inputs/ 下视频，按文件名排序编号。"""
    in_dir = os.path.join(batch_dir, "inputs")
    if not os.path.isdir(in_dir):
        return []
    files = [p for p in glob.glob(os.path.join(in_dir, "*"))
             if os.path.splitext(p)[1].lower() in VIDEO_EXTS]
    return sorted(files)


def main():
    ap = argparse.ArgumentParser(description="节点一素材元数据归一化（A1 只读辅助）")
    ap.add_argument("video", nargs="?", help="单个视频路径")
    ap.add_argument("--id", default="视频1", help="段编号，默认 视频1")
    ap.add_argument("--external", help="外部 probe 回包 JSON 路径（可选并入）")
    ap.add_argument("--batch", help="批次目录；扫描 inputs/ 依次编号")
    ap.add_argument("--external-dir", help="外部 probe JSON 目录，按视频文件名配对（可选）")
    ap.add_argument("--out", help="结果 JSON 输出路径；缺省打印到 stdout")
    ap.add_argument("--pretty", action="store_true", help="JSON 缩进输出")
    ap.add_argument("--strict", action="store_true",
                    help="关键元数据（duration/resolution/fps）缺失时退出码 2")
    args = ap.parse_args()

    if args.batch:
        paths = collect_inputs(args.batch)
        metas = []
        for i, p in enumerate(paths, 1):
            ext = None
            if args.external_dir:
                base = os.path.splitext(os.path.basename(p))[0]
                cand = os.path.join(args.external_dir, f"{base}.json")
                ext = cand if os.path.exists(cand) else None
            metas.append(probe_one(p, f"视频{i}", ext, args.strict))
    elif args.video:
        metas = [probe_one(args.video, args.id, args.external, args.strict)]
    else:
        ap.error("需提供单个视频路径或 --batch 批次目录")

    payload = {"videos": metas}
    text = json.dumps(payload, ensure_ascii=False,
                       indent=2 if args.pretty else None)
    if args.out:
        os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
        with open(args.out, "w", encoding="utf-8") as f:
            f.write(text + "\n")
        print(f"saved: {os.path.basename(args.out)} | 段 {len(metas)}")
    else:
        print(text)

    if args.strict and any(m["probe"].get("strict_block") for m in metas):
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
