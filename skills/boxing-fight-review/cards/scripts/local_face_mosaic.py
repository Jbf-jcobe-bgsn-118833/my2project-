#!/usr/bin/env python3
"""
local_face_mosaic.py — 上云前本地面部隐私打码（F13 可选工具，纯本地、不外发）。

定位（2026-12-23 v1.59 口径）：本脚本不是强制前置环节。仅对隐私清单决策为
`mosaic_then_send` 的帧做本地打码；决策为 `send`（低风险）或 `hold` / `blocked`（不送云）的帧不调用。

职责:
  - 输入原始帧 + L2 看图标注的成年人面部框（本期不做自动人脸检测，框由人工 / L2 给出）；
  - 对每个面部框做不可还原的方块马赛克，落盘到本地 staging；
  - 追加上云清单 jsonl，记录打码状态、源帧指纹、框与块大小；打码状态供
    cloud_erase.verify_blurred 在校验 `mosaic_then_send` 帧时核对。

边界（隐私与口径）:
  - 只在本机处理，不联网；不上传原始未打码帧；
  - 马赛克为方块降采样放大，块内像素取均值，不可还原原五官；
  - 脚本不识别身份、不判断主体 / 对手，面部框与擦除框均由 L2 标注；
  - 清单只存帧名、md5 指纹、几何框与决策，不存面部截图或可识别描述。
"""
import argparse
import hashlib
import io
import json
import os
import sys
from datetime import datetime

try:
    from PIL import Image
except ImportError:  # pragma: no cover
    Image = None

STAGE_DIR = "rework-stage"
MANIFEST_NAME = "cloud-manifest.jsonl"
DEFAULT_BLOCK = 12  # 方块马赛克块边长（px），不可还原


def _md5_file(path):
    h = hashlib.md5()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def mosaic_box(im, box, block=DEFAULT_BLOCK):
    """对框内区域做方块马赛克（原地副本）。box=[x1,y1,x2,y2]。"""
    if Image is None:
        raise RuntimeError("PIL 不可用，无法打码")
    x1, y1, x2, y2 = [int(round(v)) for v in box]
    W, H = im.size
    x1, y1 = max(0, x1), max(0, y1)
    x2, y2 = min(W, x2), min(H, y2)
    if x2 - x1 < 4 or y2 - y1 < 4:
        return im
    crop = im.crop((x1, y1, x2, y2))
    cw, ch = crop.size
    small = (max(1, cw // block), max(1, ch // block))
    # 降采样到小块网格再放大回原尺寸：块内统一色，不可还原原五官
    small_im = crop.resize(small, Image.BOX).resize((cw, ch), Image.NEAREST)
    im.paste(small_im, (x1, y1))
    return im


def blur_faces(src_path, face_boxes, out_path, block=DEFAULT_BLOCK):
    """读图、逐框打码、落盘。返回结构化结果 dict。"""
    if Image is None:
        return {"status": "failed", "message": "PIL 不可用"}
    if not os.path.isfile(src_path):
        return {"status": "failed", "message": f"源帧缺失: {os.path.basename(src_path)}"}
    try:
        im = Image.open(src_path)
        im.load()
        im = im.convert("RGB")
        for box in face_boxes:
            mosaic_box(im, box, block=block)
        os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
        im.save(out_path, format="PNG")
    except (OSError, ValueError) as e:
        return {"status": "failed", "message": f"打码 / 落盘失败: {type(e).__name__}"}
    return {"status": "blurred", "out_path": out_path}


def append_manifest(manifest_path, record):
    """追加一条上云清单记录（jsonl，UTF-8 不转义）。"""
    os.makedirs(os.path.dirname(os.path.abspath(manifest_path)), exist_ok=True)
    with open(manifest_path, "a", encoding="utf-8") as f:
        f.write(json.dumps(record, ensure_ascii=False) + "\n")


def _parse_boxes(items):
    boxes = []
    for it in items or []:
        parts = [p.strip() for p in it.split(",")]
        if len(parts) == 4:
            try:
                boxes.append([float(p) for p in parts])
            except ValueError:
                continue
    return boxes


def main():
    ap = argparse.ArgumentParser(description="上云前本地面部方块马赛克（隐私前置）")
    ap.add_argument("batch_dir", help="批次产物目录")
    ap.add_argument("src_frame", help="源帧文件名（位于 frames/detail/，或相对批次目录路径）")
    ap.add_argument("--face", action="append", default=[],
                    help="面部框 x1,y1,x2,y2，可重复传入；框由 L2 标注")
    ap.add_argument("--out", default="", help="输出相对路径，默认 rework-stage/<stem>/face-blurred.png")
    ap.add_argument("--block", type=int, default=DEFAULT_BLOCK, help="马赛克块边长 px")
    args = ap.parse_args()

    batch_dir = os.path.abspath(args.batch_dir)
    # 源帧优先 frames/detail/，其次批次目录直传相对路径
    cand = [os.path.join(batch_dir, "frames", "detail", args.src_frame),
            os.path.join(batch_dir, args.src_frame)]
    src_path = next((p for p in cand if os.path.isfile(p)), None)
    if not src_path:
        print(json.dumps({"status": "failed", "message": f"源帧未找到: {args.src_frame}"},
                         ensure_ascii=False))
        return 1

    face_boxes = _parse_boxes(args.face)
    stem = os.path.splitext(os.path.basename(src_path))[0]
    out_rel = args.out or f"{STAGE_DIR}/{stem}/face-blurred.png"
    out_path = os.path.join(batch_dir, out_rel)

    res = blur_faces(src_path, face_boxes, out_path, block=args.block)
    if res["status"] != "blurred":
        print(json.dumps(res, ensure_ascii=False))
        return 1

    manifest_path = os.path.join(batch_dir, STAGE_DIR, MANIFEST_NAME)
    record = {
        "exported_at": datetime.now().isoformat(timespec="seconds"),
        "src_rel": os.path.relpath(src_path, batch_dir),
        "src_md5": _md5_file(src_path),
        "blurred_rel": out_rel,
        "face_boxes": face_boxes,
        "block": args.block,
        "status": "blurred",
        "note": "本地方块马赛克；上云前隐私前置，未打码帧禁止进入云端目录",
    }
    append_manifest(manifest_path, record)
    res.update({"src_rel": record["src_rel"], "blurred_rel": out_rel,
                "face_boxes": face_boxes, "manifest": os.path.relpath(manifest_path, batch_dir)})
    print(json.dumps(res, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
