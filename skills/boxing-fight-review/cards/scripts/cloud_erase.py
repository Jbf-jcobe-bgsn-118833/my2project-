#!/usr/bin/env python3
"""
cloud_erase.py — 腾讯混元局部消除（ImageInpaintingRemoval）可插拔擦除适配器。

职责:
  - 读取本机凭证（环境变量优先，回退本机私有 env 文件），缺凭证不发请求、不伪造结果；
  - 按擦除矩形区域生成单通道灰度 mask（白=擦除，黑=保留）；
  - TC3-HMAC-SHA256 签名 v3 同步调用，base64 回包落盘到 rework-stage/<卡名>/cloud.png；
  - 失败 / 缺凭证 / 超时返回结构化结果，交本地兜底分支，不写伪图。

渠道锁定（2026-12-23 v1.59）:
  - 云端擦除只走腾讯混元 mask 型 ImageInpaintingRemoval；阿里 / 火山 / 平台指令型不接入。

边界（隐私与口径，F13 清单逐帧决策）:
  - Key 只在本机读取，不进对话、不进仓库、不写日志与异常文本；
  - 上云前逐帧做隐私决策（send / mosaic_then_send / hold / blocked）；只传必要裁剪帧，
    不传原片整段、不传标注成卡 / 带标签截图 / 成品底图；
    hold / blocked 帧不发请求，mosaic_then_send 帧须先经本地打码并在清单标记 blurred；
  - 默认 LogoAdd=0（不添加 AI 生成标识）；结果图须按 cleanup-guide.md 失真清单逐张人工复核，适配器不下视觉结论；
  - 对比择优：候选先过失真复核，再与本地底图并排对比、L3 拍板择优，不自动回灌；
    below_resolution（真机实测回包固定约 1024 长边、不可调高）候选默认仅进对比，择优受限采用须上采样并备注受限；
  - 条款口径：输入不留存、输出 7 天临时留存（协议口径，接口级以控制台 / 最新协议为准）；
    不开训练 opt-in；回包本地候选 / 中间图用完即删，台账不存面部截图。
  - 收费前置：每批送云前先向用户确认收费状态；优先免费；收费 / 额度耗尽 / 转后付费迹象停下问用户，不自动扣费。
  - 本轮为 CLI / 函数接口，工作台按钮链路后续接入；未接模型视觉判定。
"""
import argparse
import base64
import hashlib
import hmac
import io
import json
import os
import sys
import time
from datetime import datetime

import requests

try:
    from PIL import Image
except ImportError:  # pragma: no cover - 依赖由本机 python3.11 环境提供
    Image = None

# ---------- 腾讯混元局部消除接口常量 ----------
HOST = "aiart.tencentcloudapi.com"
ENDPOINT = "https://" + HOST
ACTION = "ImageInpaintingRemoval"
VERSION = "2022-12-29"
SERVICE = "aiart"
ALGORITHM = "TC3-HMAC-SHA256"

ENV_ID = "TENCENTCLOUD_SECRET_ID"
ENV_KEY = "TENCENTCLOUD_SECRET_KEY"
ENV_REGION = "TENCENTCLOUD_REGION"
# 本机私有 env：home 目录、不进 release 仓；值由用户自行填入，适配器只读取
ENV_FILE = os.path.expanduser("~/.boxing-skill.env")

STAGE_DIR = "rework-stage"
CARD_DIR = "标注截图"
MANIFEST_NAME = "cloud-manifest.jsonl"
COST_LOG_NAME = "cloud-cost.jsonl"
MAX_EDGE = 5000          # 单边分辨率上限（官方：<5000px）
MAX_B64_BYTES = 6 * 1024 * 1024  # base64 体积上限（官方：<6MB）
HTTP_TIMEOUT = 30
# 对齐闸门 check_gate.py 的 min_width_px；云端输出宽低于此值记 below_resolution。
# 候选进并排对比、L3 择优，不自动回灌；择优受限采用须上采样并备注"分辨率受限"。
MIN_OUT_WIDTH = 1600


# ---------- 凭证 ----------

def _parse_env_file(path):
    """解析本机私有 env 文件：支持 `export KEY=VALUE` 与 `KEY=VALUE`，去引号与注释。"""
    cred = {}
    if not os.path.isfile(path):
        return cred
    try:
        with open(path, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#"):
                    continue
                if line.startswith("export "):
                    line = line[len("export "):].strip()
                if "=" not in line:
                    continue
                k, v = line.split("=", 1)
                k, v = k.strip(), v.strip().strip('"').strip("'")
                if k:
                    cred[k] = v
    except OSError:
        return cred
    return cred


def load_credentials():
    """环境变量优先，回退本机私有 env 文件。返回 (cred, missing)；missing 为缺项名列表。"""
    file_cred = _parse_env_file(ENV_FILE)
    secret_id = os.environ.get(ENV_ID) or file_cred.get(ENV_ID, "")
    secret_key = os.environ.get(ENV_KEY) or file_cred.get(ENV_KEY, "")
    region = os.environ.get(ENV_REGION) or file_cred.get(ENV_REGION, "")
    cred = {"secret_id": secret_id, "secret_key": secret_key, "region": region}
    missing = [name for name, val in (
        (ENV_ID, secret_id), (ENV_KEY, secret_key), (ENV_REGION, region)) if not val]
    return cred, missing


# ---------- 上云前置隐私校验 ----------

def verify_blurred(batch_dir, image_path, manifest_name=MANIFEST_NAME):
    """前置校验（F13 可选）：决策为 mosaic_then_send 的帧须在打码清单内且 status=blurred。

    仅在调用方显式要求（`--require-blurred`）或该帧隐私决策为 mosaic_then_send 时调用；
    send（低风险）/ hold（不送云）帧不走此校验。返回 (ok, reason)。
    清单只存帧名 / md5 指纹 / 几何框 / 决策，不含面部截图。隐私口径见 cleanup-guide。
    """
    manifest = os.path.join(batch_dir, STAGE_DIR, manifest_name)
    if not os.path.isfile(manifest):
        return False, "上云清单缺失，拒绝发请求（未打码帧禁止上云）"
    target = os.path.basename(image_path)
    try:
        with open(manifest, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    rec = json.loads(line)
                except ValueError:
                    continue
                if os.path.basename(rec.get("blurred_rel", "")) == target \
                        and rec.get("status") == "blurred":
                    return True, "已本地打码，校验通过"
    except OSError:
        return False, "读取上云清单失败，拒绝发请求"
    return False, "帧未在打码清单内标记 blurred，拒绝发请求"


def append_cost_log(batch_dir, record):
    """追加一条云端调用台账（jsonl）。只存帧名 / 状态 / 尺寸 / request_id / 合规元数据，
    不存凭证、不存面部截图；接口未返回 Token / 金额时如实记"未返回"，不编造。"""
    path = os.path.join(batch_dir, STAGE_DIR, COST_LOG_NAME)
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(record, ensure_ascii=False) + "\n")


# ---------- mask ----------

def build_mask(size, regions):
    """生成单通道灰度 mask：黑底，擦除矩形区域涂白。size=(w, h)。"""
    if Image is None:
        raise RuntimeError("PIL 不可用，无法生成 mask")
    w, h = size
    mask = Image.new("L", (w, h), 0)
    px = mask.load()
    for reg in regions:
        x1, y1, x2, y2 = [int(round(v)) for v in reg]
        x1, x2 = max(0, min(x1, x2)), min(w, max(x1, x2))
        y1, y2 = max(0, min(y1, y2)), min(h, max(y1, y2))
        for y in range(y1, y2):
            for x in range(x1, x2):
                px[x, y] = 255
    return mask


def _image_to_b64(img):
    """图片转 base64；超限先等比缩小到单边上限。返回 (b64, 宽, 高)。

    送云前转 RGB 重存、不回写 EXIF / 附件元数据。
    """
    w, h = img.size
    if max(w, h) > MAX_EDGE:
        scale = MAX_EDGE / max(w, h)
        img = img.resize((int(w * scale), int(h * scale)))
        w, h = img.size
    import io
    buf = io.BytesIO()
    img.convert("RGB").save(buf, format="PNG")
    b64 = base64.b64encode(buf.getvalue()).decode("utf-8")
    # 体积超限再降一档（PNG → JPEG 质量 90），仍超限则交由调用方判失败
    if len(b64) > MAX_B64_BYTES:
        buf = io.BytesIO()
        img.convert("RGB").save(buf, format="JPEG", quality=90)
        b64 = base64.b64encode(buf.getvalue()).decode("utf-8")
    return b64, w, h


# ---------- TC3 签名 v3 ----------

def _sign(key, msg):
    return hmac.new(key, msg.encode("utf-8"), hashlib.sha256).digest()


def signed_headers(secret_id, secret_key, region, payload, timestamp):
    """按签名 v3 生成请求头（含 Authorization）。"""
    date = datetime.utcfromtimestamp(timestamp).strftime("%Y-%m-%d")
    ct = "application/json; charset=utf-8"
    canonical_headers = f"content-type:{ct}\nhost:{HOST}\nx-tc-action:{ACTION.lower()}\n"
    signed_headers = "content-type;host;x-tc-action"
    hashed_payload = hashlib.sha256(payload.encode("utf-8")).hexdigest()
    canonical_request = "\n".join([
        "POST", "/", "", canonical_headers, signed_headers, hashed_payload])
    credential_scope = f"{date}/{SERVICE}/tc3_request"
    hashed_canonical = hashlib.sha256(canonical_request.encode("utf-8")).hexdigest()
    string_to_sign = "\n".join([ALGORITHM, str(timestamp), credential_scope, hashed_canonical])

    secret_date = _sign(("TC3" + secret_key).encode("utf-8"), date)
    secret_service = _sign(secret_date, SERVICE)
    secret_signing = _sign(secret_service, "tc3_request")
    signature = hmac.new(secret_signing, string_to_sign.encode("utf-8"),
                         hashlib.sha256).hexdigest()
    authorization = (f"{ALGORITHM} Credential={secret_id}/{credential_scope}, "
                     f"SignedHeaders={signed_headers}, Signature={signature}")
    return {
        "Authorization": authorization,
        "Content-Type": ct,
        "Host": HOST,
        "X-TC-Action": ACTION,
        "X-TC-Timestamp": str(timestamp),
        "X-TC-Version": VERSION,
        "X-TC-Region": region,
    }


# ---------- 擦除主流程 ----------

def erase(image_path, regions, region, out_path, logo_add=0):
    """对单张成卡做局部消除。返回结构化结果 dict（不抛凭证到异常文本）。"""
    if Image is None:
        return {"status": "failed", "message": "PIL 不可用"}
    if not os.path.isfile(image_path):
        return {"status": "failed", "message": f"成卡文件缺失: {os.path.basename(image_path)}"}
    if not regions:
        return {"status": "failed", "message": "未提供擦除区域，拒绝全图重绘"}

    try:
        img = Image.open(image_path)
        img.load()
        src_b64, w, h = _image_to_b64(img)
        mask = build_mask((w, h), regions)
        mask_buf = __import__("io").BytesIO()
        mask.save(mask_buf, format="PNG")
        mask_b64 = base64.b64encode(mask_buf.getvalue()).decode("utf-8")
    except (OSError, ValueError) as e:
        return {"status": "failed", "message": f"读图 / 生成 mask 失败: {type(e).__name__}"}

    payload = {
        "InputImage": src_b64,
        "Mask": mask_b64,
        "RspImgType": "base64",
        "LogoAdd": int(logo_add),
    }
    payload_str = json.dumps(payload, ensure_ascii=False)
    timestamp = int(time.time())

    cred, missing = load_credentials()
    if missing:
        return {"status": "no_credential", "message": f"本机凭证缺失: {', '.join(missing)}",
                "out_path": ""}
    if len(src_b64) > MAX_B64_BYTES or len(mask_b64) > MAX_B64_BYTES:
        return {"status": "failed", "message": "图片 / mask 超 base64 体积上限，先换近帧或压缩"}

    try:
        headers = signed_headers(cred["secret_id"], cred["secret_key"], region,
                                payload_str, timestamp)
        resp = requests.post(ENDPOINT, headers=headers, data=payload_str,
                             timeout=HTTP_TIMEOUT)
        body = resp.json()
    except (requests.RequestException, ValueError) as e:
        return {"status": "failed", "message": f"请求异常: {type(e).__name__}"}

    response = body.get("Response", {}) if isinstance(body, dict) else {}
    err = response.get("Error") or {}
    if err:
        # 错误码 / 消息不携带凭证；业务报错如实透出
        return {"status": "failed",
                "message": f"云端错误 {err.get('Code', '')}: {err.get('Message', '')}"}

    result = response.get("ResultImage")
    if not result:
        return {"status": "failed", "message": "回包缺 ResultImage", "request_id": response.get("RequestId", "")}

    try:
        if result.startswith("http"):
            dl = requests.get(result, timeout=HTTP_TIMEOUT)
            dl.raise_for_status()
            data = dl.content
        else:
            data = base64.b64decode(result)
        os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
        out_im = Image.open(io.BytesIO(data))
        out_im.load()
        out_im = out_im.convert("RGB")
        out_w, out_h = out_im.size
        # 落盘剥离 EXIF / 附件元数据：按 RGB 重存，不显式回写 exif
        ext = os.path.splitext(out_path)[1].lower()
        save_format = "JPEG" if ext in (".jpg", ".jpeg") else "PNG"
        out_im.save(out_path, format=save_format)
    except (OSError, ValueError, requests.RequestException) as e:
        return {"status": "failed", "message": f"结果落盘失败: {type(e).__name__}"}

    request_id = response.get("RequestId", "")
    # 分辨率拦截：云端输出宽低于闸门阈值，仅留候选、不回灌成卡（方向 A）
    if out_w and out_w < MIN_OUT_WIDTH:
        return {"status": "below_resolution",
                "message": f"云端输出宽 {out_w}px 低于闸门 {MIN_OUT_WIDTH}px，进并排对比、L3 择优，不自动回灌",
                "out_path": out_path, "width": w, "height": h,
                "out_width": out_w, "out_height": out_h, "request_id": request_id}

    return {"status": "ok", "out_path": out_path, "width": w, "height": h,
            "out_width": out_w, "out_height": out_h, "request_id": request_id}


def _parse_regions(items):
    """解析 'x1,y1,x2,y2' 矩形列表，非法项丢弃。"""
    regions = []
    for it in items or []:
        parts = [p.strip() for p in it.split(",")]
        if len(parts) == 4:
            try:
                regions.append([float(p) for p in parts])
            except ValueError:
                continue
    return regions


def main():
    ap = argparse.ArgumentParser(description="腾讯混元局部消除适配器")
    ap.add_argument("batch_dir", help="批次产物目录")
    ap.add_argument("card_file", help="送云源文件名（必须是无标签裁剪帧 / 打码 staging；禁止标注成卡、带标签截图、成品底图）")
    ap.add_argument("--region", action="append", default=[],
                    help="擦除矩形 x1,y1,x2,y2，可重复传入")
    ap.add_argument("--out", default="", help="输出相对路径，默认 rework-stage/<卡名>/cloud.png")
    ap.add_argument("--region-code", default="", help="覆盖环境变量 Region")
    ap.add_argument("--logo-add", type=int, default=0,
                    help="LogoAdd 标识开关：0 不添加（默认），1 添加 AI 生成标识")
    ap.add_argument("--require-blurred", action="store_true",
                    help="上云前强制校验本地打码清单；未打码帧拒绝发请求")
    args = ap.parse_args()

    cred, missing = load_credentials()
    region = args.region_code or cred["region"]
    # 注意：CARD_DIR 为骨架默认目录；送云源必须是无标签底图。批次脚本通常直接调 erase()
    # 传入 clean1200 / clean_local 或打码 staging 路径，不要把标注成卡当送云源。
    image_path = os.path.join(args.batch_dir, CARD_DIR, args.card_file)
    stem = os.path.splitext(args.card_file)[0]
    out_rel = args.out or f"{STAGE_DIR}/{stem}/cloud.png"
    out_path = os.path.join(args.batch_dir, out_rel)

    if args.require_blurred:
        ok, reason = verify_blurred(args.batch_dir, image_path)
        if not ok:
            print(json.dumps({"status": "blocked_privacy", "message": reason,
                              "card_file": args.card_file}, ensure_ascii=False))
            return 3

    regions = _parse_regions(args.region)
    result = erase(image_path, regions, region, out_path, logo_add=args.logo_add)
    result["card_file"] = args.card_file
    result["out_rel"] = out_rel
    append_cost_log(args.batch_dir, {
        "timestamp": datetime.now().isoformat(timespec="seconds"),
        "card_file": args.card_file,
        "status": result.get("status"),
        "request_id": result.get("request_id", ""),
        "in_width": result.get("width"), "in_height": result.get("height"),
        "out_width": result.get("out_width"), "out_height": result.get("out_height"),
        "token": result.get("token") or "未返回",
        "cost": "未返回",
        # 合规元数据：授权 / 收费确认由批次台账与人工留痕，适配器不自动置 True、不编造收费状态
        "fee_status": "未确认（送云前须人工确认收费状态）",
        "consent_confirmed": False,
        "training_opt_in": False,
        "retention_note": "输入不留存；输出 7 天临时留存；回包本地用完即删（协议口径，以控制台最新协议为准）",
    })
    print(json.dumps(result, ensure_ascii=False))

    if result["status"] == "ok":
        return 0
    if result["status"] == "no_credential":
        return 2
    return 1


if __name__ == "__main__":
    sys.exit(main())
