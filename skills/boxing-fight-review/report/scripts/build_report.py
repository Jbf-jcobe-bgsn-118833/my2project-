#!/usr/bin/env python3
"""
搏击复盘 Word 报告生成骨架。
按 report/references/report-template.md 的固定结构填充内容; 图片放 IMG_DIR, 图题在图下。
自检: python3 -m py_compile build_report.py
依赖: python-docx, Pillow
"""
import os
import json
import re
from io import BytesIO
from PIL import Image
from docx import Document
from docx.shared import Pt, Cm, RGBColor
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.oxml.ns import qn
from docx.oxml import OxmlElement

# 按批次独立命名: IMG_DIR 指向本批标注截图目录, OUT 用本批版本名, 不覆盖上一批产物。
IMG_DIR = "标注截图"
OUT = "搏击复盘报告.docx"

# 复核工作台导出的合格清单（可选）：存在则只纳入 approved 成卡；缺失 / 解析失败维持现有全量行为（向后兼容）。
CARD_REVIEW_NAME = "card-review.json"


def load_state_cards(batch_dir="."):
    """返回 (approved 合格集合, adopted 采纳映射)；文件缺失 / 解析失败返回 (None, {})，维持全量行为。"""
    path = os.path.join(batch_dir, CARD_REVIEW_NAME)
    if not os.path.exists(path):
        return None, {}
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        approved = data.get("approved")
        approved = {str(x) for x in approved} if isinstance(approved, list) else None
        adopted = {}
        for fname, card in (data.get("cards", {}) or {}).items():
            if isinstance(card, dict):
                adopted[str(fname)] = bool(card.get("adopted", False))
        return approved, adopted
    except (json.JSONDecodeError, OSError):
        return None, {}


_APPROVED, _ADOPTED = load_state_cards()

# 规则版本：回读 config 的 schema_version（沿用其递增）；读取失败回退"未标注"，向后兼容旧批次
_SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
_SKILL_ROOT = os.path.normpath(os.path.join(_SCRIPT_DIR, "..", ".."))


def load_rule_version():
    """返回当次复盘规则版本（config.schema_version）；缺失 / 解析失败返回"未标注"。"""
    try:
        with open(os.path.join(_SKILL_ROOT, "common", "config", "skill-config.json"),
                  encoding="utf-8") as f:
            return str(json.load(f).get("schema_version", "未标注"))
    except Exception:
        return "未标注"

# ===== 固定槽位（口径唯一来源: report/references/report-template.md, common/references/acceptance-rubric.md 4-1/4-2）=====
# 章节顺序不可调；单段素材省略“跨段共性归纳”，其余章节保留；槽位缺项由闸门 4-1 拦截。
SECTION_SLOTS = [
    "基本信息", "总体印象", "分段复盘", "跨段共性归纳", "技术维度核查表",
    "待改进点", "下一阶段训练建议", "进步跟踪", "观察受限与备注",
]
# 核查表固定九维度（行顺序固定；状态取值见 technical-checklist“状态标注口径”）
CHECKLIST_DIMS = [
    "格斗式站姿", "抱架与手位", "出拳与回收", "拳后习惯", "腿法与腿防",
    "步伐与重心", "距离与角度", "防守反应", "头部与躯干位置",
]
# 训练建议表固定列头（行数按建议项，下限见 acceptance-rubric 4-2）；列头「达标检查」对应 acceptance 字段（issue-schema 称「达标项」）
TRAINING_HEADERS = ["训练方向", "馆内练习", "居家·日常练习", "达标检查"]

doc = Document()
sec = doc.sections[0]
sec.page_width, sec.page_height = Cm(21.0), Cm(29.7)
sec.top_margin = sec.bottom_margin = Cm(2.5)
sec.left_margin = sec.right_margin = Cm(2.5)


def set_run(run, size=12, bold=False, cn="宋体", color=(0, 0, 0)):
    run.font.name = "Times New Roman"
    run._element.rPr.rFonts.set(qn("w:eastAsia"), cn)
    run.font.size = Pt(size)
    run.font.bold = bold
    run.font.color.rgb = RGBColor(*color)


def title(text):
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.space_after = Pt(6)
    set_run(p.add_run(text), 18, True, "黑体")


def subtitle(text):
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.space_after = Pt(12)
    set_run(p.add_run(text), 10.5, False, "宋体")


def h1(text):
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(12)
    p.paragraph_format.space_after = Pt(6)
    p.paragraph_format.keep_with_next = True
    set_run(p.add_run(text), 14, True, "黑体")


def h2(text):
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(8)
    p.paragraph_format.space_after = Pt(4)
    p.paragraph_format.keep_with_next = True
    set_run(p.add_run(text), 12, True, "黑体")


def body(text, indent=True, bold_lead=None):
    p = doc.add_paragraph()
    p.paragraph_format.line_spacing = 1.5
    p.paragraph_format.space_after = Pt(4)
    p.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
    if indent:
        p.paragraph_format.first_line_indent = Pt(24)
    if bold_lead:
        set_run(p.add_run(bold_lead), 12, True, "宋体")
    set_run(p.add_run(text), 12, False, "宋体")


def bullet(text, lead=None):
    p = doc.add_paragraph(style="List Bullet")
    p.paragraph_format.line_spacing = 1.5
    p.paragraph_format.space_after = Pt(3)
    if lead:
        set_run(p.add_run(lead), 12, True, "宋体")
    set_run(p.add_run(text), 12, False, "宋体")


# 嵌入前插图上限宽度（像素）与 JPEG 质量；避免全尺寸原图把 docx 撑大
MAX_IMG_W = 1200
IMG_QUALITY = 85


def _compressed_image(path, max_w=MAX_IMG_W, quality=IMG_QUALITY):
    """按上限宽度缩放、白底合成去 alpha，返回 JPEG 字节流；压缩失败回退原路径。"""
    try:
        im = Image.open(path)
        if im.mode in ("RGBA", "LA", "P"):
            bg = Image.new("RGB", im.size, (255, 255, 255))
            rgba = im.convert("RGBA")
            bg.paste(rgba, mask=rgba.split()[-1])
            im = bg
        else:
            im = im.convert("RGB")
        if im.width > max_w:
            h = round(im.height * max_w / im.width)
            im = im.resize((max_w, h), Image.LANCZOS)
        buf = BytesIO()
        im.save(buf, format="JPEG", quality=quality, optimize=True)
        buf.seek(0)
        return buf
    except Exception:
        return path


def figure(fname, caption):
    # 合格清单回流：有清单时只纳入 approved 成卡；无清单（_APPROVED is None）维持全量行为。
    if _APPROVED is not None and fname not in _APPROVED:
        print(f"[跳过] 未在合格清单内，不纳入报告: {fname}")
        return
    # 未采纳的合格卡：仍配原图，图题标注待采纳效果图；已采纳取覆盖后的成卡（效果图）
    if not _ADOPTED.get(fname, False):
        caption = f"{caption}·待采纳效果图"
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.space_before = Pt(6)
    p.paragraph_format.keep_with_next = True
    p.add_run().add_picture(_compressed_image(os.path.join(IMG_DIR, fname)), width=Cm(13.5))
    c = doc.add_paragraph()
    c.alignment = WD_ALIGN_PARAGRAPH.CENTER
    c.paragraph_format.space_before = Pt(2)
    c.paragraph_format.space_after = Pt(8)
    set_run(c.add_run(caption), 10.5, False, "宋体")


def shade(cell, color="F2F2F2"):
    tc_pr = cell._tc.get_or_add_tcPr()
    sh = OxmlElement("w:shd")
    sh.set(qn("w:val"), "clear")
    sh.set(qn("w:fill"), color)
    tc_pr.append(sh)


def _fill_table(headers, rows):
    table = doc.add_table(rows=1, cols=len(headers))
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    table.style = "Table Grid"
    for i, h in enumerate(headers):
        cell = table.rows[0].cells[i]
        cell.text = ""
        p = cell.paragraphs[0]
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        set_run(p.add_run(h), 10.5, True, "宋体")
        shade(cell)
    for row in rows:
        cells = table.add_row().cells
        for i, val in enumerate(row):
            cells[i].text = ""
            p = cells[i].paragraphs[0]
            p.paragraph_format.line_spacing = 1.2
            set_run(p.add_run(val), 10.5, False, "宋体")
    return table


def training_table(headers, rows):
    _fill_table(headers, rows)


def checklist_table(headers, rows):
    """技术维度核查表，表头/样式与训练表一致。"""
    _fill_table(headers, rows)


def kid_note(text):
    """问题条目末尾的孩子能听懂的一句话。"""
    body(text, indent=True, bold_lead="给孩子的一句话：")


def issue_meta(body_part, interval, evidence, evidence_level="充分", timing="", cause="", consequence="", acceptance=""):
    """问题条目引导行：部位 / 时间区间 / 证据帧 / 证据充分度；可选时机 / 成因(教练参考) / 对抗后果 / 达标检查（acceptance，schema 称「达标项」）。"""
    parts = [f"部位：{body_part}", f"时间区间：{interval}", f"证据帧：{evidence}", f"充分度：{evidence_level}"]
    if timing:
        parts.append(f"时机 / 反应：{timing}")
    if consequence:
        parts.append(f"对抗后果：{consequence}")
    if cause:
        parts.append(f"成因（教练参考）：{cause}")
    if acceptance:
        parts.append(f"达标检查：{acceptance}")
    body("；".join(parts), indent=True, bold_lead="")


# ===== 正文: 先在 issue-schema 结构化清单填完, 再据此填充 =====
# 多段素材: 过程逐段出素材(分段小节 + 截图), 最终合并一版; 单段合并对应小节。
# 1. 基本信息(对象识别 / 逐段素材情况 / 前置评估 / 复盘口径)
# 2. 总体印象
# 3. 分段复盘(多段): 每段概述 -> 可见亮点(配亮点图) -> 待加强(配问题图) -> 受限说明; 单段并入第 4、5 项
# 4. 跨段共性归纳(多段): 反复优点 / 反复待加强 / 需慢放复核, 列跨段时间码; 单段省略
# 5. 技术维度核查表(checklist_table: 维度 / 状态 / 依据时间码 / 证据充分度 / 备注)
# 6. 待改进点(issue_meta 引导行 -> 画面表现 / 对抗后果 / 正确前置动作 / 练习方法 / 达标检查 / kid_note, 配问题图)
#    一条问题只给一条首选纠正, 备选不超过两条; 字段定义见 common/references/issue-schema.md
# 7. 下一阶段训练建议(training_table)
# 8. 进步跟踪(可选, 多次复盘填)
# 9. 观察受限与备注(含修图补全边界、运动拖影、非医疗声明)
# 篇幅图数: 每段成稿 5~15 页 A4(折算成卡 10~30 张 + 分段复盘 800~2000 字; 结论帧优先, 待复核示意帧图题标注"待复核·慢放"), 核查表 9 行, 训练表建议项 ≥5 行; 先逐段过程稿再合并总报告。

ISSUE_JSON = "issue-batch.json"
PRIORITY_RANK = {"高": 0, "中": 1, "低": 2}

# 训练建议兜底行（issues 行优先；不足 5 行按模板补齐，不砍表）。居家列为低龄可自查动作，不编造具体器械。
FALLBACK_TRAINING = [
    ["抱架稳定性", "手靶强制回收；静抱架定型；腋下夹网球影子拳", "对镜自查抱架；空击全程手不掉到胸腹以下", "影子拳一回合，双手始终在脸侧"],
    ["出拳与回收", "手靶连续拳；三拳以内短组合定型；节拍器提示每拳复位", "练习出拳后回收路线；对镜检查手套是否回到脸颊侧", "打完一拳，手套回到脸颊侧"],
    ["拳后复位", "1-2 拳后立刻后撤或侧身复位；组合收尾接移动", "影子拳每拳后做一次复位动作", "出拳后不停在原地，手收、脚挪"],
    ["步伐与重心", "滑步环绕；绕桩移动；前后小步接左右环绕", "原地屈膝弹动；跳绳练弹性", "移动中膝盖微屈、重心不前倾、不交叉脚"],
    ["距离与角度", "条件实战（只碰拳不发力）；手靶前后左右变化带动步伐", "复盘录像，判断什么时候进、什么时候退", "知道保持距离，会侧身绕角度，不正面硬顶"],
]


# 受限 / 低结论批次：按段补足的慢放复核清单与居家基础定型（只写待对照标准与练习，
# 不把不可辨画面写成已确认结论；条目全字段，不凑水字）。
SEGMENT_CHECKLIST = [
    "抱架与手位：核对时机为对峙起手与贴身相持两个节点；达标表现为双手始终在脸颊与下颌附近、肘部贴住肋侧，手套不掉到胸腹以下。本批中景帧手位高低受限，未据此判定抱架偏低或偏高，慢放时再逐帧核对前手、后手位置。",
    "出拳与回收：核对时机为拳套出手到收回脸前的连续过程；达标表现为手套沿原路收回、拳后脚顺势复位。本批精读帧多为对峙、贴身或背影，未见清晰可辨的出拳—回收连续动作，拳后习惯留待慢放复核，不预设回收不到位。",
    "防守反应：核对时机为对手起腿或出拳的一瞬；达标表现为及时抬手拍挡或侧身躲开、防完回到抱架。本批未观察到清晰可辨的防守拍挡 / 闪躲帧，不判定防守反应水平，待慢放确认抬手与闪躲时机。",
    "步伐与重心：核对时机为环绕移步与站位移动过程；达标表现为膝盖微屈、重心不前倾、两脚不交叉。中远景帧上步伐与重心起伏不可辨，留待慢放逐帧确认下肢姿态与重心起伏。",
    "头部与躯干位置：核对时机为侧身与贴身接触姿态；达标表现为下巴微收、头不前伸、躯干不过度俯身压进。本批中景帧细节不清，未形成头躯干位置结论，慢放时再核对头颈与躯干姿态。",
    "重心与距离角度：核对时机为出拳前后帧对照；达标表现为拳后重心留在原位、不后撤或侧身让位。受限帧不据此下重心与距离角度结论，以上各项均须在原片暂停、逐帧确认后再下判断。",
]
SEGMENT_HOME = [
    "对镜静站定型 3 组×10 秒：双脚开立、膝盖微屈、侧身站定，肩膀放松不缩脖，组间休息约 20 秒；达标项为 10 秒站姿不变形、膝盖不僵直、肩膀不缩，居家对镜自查并记录组数与完成情况。",
    "影子拳空手小组合：每次 1 回合（约 30 秒），出拳后手套回到脸颊侧，全程手不掉到胸腹以下；配合原地轻滑步，一次只改手位一个点，不追求发力与幅度，动作可对镜对照样板。",
    "原地左右小步滑步环绕：每组约 20 秒，配合屈膝弹动，不交叉脚、脚跟不踩死；达标项为移动中膝盖保持微屈、重心不前倾，动作可反复练习并由家长或教练对照样板观察。",
    "达标项汇总：静站 10 秒站姿不变形、影子拳一回合手套始终在脸颊侧；居家练习以定型为主，技术动作先于力量对抗，低龄阶段不安排高难度腾空腿法与大幅度劈腿。",
]


def _g(d, key, default=""):
    """宽松取字段：缺键 / None 回落默认值。"""
    if not isinstance(d, dict):
        return default
    v = d.get(key, default)
    return default if v is None else v


def load_issue_batch(batch_dir="."):
    path = os.path.join(batch_dir, ISSUE_JSON)
    if not os.path.exists(path):
        return {}
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except (json.JSONDecodeError, OSError):
        return {}


def _video_of(item):
    m = re.search(r"视频\d+", str(_g(item, "interval", "")))
    if m:
        return m.group(0)
    return _g(_g(item, "card", {}), "video", "")


def _is_light(item):
    return str(_g(item, "id", "")).startswith("L")


def _sorted_probs(items):
    probs = [i for i in items if not _is_light(i)]
    return sorted(probs, key=lambda i: PRIORITY_RANK.get(_g(i, "priority", ""), 3))


def _fig_placeholder(p):
    """占位卡配图：不经过合格清单过滤，图题标注待复核·慢放。"""
    fname = _g(p, "file", "")
    if not fname:
        return
    if not os.path.isfile(os.path.join(IMG_DIR, fname)):
        print(f"[跳过] 占位卡文件不存在: {fname}")
        return
    pp = doc.add_paragraph()
    pp.alignment = WD_ALIGN_PARAGRAPH.CENTER
    pp.paragraph_format.space_before = Pt(6)
    pp.paragraph_format.keep_with_next = True
    pp.add_run().add_picture(_compressed_image(os.path.join(IMG_DIR, fname)), width=Cm(13.5))
    cap = doc.add_paragraph()
    cap.alignment = WD_ALIGN_PARAGRAPH.CENTER
    cap.paragraph_format.space_before = Pt(2)
    cap.paragraph_format.space_after = Pt(8)
    # 时间码溯源：从 frame（v1_18s.jpg）解析秒数，前缀落图题
    tc = ""
    fm = re.search(r"_(\d+)s", str(_g(p, "frame", "")))
    if fm:
        sec = int(fm.group(1))
        tc = f"[{_g(p, 'video', '')} {sec // 60:02d}:{sec % 60:02d}] "
    label = f"待复核·慢放 {tc}：{_g(p, 'dimension', '')}".strip("：")
    if _g(p, "note", ""):
        label += f"（{_g(p, 'note')}）"
    # 合格但未采纳的占位卡：配原图，图题标注待采纳效果图；普通占位卡维持原口径
    if _APPROVED is not None and fname in _APPROVED and not _ADOPTED.get(fname, False):
        label += "·待采纳效果图"
    set_run(cap.add_run(label), 10.5, False, "宋体")


def _render_issue(it):
    h2(f"{_g(it, 'id', '')} {_g(it, 'dimension', '')}".strip())
    frames = "、".join(_g(it, "evidence_frames", []) or [])
    issue_meta(
        _g(it, "body_part", ""), _g(it, "interval", ""), frames,
        _g(it, "evidence_level", "充分"),
        timing=_g(it, "timing", ""), consequence=_g(it, "consequence", ""),
        cause=_g(it, "cause", ""), acceptance=_g(it, "acceptance", ""))
    if _g(it, "observation", ""):
        body(_g(it, "observation"), bold_lead="画面表现（WHAT）：")
    if _g(it, "consequence", ""):
        body(_g(it, "consequence"), bold_lead="对抗后果（SO WHAT）：")
    if _g(it, "standard_action", ""):
        body(_g(it, "standard_action"), bold_lead="正确前置动作：")
    if _g(it, "drill", ""):
        body(_g(it, "drill"), bold_lead="练习方法：")
    if _g(it, "acceptance", ""):
        body(_g(it, "acceptance"), bold_lead="达标检查：")
    if _g(it, "kid_line", ""):
        kid_note(_g(it, "kid_line"))
    card = _g(it, "card", {})
    if _g(card, "file", ""):
        figure(_g(card, "file"), f"{_g(it, 'id', '')} 标注截图（{_g(it, 'interval', '')}）")


def _training_rows(probs):
    rows, seen = [], set()
    for it in probs:
        direction = _g(it, "dimension", "") or _g(it, "body_part", "")
        if not direction or direction in seen:
            continue
        seen.add(direction)
        rows.append([direction, _g(it, "drill", "") or "对镜定型 / 影子拳对照样板",
                     "对镜或空击自查动作，对照样板找差距", _g(it, "acceptance", "")])
    for fb in FALLBACK_TRAINING:
        if len(rows) >= 5:
            break
        if fb[0] not in seen:
            seen.add(fb[0])
            rows.append(fb)
    return rows


def _render_segment(items, heading=None, ph_items=None, limited_items=None):
    ph_items = ph_items or []
    limited_items = limited_items or []
    lights = [i for i in items if _is_light(i)]
    probs = _sorted_probs(items)
    if heading:
        h2(heading)
    if limited_items:
        h2("本段受限说明")
        for x in limited_items:
            bullet(str(x))
    if lights:
        h2("可见亮点")
        for it in lights:
            bullet(_g(it, "observation", ""), lead=f"{_g(it, 'interval', '')} {_g(it, 'dimension', '')}")
            card = _g(it, "card", {})
            if _g(card, "file", ""):
                figure(_g(card, "file"), f"{_g(it, 'id', '')} 亮点截图（{_g(it, 'interval', '')}）")
    if probs:
        h2("待加强")
        for it in probs:
            bullet(_g(it, "observation", ""), lead=f"{_g(it, 'interval', '')} {_g(it, 'dimension', '')}")
    # 本段占位卡（待复核示意帧），按段落入分段复盘
    if ph_items:
        h2("待复核示意帧（受限帧，动作细节以原片慢放为准）")
        for p in ph_items:
            _fig_placeholder(p)
    if not items:
        body("本段素材可辨细节不足，未形成确定性结论；下列清单为待慢放复核方向，不据此下动作结论。")
        h2("慢放复核清单（需在原片暂停 / 逐帧确认）")
        for x in SEGMENT_CHECKLIST:
            bullet(x)
        h2("居家基础定型练习（低龄可做）")
        for x in SEGMENT_HOME:
            bullet(x)


def render_report(batch_dir="."):
    data = load_issue_batch(batch_dir)
    meta = _g(data, "meta", {})
    issues = _g(data, "issues", []) or []
    checklist = _g(data, "checklist", []) or []
    placeholders = _g(data, "placeholders", []) or []
    pre = _g(meta, "preassessment", {})
    vids = _g(meta, "videos", []) or []

    title("搏击实战复盘报告")
    sub = "；".join(f"{_g(v, 'id', '')} {_g(v, 'duration', '—')}s" for v in vids) or "本批素材"
    subtitle(f"批次：{_g(meta, 'batch', '未命名')}　{sub}")

    # 1. 基本信息
    h1("一、基本信息")
    if _g(meta, "subject_features", ""):
        body(_g(meta, "subject_features"), bold_lead="对象识别特征：")
    if vids:
        h2("素材情况")
        for v in vids:
            bullet(f"{_g(v, 'id', '')}：时长 {_g(v, 'duration', '—')}，分辨率 {_g(v, 'resolution', '—')}，帧率 {_g(v, 'fps', '—')}")
    if pre:
        h2("前置评估")
        bullet(f"年龄段：{_g(pre, 'age', '—')}　训练阶段：{_g(pre, 'stage', '—')}")
        bullet(f"本次重点：{_g(pre, 'focus', '—')}　低龄难度预期：{_g(pre, 'kid_difficulty', '—')}")
    body("复盘口径：对照技术要点逐项核对，只写画面可辨事实；看不清或未出现的动作如实标注，不推测、不硬下结论。")
    body(f"复盘规则版本：{load_rule_version()}")

    # 2. 总体印象
    h1("二、总体印象")
    lights = [i for i in issues if _is_light(i)]
    probs = _sorted_probs(issues)
    if issues:
        body(f"本场可辨片段中，记录到亮点 {len(lights)} 项、待加强 {len(probs)} 项。")
        high = [i for i in probs if _g(i, "priority", "") == "高"]
        if high:
            focus = "、".join(dict.fromkeys(_g(i, "dimension", "") for i in high if _g(i, "dimension", "")))
            body("最需优先巩固的方向：" + focus)
        else:
            body("优先巩固方向以技术维度核查表为准。")
    else:
        body("本场素材远景 / 遮挡 / 模糊导致可辨维度不足，未形成确定性结论，详见待复核示意帧与受限备注。")

    # 3. 分段复盘（占位卡 / 本段受限说明按段落入各段小节；受限段补慢放清单 + 居家定型）
    h1("三、分段复盘")
    ph_by_video = {}
    for p in placeholders:
        ph_by_video.setdefault(_g(p, "video", ""), []).append(p)
    limited_by_video = {}
    for x in (_g(meta, "limited", []) or []):
        lm = re.match(r"视频(\d+)", str(x))
        if lm:
            limited_by_video.setdefault("视频" + lm.group(1), []).append(str(x))
    if len(vids) >= 2:
        by_video = {}
        for it in issues:
            by_video.setdefault(_video_of(it), []).append(it)
        for v in vids:
            vid = _g(v, "id", "")
            _render_segment(by_video.get(vid, []), heading=vid,
                            ph_items=ph_by_video.get(vid, []),
                            limited_items=limited_by_video.get(vid, []))
    else:
        _render_segment(issues, ph_items=placeholders,
                        limited_items=limited_by_video.get(_g(vids[0], "id", ""), []))
    limited = _g(meta, "limited", []) or []
    if limited:
        h2("受限说明（汇总）")
        for x in limited:
            bullet(str(x))

    # 4. 跨段共性归纳（多段）
    if len(vids) >= 2:
        h1("四、跨段共性归纳")
        if lights:
            h2("反复出现的优点")
            for it in lights:
                bullet(f"{_g(it, 'interval', '')}：{_g(it, 'observation', '')}", lead=_g(it, "dimension", ""))
        else:
            h2("反复出现的优点")
            body("本批无证据充分的亮点条目，未跨段归纳优点；待慢放复核后补充。")
        if probs:
            h2("反复出现的待加强项")
            for it in probs:
                bullet(f"{_g(it, 'interval', '')}：{_g(it, 'observation', '')}", lead=_g(it, "dimension", ""))
        else:
            h2("反复出现的待加强项")
            body("本批无证据充分的待加强条目，未跨段归纳问题；待慢放复核后补充。")
        slow = [i for i in issues if ("不足" in str(_g(i, "evidence_level", "")) or "未观察" in str(_g(i, "evidence_level", "")))]
        if slow:
            h2("需慢放复核")
            for it in slow:
                bullet(f"{_g(it, 'interval', '')}：{_g(it, 'evidence_level', '')}")
        else:
            h2("需慢放复核")
            body("九维度中多数为证据不足·建议慢放复核，出拳回收、防守反应为本次未观察到；逐项状态见第五部分技术维度核查表，不跨段下结论。")

    # 5. 技术维度核查表（九行齐全）
    h1("五、技术维度核查表")
    cl_map = {_g(c, "dimension"): c for c in checklist}
    rows = []
    for dim in CHECKLIST_DIMS:
        c = cl_map.get(dim)
        if c:
            rows.append([dim, _g(c, "status", ""), _g(c, "interval", ""),
                         _g(c, "evidence_level", ""), _g(c, "note", "")])
        else:
            rows.append([dim, "本次未观察到", "", "", "本批素材未出现或未可辨该维度动作"])
    checklist_table(["技术维度", "状态", "依据时间码", "证据充分度", "备注"], rows)

    # 6. 待改进点（本批 issues 为空：占位示意帧已在第三部分分段复盘配图，不在此重复）
    h1("六、待改进点（按优先级）")
    if not probs:
        body("本场未形成证据充分的待改进结论；待慢放复核后再列具体纠正。待复核示意帧已在第三部分分段复盘配图。")
    for it in probs:
        _render_issue(it)

    # 7. 下一阶段训练建议（≥5 行）
    h1("七、下一阶段训练建议")
    training_table(TRAINING_HEADERS, _training_rows(probs))

    # 8. 进步跟踪
    h1("八、进步跟踪")
    body("本场为首场复盘，暂无前后对照；下次复盘先核对上一阶段达标项是否保持。")

    # 9. 观察受限与备注
    h1("九、观察受限与备注")
    for x in limited:
        bullet(str(x))
    # 修图 / 补全边界：按 meta.cleanup 实际动作动态渲染，缺省兼容旧批次（背景未移除 / 未压淡 / 未补全，主体轻锐化）
    cleanup = _g(meta, "cleanup", {}) or {}
    bg_removed = bool(_g(cleanup, "background_removed", False))
    bg_faded = bool(_g(cleanup, "background_faded", False))
    subj_enh = bool(_g(cleanup, "subject_enhanced", True))
    inpaint = bool(_g(cleanup, "generative_inpaint", False))
    cleanup_note = _g(cleanup, "note", "")
    if bg_removed or bg_faded:
        _bg_parts = []
        if bg_removed:
            _bg_parts.append("背景场边人员、杂物与围栏残留已生成式移除")
        if bg_faded:
            _bg_parts.append("背景做了程序化压淡（降饱和、轻模糊、略压暗）")
        body("修图与清理边界：" + "；".join(_bg_parts) + "，远景沙袋保留作环境；背景配色未更换，主体轮廓与清晰度未受清理损伤。")
    else:
        body("修图与清理边界：背景场边人员、教练、货架护具堆与沙袋保留在画面中，未做生成式移除，也未做背景压淡；背景配色未更换，主体轮廓与清晰度未受清理损伤。")
    _enh = "主体做局部对比度与轮廓锐化。" if subj_enh else "主体未做局部增强。"
    if inpaint:
        body("双方头盔、护胸、护腿与出拳手臂完整入镜、动作清晰可辨；" + _enh +
             "出拳拳套、起腿小腿等运动部位保留源帧固有拖影。被遮挡区域为生成式自然补全，站姿 / 配色 / 肢体属存疑，细微动作与配色以原片慢放为准，不据此编造结论。")
    else:
        body("双方头盔、护胸、护腿与出拳手臂完整入镜；" + _enh +
             "出拳拳套、起腿小腿等运动部位保留源帧固有拖影。本批未做 AI 补像素与生成式补全，看不清的手位、拳路以原片慢放为准，不据此编造结论。")
    if cleanup_note:
        body("清理说明：" + cleanup_note)
    body("本报告为训练技术复盘，不构成医疗 / 损伤判断；身体不适或疼痛请咨询专业医师。")


if __name__ == "__main__":
    render_report(".")
    doc.save(OUT)
    print("saved:", OUT)
