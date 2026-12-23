#!/usr/bin/env python3
"""
workbench_server.py — 搏击复盘本地工作台（Flask，仅绑定 127.0.0.1）。

为 boxing-fight-review skill 服务的全流程编排工作台：
  - 读取批次目录已有产物（issue-batch / gate-report / trace-report / 成卡 / 帧 / 报告）聚合渲染；
  - 节点三成卡逐张三态判定（合格 / 不合格 / 待确认），写回批次目录 card-review.json；
  - 上传图片 / 视频落盘到批次目录；节点四报告脚本可由页面触发；
  - 节点二 / 节点三脚本链路在档二接通，MVP 阶段按钮占位。

边界：
  - 只监听本机回环，不对外网；只读写指定批次目录，路径穿越一律拒绝；
  - 不替代 L2 规则复核与 L3 人工拍板；视觉结论以人工复核为准；
  - 云端生成式清理位置预留接口，待可用模型实测后接入（见 backlog）。

启动：
  python3 workbench_server.py [--port 8765] [--host 127.0.0.1]
"""
import argparse
import functools
import glob
import json
import mimetypes
import os
import re
import shutil
import subprocess
import sys
import threading
import traceback
from datetime import datetime

from flask import Flask, abort, jsonify, request, send_from_directory
from werkzeug.exceptions import HTTPException

SERVER_DIR = os.path.dirname(os.path.abspath(__file__))
WEB_DIR = os.path.join(SERVER_DIR, "workbench")
STATE_NAME = "card-review.json"
ISSUE_BATCH_NAME = "issue-batch.json"
# 核查表在线写回前的备份目录前缀：人工改清单前先复制原 issue-batch.json；历史备份不被二次清空
ANALYZE_BACKUP_PREFIX = "analyze-backup-"
# 工作台侧闸门累积缓存：闸门脚本命令行/人工调用仍是覆盖写 gate-report.json；
# 后端按阶段整桶合并到本文件，避免后跑阶段把历史阶段判定从页面清掉
GATE_AGGREGATE_NAME = "gate-aggregate.json"
# 各子模块脚本相对主调度目录的位置（单体内部结构，不写死本机绝对路径）
MODULE_SCRIPTS = {
    "input": "../../input/scripts",
    "common": "../../common/scripts",
    "cards": "../../cards/scripts",
    "report": "../../report/scripts",
}
# 白名单脚本 → 所属模块（文件名唯一，跨模块不重名）
SCRIPT_MODULE = {
    "frame_index.py": "input",
    "detect_subjects.py": "common",
    "check_gate.py": "common",
    "rework_rounds.py": "common",
    "rework_cards.py": "cards",
    "rework_draft.py": "cards",
    "build_report.py": "report",
}
CARD_DIR = "标注截图"
STAGE_DIR = "rework-stage"
# 六点验收台账与多轮返工台账（P0 脚本产出，工作台只读回显，不写回）
ACCEPTANCE_FILE = "card-acceptance.json"
ROUNDS_FILE = "rework-rounds.json"
# 六点项 → 不合格原因分组标签（多标签，一张卡可命中多类，跨组重复出现）
# 项1 取景/占比、项2 双方完整、项3 正面遮挡、项4 文字避让、项5 人员杂物残留
POINT_TAG = {"1": "占比", "2": "不完整", "3": "遮挡", "4": "避让", "5": "残留"}
# 严格项（2/3/5）：WARN 不纳入分组，仅 FAIL/未核验纳入；占比/避让(1/4) 的 WARN 也纳入
STRICT_TAG_POINTS = {"2", "3", "5"}
# 本地上限台账状态：连续两轮停滞 / 达轮次上限仍未采纳 → 本地再循环已无法改进，建议人工送云
LOCAL_LIMIT_STATUS = {"stagnant", "exhausted"}
# 自动多轮循环判据（与 rework_rounds.py 默认一致）：单卡最多轮次、连续无进展停滞阈值
REWORK_ROUND_LIMIT = 5
REWORK_MAX_STAGNANT = 2
# 循环停止即转人工 / 离线处置的台账态：停滞、超限、受阻；其余 open 可继续下一轮
REWORK_STOP_STATUS = {"stagnant", "exhausted", "blocked"}
# 重置备份目录前缀：整批清空前先复制进该目录；历史重置备份不被反复打包、也不被二次清空
RESET_BACKUP_PREFIX = "reset-backup-"
VIDEO_EXTS = (".mp4", ".mov", ".m4v", ".webm")
IMAGE_EXTS = (".jpg", ".jpeg", ".png", ".webp")

app = Flask(__name__, static_folder=WEB_DIR, static_url_path="/web")

# 状态文件合并写串行化：避免并发 POST 交错截断 / 写坏 JSON
state_lock = threading.Lock()


def json_errors(fn):
    """把未捕获异常转成 JSON 500，避免 Flask 默认 HTML 错误页让前端 r.json() 解析崩溃。

    HTTPException（403/404 等）原样抛出，交给 Flask 处理。
    """
    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except HTTPException:
            raise
        except Exception as e:  # noqa: BLE001
            return jsonify({"ok": False, "error": str(e),
                            "trace": traceback.format_exc()[-1000:]}), 500
    return wrapper


# ---------- 基础工具 ----------

def read_json(path, default):
    if not os.path.exists(path):
        return default
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return json.load(f)
    except (json.JSONDecodeError, OSError, UnicodeDecodeError, ValueError):
        return default


def safe_join(base, rel):
    """把相对路径拼到批次目录内，穿越则 403。返回绝对路径。"""
    base = os.path.abspath(base)
    p = os.path.abspath(os.path.join(base, rel or ""))
    if p != base and not p.startswith(base + os.sep):
        abort(403, description="路径越界")
    return p


# ---------- 返工换帧联动回写（阶段 C） ----------

_FRAME_RE = re.compile(r"[Vv](\d+)_(\d+(?:\.\d+)?)s")


def _common_scripts_dir():
    return os.path.join(SERVER_DIR, MODULE_SCRIPTS["common"])


def _import_detector():
    """惰性导入 ort 检测器；返回 (detector, reason)，不可用时 detector=None。"""
    common_dir = _common_scripts_dir()
    if common_dir not in sys.path:
        sys.path.insert(0, common_dir)
    try:
        import detect_subjects  # noqa: E402
        return detect_subjects.OrtDetector(), ""
    except Exception as e:  # noqa: BLE001
        return None, f"detect 导入失败: {e}"


def relocate_subject_boxes(image_path):
    """在采纳图上 ort 重落双方主体框（height_ratio 前 2）。

    ort 只出 person 全身框、不分敌我；归属 / 完整度仍由 L2 复核。
    返回 {"boxes": [[x1,y1,x2,y2],...], "engine", "note"}；不可用 / 无检出 boxes 为空。
    """
    if not image_path or not os.path.isfile(image_path):
        return {"boxes": [], "engine": "unavailable", "note": "采纳图不存在，主体框转 L2 人工落框"}
    det, reason = _import_detector()
    if det is None:
        return {"boxes": [], "engine": "unavailable", "note": reason}
    try:
        import cv2  # noqa: E402
        bgr = cv2.imread(image_path)
        if bgr is None:
            return {"boxes": [], "engine": getattr(det, "engine", "unavailable"), "note": "读图失败"}
        dets = det.detect(bgr)
        ordered = sorted(dets, key=lambda d: d.get("height_ratio", 0), reverse=True)
        hero = [d["box"] for d in ordered[:2]]
        if not hero:
            return {"boxes": [], "engine": det.engine, "note": "ort 无检出，主体框转 L2 人工落框"}
        return {"boxes": hero, "engine": det.engine,
                "note": "ort 主体框重落（不分敌我，归属 / 完整度 L2 复核）"}
    except Exception as e:  # noqa: BLE001
        return {"boxes": [], "engine": "unavailable", "note": f"主体框重落异常: {e}"}


def _frame_video_sec(frame):
    """帧名 V{N}_<秒>s → (视频号, 秒数)；解析不出返回 (None, None)。"""
    m = _FRAME_RE.search(os.path.basename(str(frame or "")))
    if not m:
        return None, None
    return m.group(1), round(float(m.group(2)))


def _backup_issue_batch(batch_dir):
    """改前备份 issue-batch.json 到 analyze-backup-<时间戳>/，返回备份目录名。"""
    ts = datetime.now().strftime("%Y%m%d-%H%M%S")
    backup_dir = os.path.join(batch_dir, f"{ANALYZE_BACKUP_PREFIX}{ts}")
    os.makedirs(backup_dir, exist_ok=True)
    src = os.path.join(batch_dir, ISSUE_BATCH_NAME)
    if os.path.isfile(src):
        shutil.copy2(src, os.path.join(backup_dir, ISSUE_BATCH_NAME))
    return os.path.basename(backup_dir)


def apply_rework_linkback(batch_dir, card_file, rw, kind, image_path):
    """采纳换帧后回写 issue-batch：证据帧 / 帧引用 / 主体框 / 返工元信息。

    - 换帧（recommended_frame ≠ current_frame）：回写 evidence_frames、card.frame、interval（单点）、
      ort 主体框重落；红圈 / 箭头部位标注不自动落，标 parts_pending_manual 转 L2 人工。
    - 同底图草稿（未换帧）：不改证据帧 / 时间码 / 主体框，仅记返工元信息。
    定位不到条目 / 字段缺失不崩，记 WARN 留痕。
    """
    batch_json = os.path.join(batch_dir, ISSUE_BATCH_NAME)
    data = read_json(batch_json, None)
    if not isinstance(data, dict):
        return {"ok": False, "reason": "issue-batch 不可读，未回写"}

    prev_frame = rw.get("current_frame", "") or ""
    new_frame = rw.get("recommended_frame") or rw.get("draft", "") or ""
    resampled = bool(new_frame) and \
        os.path.basename(str(new_frame)) != os.path.basename(str(prev_frame))
    relocated = relocate_subject_boxes(image_path) if resampled else None

    stamped = datetime.now().isoformat(timespec="seconds")
    rework_meta = {
        "prev_frame": prev_frame,
        "new_frame": new_frame,
        "action": rw.get("action", ""),
        "adopted_kind": kind,
        "relocated_at": stamped,
        "parts_status": "parts_pending_manual",
        "note": "红圈 / 箭头部位标注待新帧人工重定位；主体框 ort 重落，归属 L2 复核",
    }

    matched = []

    def _sync_card(card, frame):
        card["frame"] = frame
        card["evidence"] = frame
        if relocated is not None:
            boxes = relocated["boxes"]
            if boxes:
                card["subject_box"] = boxes[0]
                if len(boxes) > 1:
                    card["opponent_box"] = boxes[1]
            card["subject_box_engine"] = relocated.get("engine", "")
            card["subject_box_note"] = relocated.get("note", "")
        card["annot_status"] = "parts_pending_manual"
        card["rework"] = dict(rework_meta)

    for it in data.get("issues", []):
        card = it.get("card") or {}
        if card.get("file") != card_file:
            continue
        matched.append(f"issue {it.get('id', '?')}")
        if resampled:
            it["evidence_frames"] = [new_frame]
            v, sec = _frame_video_sec(new_frame)
            if v and sec is not None:
                it["interval"] = f"视频{v} {sec // 60:02d}:{sec % 60:02d}"
            _sync_card(card, new_frame)
        else:
            card.setdefault("rework", dict(rework_meta))
        it["card"] = card

    for ph in data.get("placeholders", []):
        if ph.get("file") != card_file:
            continue
        matched.append(f"placeholder {ph.get('video', '?')}")
        if resampled:
            ph["frame"] = new_frame
            if isinstance(ph.get("evidence_frames"), list):
                ph["evidence_frames"] = [new_frame]
            boxes = (relocated or {}).get("boxes", [])
            if boxes:
                ph["subject_box"] = boxes[0]
                if len(boxes) > 1:
                    ph["opponent_box"] = boxes[1]
            ph["subject_box_engine"] = (relocated or {}).get("engine", "")
            ph["annot_status"] = "parts_pending_manual"
            ph["rework"] = dict(rework_meta)
        else:
            ph.setdefault("rework", dict(rework_meta))

    if not matched:
        return {"ok": False, "reason": "issue-batch 未定位到该卡，未回写", "matched": []}

    backup_name = _backup_issue_batch(batch_dir)
    tmp = batch_json + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.replace(tmp, batch_json)

    return {"ok": True, "matched": matched, "resampled": resampled,
            "backup": backup_name,
            "subject_boxes": (relocated or {}).get("boxes", []),
            "subject_note": (relocated or {}).get("note", "未换帧，主体框未重落")}


def run_script(script, batch_dir, extra_args=None, timeout=300):
    """以批次目录为 cwd 调用白名单脚本；list 传参不拼 shell，返回结构化结果。"""
    module = SCRIPT_MODULE.get(script)
    if not module:
        return {"ok": False, "error": "脚本不在白名单: " + script}
    script_path = os.path.normpath(os.path.join(SERVER_DIR, MODULE_SCRIPTS[module], script))
    if not os.path.isfile(script_path):
        return {"ok": False, "error": "脚本不存在: " + script}
    cmd = [sys.executable, script_path] + (extra_args or [])
    try:
        proc = subprocess.run(cmd, cwd=batch_dir, capture_output=True, text=True,
                              timeout=timeout)
        return {"ok": proc.returncode == 0, "returncode": proc.returncode,
                "stdout": proc.stdout[-2000:], "stderr": proc.stderr[-2000:]}
    except subprocess.TimeoutExpired:
        return {"ok": False, "error": "脚本执行超时（%ds）" % timeout}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "error": str(e), "trace": traceback.format_exc()[-1000:]}


def run_gate(batch_dir, stage):
    """跑指定阶段闸门并回读汇总判定计数；同时合并到工作台累积缓存 gate-aggregate.json。

    口径：闸门退出码 1 = 存在 FAIL（正常判定结果），不计为脚本错误；仅脚本异常 / 超时 /
    缺文件才记 gate.script_error。闸门结果不拖累业务节点本身的 ok，由调用方单独挂 gate 字段。
    累积缓存：闸门脚本覆盖写 gate-report.json，这里按检查项 id 去重并入 aggregate——
    本次结果同 id 覆盖旧项，未出现的检查项保留；aggregate 仅供工作台渲染，命令行重跑不回写。
    """
    stage = str(stage)
    run = run_script("check_gate.py", batch_dir, [batch_dir, "--stage", stage])
    gate = read_json(os.path.join(batch_dir, "gate-report.json"), {})
    checks = gate.get("checks", []) if gate else []
    counts = {"PASS": 0, "WARN": 0, "SKIP": 0, "FAIL": 0}
    items = []
    for c in checks:
        st = c.get("status", "")
        if st in counts:
            counts[st] += 1
        if str(c.get("stage", "")) == stage:
            items.append({"id": c.get("id", ""), "status": st,
                          "text": c.get("detail") or "",
                          "files": c.get("files", []) or []})
    # 按检查项 id 合并到累积缓存（本次优先，未出现项保留）；原子替换避免写坏 JSON。
    # 注意：同一 id 可能有多条（如 3-4 宽度 / JPG），按 id+明细+状态组合键保留，避免空 files 项覆盖。
    with state_lock:
        agg = read_json(os.path.join(batch_dir, GATE_AGGREGATE_NAME), {})
        agg_map = {(c.get("id"), c.get("detail"), c.get("status")): c
                   for c in agg.get("checks", [])}
        for c in checks:
            agg_map[(c.get("id"), c.get("detail"), c.get("status"))] = c
        merged = list(agg_map.values())
        tmp = os.path.join(batch_dir, GATE_AGGREGATE_NAME + ".tmp")
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"batch": os.path.basename(batch_dir), "checks": merged,
                       "updated_at": datetime.now().isoformat(timespec="seconds")},
                      f, ensure_ascii=False, indent=1)
        os.replace(tmp, os.path.join(batch_dir, GATE_AGGREGATE_NAME))
    return {
        "stage": stage,
        "ran": bool(checks),
        "script_error": run.get("error"),
        "returncode": run.get("returncode"),
        "counts": counts,
        "items": items,
    }


def _duration_ffmpeg(src):
    """ffprobe 缺失时的回退：解析 `ffmpeg -i` stderr 中的 Duration（秒）；失败返回 None。"""
    try:
        proc = subprocess.run(["ffmpeg", "-i", src], capture_output=True,
                              text=True, timeout=15)
        m = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", proc.stderr or "")
        if m:
            h, mnt, s = m.groups()
            return int(h) * 3600 + int(mnt) * 60 + float(s)
    except (subprocess.TimeoutExpired, OSError, ValueError):
        return None
    return None


def _duration_pyav(src):
    """再回退：用既有 PyAV 读视频时长（秒）；解释器未装 av / 失败返回 None。"""
    try:
        import av
        with av.open(src) as container:
            vs = container.streams.video[0]
            if vs.duration is not None and vs.time_base is not None:
                return float(vs.duration * vs.time_base)
            if container.duration is not None:
                return float(container.duration / 1_000_000)
    except Exception:  # noqa: BLE001
        return None
    return None


def probe_duration(src):
    """读视频时长（秒）：ffprobe 优先 → ffmpeg -i 解析 → PyAV；都不可用返回 None，调用方兜底 1fps。"""
    try:
        proc = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration",
             "-of", "default=noprint_wrappers=1:nokey=1", src],
            capture_output=True, text=True, timeout=15)
        if proc.returncode == 0:
            return float(proc.stdout.strip())
    except (FileNotFoundError, ValueError, subprocess.TimeoutExpired, OSError):
        pass
    return _duration_ffmpeg(src) or _duration_pyav(src)


def overview_fps(duration):
    """按时长分级选概览帧率（口径同 extract_frames.sh）；时长未知兜底 1fps。"""
    if duration is None:
        return 1
    if duration <= 30:
        return 2
    if duration <= 180:
        return 1
    return 0.5


def extract_overview(batch_dir, video_rel, slot, timeout=300):
    """节点一：对单段视频抽一级概览帧（不裁，整帧缩小到 880 宽，按时长分级）。

    直接调 ffmpeg，不经 shell 脚本白名单；帧命名 f_%03d.jpg，落到 frames/overview/<slot>/。
    抽帧前清空目标槽位旧帧，避免旧帧数多于新帧时残留尾帧；概览帧只用于定位，
    不在概览帧上下结论；二级精读帧不在本链路。
    """
    src = os.path.join(batch_dir, video_rel)
    out_dir = os.path.join(batch_dir, "frames", "overview", slot)
    os.makedirs(out_dir, exist_ok=True)
    for old in glob.glob(os.path.join(out_dir, "f_*.jpg")):
        os.remove(old)
    duration = probe_duration(src)
    fps = overview_fps(duration)
    pattern = os.path.join(out_dir, "f_%03d.jpg")
    cmd = ["ffmpeg", "-v", "error", "-i", src,
           "-vf", f"fps={fps},scale=880:-1", "-q:v", "2", pattern]
    try:
        proc = subprocess.run(cmd, cwd=batch_dir, capture_output=True, text=True,
                              timeout=timeout)
        frames = len(glob.glob(os.path.join(out_dir, "f_*.jpg")))
        return {"ok": proc.returncode == 0, "slot": slot,
                "video": os.path.basename(video_rel),
                "out_dir": os.path.relpath(out_dir, batch_dir), "frames": frames,
                "duration": round(duration, 2) if duration is not None else None,
                "fps": fps, "stderr": proc.stderr[-1000:]}
    except subprocess.TimeoutExpired:
        return {"ok": False, "slot": slot, "video": os.path.basename(video_rel),
                "error": "抽帧超时（%ds）" % timeout}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "slot": slot, "video": os.path.basename(video_rel),
                "error": str(e)}


def has_images(dir_path):
    """目录内是否存在图片帧（用于节点二空目录容错，不硬跑脚本）。"""
    if not os.path.isdir(dir_path):
        return False
    return any(glob.glob(os.path.join(dir_path, "**", "*.jpg"), recursive=True) +
               glob.glob(os.path.join(dir_path, "*.png")))


# 每段精读候选默认预算（可在调用处调整；概览帧不足则全取）；区间 12~15 取上限 15
DETAIL_BUDGET = 15


def _uniform_pick(cand, budget):
    """场景转折帧优先，其余按时间码等距补齐到 budget；候选不足全取。"""
    if len(cand) <= budget:
        return list(cand)
    cuts = [f for f in cand if f.get("scene_cut")]
    others = sorted((f for f in cand if not f.get("scene_cut")),
                    key=lambda f: f.get("timestamp") or 0)
    picked = cuts[:budget]
    remain = budget - len(picked)
    if remain > 0 and others:
        step = max(1, len(others) // remain)
        picked += others[::step][:remain]
    return picked


def recommend_detail_frames(batch_dir, budget=DETAIL_BUDGET, timeout=300):
    """节点二：从概览帧索引结果推荐精读候选，回原片抽原分辨率帧到 frames/detail。

    纯规则推荐：排除近重复 / 失败帧，场景转折优先、清晰度降序，时间轴均匀分布；
    只产出候选，不自动下结论、不成卡；已有 detail 帧不覆盖、不删除。
    """
    overview_root = os.path.join(batch_dir, "frames", "overview")
    detail_dir = os.path.join(batch_dir, "frames", "detail")
    os.makedirs(detail_dir, exist_ok=True)
    frames_doc = read_json(os.path.join(overview_root, "frames.json"), {})
    frames = frames_doc.get("frames", []) if frames_doc else []
    if not frames:
        return {"ok": True, "skipped": "概览帧索引为空，未推荐精读候选", "results": []}

    # 槽位 → inputs 原片（与节点一编号一致：按文件名排序 V1…）
    inputs_dir = os.path.join(batch_dir, "inputs")
    videos = sorted(
        fn for fn in os.listdir(inputs_dir)
        if os.path.splitext(fn)[1].lower() in VIDEO_EXTS
    ) if os.path.isdir(inputs_dir) else []

    # 按帧路径归属槽位（path 形如 frames/overview/V1/f_001.jpg）
    by_slot = {}
    for f in frames:
        m = re.search(r"V\d+", f.get("path") or "")
        slot = m.group(0) if m else "V1"
        by_slot.setdefault(slot, []).append(f)
    # timestamp 缺失（索引未传 fps）时，按帧序号 / 概览帧率兜底估算秒数；帧率未知兜底 1
    overview_fps = (frames_doc.get("meta") or {}).get("fps") or 1

    results = []
    total_new = total_skip = 0
    for slot in sorted(by_slot):
        idx = int(slot[1:]) - 1
        src_rel = os.path.join("inputs", videos[idx]) if 0 <= idx < len(videos) else ""
        src = os.path.join(batch_dir, src_rel)
        cand = [f for f in by_slot[slot] if not f.get("near_dup") and "error" not in f]
        cand.sort(key=lambda f: (not f.get("scene_cut", False), -(f.get("sharpness") or 0)))
        chosen = _uniform_pick(cand, budget)

        slot_new = slot_skip = 0
        picked_secs = []
        for f in chosen:
            ts = f.get("timestamp")
            if ts is None:
                idx_no = f.get("index") or 1
                ts = (idx_no - 1) / overview_fps
            if ts is None:
                continue
            sec = int(round(float(ts)))
            if sec in picked_secs:
                continue
            picked_secs.append(sec)
            out_name = f"{slot}_{sec}s.jpg"
            out_path = os.path.join(detail_dir, out_name)
            if os.path.isfile(out_path) or not src_rel or not os.path.isfile(src):
                slot_skip += 1
                continue
            cmd = ["ffmpeg", "-v", "error", "-ss", str(sec), "-i", src,
                   "-frames:v", "1", "-q:v", "2", out_path]
            try:
                proc = subprocess.run(cmd, cwd=batch_dir, capture_output=True,
                                     text=True, timeout=timeout)
                if proc.returncode == 0 and os.path.isfile(out_path):
                    slot_new += 1
                else:
                    slot_skip += 1
            except (subprocess.TimeoutExpired, OSError):
                slot_skip += 1
        total_new += slot_new
        total_skip += slot_skip
        picked_secs.sort()
        results.append({"slot": slot, "candidates": len(chosen),
                        "new": slot_new, "skipped": slot_skip, "seconds": picked_secs})

    return {"ok": True, "summary": {"new": total_new, "skipped": total_skip,
            "slots": len(results)}, "results": results}


def resolve_video_rel(batch_dir, file):
    """在批次目录内定位原片，返回相对路径；原片已归档则返回空串。"""
    if not file:
        return ""
    for rel in (file, f"inputs/{file}"):
        if os.path.isfile(os.path.join(batch_dir, rel)):
            return rel
    return ""


def list_files(batch_dir, subdir, exts):
    d = os.path.join(batch_dir, subdir)
    if not os.path.isdir(d):
        return []
    out = []
    for fn in sorted(os.listdir(d)):
        if os.path.splitext(fn)[1].lower() in exts:
            out.append({"name": fn, "rel": f"{subdir}/{fn}"})
    return out


def list_files_recursive(batch_dir, subdir, exts):
    """递归列子目录素材（如 frames/overview/V1/*.jpg）；rel 保留相对路径。"""
    base = os.path.join(batch_dir, subdir)
    if not os.path.isdir(base):
        return []
    out = []
    for root, _, files in os.walk(base):
        for fn in sorted(files):
            if os.path.splitext(fn)[1].lower() in exts:
                abs_path = os.path.join(root, fn)
                rel = os.path.relpath(abs_path, batch_dir)
                out.append({"name": fn, "rel": rel})
    return out


def sanitize_name(name):
    """上传文件名安全化：去掉路径分量与危险字符。"""
    name = os.path.basename(name or "file")
    name = re.sub(r"[^A-Za-z0-9._\-\u4e00-\u9fa5]", "_", name)
    return name or "file"


# ---------- 状态读写（兼容现有报告回流口径） ----------

def load_state(batch_dir):
    state = read_json(os.path.join(batch_dir, STATE_NAME), {})
    state.setdefault("approved", [])
    state.setdefault("cards", {})
    state.setdefault("preassessment", {})
    return state


def save_state(batch_dir, state):
    # 由三态判定同步派生 approved 列表，兼容 build_report.py 的合格清单回流
    approved = [f for f, c in state.get("cards", {}).items()
                if isinstance(c, dict) and c.get("verdict") == "approved"]
    state["approved"] = approved
    # 先写临时文件再原子替换，避免并发 / 截断交错把 JSON 写坏
    tmp = os.path.join(batch_dir, STATE_NAME + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=1)
    os.replace(tmp, os.path.join(batch_dir, STATE_NAME))


# ---------- 批次产物聚合 ----------

def collect_cards(batch_dir, data):
    """归集结论卡（issues.card）与占位卡（placeholders）；占位卡 role=placeholder 不计合格。"""
    cards = []
    existing = set()
    card_dir = os.path.join(batch_dir, CARD_DIR)
    if os.path.isdir(card_dir):
        existing = set(os.listdir(card_dir))

    for it in (data or {}).get("issues", []):
        card = it.get("card") or {}
        cf = card.get("file")
        if not cf or cf not in existing:
            continue
        cards.append({
            "file": cf,
            "src": f"{CARD_DIR}/{cf}",
            "role": card.get("role", "conclusion"),
            "kind": card.get("kind") or ("亮点卡" if str(it.get("id", "")).startswith("L") else "问题卡"),
            "video": re.search(r"视频(\d+)", str(cf)).group(0) if re.search(r"视频(\d+)", str(cf)) else "",
            "dimension": it.get("dimension", ""),
            "frame": card.get("frame") or card.get("evidence")
                     or (it.get("evidence_frames") or [""])[0] or "",
            "standard_action": it.get("standard_action", ""),
            "visible_detail": "",
            "note": "",
        })
    for ph in (data or {}).get("placeholders", []):
        cf = ph.get("file")
        if not cf or cf not in existing:
            continue
        cards.append({
            "file": cf,
            "src": f"{CARD_DIR}/{cf}",
            "role": "placeholder",
            "kind": "占位卡",
            "video": ph.get("video", ""),
            "dimension": ph.get("dimension", ""),
            "frame": ph.get("frame", ""),
            "standard_action": ph.get("standard", ""),
            "visible_detail": ph.get("visible_detail", ""),
            "note": ph.get("note", ""),
        })
    return cards


def merge_rework_results(cards_doc, draft_doc, batch_name):
    """合并帧池重选（rework_cards）与本地草稿（rework_draft）两路返工结果，按成卡文件归并。

    草稿就绪（有 draft）优先标 resampled 待人工确认；其余沿用帧池重选动作。
    """
    cards_by = {r.get("file"): r for r in (cards_doc or {}).get("results", []) if r.get("file")}
    draft_by = {r.get("file"): r for r in (draft_doc or {}).get("results", []) if r.get("file")}
    files = list(dict.fromkeys(list(cards_by.keys()) + list(draft_by.keys())))
    merged = []
    for f in files:
        c = cards_by.get(f, {})
        d = draft_by.get(f, {})
        entry = dict(c)
        for k, v in d.items():
            if v not in (None, ""):
                entry[k] = v
        if d.get("draft"):
            entry["action"] = "resampled"
            entry["draft"] = d["draft"]
            entry["reason"] = d.get("reason") or c.get("reason", "")
        # 分流：受阻卡中需近景帧 / 云端清理的标 cloud_needed；配置缺失 / 本地异常归 local_issue
        if entry.get("action") == "blocked":
            txt = str(entry.get("reason", ""))
            entry["cloud_needed"] = ("云端" in txt or "近景" in txt)
        else:
            entry["cloud_needed"] = False
        merged.append(entry)
    summary = {
        "resampled": sum(r.get("action") == "resampled" for r in merged),
        "kept": sum(r.get("action") == "kept" for r in merged),
        "blocked": sum(r.get("action") == "blocked" for r in merged),
    }
    return {"schema_version": "1.0", "batch": batch_name, "count": len(merged),
            "summary": summary, "results": merged}


def write_rework_list(batch_dir, pending):
    """把待返工卡写定向清单 rework-list.json，供返工脚本按清单过滤。"""
    rework_list = {"rework": [{
        "file": c.get("file", ""), "video": c.get("video", ""),
        "frame": c.get("frame", ""), "dimension": c.get("dimension", ""),
        "reason": c.get("reason", ""), "note": c.get("note", ""),
    } for c in pending]}
    with open(os.path.join(batch_dir, "rework-list.json"), "w", encoding="utf-8") as f:
        json.dump(rework_list, f, ensure_ascii=False, indent=1)


def run_one_rework_round(batch_dir, pending):
    """跑一轮本地返工：帧池重选 → 本地草稿 → 两路合并 → 云端受阻分流。
    不覆盖成卡；草稿落 rework-stage，待人工采纳。返回本轮合并结果与两路脚本运行状态。
    """
    write_rework_list(batch_dir, pending)
    run_cards = run_script("rework_cards.py", batch_dir, [batch_dir])
    cards_doc = read_json(os.path.join(batch_dir, "rework-result.json"), {})
    run_draft = run_script("rework_draft.py", batch_dir, [batch_dir])
    draft_doc = read_json(os.path.join(batch_dir, "rework-result.json"), {})
    merged = merge_rework_results(cards_doc, draft_doc, os.path.basename(batch_dir))
    with open(os.path.join(batch_dir, "rework-result.json"), "w", encoding="utf-8") as f:
        json.dump(merged, f, ensure_ascii=False, indent=1)
    cloud = [r for r in merged.get("results", []) if r.get("cloud_needed")]
    cloud_doc = {"schema_version": "1.0", "batch": os.path.basename(batch_dir),
                 "count": len(cloud), "results": cloud}
    with open(os.path.join(batch_dir, "rework-cloud-list.json"), "w", encoding="utf-8") as f:
        json.dump(cloud_doc, f, ensure_ascii=False, indent=1)
    return {"ok": run_cards["ok"] and run_draft["ok"],
            "summary": merged.get("summary"), "results": merged.get("results", []),
            "cloud": len(cloud), "run": {"cards": run_cards, "draft": run_draft}}


def refresh_rework_ledger(batch_dir):
    """调台账脚本聚合五态 / 停滞 / 超限判定（只读判定，不改成卡）。
    退出码 1/2 是判定结果（超限 / 未收敛），不计为脚本错误；返回台账摘要。
    """
    run = run_script("rework_rounds.py", batch_dir, [batch_dir,
                     "--round-limit", str(REWORK_ROUND_LIMIT),
                     "--max-stagnant", str(REWORK_MAX_STAGNANT)])
    doc = read_json(os.path.join(batch_dir, ROUNDS_FILE), {})
    summary = doc.get("summary", {}) or {}
    return {"run": run, "summary": summary, "cards": doc.get("cards", {}) or {},
            "converged": bool(doc.get("converged", False))}


def assemble_pending(state, batch_meta, files):
    """按台账未收敛卡文件名，从人工判定态与批次元数据组装返工清单。"""
    out = []
    state_cards = state.get("cards", {}) if isinstance(state, dict) else {}
    for f in files:
        st = state_cards.get(f, {}) if isinstance(state_cards.get(f), dict) else {}
        meta = batch_meta.get(f, {})
        out.append({"file": f, "video": meta.get("video", ""), "frame": meta.get("frame", ""),
                    "dimension": meta.get("dimension", ""), "reason": st.get("reason", ""),
                    "note": st.get("review_note", st.get("note", ""))})
    return out


def group_checks(gate):
    by_stage = {str(k): [] for k in ("1", "2", "3", "4")}
    for c in (gate or {}).get("checks", []):
        by_stage.setdefault(str(c.get("stage", "?")), []).append({
            "id": c.get("id", ""),
            "status": c.get("status", ""),
            "text": c.get("text") or c.get("detail") or "",
        })
    return by_stage


def max_backup_round(batch_dir):
    """只读派生返工/备份累计轮次：rework-backup/round-N 最大序号。

    口径如实：round-N 由返工（rework_cards 每次运行 next_round +1）与采纳覆盖
    （adopt 备份原卡）共用同一目录递增；返工轮次目录在成卡缺失时可能为空目录。
    本函数只取目录最大序号，不区分返工还是采纳；无备份目录返回 0。
    """
    backup_root = os.path.join(batch_dir, "rework-backup")
    if not os.path.isdir(backup_root):
        return 0
    rounds = []
    for name in os.listdir(backup_root):
        if re.match(r"^round-\d+$", name) and os.path.isdir(os.path.join(backup_root, name)):
            rounds.append(int(re.sub(r"^round-", "", name)))
    return max(rounds) if rounds else 0


def load_batch(batch_dir):
    if not os.path.isdir(batch_dir):
        abort(404, description="批次目录不存在")
    data = read_json(os.path.join(batch_dir, "issue-batch.json"), {})
    # 闸门判定：优先读工作台累积缓存（多阶段不被覆盖）；缓存缺失（历史批次 / 首次）回退脚本报告
    gate = read_json(os.path.join(batch_dir, GATE_AGGREGATE_NAME), {})
    if not gate:
        gate = read_json(os.path.join(batch_dir, "gate-report.json"), {})
    trace = read_json(os.path.join(batch_dir, "trace-report.json"), {})
    state = load_state(batch_dir)
    checks = group_checks(gate)

    meta = data.get("meta", {})
    videos = meta.get("videos", [])
    # inputs 扫描只补元数据未登记的素材；已在 meta.videos 登记的原片不重复入列
    registered = {os.path.basename(str(v.get("file", ""))) for v in videos}
    input_images = list_files(batch_dir, "inputs", IMAGE_EXTS)
    input_videos = [f for f in list_files(batch_dir, "inputs", VIDEO_EXTS)
                    if os.path.basename(f["name"]) not in registered]
    overview = list_files_recursive(batch_dir, "frames/overview", IMAGE_EXTS)
    detail = list_files_recursive(batch_dir, "frames/detail", IMAGE_EXTS)
    cards = collect_cards(batch_dir, data)

    # 闸门卡级标记：汇总各阶段检查项 files（FAIL/WARN），仅取成卡目录实际存在的文件；
    # 同一卡被多项标记时 FAIL 优先，来源检查项与明细合并保留。阶段级检查项 files 为空，不参与。
    card_dir = os.path.join(batch_dir, CARD_DIR)
    existing_cards = set(os.listdir(card_dir)) if os.path.isdir(card_dir) else set()
    gate_mark_map = {}
    for c in (gate or {}).get("checks", []):
        st = c.get("status", "")
        if st not in ("FAIL", "WARN"):
            continue
        for fn in c.get("files", []) or []:
            if fn not in existing_cards:
                continue
            entry = gate_mark_map.setdefault(
                fn, {"file": fn, "status": "WARN", "sources": [], "details": []})
            if st == "FAIL":
                entry["status"] = "FAIL"
            entry["sources"].append({"id": c.get("id", ""), "label": c.get("label", "")})
            if c.get("detail"):
                entry["details"].append(c["detail"])
    gate_mark = list(gate_mark_map.values())
    # 只读清单数据：核查表（9 维度）与问题条目；issue-batch 仍由会话内写入，工作台只读展示
    checklist = data.get("checklist", [])
    issues = data.get("issues", [])

    # 返工结果（rework_cards.py 产出）并入卡片，供页面回显返工动作与推荐帧
    rework = read_json(os.path.join(batch_dir, "rework-result.json"), {})
    rework_by_file = {r.get("file"): r for r in rework.get("results", [])}

    # 六点验收台账（只读回显）：缺失 / 损坏给空结构，兼容旧批次
    acceptance_doc = read_json(os.path.join(batch_dir, ACCEPTANCE_FILE), {})
    acceptance_cards = acceptance_doc.get("cards", {}) or {}
    acceptance_counts = {"PASS": 0, "WARN": 0, "FAIL": 0, "未核验": 0}
    acceptance_map = {}
    for fn, entry in acceptance_cards.items():
        overall = entry.get("overall", "")
        if overall in acceptance_counts:
            acceptance_counts[overall] += 1
        tags, pending_tags = [], []
        for pt, it in (entry.get("items", {}) or {}).items():
            st = (it or {}).get("status", "")
            if st == "PASS":
                continue
            if pt in STRICT_TAG_POINTS and st == "WARN":
                continue
            tag = POINT_TAG.get(pt)
            if not tag:
                continue
            if tag not in tags:
                tags.append(tag)
            if st == "未核验" and tag not in pending_tags:
                pending_tags.append(tag)
        acceptance_map[fn] = {"overall": overall, "role": entry.get("role", ""),
                              "tags": tags, "pending_tags": pending_tags}
    acceptance = {"round": acceptance_doc.get("round"), "counts": acceptance_counts,
                  "cards": acceptance_map}

    # 多轮返工台账（只读回显）：五态计数 + 每卡状态 / 轮次
    rounds_doc = read_json(os.path.join(batch_dir, ROUNDS_FILE), {})
    rounds_summary = rounds_doc.get("summary", {}) or {}
    rounds_cards = rounds_doc.get("cards", {}) or {}
    rounds_map = {fn: {"status": e.get("status", ""), "last_round": e.get("last_round", 0),
                       "stagnant_rounds": e.get("stagnant_rounds", 0)}
                  for fn, e in rounds_cards.items()}
    rounds_counts = {k: len(v) for k, v in rounds_summary.items()}
    rework_rounds = {"converged": bool(rounds_doc.get("converged", False)),
                     "round_limit": rounds_doc.get("round_limit"),
                     "counts": rounds_counts, "cards": rounds_map}

    # 把人工判定状态并入卡片
    state_cards = state.get("cards", {})
    for c in cards:
        st = state_cards.get(c["file"], {})
        c["verdict"] = st.get("verdict", "")
        c["reason"] = st.get("reason", "")
        # 批次卡的受限备注 note 只读保留；人工备注走独立字段 review_note，互不覆盖
        c["review_note"] = st.get("review_note", "")
        # 采纳留痕：该卡是否已采用效果图及来源（draft/cloud），旧记录缺字段按未采纳
        c["adopted"] = bool(st.get("adopted", False))
        c["adopted_kind"] = st.get("adopted_kind", "")
        rw = rework_by_file.get(c["file"]) or {}
        c["rework_action"] = rw.get("action", "")
        c["recommended_frame"] = rw.get("recommended_frame", "")
        c["rework_reason"] = rw.get("reason", "")
        c["draft"] = rw.get("draft", "")
        c["cloud_needed"] = bool(rw.get("cloud_needed", False))
        # 台账回显：六点验收整体结论 + 返工台账状态（只读，不参与判定写回）
        am = acceptance_map.get(c["file"], {})
        c["acceptance_overall"] = am.get("overall", "")
        c["tags"] = am.get("tags", [])
        c["pending_tags"] = am.get("pending_tags", [])
        c["rework_status"] = rounds_map.get(c["file"], {}).get("status", "")
        c["rework_last_round"] = rounds_map.get(c["file"], {}).get("last_round", 0)
        # 本地已达上限：停滞 / 超轮次卡标记，建议人工送云端擦除补全（不自动调云）
        c["local_limit"] = c["rework_status"] in LOCAL_LIMIT_STATUS
        # 半自动云端清理图：会话内处理后落 rework-stage/<卡名>/cloud.png，存在才带出对照路径
        out = os.path.splitext(c["file"])[0]
        cloud_rel = f"{STAGE_DIR}/{out}/cloud.png"
        c["cloud"] = cloud_rel if os.path.isfile(os.path.join(batch_dir, cloud_rel)) else ""

    docx = [f for f in os.listdir(batch_dir) if f.lower().endswith(".docx")]
    zips = [f for f in os.listdir(batch_dir) if f.lower().endswith(".zip")]

    nodes = [
        {
            "id": "1", "title": "节点一 · 输入（素材与主体）",
            "desc": "素材准入、主角特征锁定、前置评估（年龄段 / 训练阶段 / 本次重点 / 难度预期）、候选时间码。",
            "checks": checks.get("1", []),
            "outputs": [
                {"name": v.get("id", ""), "rel": resolve_video_rel(batch_dir, v.get("file")),
                 "kind": "video", "meta": v} for v in videos
            ] + [{"name": f["name"], "rel": f["rel"], "kind": "image"} for f in input_images]
              + [{"name": f["name"], "rel": f["rel"], "kind": "video"} for f in input_videos],
        },
        {
            "id": "2", "title": "节点二 · 抽帧分析（教练视角核查）",
            "desc": "概览帧定位场景转折，精读帧逐技术关键点对照标准要点，形成结构化清单与证据帧。",
            "checks": checks.get("2", []),
            "outputs": [
                {"name": f"概览帧 {len(overview)} 张", "rel": "", "kind": "dir"},
                {"name": f"精读帧 {len(detail)} 张", "rel": "", "kind": "dir"},
                {"name": "issue-batch.json", "rel": "issue-batch.json", "kind": "doc"},
            ],
            "frames": {"overview": overview, "detail": detail},
            "checklist": checklist,
            "issues": issues,
        },
        {
            "id": "3", "title": "节点三 · 图片处理与标注",
            "desc": "取景清理（本地程序化 G1 → 云端生成式 G2）→ 归一化 → 标注成卡；不合格卡返工重选 / 重做，全部合格再放行。",
            "checks": checks.get("3", []),
            "outputs": [{"name": f"成卡 {len(cards)} 张", "rel": "", "kind": "dir"}],
            "cards": cards,
            "gate_mark": gate_mark,
            "backup_round": max_backup_round(batch_dir),
            "acceptance": acceptance,
            "rework_rounds": rework_rounds,
            "cloud_limit": [c["file"] for c in cards if c.get("local_limit")],
        },
        {
            "id": "4", "title": "节点四 · 生成报告",
            "desc": "核查表、问题清单、训练建议、孩子话；生成 docx 报告与对外展示截图包。",
            "checks": checks.get("4", []),
            "outputs": [
                {"name": d, "rel": d, "kind": "doc"} for d in sorted(docx)
            ] + [{"name": z, "rel": z, "kind": "archive"} for z in sorted(zips)],
        },
    ]

    return {
        "batch": os.path.basename(batch_dir.rstrip(os.sep)),
        "batch_dir": batch_dir,
        "meta": meta,
        "preassessment": {**(meta.get("preassessment") or {}), **(state.get("preassessment") or {})},
        "trace": {"checked": trace.get("checked"), "cards": trace.get("cards"),
                  "frames": trace.get("frames"), "problems": trace.get("problem_count")},
        "nodes": nodes,
        "cards": cards,
        "state": state,
    }


# ---------- 路由 ----------

@app.route("/")
def index():
    return send_from_directory(WEB_DIR, "index.html")


@app.route("/api/batch")
@json_errors
def api_batch():
    batch_dir = request.args.get("dir", "").strip()
    if not batch_dir:
        return jsonify({"error": "缺少批次目录参数 dir"}), 400
    return jsonify(load_batch(batch_dir))


@app.route("/api/state", methods=["GET", "POST"])
@json_errors
def api_state():
    batch_dir = request.args.get("dir", "").strip()
    if not batch_dir:
        return jsonify({"error": "缺少批次目录参数 dir"}), 400
    if request.method == "GET":
        return jsonify(load_state(batch_dir))
    payload = request.get_json(force=True, silent=True) or {}
    with state_lock:
        state = load_state(batch_dir)
        if "cards" in payload and isinstance(payload["cards"], dict):
            merged = dict(state.get("cards", {}))
            merged.update(payload["cards"])  # 按文件覆盖，未上传的卡保留
            state["cards"] = merged
        if "preassessment" in payload and isinstance(payload["preassessment"], dict):
            merged_pa = dict(state.get("preassessment", {}))
            merged_pa.update(payload["preassessment"])
            state["preassessment"] = merged_pa
        save_state(batch_dir, state)
    return jsonify({"ok": True, "approved": state["approved"]})


@app.route("/api/checklist", methods=["POST"])
@json_errors
def api_checklist():
    """节点二核查表在线写回：按 dimension 合并更新 checklist 段；issues / placeholders / meta 原样保留。
    改前备份原 issue-batch.json 到 analyze-backup-<时间戳>/，tmp + 原子替换写盘。"""
    batch_dir = request.args.get("dir", "").strip()
    if not batch_dir or not os.path.isdir(batch_dir):
        return jsonify({"error": "批次目录不存在"}), 400
    safe_join(batch_dir, "")
    if not os.access(batch_dir, os.W_OK):
        return jsonify({"error": "批次目录不可写，拒绝写回"}), 403
    payload = request.get_json(force=True, silent=True) or {}
    new_rows = payload.get("checklist")
    if not isinstance(new_rows, list):
        return jsonify({"error": "checklist 须为数组"}), 400

    batch_json = os.path.join(batch_dir, ISSUE_BATCH_NAME)
    data = read_json(batch_json, None)
    if not isinstance(data, dict):
        return jsonify({"error": "未找到可读的 issue-batch.json"}), 400

    # 字段白名单：只允许更新核查表这四列；dimension 作为匹配键，不允许改
    editable = {"status", "interval", "evidence_level", "note"}
    clean_rows = []
    for row in new_rows:
        if not isinstance(row, dict):
            continue
        dim = str(row.get("dimension", "")).strip()
        if not dim:
            return jsonify({"error": "核查表行缺少 dimension"}), 400
        clean = {"dimension": dim}
        for k in editable:
            v = row.get(k)
            clean[k] = "" if v is None else str(v)
        clean_rows.append(clean)
    if not clean_rows:
        return jsonify({"error": "提交的核查表为空"}), 400

    with state_lock:
        # 改前备份：复制原文件到 analyze-backup-<时间戳>/
        ts = datetime.now().strftime("%Y%m%d-%H%M%S")
        backup_dir = os.path.join(batch_dir, f"{ANALYZE_BACKUP_PREFIX}{ts}")
        os.makedirs(backup_dir, exist_ok=True)
        shutil.copy2(batch_json, os.path.join(backup_dir, ISSUE_BATCH_NAME))

        existing = data.get("checklist")
        if not isinstance(existing, list):
            existing = []
        by_dim = {str(r.get("dimension", "")): r for r in existing if isinstance(r, dict)}
        updated = appended = 0
        for row in clean_rows:
            dim = row["dimension"]
            if dim in by_dim:
                by_dim[dim].update({k: row[k] for k in editable})
                updated += 1
            else:
                by_dim[dim] = dict(row)
                appended += 1
        data["checklist"] = list(by_dim.values())

        tmp = batch_json + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        os.replace(tmp, batch_json)

    return jsonify({"ok": True, "updated": updated, "appended": appended,
                    "backup": os.path.basename(backup_dir)})


@app.route("/api/artifact")
def api_artifact():
    batch_dir = request.args.get("dir", "").strip()
    rel = request.args.get("path", "").strip()
    if not batch_dir or not rel:
        return jsonify({"error": "缺少 dir / path"}), 400
    p = safe_join(batch_dir, rel)
    if not os.path.isfile(p):
        abort(404, description="文件不存在")
    mimetype, _ = mimetypes.guess_type(p)
    return send_from_directory(os.path.dirname(p), os.path.basename(p), mimetype=mimetype)


@app.route("/api/upload", methods=["POST"])
def api_upload():
    batch_dir = request.args.get("dir", "").strip()
    if not batch_dir:
        return jsonify({"error": "缺少批次目录参数 dir"}), 400
    safe_join(batch_dir, "")
    inputs_dir = os.path.join(batch_dir, "inputs")
    os.makedirs(inputs_dir, exist_ok=True)
    saved = []
    for f in request.files.getlist("files"):
        if not f or not f.filename:
            continue
        fn = sanitize_name(f.filename)
        dest = os.path.join(inputs_dir, fn)
        f.save(dest)
        saved.append({"name": fn, "rel": f"inputs/{fn}"})
    return jsonify({"ok": True, "saved": saved})


@app.route("/api/run", methods=["POST"])
@json_errors
def api_run():
    payload = request.get_json(force=True, silent=True) or {}
    batch_dir = (request.args.get("dir") or payload.get("dir") or "").strip()
    node = request.args.get("node") or payload.get("node", "")
    if not batch_dir or not os.path.isdir(batch_dir):
        return jsonify({"error": "批次目录不存在"}), 400

    # 节点一：概览抽帧——遍历 inputs 视频，按文件名排序编号 V1…，逐段抽一级概览帧
    if node == "1":
        inputs_dir = os.path.join(batch_dir, "inputs")
        videos = []
        if os.path.isdir(inputs_dir):
            videos = sorted(fn for fn in os.listdir(inputs_dir)
                            if os.path.splitext(fn)[1].lower() in VIDEO_EXTS)
        if not videos:
            return jsonify({"ok": True, "skipped": "inputs 目录无视频，未抽帧"})
        # 槽位对齐：删除已不在 inputs 清单的旧 V* 概览槽位；detail 精读帧目录不动
        overview_root = os.path.join(batch_dir, "frames", "overview")
        target_slots = {"V%d" % i for i in range(1, len(videos) + 1)}
        if os.path.isdir(overview_root):
            for name in os.listdir(overview_root):
                p = os.path.join(overview_root, name)
                if (os.path.isdir(p) and re.fullmatch(r"V\d+", name)
                        and name not in target_slots):
                    shutil.rmtree(p)
        results = []
        for i, fn in enumerate(videos, start=1):
            slot = "V%d" % i
            results.append(extract_overview(batch_dir, os.path.join("inputs", fn), slot))
        return jsonify({"ok": all(r.get("ok") for r in results), "results": results,
                        "summary": {"videos": len(videos),
                                    "frames": sum(r.get("frames", 0) for r in results)},
                        "gate": run_gate(batch_dir, "1")})

    # 节点二：帧索引（概览）+ 主体识别（精读）；无帧目录容错跳过，不硬跑
    if node == "2":
        action = payload.get("action", "")
        # 精读候选推荐：仅从概览索引选候选帧回抽原分辨率帧，不跑索引 / 识别
        if action == "recommend":
            rec = recommend_detail_frames(batch_dir, budget=DETAIL_BUDGET)
            rec["gate"] = run_gate(batch_dir, "2")
            return jsonify(rec)
        results = {}
        overview_dir = os.path.join(batch_dir, "frames", "overview")
        detail_dir = os.path.join(batch_dir, "frames", "detail")
        if has_images(overview_dir):
            results["index"] = run_script(
                "frame_index.py", batch_dir,
                [overview_dir, "--track", "overview",
                 "--json", os.path.join("frames", "overview", "frames.json")])
        else:
            results["index"] = {"ok": True, "skipped": "无概览帧目录或无图片"}
        if has_images(detail_dir):
            results["detect"] = run_script(
                "detect_subjects.py", batch_dir,
                [detail_dir, "--json", "detect-report.json"])
        else:
            results["detect"] = {"ok": True, "skipped": "无精读帧目录或无图片"}
        return jsonify({"ok": all(v.get("ok") for v in results.values()), "results": results,
                        "gate": run_gate(batch_dir, "2")})

    # 节点三：返工草稿——导出不合格清单 → 当前图本地重绘草稿 → 人工确认后 adopt 覆盖
    if node == "3":
        action = payload.get("action", "rework")

        # adopt：人工确认草稿，备份原卡后用草稿覆盖成卡（可回退）
        if action == "adopt":
            f = (payload.get("file") or "").strip()
            if not f:
                return jsonify({"ok": False, "error": "缺少待采用卡 file"}), 400
            kind = payload.get("kind", "draft")
            result = read_json(os.path.join(batch_dir, "rework-result.json"), {})
            rw = next((r for r in result.get("results", []) if r.get("file") == f), {})
            if kind == "cloud":
                out = os.path.splitext(f)[0]
                draft_rel = f"{STAGE_DIR}/{out}/cloud.png"
            else:
                draft_rel = rw.get("draft", "")
            if not draft_rel:
                return jsonify({"ok": False, "error": "该卡无可用草稿，无法采用"}), 400
            src = os.path.join(batch_dir, CARD_DIR, f)
            draft = os.path.join(batch_dir, draft_rel)
            if not os.path.isfile(draft):
                return jsonify({"ok": False, "error": "草稿文件不存在，无法采用"}), 400
            backup_root = os.path.join(batch_dir, "rework-backup")
            existing = [int(re.sub(r"^round-", "", d)) for d in os.listdir(backup_root)
                       if os.path.isdir(os.path.join(backup_root, d)) and re.match(r"^round-\d+$", d)] \
                if os.path.isdir(backup_root) else []
            rnd = (max(existing) + 1) if existing else 1
            backup_dir = os.path.join(backup_root, f"round-{rnd}")
            os.makedirs(backup_dir, exist_ok=True)
            if os.path.isfile(src):
                shutil.copy2(src, os.path.join(backup_dir, f))
            shutil.copy2(draft, src)
            # 采纳留痕：标记该卡已采纳效果图及来源，供报告区分效果图 / 待采纳
            state = load_state(batch_dir)
            entry = state.get("cards", {}).setdefault(f, {})
            entry["adopted"] = True
            entry["adopted_kind"] = kind
            save_state(batch_dir, state)
            # 阶段 C：换帧联动回写 issue-batch（证据帧 / 时间码 / 主体框重落 / 部位留人工位）
            linkback = apply_rework_linkback(batch_dir, f, rw, kind, draft)
            return jsonify({"ok": True, "adopted": f,
                            "backup": os.path.join("rework-backup", f"round-{rnd}", f),
                            "linkback": linkback,
                            "gate": run_gate(batch_dir, "3")})

        if action != "rework":
            return jsonify({"ok": False, "pending": True,
                            "message": "节点三目前仅接通返工（rework）与采用（adopt）动作。"}), 501

        state = load_state(batch_dir)
        batch_meta = {c.get("file"): c for c in load_batch(batch_dir).get("cards", [])}
        # 定向勾选返工（前端显式传 cards）：人工指定单轮处理，不进入自动循环；
        # 整批返工（不传 cards）：取所有 pending 不合格卡，自动多轮循环到收敛 / 转人工 / 达上限。
        targeted = bool(payload.get("cards"))
        if targeted:
            pending = payload.get("cards")
        else:
            pending = assemble_pending(state, batch_meta, [
                f for f, c in state.get("cards", {}).items()
                if isinstance(c, dict) and c.get("verdict") == "pending"])
        if not pending:
            return jsonify({"ok": True, "skipped": True, "message": "无不合格卡需要返工。"})

        def ledger_counts(summary):
            return {k: len(v) for k, v in (summary or {}).items()}

        if targeted:
            # 定向返工：单轮，刷一次台账供回显，不自动追轮
            one = run_one_rework_round(batch_dir, pending)
            ledger = refresh_rework_ledger(batch_dir)
            return jsonify({"ok": one["ok"], "run": one["run"],
                            "summary": one["summary"], "cloud": one["cloud"],
                            "results": one["results"], "rounds_run": 1,
                            "stop_reason": "single", "ledger": ledger_counts(ledger["summary"]),
                            "gate": run_gate(batch_dir, "3")})

        # 整批自动多轮循环：每轮本地返工 → 台账判定；收敛即停；停滞 / 超限 / 受阻转人工不追轮；
        # 仅 open 才进下一轮；达轮次上限停止。云端仍人工触发，本循环不自动送图。
        trace = []
        last = None
        cur_pending = pending
        stop_reason = "converged"
        ledger = {"summary": {}}
        for rnd in range(1, REWORK_ROUND_LIMIT + 1):
            one = run_one_rework_round(batch_dir, cur_pending)
            last = one
            ledger = refresh_rework_ledger(batch_dir)
            sm = ledger["summary"]
            trace.append({"round": rnd, "summary": one["summary"], "ledger": ledger_counts(sm)})
            unconverged = sum(len(sm.get(k, [])) for k in ("open", "blocked", "stagnant", "exhausted"))
            if unconverged == 0:
                stop_reason = "converged"
                break
            stop = [k for k in REWORK_STOP_STATUS if sm.get(k)]
            if stop:
                stop_reason = "manual:" + ",".join(stop)
                break
            if rnd == REWORK_ROUND_LIMIT:
                stop_reason = "round_limit"
                break
            # 仅待处理卡进下一轮；受阻 / 停滞 / 超限已在上一分支截停
            cur_pending = assemble_pending(state, batch_meta, sm.get("open", []))
            if not cur_pending:
                stop_reason = "converged"
                break

        return jsonify({"ok": bool(last and last["ok"]), "run": last["run"] if last else {},
                        "summary": last["summary"] if last else {},
                        "cloud": last["cloud"] if last else 0,
                        "results": last["results"] if last else [],
                        "rounds_run": len(trace), "rounds_trace": trace,
                        "stop_reason": stop_reason,
                        "ledger": ledger_counts(ledger["summary"]),
                        "gate": run_gate(batch_dir, "3")})

    # 节点四：复用 build_report.py（相对路径约定，cwd 切到批次目录）
    if node == "4":
        run = run_script("build_report.py", batch_dir)
        run["gate"] = run_gate(batch_dir, "4")
        return jsonify(run)

    return jsonify({"ok": False, "pending": True,
                    "message": "该环节脚本链路尚未接通。"}), 501


@app.route("/api/reset", methods=["POST"])
@json_errors
def api_reset():
    """整批清空重来：先把现有产物复制到 reset-backup-<时间戳>，再清空目录其余条目。
    历史重置备份（前缀 RESET_BACKUP_PREFIX）保留，不打包进新备份、也不被二次清空。"""
    batch_dir = request.args.get("dir", "").strip()
    if not batch_dir or not os.path.isdir(batch_dir):
        return jsonify({"error": "批次目录不存在"}), 400
    safe_join(batch_dir, "")
    # 破坏性操作：拒绝不可写目录（如系统目录），避免误删
    if not os.access(batch_dir, os.W_OK):
        return jsonify({"error": "批次目录不可写，拒绝清空"}), 403

    ts = datetime.now().strftime("%Y%m%d-%H%M%S")
    backup_name = f"{RESET_BACKUP_PREFIX}{ts}"
    backup_dir = os.path.join(batch_dir, backup_name)
    with state_lock:
        # 待清空条目：排除历史重置备份；无可删内容则不建空备份目录，直接返回
        targets = [name for name in os.listdir(batch_dir)
                   if not name.startswith(RESET_BACKUP_PREFIX)]
        if not targets:
            return jsonify({"ok": True, "skipped": True, "backup": "", "removed": []})
        os.makedirs(backup_dir, exist_ok=True)
        # 1) 复制现有产物到备份（跳过历史重置备份）；复制失败则原条目未删，回滚到原状
        for name in targets:
            src = os.path.join(batch_dir, name)
            dst = os.path.join(backup_dir, name)
            if os.path.isdir(src):
                shutil.copytree(src, dst)
            else:
                shutil.copy2(src, dst)
        # 2) 复制成功后删除其余条目；保留批次目录本体与所有重置备份目录
        for name in targets:
            target = os.path.join(batch_dir, name)
            if os.path.isdir(target):
                shutil.rmtree(target)
            else:
                os.remove(target)
    return jsonify({"ok": True, "backup": backup_name, "removed": targets})


def main():
    ap = argparse.ArgumentParser(description="搏击复盘本地工作台（仅本机回环）")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8765)
    args = ap.parse_args()
    if args.host not in ("127.0.0.1", "localhost", "::1"):
        print("[warn] 仅建议绑定本机回环地址，避免对外暴露。")
    app.run(host=args.host, port=args.port, debug=False, threaded=True)


if __name__ == "__main__":
    main()
