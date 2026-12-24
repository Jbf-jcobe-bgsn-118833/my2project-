#!/usr/bin/env python3
"""
闸门自动校验脚本（L1 客观项）。

用途：对一批复盘产物跑硬规则校验——JSON 字段齐全、计数、一致性、卡片尺寸 / 大小 / 命名、
交付物存在性与报告结构；输出 gate-report.json（机器读）与 gate-report.md（人读）。
本脚本只做 L1 客观判定；L2 规则复核、L3 用户拍板仍按 common/references/stage-checklist.md 漏斗执行。

用法:
    python3 check_gate.py <批次目录> [--stage 1|2|3|4|all]
    python3 check_gate.py ./review-xxxx --stage all

约定目录名（按当前批次产物目录，可在下方 CONFIG 调整）:
    issue-batch.json   节点二机器可读清单（脚本数据源）
    frames/detail/      精读证据帧
    标注截图/           最终成卡
    *.docx              复盘报告
    截图包/ 或 *.zip   交付截图包

退出码: FAIL 为 1；无 FAIL 但有未核验为 2（补 L2 复核前不放行）；仅 PASS / WARN / SKIP 为 0。
自检: python3 -m py_compile check_gate.py
"""
import argparse
import json
import os
import re
import sys
from collections import defaultdict

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import config_loader  # noqa: E402

# ===== 配置区: 口径阈值与字段; 数值阈值可被 common/config/skill-config.json 的 gate 段覆盖 =====
_CONFIG = config_loader.load_config()
_GATE_CFG = config_loader.section(_CONFIG, "gate")

CONFIG = {
    "json_name": "issue-batch.json",
    "frames_dir": "frames/detail",
    "card_dir": "标注截图",
    "min_width_px": 1600,          # 底图宽 ≥1600px
    "min_jpg_bytes": 500 * 1024,   # JPG 单卡 ≥500KB
    "max_cards_per_video": 30,     # 每段成卡（结论+占位）上限；素材优秀可 ≤30，16~30 记 WARN 并留痕说明
    "cards_warn_from": 16,         # 成卡超过此数进入 WARN 区间（16~30 放宽，需留痕理由）
    "min_native_height_px": 200,   # 原生帧主角高度初筛线（阈值随素材校准）；低于记受限 WARN
    "min_frames_per_video": 10,    # 每段精读底图 ≥10 张（一图一卡）
    "card_ext": {".png", ".jpg", ".jpeg"},
    # 节点二每条必填字段（对齐 issue-schema.md 第一节字段表）
    "issue_required": [
        "id", "dimension", "body_part", "interval", "evidence_frames",
        "observation", "standard_action", "drill", "acceptance",
        "kid_line", "priority", "evidence_level",
    ],
    # 教学闭环字段（WHAT / SO WHAT / NOW WHAT）
    "closure_fields": ["observation", "consequence", "standard_action", "drill", "acceptance"],
    "dimensions": [
        "格斗式站姿", "抱架与手位", "出拳与回收", "拳后习惯", "腿法与腿防",
        "步伐与重心", "距离与角度", "防守反应", "头部与躯干位置",
    ],
    "evidence_levels": {"充分", "不足·建议慢放复核", "证据不足·建议慢放复核", "本次未观察到"},  # 前缀缩写与完整写法均接受（别名）
    "interval_re": re.compile(r"视频\d+\s+\d{2}:\d{2}(–\d{2}:\d{2})?"),
    "card_name_re": re.compile(r"^\d+_.+_视频\d+-\d{2}-\d{2}\.(png|jpg|jpeg)$"),
    # 报告固定结构关键词（docx 段落标题命中即可）
    "report_sections": ["基本信息", "总体印象", "复盘", "核查表", "待改进", "训练建议", "备注"],
    # 部位词表（用于问题部位 ↔ 纠正部位 ↔ drill 对应初筛）
    "part_terms": ["前手", "后手", "拳套", "下巴", "脸", "脸颊", "肘", "膝", "腿", "小腿",
                   "脚", "重心", "头", "躯干", "肋", "腰", "髋", "肩", "胸", "腰侧", "肋侧", "腹"],
    "min_subject_height_ratio": 0.50,   # 主角高度占比：竖屏目标 ≥50%；横屏完整优先、占比尽量提高（受限素材转 WARN）
    "expand_min": 0.20,                  # 横向(左右,按框宽)外扩区间下限，与 annotate_cards.EXPAND_H_MIN 同源
    "expand_max": 0.50,                  # 横向(左右,按框宽)外扩区间上限，与 annotate_cards.EXPAND_H_MAX 同源
    "expand_v_min": 0.20,                # 纵向(上下各边,按框高)外扩区间下限
    "expand_v_max": 0.30,               # 纵向(上下各边,按框高)外扩区间上限
    "label_margin_px": 14,              # 标签与主体安全边距 12–16px，取中值
    "subject_edge_margin_px": 8,        # 主体框距画面四周边界最小余量，小于则判被裁切
    "placeholder_marker": "待复核",      # 示意占位卡命名 / 文案标记
    "native_restricted_width": 1280,     # 素材原生宽 ≤此值视为分辨率受限，规格缺口归 WARN 不判 FAIL
    "min_segment_words": 800,           # 每段分段复盘正文字数下限（对应每段 ≥5 页 A4 折算；去图题 / 标签后近似统计）
    "max_segment_words": 2000,           # 每段分段复盘正文字数上限（超出记 WARN 留痕，不硬阻断；可被 JSON 覆盖）
    "min_cards_total": 10,              # 每段成卡合计（结论卡 + 占位卡）下限；区别于精读底图张数 min_frames_per_video
    "min_training_rows": 5,              # 训练建议表建议项数据行下限（固定 4 列头，行数按建议项）
    # 空目标词：不可观察 / 不可核对，出现在达标项 / 纠正 / 练习 / 孩子话即判不通过
    "empty_goal_terms": ["提高意识", "增强感觉", "提高感觉", "加强意识", "增强意识",
                          "培养感觉", "练出感觉", "悟性", "球感"],
    # 术语词：不该出现在给孩子的一句话里（标签 / kid_line），命中提示转孩子话
    "label_jargon_terms": ["重心", "肘贴身", "回收", "发力", "躯干", "髋", "幅度"],
    # 素材状态标注枚举（损坏 / 受限类）
    "video_flag_levels": {"正常", "损坏", "过短", "无对练", "背影", "远景", "遮挡", "模糊", "竖屏", "受限"},
    "max_alternatives": 2,              # 一条问题备选纠正条数上限
    "color_modes": {"彩色", "黑白"},     # 配色口径；默认彩色，黑白须用户确认
    # 失真粗检子集（纯规则，只 WARN 转 L2 人工，不判 FAIL、不自动重生 / 换帧）
    "low_sharpness": 60,              # 精读帧拉普拉斯清晰度方差低于此值 → 疑运动模糊 WARN
    "border_strip_px": 3,            # 边缘白边粗检：四边条带宽度 px
    "border_white_frac": 0.30,       # 任一边条带近白(三通道>245)占比 ≥ 此值 → 疑白边/接缝 WARN
    "detect_report": "detect-report.json",  # 精读帧识别报告（清晰度 / 绳色 / 占比）
    "acceptance_file": "card-acceptance.json",  # 六点验收台账（L1 回填 + L2 留痕位；未核验≠通过）
    "delivery_file": "delivery-check.json",    # 交付集校验台账（节点四；登记/现存/交付一致性）
    # 占位卡（待复核示意）不豁免取景 / 完整入镜 / 避让等图片质量项：有框必经校验，无框转 L2 人工复核
    "placeholder_quality_exempt": False,
    # 残留复核要点（不引入检测模型，仅作 L2 逐张视觉复核留痕项）
    "residue_review_points": ["前景其他队员", "正面边绳", "观众 / 评委席", "锥桶 / 杂物 / 货架",
                              "远景沙袋默认保留作环境"],
    # 主体局部清晰度：双方主体框内拉普拉斯方差下限（初值与整图初筛线一致，待本批实测校准）
    "subject_sharpness_min": 60,
    # ort 旁证人员（bystanders）≥ 此数记 WARN，提示 L2 复核是否有需移除的场边人员
    "bystander_warn": 3,
    # 标签落位白名单：底部留白带 / 右下 / 左下；标签落入两人夹空记 WARN 转 L2 复核
    "label_gap_warn": True,
    # 标签—主体交集量化断言：矩形交集面积 >0 记压主体 FAIL；置 False 退回纯几何相交判定
    "label_intersection_check": True,
}

# 数值阈值由 skill-config.json 的 gate 段覆盖；枚举集合 / 词表 / 正则 / 文案常量保留在脚本内。
_GATE_KEYS = (
    "min_width_px", "min_jpg_bytes", "max_cards_per_video", "cards_warn_from",
    "min_native_height_px", "min_frames_per_video", "min_subject_height_ratio",
    "expand_min", "expand_max", "expand_v_min", "expand_v_max", "label_margin_px", "subject_edge_margin_px",
    "native_restricted_width", "min_segment_words", "max_segment_words",
    "min_cards_total", "min_training_rows", "max_alternatives", "low_sharpness",
    "border_strip_px", "border_white_frac", "subject_sharpness_min",
    "bystander_warn",
    "label_gap_warn", "label_intersection_check",
)
for _k in _GATE_KEYS:
    if _k in _GATE_CFG:
        CONFIG[_k] = _GATE_CFG[_k]

# 可选依赖: 缺失时对应项降级为 WARN（转人工 L2），不崩。
try:
    from PIL import Image
    _PIL_OK = True
except Exception:
    _PIL_OK = False

try:
    from docx import Document
    _DOCX_OK = True
except Exception:
    _DOCX_OK = False


# 四态 + 容错态：已核验 PASS / 未通过 FAIL / 未核验 PENDING（该检查未跑，≠通过）/ 存疑 WARN；
# SKIP 为依赖或数据缺失转人工（区别于“未跑”的未核验）。
STATUS_PASS, STATUS_WARN, STATUS_FAIL, STATUS_PENDING, STATUS_SKIP = \
    "PASS", "WARN", "FAIL", "未核验", "SKIP"


def _check(stage, cid, label, status, detail="", files=None):
    """files: 该检查项直接关联的成卡文件名列表（卡级可定位项填写；阶段级留空）。"""
    return {"stage": stage, "id": cid, "label": label, "level": "L1",
            "status": status, "detail": detail, "files": files or []}


def load_json(path):
    if not os.path.exists(path):
        return None, f"未找到 {os.path.basename(path)}"
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f), ""
    except json.JSONDecodeError as e:
        return None, f"JSON 解析失败: {e}"


def acceptance_pending_cards(batch_dir):
    """读六点验收台账，返回 (未核验卡清单, reason)。台账缺失/解析失败返回 (None, reason)，不崩。"""
    path = os.path.join(batch_dir, CONFIG["acceptance_file"])
    if not os.path.exists(path):
        return None, "未找到六点验收台账，未核验态转人工核对"
    try:
        with open(path, encoding="utf-8") as f:
            doc = json.load(f)
    except json.JSONDecodeError as e:
        return None, f"台账 JSON 解析失败: {e}"
    cards = doc.get("cards", {}) if isinstance(doc, dict) else {}
    pending = [fn for fn, e in cards.items()
               if isinstance(e, dict) and e.get("overall") == STATUS_PENDING]
    return sorted(pending), ""


def collect_files(root, ext_set):
    """递归收集目录下指定后缀文件名集合与相对路径映射。"""
    names, rels = set(), {}
    if not os.path.isdir(root):
        return names, rels
    for dirpath, _, files in os.walk(root):
        for fn in files:
            ext = os.path.splitext(fn)[1].lower()
            if ext in ext_set:
                names.add(fn)
                rels[fn] = os.path.join(dirpath, fn)
    return names, rels


def parts_of(text):
    """从文本提取命中的部位词集合。"""
    if not text:
        return set()
    return {t for t in CONFIG["part_terms"] if t in text}


def video_no(text):
    """提取“视频N”中的序号；取不到返回 None。"""
    m = re.search(r"视频(\d+)", str(text or ""))
    return m.group(1) if m else None


def valid_box(b):
    """框坐标为 [x1,y1,x2,y2] 四个数值。"""
    return isinstance(b, (list, tuple)) and len(b) == 4 and all(isinstance(v, (int, float)) for v in b)


def border_white_frac(im):
    """四边窄条带近白像素占比最大值；读图 / 转数组失败返回 None。"""
    try:
        import numpy as np
        arr = np.asarray(im.convert("RGB"))
    except Exception:
        return None
    k = CONFIG["border_strip_px"]
    strips = [arr[:k], arr[-k:], arr[:, :k], arr[:, -k:]]
    ratios = []
    for s in strips:
        mask = (s[:, :, 0] > 245) & (s[:, :, 1] > 245) & (s[:, :, 2] > 245)
        ratios.append(float(mask.mean()))
    return max(ratios) if ratios else None


def native_max_width(data):
    """从 meta.videos.resolution 解析素材原生最大宽（px）；取不到返回 None。"""
    vids = (data or {}).get("meta", {}).get("videos", [])
    widths = []
    for v in vids:
        m = re.match(r"(\d+)\s*[x×]\s*(\d+)", str(v.get("resolution", "")))
        if m:
            widths.append(int(m.group(1)))
    return max(widths) if widths else None


def boxes_overlap(a, b):
    """两矩形是否相交（含边界相接）。"""
    return not (a[2] <= b[0] or b[2] <= a[0] or a[3] <= b[1] or b[3] <= a[1])


def box_margin(a, b):
    """两矩形不重叠时的最近间距；重叠返回 0。"""
    if boxes_overlap(a, b):
        return 0
    dx = max(b[0] - a[2], a[0] - b[2], 0)
    dy = max(b[1] - a[3], a[1] - b[3], 0)
    return (dx * dx + dy * dy) ** 0.5


def intersection_area(a, b):
    """两矩形交集面积（像素）；不相交返回 0。几何矩形层级，非人体蒙版逐像素交集。"""
    x1 = max(a[0], b[0])
    y1 = max(a[1], b[1])
    x2 = min(a[2], b[2])
    y2 = min(a[3], b[3])
    if x2 <= x1 or y2 <= y1:
        return 0
    return int((x2 - x1) * (y2 - y1))



def roi_sharpness(im, box):
    """主体框内局部清晰度（拉普拉斯方差，numpy 实现，不新增硬依赖）。

    im: PIL Image；box: [x1,y1,x2,y2]。框无效 / 读图失败返回 None。
    供六点台账项 2 / 6 主体局部清晰度判定复用；与整图拉普拉斯互补，避免背景空场拉高整图分值。
    """
    if im is None or not valid_box(box):
        return None
    try:
        import numpy as np
        arr = np.asarray(im.convert("RGB")).astype("float64")
        x1, y1, x2, y2 = [int(round(v)) for v in box]
        H, W = arr.shape[:2]
        x1, y1 = max(0, x1), max(0, y1)
        x2, y2 = min(W, x2), min(H, y2)
        if x2 - x1 < 4 or y2 - y1 < 4:
            return None
        roi = arr[y1:y2, x1:x2]
        gray = roi.mean(axis=2)
        lap = (-4.0 * gray[1:-1, 1:-1]
               + gray[:-2, 1:-1] + gray[2:, 1:-1]
               + gray[1:-1, :-2] + gray[1:-1, 2:])
        return float(lap.var())
    except Exception:
        return None


def label_in_gap(lb, sb, ob):
    """标签是否落在两人夹空：标签水平中点在两主体框之间，且与两框均不重叠。

    仅作几何近似（夹空风险提示）；最终落位由 L2 视觉复核。两主体框缺一则不判。
    """
    if not (valid_box(lb) and valid_box(sb) and valid_box(ob)):
        return False
    lcx = (lb[0] + lb[2]) / 2
    c1, c2 = (sb[0] + sb[2]) / 2, (ob[0] + ob[2]) / 2
    lo, hi = min(c1, c2), max(c1, c2)
    if not (lo < lcx < hi):
        return False
    return not boxes_overlap(lb, sb) and not boxes_overlap(lb, ob)


def check_stage_one(data, batch_dir, checks):
    """节点一: 素材元数据与前置评估字段。"""
    if data is None:
        checks.append(_check("1", "1-1", "素材元数据与前置评估", "WARN",
                             "issue-batch.json 缺失，节点一 / 二客观项无法自动校验，转 L2 人工核对"))
        return
    meta = data.get("meta", {})

    videos = meta.get("videos", [])
    bad_flag = []
    scene_missing = []
    if videos:
        for v in videos:
            miss = [k for k in ("id", "duration", "resolution", "fps") if not v.get(k)]
            if miss:
                checks.append(_check("1", "1-1", f"素材 {v.get('id', '?')} 元数据", "FAIL",
                                     f"缺字段: {', '.join(miss)}"))
            # 新增可选标注：场景类型 / 是否头盔；未登记记 WARN（不 FAIL，兼容旧批次）
            if not v.get("scene") or v.get("helmet") is None:
                scene_missing.append(v.get("id", "?"))
            flags = v.get("flags") or v.get("status") or []
            if isinstance(flags, str):
                flags = [flags]
            for f in flags:
                if f and f not in CONFIG["video_flag_levels"]:
                    bad_flag.append(f"{v.get('id', '?')}: {f}")
        if bad_flag:
            checks.append(_check("1", "1-1", "素材状态标注取值", "WARN",
                                 "未识别状态: " + ", ".join(bad_flag) + "，L2 核对标注口径"))
        if scene_missing:
            checks.append(_check("1", "1-1", "素材场景 / 头盔标注", "WARN",
                                 "未标注 scene / helmet: " + ", ".join(scene_missing) +
                                 "；节点一补登记（训练 / 实战 / 比赛、是否头盔），旧批次兼容"))
        if not any(c["stage"] == "1" and c["status"] == "FAIL" for c in checks):
            checks.append(_check("1", "1-1", "各段时长 / 分辨率 / 帧率", "PASS", f"{len(videos)} 段元数据齐全"))
    else:
        checks.append(_check("1", "1-1", "素材清单", "WARN", "meta.videos 为空，转人工核对素材侦察"))

    pre = meta.get("preassessment", {})
    pre_keys = ("age", "stage", "focus", "kid_difficulty")
    miss_pre = [k for k in pre_keys if not pre.get(k)]
    if miss_pre:
        checks.append(_check("1", "1-4", "前置评估四字段", "FAIL", f"缺: {', '.join(miss_pre)}"))
    else:
        checks.append(_check("1", "1-4", "前置评估四字段", "PASS", "年龄 / 阶段 / 重点 / 低龄预期齐全"))

    if meta.get("subject_features"):
        checks.append(_check("1", "1-3", "主角特征卡", "PASS", "护具 / 服装 / 拳套特征已锁定（L2 复核是否串人）"))
    else:
        checks.append(_check("1", "1-3", "主角特征卡", "WARN", "缺 subject_features 字段，L2 复核主体锁定"))

    if "limited" in meta:
        checks.append(_check("1", "1-5", "受限素材标注", "PASS", f"受限项 {len(meta['limited'])} 条（L2 复核是否如实）"))
    else:
        checks.append(_check("1", "1-5", "受限素材标注", "WARN", "未提供 limited 字段，转人工核对受限标注"))

    cands = meta.get("candidates")
    if cands is None:
        checks.append(_check("1", "1-2", "候选时间码记录", "WARN", "未提供 candidates 字段，L2 复核概览抽帧是否留痕"))
    elif not cands:
        checks.append(_check("1", "1-2", "候选时间码记录", "WARN", "candidates 为空，概览可疑时间码未记录"))
    else:
        checks.append(_check("1", "1-2", "候选时间码记录", "PASS", f"{len(cands)} 条候选时间码"))


def check_stage_two(data, batch_dir, checks):
    """节点二: 清单字段、分档、溯源一致性、核查表维度。"""
    if data is None:
        checks.append(_check("2", "2-3", "结构化清单", "WARN", "issue-batch.json 缺失，节点二客观项转 L2 人工核对"))
        return

    issues = data.get("issues", [])
    placeholders = data.get("placeholders", []) or []
    if not issues:
        if placeholders:
            checks.append(_check("2", "2-3", "结构化清单", "WARN",
                                 "结论条目为空，受限帧以待复核占位卡补足图数，不硬凑结论；核查表九维度仍逐项核对"))
        else:
            checks.append(_check("2", "2-3", "结构化清单", "WARN",
                                 "无结论条目（受限批次如实反映，不凑条目、不配卡）；核查表九维度仍逐项核对"))

    # 证据帧文件名集合
    frames_root = os.path.join(batch_dir, CONFIG["frames_dir"])
    frame_names, _ = collect_files(frames_root, {".jpg", ".jpeg", ".png"})
    if not frame_names:
        checks.append(_check("2", "2-5", "证据帧目录", "WARN", f"未找到 {CONFIG['frames_dir']}，证据帧存在性转人工核对"))
    else:
        frame_video = defaultdict(int)
        for fn in frame_names:
            m = re.match(r"^v(\d+)_", fn)
            if m:
                frame_video[m.group(1)] += 1
        under_frames = {v: n for v, n in frame_video.items() if n < CONFIG["min_frames_per_video"]}
        if under_frames:
            checks.append(_check("2", "2-5", "每段精读底图 ≥10", "WARN",
                                 "; ".join(f"视频{v} 底图 {n} 张" for v, n in under_frames.items()) +
                                 "；先补抽帧，不用同帧重复出卡"))

    bad_field, bad_id, bad_interval, bad_evidence, bad_level, thin_frame, bad_cross = [], [], [], [], [], [], []
    for it in issues:
        iid = it.get("id", "?")
        miss = [k for k in CONFIG["issue_required"] if not it.get(k)]
        if miss:
            bad_field.append(f"{iid} 缺 {', '.join(miss)}")
        if not re.match(r"^[LP]\d+", iid):
            bad_id.append(iid)
        if not CONFIG["interval_re"].match(str(it.get("interval", ""))):
            bad_interval.append(f"{iid}: {it.get('interval')}")
        frames = it.get("evidence_frames", []) or []
        for ef in frames:
            if frame_names and os.path.basename(ef) not in frame_names:
                bad_evidence.append(f"{iid} -> {ef}")
        if iid.startswith("P") and len(frames) == 1:
            thin_frame.append(iid)
        if it.get("evidence_level") not in CONFIG["evidence_levels"]:
            bad_level.append(f"{iid}: {it.get('evidence_level')}")
        # 区间视频号 ↔ 卡片文件名视频号交叉对应
        iv = video_no(it.get("interval"))
        cf = (it.get("card") or {}).get("file")
        cv = video_no(cf)
        if iv and cv and cv != iv:
            bad_cross.append(f"{iid} 区间视频{iv} / 卡片视频{cv}")

    checks.append(_check("2", "2-3", "清单必填字段齐全",
                         "FAIL" if bad_field else "PASS",
                         "; ".join(bad_field) or f"{len(issues)} 条字段齐全"))
    checks.append(_check("2", "2-4", "条目编号分档规范",
                         "FAIL" if bad_id else "PASS",
                         "编号应为 L1… / P1…: " + ", ".join(bad_id) if bad_id else "编号前缀规范"))
    checks.append(_check("2", "2-5", "时间区间格式",
                         "FAIL" if bad_interval else "PASS",
                         "; ".join(bad_interval) or "时间区间格式正确"))
    checks.append(_check("2", "2-5", "证据帧文件存在",
                         "FAIL" if bad_evidence else ("PASS" if frame_names else "SKIP"),
                         "; ".join(bad_evidence) or "证据帧与目录对应"))
    checks.append(_check("2", "2-4", "证据充分度分档",
                         "FAIL" if bad_level else "PASS",
                         "; ".join(bad_level) or "充分度取值合规"))

    # 核查表九维度齐全
    checklist = data.get("checklist", [])
    have_dims = {c.get("dimension") for c in checklist}
    miss_dims = [d for d in CONFIG["dimensions"] if d not in have_dims]
    if miss_dims:
        checks.append(_check("2", "2-3", "核查表九维度", "FAIL", "缺维度: " + ", ".join(miss_dims)))
    else:
        checks.append(_check("2", "2-3", "核查表九维度", "PASS", "九个维度均有状态"))

    if thin_frame:
        checks.append(_check("2", "2-1", "问题条目佐证帧数量", "WARN",
                             "仅 1 帧佐证: " + ", ".join(thin_frame) + "；反复习惯需 ≥2 帧，L2 复核是否充分"))
    if bad_cross:
        checks.append(_check("2", "2-5", "区间 ↔ 卡片视频号对应", "WARN",
                             "; ".join(bad_cross) + "；时间区间与成卡归属段不一致，L2 核对"))

    # 规则 A：精读帧清晰度初筛（消费 detect-report.json；缺报告 / 解析失败转 SKIP，不崩）
    detect_doc, _ = load_json(os.path.join(batch_dir, CONFIG["frames_dir"], CONFIG["detect_report"]))
    if detect_doc is None:
        checks.append(_check("2", "2-7", "精读帧清晰度初筛", "SKIP",
                             "未找到 detect-report.json，清晰度转人工核对"))
    else:
        low_sharp = []
        for f in detect_doc.get("frames", []):
            sh = f.get("sharpness")
            if isinstance(sh, (int, float)) and sh < CONFIG["low_sharpness"]:
                low_sharp.append(f"{f.get('file', '?')} {sh:.0f}")
        if low_sharp:
            checks.append(_check("2", "2-7", "精读帧清晰度初筛", "WARN",
                                 "疑运动模糊: " + "; ".join(low_sharp) +
                                 "；优先换相邻清晰帧，不在模糊帧上硬量框（L2 复核）"))
        else:
            checks.append(_check("2", "2-7", "精读帧清晰度初筛", "PASS", "精读帧清晰度达标"))

        # ort 场边人员旁证（可选；旧报告无 ort 段则跳过）。ort 只给位置 / 数量旁证，
        # 是否为需移除人员、是否遮挡对战双方，仍由 L2 看图判定，旁证不自动放行。
        ort_byst, ort_present = [], False
        for f in detect_doc.get("frames", []):
            o = f.get("ort")
            if not isinstance(o, dict):
                continue
            ort_present = True
            nb = len(o.get("bystanders") or [])
            if nb >= CONFIG["bystander_warn"]:
                ort_byst.append(f"{f.get('file', '?')} 旁证人员 {nb}")
        if ort_present:
            if ort_byst:
                checks.append(_check("2", "2-8", "场边人员旁证（ort）", "WARN",
                                     "; ".join(ort_byst[:8]) +
                                     "；ort 仅给位置 / 数量旁证，是否移除由 L2 看图判定，旁证不自动放行"))
            else:
                checks.append(_check("2", "2-8", "场边人员旁证（ort）", "PASS",
                                     "ort 检出旁证人员在阈值内"))


def check_stage_three(data, batch_dir, checks):
    """节点三: 成卡尺寸 / 大小 / 命名 / 计数，卡片与条目对应。"""
    card_root = os.path.join(batch_dir, CONFIG["card_dir"])
    card_names, card_rels = collect_files(card_root, CONFIG["card_ext"])

    # 六点台账未核验聚合：overall=未核验 的卡补 L2 复核前不放行（未核验≠通过）；台账缺失转 SKIP 人工
    pending, p_reason = acceptance_pending_cards(batch_dir)
    if pending is None:
        checks.append(_check("3", "3-11", "六点台账未核验项", STATUS_SKIP, p_reason))
    elif pending:
        checks.append(_check("3", "3-11", "六点台账未核验项", STATUS_PENDING,
                             f"{len(pending)} 张未核验，补 L2 复核前不放行: " + "; ".join(pending),
                             files=pending))
    else:
        checks.append(_check("3", "3-11", "六点台账未核验项", STATUS_PASS, "台账无未核验项"))

    if not card_names:
        checks.append(_check("3", "3-4", "成卡目录", "WARN",
                             f"未找到 {CONFIG['card_dir']}，节点三客观项转 L2 人工核对"))
        return

    # 卡片角色：conclusion 结论卡 / placeholder 示意占位卡（缺省结论卡）；占位卡按文件名“待复核”标记识别
    role_by_file = {}
    for it in (data or {}).get("issues", []):
        card = it.get("card") or {}
        cf = card.get("file")
        if cf:
            role_by_file[cf] = card.get("role", "conclusion")

    restricted = native_max_width(data) is not None and \
        native_max_width(data) <= CONFIG["native_restricted_width"]

    bad_name, bad_size, bad_jpg, bad_border = [], [], [], []
    # 对应纯成卡文件名（卡级联动返工用；bad_* 文本含尺寸/比例后缀，files 单列干净文件名）
    bad_size_files, bad_jpg_files, bad_border_files = [], [], []
    concl_video = defaultdict(int)   # 结论卡按段计数
    ph_video = defaultdict(int)      # 示意占位卡按段计数（不计合格）
    no_video = []
    tc_seen = defaultdict(list)   # 视频号+时间码 -> 成卡文件名，初筛同帧重复出卡
    for fn in sorted(card_names):
        if not CONFIG["card_name_re"].match(fn):
            bad_name.append(fn)
        m = re.search(r"视频(\d+)", fn)
        is_ph = role_by_file.get(fn, "conclusion") == "placeholder" or CONFIG["placeholder_marker"] in fn
        if m:
            (ph_video if is_ph else concl_video)[m.group(1)] += 1
        else:
            no_video.append(fn)
        m_tc = re.search(r"视频(\d+)-(\d{2})-(\d{2})", fn)
        if m_tc:
            tc_seen[f"v{m_tc.group(1)}-{m_tc.group(2)}:{m_tc.group(3)}"].append(fn)
        path = card_rels[fn]
        size_bytes = os.path.getsize(path)
        ext = os.path.splitext(fn)[1].lower()
        if ext in (".jpg", ".jpeg") and size_bytes < CONFIG["min_jpg_bytes"]:
            bad_jpg.append(f"{fn} {size_bytes // 1024}KB")
            bad_jpg_files.append(fn)
        if _PIL_OK:
            try:
                with Image.open(path) as im:
                    if im.width < CONFIG["min_width_px"]:
                        bad_size.append(f"{fn} {im.width}px")
                        bad_size_files.append(fn)
                    wf = border_white_frac(im)
                    if wf is not None and wf >= CONFIG["border_white_frac"]:
                        bad_border.append(f"{fn} 边白 {wf:.0%}")
                        bad_border_files.append(fn)
            except Exception as e:
                checks.append(_check("3", "3-4", f"读图 {fn}", "WARN", f"{e}"))
        # PIL 不可用：跳过本图读图项，不中断卡片归集；宽度 / 白边由后续 SKIP 项统一提示

    checks.append(_check("3", "3-7", "成卡命名规范",
                         "FAIL" if bad_name else "PASS",
                         "; ".join(bad_name) or "命名符合 序号_主题_视频号-时间码",
                         files=bad_name))

    # 宽度 / 大小：素材原生分辨率受限 → WARN 规格缺口（非制作不达标）；素材够清晰仍出小图 → FAIL
    width_level = "FAIL" if bad_size and not restricted else ("WARN" if bad_size else "PASS")
    size_level = "FAIL" if bad_jpg and not restricted else ("WARN" if bad_jpg else "PASS")
    width_note = "; ".join(bad_size) or f"{len(card_names)} 张宽度达标"
    size_note = "; ".join(bad_jpg) or "JPG 大小达标"
    if restricted and bad_size:
        width_note += "；素材原生分辨率受限，底图宽为素材上限，非制作不达标"
    if restricted and bad_jpg:
        size_note += "；素材原生分辨率受限，图片大小为素材上限，非制作不达标"
    if _PIL_OK:
        checks.append(_check("3", "3-4", "底图宽 ≥1600px", width_level, width_note,
                             files=bad_size_files))
    else:
        checks.append(_check("3", "3-4", "底图宽 ≥1600px", "SKIP", "未安装 Pillow，宽度转人工核对"))
    checks.append(_check("3", "3-4", "JPG 单卡 ≥500KB", size_level, size_note,
                         files=bad_jpg_files))

    # 规则 B：边缘白边 / 接缝粗检（纯规则，WARN 转 L2；PIL 不可用转 SKIP）
    if not _PIL_OK:
        checks.append(_check("3", "3-12", "边缘白边 / 接缝粗检", "SKIP", "未安装 Pillow，边缘白边转人工核对"))
    elif bad_border:
        checks.append(_check("3", "3-12", "边缘白边 / 接缝粗检", "WARN",
                             "疑白边假线 / 补边接缝: " + "; ".join(bad_border) +
                             "；L2 复核是否重绘接缝或正常排版留白",
                             files=bad_border_files))
    else:
        checks.append(_check("3", "3-12", "边缘白边 / 接缝粗检", "PASS", "四边无异常近白条带"))

    # 结论帧优先：结论卡不强制数量，受限才降级占位；示意占位卡单列、不计合格
    if ph_video:
        checks.append(_check("3", "3-2", "示意占位卡（不计合格）", "PASS",
                             "；".join(f"视频{v} {n} 张待复核" for v, n in sorted(ph_video.items()))))
    # 每段成卡合计（结论 + 占位）：下限 10；常规 10~15；素材优秀可 ≤30，16~30 记 WARN 并留痕说明
    total_video = defaultdict(int)
    for v, n in concl_video.items():
        total_video[v] += n
    for v, n in ph_video.items():
        total_video[v] += n
    under_total = {v: n for v, n in total_video.items() if n < CONFIG["min_cards_total"]}
    if total_video and under_total:
        checks.append(_check("3", "3-2", "每段成卡合计 ≥10（结论+占位）", "WARN",
                             "; ".join(f"视频{v} 合计 {n} 张" for v, n in under_total.items()) +
                             "；受限段用占位帧补足图数下限，不硬凑结论"))
    warn_total = {v: n for v, n in total_video.items()
                  if CONFIG["cards_warn_from"] <= n <= CONFIG["max_cards_per_video"]}
    over_total = {v: n for v, n in total_video.items() if n > CONFIG["max_cards_per_video"]}
    if warn_total:
        checks.append(_check("3", "3-2", "每段成卡 16~30（放宽区间）", "WARN",
                             "; ".join(f"视频{v} 合计 {n} 张" for v, n in warn_total.items()) +
                             "；超出常规区间，须在留痕说明放宽理由（结论帧质量 / 充分证据）"))
    if over_total:
        checks.append(_check("3", "3-2", "每段成卡合计 ≤30（结论+占位）", "WARN",
                             "; ".join(f"视频{v} 合计 {n} 张，超上限 {CONFIG['max_cards_per_video']}"
                                       for v, n in over_total.items()) +
                             "；同帧重复出卡或拆条过细，合并到相邻要点"))
    if no_video:
        checks.append(_check("3", "3-2", "卡片视频段归属", "WARN",
                             f"{len(no_video)} 张未标注视频号，无法按段计数: " + "; ".join(no_video[:5])))
    dup_tc = {k: v for k, v in tc_seen.items() if len(v) > 1}
    if dup_tc:
        checks.append(_check("3", "3-2", "成卡时间码重复初筛", "WARN",
                             "同一视频同一秒多张成卡，核对是否同帧重复出卡 / 拆条过细: " +
                             "; ".join(f"{k} ×{len(v)}" for k, v in sorted(dup_tc.items()))))

    # 条目 - 成卡对应 + 几何校验（占比 / 标签避让；缺框 SKIP 转人工）
    # 结论卡（issues.card）与占位卡（placeholders 扁平字段）统一纳入几何校验
    if data is not None:
        size_cache = {}

        def img_size(fn):
            if fn not in size_cache:
                try:
                    with Image.open(card_rels[fn]) as im:
                        size_cache[fn] = (im.width, im.height)
                except Exception:
                    size_cache[fn] = None
            return size_cache[fn]

        cards = []
        for it in data.get("issues", []):
            card = it.get("card") or {}
            cf = card.get("file")
            if cf:
                cards.append({
                    "id": it.get("id", "?"), "file": cf, "role": card.get("role", "conclusion"),
                    "sb": card.get("subject_box"), "ob": card.get("opponent_box"),
                    "lb": card.get("label_box"), "raw_h": card.get("raw_height"),
                    "lines": card.get("lines"), "kind": card.get("kind"),
                    "has_red": card.get("has_red"), "has_arrow": card.get("has_arrow"),
                    "visible": None, "standard": None, "native_h": card.get("native_height"),
                    "expand": card.get("expand"), "expand_h": card.get("expand_h"), "expand_v": card.get("expand_v"), "crop_box": card.get("crop_box"),
                })
        for ph in data.get("placeholders", []):
            cf = ph.get("file")
            if cf:
                cards.append({
                    "id": ph.get("video", "占位"), "file": cf, "role": "placeholder",
                    "sb": ph.get("subject_box"), "ob": ph.get("opponent_box"),
                    "lb": ph.get("label_box"), "raw_h": ph.get("raw_height"),
                    "lines": None, "kind": "占位卡", "has_red": None, "has_arrow": None,
                    "visible": ph.get("visible_detail"), "standard": ph.get("standard"),
                    "native_h": ph.get("native_height"),
                    "expand": ph.get("expand"), "expand_h": ph.get("expand_h"), "expand_v": ph.get("expand_v"), "crop_box": ph.get("crop_box"),
                })

        missing_card, overlap, margin_low, out_bound, ratio_low, clipped, no_box = [], [], [], [], [], [], []
        overlap_px = {}  # iid -> 标签与主体框交集最大像素数（几何矩形层级）
        conclusion_no_box = []
        expand_out, expand_na, label_gap = [], [], []
        # 几何告警 → 成卡文件名平行收集（卡级联动返工用；条目-成卡对应 missing_card 为条目级，不绑定）
        geo_files = {k: [] for k in
                     ("ratio", "clipped", "out_bound", "overlap", "margin", "no_box", "conclusion_no_box", "expand", "gap")}
        bad_lines, bad_red, bad_arrow, native_low, dup_text = [], [], [], [], []
        for c in cards:
            iid = c["id"]
            cf = c["file"]
            if cf not in card_names:
                missing_card.append(f"{iid} -> {cf}")
                continue
            kind = c["kind"] or ("亮点卡" if iid.startswith("L") else "问题卡")
            # 文案行数：问题卡 2 行、亮点卡 1 行（lines 缺字段 SKIP；占位卡不校验）
            n_lines = c["lines"]
            if n_lines is not None:
                expect = 1 if kind == "亮点卡" else 2
                if n_lines != expect:
                    bad_lines.append(f"{iid} {kind} {n_lines} 行(期望 {expect})")
            # 标注元素：问题卡须红圈；两类卡都须箭头（显式 false 才判，缺字段 SKIP；占位卡不校验）
            if c["has_red"] is False and kind != "亮点卡":
                bad_red.append(iid)
            if c["has_arrow"] is False:
                bad_arrow.append(iid)
            # 原生像素高度初筛：低于初筛线记受限 WARN（缺字段不报错，转人工）
            nh = c["native_h"]
            if isinstance(nh, (int, float)) and nh < CONFIG["min_native_height_px"]:
                native_low.append(f"{iid} 原生高 {nh}px")
            # 取景外扩区间校验：新批次分横/纵方向判定；旧批次仅有单 expand 时按宽区间兼容判定，不区分方向、不阻断。
            def _as_num(x):
                try:
                    return float(x) if x is not None else None
                except (TypeError, ValueError):
                    return None
            h_val = _as_num(c.get("expand_h"))
            v_val = _as_num(c.get("expand_v"))
            leg_val = _as_num(c.get("expand"))
            if h_val is not None or v_val is not None:
                if h_val is not None and (h_val < CONFIG["expand_min"] or h_val > CONFIG["expand_max"]):
                    expand_out.append(f"{iid} 横向外扩 {h_val:.0%}（区间 {CONFIG['expand_min']:.0%}~{CONFIG['expand_max']:.0%}）")
                    geo_files["expand"].append(cf)
                if v_val is not None and (v_val < CONFIG["expand_v_min"] or v_val > CONFIG["expand_v_max"]):
                    expand_out.append(f"{iid} 纵向外扩 {v_val:.0%}（区间 {CONFIG['expand_v_min']:.0%}~{CONFIG['expand_v_max']:.0%}）")
                    geo_files["expand"].append(cf)
                if h_val is None or v_val is None:
                    expand_na.append(iid + "（缺横/纵外扩字段，转 L2 复核）")
            elif leg_val is None:
                expand_na.append(iid)
            elif leg_val < CONFIG["expand_min"] or leg_val > CONFIG["expand_max"]:
                expand_out.append(f"{iid} 外扩 {leg_val:.0%}（旧口径宽区间 {CONFIG['expand_min']:.0%}~{CONFIG['expand_max']:.0%}）")
                geo_files["expand"].append(cf)
            sb, ob, lb = c["sb"], c["ob"], c["lb"]
            sb_ok, ob_ok = valid_box(sb), valid_box(ob)
            subjects = [b for b in (sb, ob) if valid_box(b)]
            if c["role"] != "placeholder":
                # 结论卡：主角 / 对手框任一缺失或无效即 FAIL（双方完整入镜是必达项）
                if not (sb_ok and ob_ok):
                    conclusion_no_box.append(iid)
                    geo_files["conclusion_no_box"].append(cf)
                    continue
            elif not subjects and not valid_box(lb):
                # 远景占位卡缺框转 L2 人工复核，不升 FAIL
                no_box.append(iid)
                geo_files["no_box"].append(cf)
                continue
            W, H = img_size(cf) if _PIL_OK else (None, None)
            if valid_box(sb) and W and H:
                raw_h = c["raw_h"] or H  # 占比以拼白带前原图高度为分母
                ratio = (sb[3] - sb[1]) / raw_h
                if ratio < CONFIG["min_subject_height_ratio"]:
                    ratio_low.append(f"{iid} {ratio:.0%}")
                    geo_files["ratio"].append(cf)
            # 双方完整入镜：各主体框四边距画面边界留余量，贴边视为被裁切
            em = CONFIG["subject_edge_margin_px"]
            for b in subjects:
                if b[0] < em or b[1] < em or b[2] > W - em or b[3] > H - em:
                    clipped.append(iid)
                    geo_files["clipped"].append(cf)
                    break
            if valid_box(lb):
                if W and H and (lb[0] < 0 or lb[1] < 0 or lb[2] > W or lb[3] > H):
                    out_bound.append(iid)
                    geo_files["out_bound"].append(cf)
                for b in subjects:
                    if CONFIG.get("label_intersection_check", True):
                        px = intersection_area(lb, b)
                    else:
                        px = 1 if boxes_overlap(lb, b) else 0
                    if px > 0:
                        overlap.append(iid)
                        geo_files["overlap"].append(cf)
                        overlap_px[iid] = max(overlap_px.get(iid, 0), px)
                        break
                    elif box_margin(lb, b) < CONFIG["label_margin_px"]:
                        margin_low.append(iid)
                        geo_files["margin"].append(cf)
                if CONFIG["label_gap_warn"] and label_in_gap(lb, sb, ob):
                    label_gap.append(iid)
                    geo_files["gap"].append(cf)

        checks.append(_check("3", "3-5", "条目 - 成卡对应",
                             "FAIL" if missing_card else "PASS",
                             "; ".join(missing_card) or "条目与成卡一一对应"))
        have_box = any(valid_box(c["sb"]) or valid_box(c["lb"]) for c in cards)
        if ratio_low:
            ratio_note = "; ".join(ratio_low) + "（框高度 / 原图高度）"
            ratio_files = list(dict.fromkeys(geo_files["ratio"]))
            if restricted:
                ratio_note += "；远景取景占比上限，两人完整入镜，非制作不达标"
                checks.append(_check("3", "3-1", "主角高度占比（竖屏 ≥50%）", "WARN", ratio_note, ratio_files))
            else:
                checks.append(_check("3", "3-1", "主角高度占比（竖屏 ≥50%）", "FAIL", ratio_note, ratio_files))
        elif have_box:
            checks.append(_check("3", "3-1", "主角高度占比（竖屏 ≥50%）", "PASS", "主体框高度占比达标"))
        if out_bound:
            checks.append(_check("3", "3-5", "标签未超界", "FAIL", "标签超出画面: " + ", ".join(out_bound),
                                 list(dict.fromkeys(geo_files["out_bound"]))))
        if clipped:
            checks.append(_check("3", "3-1", "双方完整入镜未被裁切", "FAIL",
                                 "主体框贴画面边缘，疑切到头盔 / 护腿 / 手臂: " + ", ".join(clipped),
                                 list(dict.fromkeys(geo_files["clipped"]))))
        if overlap:
            overlap_notes = [f"{iid}（交集 {overlap_px.get(iid, 0)}px）" if iid in overlap_px else iid
                             for iid in overlap]
            checks.append(_check("3", "3-5", "标签不压主体", "FAIL", "标签与主体框重叠: " + ", ".join(overlap_notes),
                                 list(dict.fromkeys(geo_files["overlap"]))))
        if margin_low:
            checks.append(_check("3", "3-5", "标签安全边距", "WARN",
                                 "边距不足 12–16px: " + ", ".join(margin_low),
                                 list(dict.fromkeys(geo_files["margin"]))))
        if label_gap:
            checks.append(_check("3", "3-5", "标签不插两人夹空", "WARN",
                                 "标签落入两人夹空带，易压头盔 / 躯干，转 L2 复核落位: " +
                                 ", ".join(label_gap),
                                 list(dict.fromkeys(geo_files["gap"]))))
        if bad_lines:
            checks.append(_check("3", "3-7", "文案行数", "WARN",
                                 "; ".join(bad_lines) + "；问题卡两行、亮点卡一行"))
        if bad_red:
            checks.append(_check("3", "3-6", "问题卡红圈", "WARN",
                                 "问题卡缺红圈: " + ", ".join(bad_red)))
        if bad_arrow:
            checks.append(_check("3", "3-6", "标注箭头", "WARN",
                                 "卡片缺箭头: " + ", ".join(bad_arrow)))
        if native_low:
            checks.append(_check("3", "3-1", "原生像素高度初筛", "WARN",
                                 "; ".join(native_low) +
                                 f"；低于初筛线 {CONFIG['min_native_height_px']}px，记受限帧，优先换近帧，不在差帧上硬放大"))
        # 取景外扩区间硬判：越界记 WARN（生成侧回调至边界）；缺字段转 L2 人工复核（向后兼容旧批次，不阻断）
        _expand_title = "取景外扩区间（横 20%~50% / 纵 20%~30%）"
        if expand_out:
            checks.append(_check("3", "3-1", _expand_title, "WARN",
                                 "; ".join(expand_out),
                                 list(dict.fromkeys(geo_files["expand"]))))
        elif expand_na:
            checks.append(_check("3", "3-1", _expand_title, "WARN",
                                 "未登记完整外扩比例: " + ", ".join(expand_na) +
                                 "；转 L2 人工复核取景留白，新批次生成时由 crop_to_subject 登记横/纵实际采用值"))
        else:
            checks.append(_check("3", "3-1", _expand_title, "PASS",
                                 "横向 20%~50%、纵向 20%~30% 落在区间内"))
        if conclusion_no_box:
            checks.append(_check("3", "3-1", "结论卡双方框完整", "FAIL",
                                 "结论卡主角 / 对手框缺失或无效: " + ", ".join(conclusion_no_box) +
                                 "；双方完整入镜为必达项，补全主体框或回退取景 / 换帧",
                                 list(dict.fromkeys(geo_files["conclusion_no_box"]))))
        if no_box:
            checks.append(_check("3", "3-1", "几何框坐标", "WARN",
                                 "未提供主体框: " + ", ".join(no_box) +
                                 "；轮廓可辨时主角 / 对手框必填，近身交错 / 模糊 / 遮挡 / 背对无法分界时留空并在 note 写明原因，转 L2 人工复核；label_box 可选；禁止为凑占比虚扩框。占位卡图片质量项不豁免",
                                 list(dict.fromkeys(geo_files["no_box"]))))

        # 占位卡文案逐帧绑定：同段 visible_detail / standard 不得逐字雷同
        ph_by_video = defaultdict(list)
        for c in cards:
            if c["role"] == "placeholder":
                v = video_no(c["file"]) or c["id"]
                ph_by_video[v].append(c)
        for v, group in ph_by_video.items():
            seen = {}
            for c in group:
                key = (str(c["visible"] or "").strip(), str(c["standard"] or "").strip())
                if key == ("", ""):
                    continue
                if key in seen:
                    dup_text.append(f"{v} {c['file']} 与 {seen[key]} 文案雷同")
                else:
                    seen[key] = c["file"]
        if dup_text:
            checks.append(_check("3", "3-7", "占位文案逐帧绑定", "WARN",
                                 "; ".join(dup_text) + "；同段占位卡不可辨部位 / 标准做法不得逐字相同"))

    # 残留人员 / 边绳 / 观众 / 杂物：不接检测模型，逐张 L2 视觉复核并留痕；失真信号命中整张重生 / 换帧
    residue_cards = [c["file"] for c in cards if c["file"] in card_names] if data is not None else []
    if residue_cards:
        checks.append(_check("3", "3-8", "残留人员 / 绳段 / 杂物 L2 复核",
                             "WARN",
                             f"{len(residue_cards)} 张成卡逐张复核：{('、'.join(CONFIG['residue_review_points']))}；"
                             "失真信号（护具变色 / 多肢体 / 白边假线 / 站位调换 / 场景重绘 / 杂物回潮）命中整张重生 / 换帧，二次重生仍不通过才退回裁剪底图"))


def check_trace_md(data, batch_dir, checks):
    """留痕 md 与 JSON 一致性：卡数 / 帧表同步回填，不允许产物更新后留痕停在旧口径。"""
    if data is None:
        return
    json_cards = set()
    for it in data.get("issues", []):
        cf = (it.get("card") or {}).get("file")
        if cf:
            json_cards.add(os.path.basename(str(cf)))
    for ph in data.get("placeholders", []):
        cf = ph.get("file")
        if cf:
            json_cards.add(os.path.basename(str(cf)))
    if not json_cards:
        return
    loose_re = re.compile(r"\d+_[^\s_]+_视频\d+-\d{2}-\d{2}\.(?:png|jpg|jpeg)")
    for md_name in ("issue-batch.md", "stage-checklist.md"):
        md_path = os.path.join(batch_dir, md_name)
        if not os.path.exists(md_path):
            checks.append(_check("4", "4-5", f"留痕 {md_name}", "WARN",
                                 "留痕文件缺失，转人工核对卡数 / 帧表"))
            continue
        with open(md_path, "r", encoding="utf-8") as f:
            md_text = f.read()
        md_cards = set(loose_re.findall(md_text))
        missing = sorted(json_cards - md_cards)
        extra = sorted(md_cards - json_cards)
        if missing or extra:
            detail = []
            if missing:
                detail.append("JSON 已登记、留痕缺: " + ", ".join(missing[:8]))
            if extra:
                detail.append("留痕多出: " + ", ".join(extra[:8]))
            checks.append(_check("4", "4-5", f"留痕 {md_name} 与 JSON 一致", "WARN",
                                 "；".join(detail) + "；卡数 / 帧表须与 JSON 同步回填"))
        else:
            checks.append(_check("4", "4-5", f"留痕 {md_name} 与 JSON 一致", "PASS",
                                 f"{len(json_cards)} 张成卡卡数 / 帧表一致"))


def check_stage_four(data, batch_dir, checks):
    """节点四: 交付物存在、报告结构、教学闭环字段、孩子话。"""
    # 交付物存在性
    docx_files = [f for f in os.listdir(batch_dir) if f.lower().endswith(".docx")] \
        if os.path.isdir(batch_dir) else []
    if docx_files:
        checks.append(_check("4", "4-8", "报告 docx 存在", "PASS", docx_files[0]))
    else:
        checks.append(_check("4", "4-8", "报告 docx 存在", "WARN", "未找到 docx，交付物转人工核对"))

    pkg_dir = os.path.join(batch_dir, "截图包")
    pkg_zip = [f for f in os.listdir(batch_dir) if f.lower().endswith(".zip")] \
        if os.path.isdir(batch_dir) else []
    if os.path.isdir(pkg_dir) or pkg_zip:
        checks.append(_check("4", "4-8", "截图包存在", "PASS", "目录或压缩包齐备"))
    else:
        checks.append(_check("4", "4-8", "截图包存在", "WARN", "未找到截图包，转人工核对"))

    # 交付集校验台账存在性：节点四交付前必跑 check_delivery_package.py；缺失记 WARN 未核验位，不升 FAIL
    delivery_path = os.path.join(batch_dir, CONFIG["delivery_file"])
    if os.path.isfile(delivery_path):
        checks.append(_check("4", "4-8", "交付集校验台账", "PASS", "delivery-check.json 已留痕"))
    else:
        checks.append(_check("4", "4-8", "交付集校验台账", "WARN",
                             "未找到 delivery-check.json，交付集一致性转人工核对（补跑交付集校验）"))

    # 配色口径：缺省视为彩色不判；显式黑白须用户确认标记
    meta = (data or {}).get("meta", {})
    cm = meta.get("color_mode")
    if cm:
        if cm not in CONFIG["color_modes"]:
            checks.append(_check("4", "4-8", "配色口径", "WARN", f"未识别配色: {cm}，应为 彩色 / 黑白"))
        elif cm == "黑白" and not meta.get("color_confirmed"):
            checks.append(_check("4", "4-8", "配色口径", "WARN", "黑白版本未经用户确认；默认彩色，黑白须用户明确选择"))

    # 报告结构（解析 docx 标题关键词）+ 篇幅保底核对
    if docx_files and _DOCX_OK:
        try:
            doc = Document(os.path.join(batch_dir, docx_files[0]))
            paras = [p.text.strip() for p in doc.paragraphs]
            text = "\n".join(paras)
            miss_sec = [s for s in CONFIG["report_sections"] if s not in text]
            checks.append(_check("4", "4-1", "固定结构小节齐全",
                                 "FAIL" if miss_sec else "PASS",
                                 "缺小节: " + ", ".join(miss_sec) if miss_sec else "结构小节齐全"))
            # 4-2 分段复盘字数：定位“分段复盘”章节，按“视频N”小节统计中文字数
            start = next((i for i, t in enumerate(paras) if "分段复盘" in t), None)
            if start is not None:
                end = next((i for i, t in enumerate(paras[start + 1:], start + 1)
                            if any(k in t for k in ("跨段", "技术维度", "核查表", "做得好", "待改进", "训练建议", "观察受限"))),
                           len(paras))
                seg_words, cur = {}, None
                for t in paras[start:end]:
                    # 小节标题须整行就是“视频N”；受限说明“视频1：…”、时间码行不得误判为新小节标题
                    m = re.fullmatch(r"视频(\d+)", t)
                    if m:
                        cur = m.group(1)
                        seg_words[cur] = 0
                    elif cur and not re.match(r"图\d", t):
                        seg_words[cur] += len(re.findall(r"[\u4e00-\u9fff]", t))
                thin = {v: n for v, n in seg_words.items() if n < CONFIG["min_segment_words"]}
                over = {v: n for v, n in seg_words.items() if n > CONFIG["max_segment_words"]}
                if thin:
                    checks.append(_check("4", "4-2", "分段复盘字数 ≥800", "WARN",
                                         "; ".join(f"视频{v} {n} 字" for v, n in thin.items()) +
                                         "；受限段用受限说明 / 居家练习补齐，不静默留空、不凑水字"))
                elif seg_words:
                    checks.append(_check("4", "4-2", "分段复盘字数 ≥800", "PASS",
                                         "；".join(f"视频{v} {n} 字" for v, n in sorted(seg_words.items()))))
                if over:
                    checks.append(_check("4", "4-2", f"分段复盘字数 ≤{CONFIG['max_segment_words']}", "WARN",
                                         "; ".join(f"视频{v} {n} 字" for v, n in over.items()) +
                                         "；超出上限区间，留痕说明是否拆条过细 / 篇幅冗余"))
            else:
                checks.append(_check("4", "4-2", "分段复盘字数 ≥800", "SKIP",
                                     "未定位到分段复盘章节（单段素材并入对应小节）"))
            # 4-5 图文一致：正文时间码 ↔ 本段配图帧交叉（含占位卡帧；issues 为空不整段跳过）
            if data is not None:
                frames_by_video = defaultdict(set)
                for it in data.get("issues", []):
                    v = video_no(it.get("interval"))
                    for ef in it.get("evidence_frames", []) or []:
                        fm = re.search(r"_(\d+(?:\.\d+)?)s", os.path.basename(str(ef)))
                        if v and fm:
                            frames_by_video[v].add(round(float(fm.group(1))))
                for ph in data.get("placeholders", []):
                    v = video_no(ph.get("video")) or video_no(ph.get("file"))
                    if not v:
                        continue
                    sec = None
                    fm = re.search(r"_(\d+(?:\.\d+)?)s", os.path.basename(str(ph.get("frame") or "")))
                    if fm:
                        sec = round(float(fm.group(1)))
                    else:
                        fm2 = re.search(r"视频\d+-\d{2}-(\d{2})", os.path.basename(str(ph.get("file") or "")))
                        if fm2:
                            sec = int(fm2.group(1))
                    if sec is not None:
                        frames_by_video[v].add(sec)
                tc_re = re.compile(r"视频(\d+)\s+(\d{2}):(\d{2})")
                unmatched = []
                for m in tc_re.finditer(text):
                    v, sec = m.group(1), int(m.group(2)) * 60 + int(m.group(3))
                    if v in frames_by_video and sec not in frames_by_video[v]:
                        unmatched.append(f"视频{v} {m.group(2)}:{m.group(3)}")
                if unmatched:
                    checks.append(_check("4", "4-5", "正文时间码 ↔ 配图帧交叉", "WARN",
                                         "正文引用未配图帧: " + ", ".join(sorted(set(unmatched))) +
                                         "；时间码须落在本段配图帧集合内"))
                elif frames_by_video:
                    checks.append(_check("4", "4-5", "正文时间码 ↔ 配图帧交叉", "PASS",
                                         "正文时间码与本段配图帧对应（含占位卡）"))
            # 4-2/4-3 表格行数：核查表 9 数据行；训练表建议项 ≥ min_training_rows
            train_rows = checklist_rows = None
            for t in doc.tables:
                hdr = [c.text for c in t.rows[0].cells]
                if any("达标检查" in h for h in hdr):
                    train_rows = len(t.rows) - 1
                if any("状态" in h for h in hdr) and any("时间码" in h for h in hdr):
                    checklist_rows = len(t.rows) - 1
            if checklist_rows is not None:
                if checklist_rows < len(CONFIG["dimensions"]):
                    checks.append(_check("4", "4-3", "核查表九维度行数", "FAIL",
                                         f"核查表 {checklist_rows} 行数据，缺 "
                                         f"{len(CONFIG['dimensions']) - checklist_rows} 维度"))
                else:
                    checks.append(_check("4", "4-3", "核查表九维度行数", "PASS", f"{checklist_rows} 行数据"))
            if train_rows is not None:
                if train_rows < CONFIG["min_training_rows"]:
                    checks.append(_check("4", "4-2", "训练建议表建议项 ≥5 行", "WARN",
                                         f"训练表 {train_rows} 行建议项；受限段写清说明，不砍表凑数"))
                else:
                    checks.append(_check("4", "4-2", "训练建议表建议项 ≥5 行", "PASS", f"{train_rows} 行建议项"))
        except Exception as e:
            checks.append(_check("4", "4-1", "报告结构解析", "WARN", f"{e}"))
    elif docx_files and not _DOCX_OK:
        checks.append(_check("4", "4-1", "报告结构", "SKIP", "未安装 python-docx，结构转人工核对"))

    # 教学闭环与孩子话（基于 issues）
    if data is not None:
        issues = data.get("issues", [])
        bad_closure, bad_kid, bad_match, bad_empty, bad_jargon, bad_alt = [], [], [], [], [], []
        for it in issues:
            iid = it.get("id", "?")
            miss = [k for k in CONFIG["closure_fields"] if not it.get(k)]
            if miss:
                bad_closure.append(f"{iid} 缺 {', '.join(miss)}")
            if not it.get("kid_line"):
                bad_kid.append(iid)
            # 部位 ↔ 纠正部位对症核对只针对问题卡（P 前缀）；亮点卡（L 前缀）的
            # standard_action 为巩固要点，与观察部位本可不对应，不做部位脱节核对（D-1 修复）。
            if iid.startswith("P"):
                body_p = parts_of(it.get("body_part", ""))
                action_p = parts_of(it.get("standard_action", ""))
                if body_p and action_p and body_p.isdisjoint(action_p):
                    bad_match.append(f"{iid} 问题 {sorted(body_p)} / 纠正 {sorted(action_p)}")
            # 空目标词扫描（达标项 / 纠正 / 练习 / 孩子话）
            empty_pool = " ".join(str(it.get(k, "")) for k in
                                  ("acceptance", "standard_action", "drill", "kid_line"))
            hit_empty = [t for t in CONFIG["empty_goal_terms"] if t in empty_pool]
            if hit_empty:
                bad_empty.append(f"{iid}: {', '.join(hit_empty)}")
            # 术语词扫描（只查孩子话）
            kid = str(it.get("kid_line", ""))
            hit_j = [t for t in CONFIG["label_jargon_terms"] if t in kid]
            if hit_j:
                bad_jargon.append(f"{iid}: {', '.join(hit_j)}")
            alts = it.get("alternatives") or []
            if isinstance(alts, list) and len(alts) > CONFIG["max_alternatives"]:
                bad_alt.append(f"{iid} {len(alts)} 条")
        checks.append(_check("4", "4-4", "教学闭环字段完整",
                             "FAIL" if bad_closure else "PASS",
                             "; ".join(bad_closure) or "WHAT / SO WHAT / NOW WHAT 字段齐全"))
        if bad_match:
            checks.append(_check("4", "4-4", "问题部位 ↔ 纠正部位对应", "WARN",
                                 "; ".join(bad_match) + "；部位脱节，L2 复核是否对症"))
        if bad_empty:
            checks.append(_check("4", "4-4", "空目标词排查", "FAIL",
                                 "; ".join(bad_empty) + "；达标项须可观察可核对"))
        if bad_jargon:
            checks.append(_check("4", "4-6", "孩子话术语排查", "WARN",
                                 "; ".join(bad_jargon) + "；术语应转 7 岁能懂的大白话"))
        if bad_alt:
            checks.append(_check("4", "4-4", "备选纠正 ≤2 条", "WARN",
                                 "; ".join(bad_alt) + "；一条问题首选纠正为主，备选不超过两条"))
        checks.append(_check("4", "4-6", "孩子话字段",
                             "FAIL" if bad_kid else "PASS",
                             "缺孩子话: " + ", ".join(bad_kid) if bad_kid else "每条均有孩子话"))

    # 留痕 md 与 JSON 卡数 / 帧表一致性回填核对
    check_trace_md(data, batch_dir, checks)


def render_markdown(checks):
    lines = ["# 闸门校验报告 · L1 自动", ""]
    order = {"FAIL": 0, "未核验": 1, "WARN": 2, "SKIP": 3, "PASS": 4}
    by_stage = defaultdict(list)
    for c in checks:
        by_stage[c["stage"]].append(c)
    stage_names = {"1": "节点一 · 输入", "2": "节点二 · 抽帧分析",
                   "3": "节点三 · 图片处理", "4": "节点四 · 生成报告"}
    for st in ("1", "2", "3", "4"):
        items = sorted(by_stage.get(st, []), key=lambda c: order[c["status"]])
        if not items:
            continue
        lines.append(f"## {stage_names[st]}")
        for c in items:
            lines.append(f"- **[{c['status']}]** {c['id']} {c['label']}：{c['detail']}")
        lines.append("")
    n_fail = sum(c["status"] == STATUS_FAIL for c in checks)
    n_pending = sum(c["status"] == STATUS_PENDING for c in checks)
    n_warn = sum(c["status"] == STATUS_WARN for c in checks)
    lines.append(f"## 汇总：FAIL {n_fail} / 未核验 {n_pending} / WARN {n_warn} / 共 {len(checks)} 项")
    lines.append("未核验项补 L2 复核前不放行（未核验≠通过）；WARN / SKIP 项转 L2 人工规则复核；L3 存疑项汇总交用户拍板。")
    return "\n".join(lines)


def main():
    ap = argparse.ArgumentParser(description="复盘批次闸门自动校验（L1）")
    ap.add_argument("batch_dir", help="批次产物目录")
    ap.add_argument("--stage", default="all", choices=["1", "2", "3", "4", "all"])
    args = ap.parse_args()

    batch_dir = os.path.abspath(args.batch_dir)
    if not os.path.isdir(batch_dir):
        print(f"[FAIL] 批次目录不存在: {batch_dir}")
        return 1

    data, err = load_json(os.path.join(batch_dir, CONFIG["json_name"]))
    checks = []
    if data is None and err:
        # json 缺失不崩：记录 WARN，后续阶段按缺数据处理
        checks.append(_check("2", "2-3", "清单数据源", "WARN", err))

    stage = args.stage
    if stage in ("1", "all"):
        check_stage_one(data, batch_dir, checks)
    if stage in ("2", "all"):
        check_stage_two(data, batch_dir, checks)
    if stage in ("3", "all"):
        check_stage_three(data, batch_dir, checks)
    if stage in ("4", "all"):
        check_stage_four(data, batch_dir, checks)

    # 校准状态提示（不阻断交付）：阈值未标 calibrated 时记 WARN，误杀 / 漏放指标仅回归参考
    if not _GATE_CFG.get("calibrated", False):
        checks.append(_check("1", "1-0", "阈值校准状态", "WARN",
                             f"阈值未校准（calibrated=false，阈值版本 "
                             f"{_GATE_CFG.get('calibration_version', '1.0')}）；误杀率 / 漏放率仅作回归参考，不阻断交付。"))

    # 落报告
    with open(os.path.join(batch_dir, "gate-report.json"), "w", encoding="utf-8") as f:
        json.dump({"batch": os.path.basename(batch_dir), "checks": checks},
                  f, ensure_ascii=False, indent=2)
    with open(os.path.join(batch_dir, "gate-report.md"), "w", encoding="utf-8") as f:
        f.write(render_markdown(checks))

    n_fail = sum(c["status"] == STATUS_FAIL for c in checks)
    n_pending = sum(c["status"] == STATUS_PENDING for c in checks)
    n_warn = sum(c["status"] == STATUS_WARN for c in checks)
    print(f"闸门校验完成：FAIL {n_fail} / 未核验 {n_pending} / WARN {n_warn} / 共 {len(checks)} 项")
    print("报告：gate-report.json, gate-report.md")
    if n_fail:
        return 1
    if n_pending:
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
