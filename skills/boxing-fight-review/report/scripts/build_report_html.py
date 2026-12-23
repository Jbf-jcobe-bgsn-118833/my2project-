#!/usr/bin/env python3
"""
可折叠分章 HTML 报告生成（附 B，零重型依赖）。

与 `build_report.py`（docx）同源：读同一 `issue-batch.json`，章节 / 条目 / 图数与 docx
一致；输出本地静态 HTML，九章一级折叠（`<details>/<summary>`），图片走相对路径
`标注截图/<file>`，不引前端框架。HTML 失败仅告警，不影响 docx 主交付。

边界：
  - 纯字符串 / JSON 生成，不引重型前端库；文本经 HTML 转义；
  - 图片文件不存在则跳过插图（与 docx 跳过口径一致），不编造图；
  - 合格清单 `card-review.json` 的 approved / adopted 过滤口径与 docx 一致；
  - 不做 PDF；后续不手工改 HTML 内容，改动回归数据源。

用法:
    python3 build_report_html.py <批次目录>

自检: python3 -m py_compile build_report_html.py
"""
import argparse
import html
import json
import os
import re

IMG_DIR = "标注截图"
ISSUE_JSON = "issue-batch.json"
CARD_REVIEW_NAME = "card-review.json"

CHECKLIST_DIMS = [
    "格斗式站姿", "抱架与手位", "出拳与回收", "拳后习惯", "腿法与腿防",
    "步伐与重心", "距离与角度", "防守反应", "头部与躯干位置",
]
TRAINING_HEADERS = ["训练方向", "馆内练习", "居家·日常练习", "达标检查"]
FALLBACK_TRAINING = [
    ["抱架稳定性", "手靶强制回收；静抱架定型；腋下夹网球影子拳", "对镜自查抱架；空击全程手不掉到胸腹以下", "影子拳一回合，双手始终在脸侧"],
    ["出拳与回收", "手靶连续拳；三拳以内短组合定型；节拍器提示每拳复位", "练习出拳后回收路线；对镜检查手套是否回到脸颊侧", "打完一拳，手套回到脸颊侧"],
    ["拳后复位", "1-2 拳后立刻后撤或侧身复位；组合收尾接移动", "影子拳每拳后做一次复位动作", "出拳后不停在原地，手收、脚挪"],
    ["步伐与重心", "滑步环绕；绕桩移动；前后小步接左右环绕", "原地屈膝弹动；跳绳练弹性", "移动中膝盖微屈、重心不前倾、不交叉脚"],
    ["距离与角度", "条件实战（只碰拳不发力）；手靶前后左右变化带动步伐", "复盘录像，判断什么时候进、什么时候退", "知道保持距离，会侧身绕角度，不正面硬顶"],
]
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
PRIORITY_RANK = {"高": 0, "中": 1, "低": 2}

_SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
_SKILL_ROOT = os.path.normpath(os.path.join(_SCRIPT_DIR, "..", ".."))


def esc(s):
    return html.escape(str(s if s is not None else ""), quote=True)


def _g(d, key, default=""):
    if not isinstance(d, dict):
        return default
    v = d.get(key, default)
    return default if v is None else v


def load_json(path, default=None):
    if not os.path.exists(path):
        return default
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (json.JSONDecodeError, OSError, UnicodeDecodeError, ValueError):
        return default


def load_rule_version():
    try:
        with open(os.path.join(_SKILL_ROOT, "common", "config", "skill-config.json"),
                  encoding="utf-8") as f:
            return str(json.load(f).get("schema_version", "未标注"))
    except Exception:
        return "未标注"


def load_state_cards(batch_dir):
    path = os.path.join(batch_dir, CARD_REVIEW_NAME)
    data = load_json(path)
    if not data:
        return None, {}
    approved = data.get("approved")
    approved = {str(x) for x in approved} if isinstance(approved, list) else None
    adopted = {str(k): bool(v.get("adopted", False))
               for k, v in (data.get("cards", {}) or {}).items() if isinstance(v, dict)}
    return approved, adopted


def _is_light(item):
    return str(_g(item, "id", "")).startswith("L")


def _video_of(item):
    m = re.search(r"视频\d+", str(_g(item, "interval", "")))
    if m:
        return m.group(0)
    return _g(_g(item, "card", {}), "video", "")


def _sorted_probs(items):
    probs = [i for i in items if not _is_light(i)]
    return sorted(probs, key=lambda i: PRIORITY_RANK.get(_g(i, "priority", ""), 3))


def figure(batch_dir, fname, caption, approved, adopted):
    """插图 + 图题；不在 approved 集合则跳过；未采纳图题标注待采纳效果图。"""
    if not fname:
        return ""
    if approved is not None and fname not in approved:
        return f"<!-- 未在合格清单内，跳过: {esc(fname)} -->"
    if not os.path.isfile(os.path.join(batch_dir, IMG_DIR, fname)):
        return f"<!-- 图片不存在: {esc(fname)} -->"
    if not adopted.get(fname, False):
        caption = f"{caption}·待采纳效果图"
    src = f"{IMG_DIR}/{esc(fname)}"
    return (f'<figure><img src="{src}" alt="{esc(caption)}" loading="lazy">'
            f'<figcaption>{esc(caption)}</figcaption></figure>')


def bullet(text, lead=""):
    lead_html = f"<strong>{esc(lead)}</strong> " if lead else ""
    return f"<li>{lead_html}{esc(text)}</li>"


def table_html(headers, rows):
    th = "".join(f"<th>{esc(h)}</th>" for h in headers)
    trs = []
    for row in rows:
        tds = "".join(f"<td>{esc(c)}</td>" for c in row)
        trs.append(f"<tr>{tds}</tr>")
    return f"<table><thead><tr>{th}</tr></thead><tbody>{''.join(trs)}</tbody></table>"


def render_issue(it, batch_dir, approved, adopted):
    parts = [f"<h3>{esc(_g(it, 'id', ''))} {esc(_g(it, 'dimension', ''))}</h3>"]
    frames = "、".join(_g(it, "evidence_frames", []) or [])
    meta = [f"部位：{_g(it, 'body_part', '')}", f"时间区间：{_g(it, 'interval', '')}",
            f"证据帧：{frames}", f"充分度：{_g(it, 'evidence_level', '充分')}"]
    if _g(it, "timing", ""):
        meta.append(f"时机 / 反应：{_g(it, 'timing', '')}")
    if _g(it, "consequence", ""):
        meta.append(f"对抗后果：{_g(it, 'consequence', '')}")
    if _g(it, "cause", ""):
        meta.append(f"成因（教练参考）：{_g(it, 'cause', '')}")
    if _g(it, "acceptance", ""):
        meta.append(f"达标检查：{_g(it, 'acceptance', '')}")
    parts.append(f"<p class='meta'>{esc('；'.join(meta))}</p>")
    for label, key in [("画面表现（WHAT）", "observation"), ("对抗后果（SO WHAT）", "consequence"),
                       ("正确前置动作", "standard_action"), ("练习方法", "drill"),
                       ("达标检查", "acceptance")]:
        if _g(it, key, ""):
            parts.append(f"<p><strong>{esc(label)}：</strong>{esc(_g(it, key, ''))}</p>")
    if _g(it, "kid_line", ""):
        parts.append(f"<p class='kid'>给孩子的一句话：{esc(_g(it, 'kid_line'))}</p>")
    card = _g(it, "card", {})
    if _g(card, "file", ""):
        parts.append(figure(batch_dir, _g(card, "file"),
                           f"{_g(it, 'id', '')} 标注截图（{_g(it, 'interval', '')}）",
                           approved, adopted))
    return "".join(parts)


def training_rows(probs):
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


def placeholder_figure(p, batch_dir, approved, adopted):
    fname = _g(p, "file", "")
    if not fname:
        return ""
    if not os.path.isfile(os.path.join(batch_dir, IMG_DIR, fname)):
        return f"<!-- 占位卡图片不存在: {esc(fname)} -->"
    tc = ""
    fm = re.search(r"_(\d+)s", str(_g(p, "frame", "")))
    if fm:
        sec = int(fm.group(1))
        tc = f"[{_g(p, 'video', '')} {sec // 60:02d}:{sec % 60:02d}] "
    label = f"待复核·慢放 {tc}：{_g(p, 'dimension', '')}".strip("：")
    if _g(p, "note", ""):
        label += f"（{_g(p, 'note')}）"
    if approved is not None and fname in approved and not adopted.get(fname, False):
        label += "·待采纳效果图"
    src = f"{IMG_DIR}/{esc(fname)}"
    return (f'<figure><img src="{src}" alt="{esc(label)}" loading="lazy">'
            f'<figcaption>{esc(label)}</figcaption></figure>')


def chapter(title, body, open_default=False):
    attr = " open" if open_default else ""
    return f"<details class='chapter'{attr}><summary>{esc(title)}</summary><div class='chapter-body'>{body}</div></details>"


def render(batch_dir):
    data = load_json(os.path.join(batch_dir, ISSUE_JSON), {}) or {}
    approved, adopted = load_state_cards(batch_dir)
    meta = _g(data, "meta", {})
    issues = _g(data, "issues", []) or []
    checklist = _g(data, "checklist", []) or []
    placeholders = _g(data, "placeholders", []) or []
    pre = _g(meta, "preassessment", {})
    vids = _g(meta, "videos", []) or []
    lights = [i for i in issues if _is_light(i)]
    probs = _sorted_probs(issues)

    # 1 基本信息
    b = []
    if _g(meta, "subject_features", ""):
        b.append(f"<p><strong>对象识别特征：</strong>{esc(_g(meta, 'subject_features'))}</p>")
    if vids:
        b.append("<h2>素材情况</h2><ul>" + "".join(
            bullet(f"{_g(v, 'duration', '—')}s，分辨率 {_g(v, 'resolution', '—')}，帧率 {_g(v, 'fps', '—')}",
                   lead=_g(v, "id", "")) for v in vids) + "</ul>")
    if pre:
        b.append("<h2>前置评估</h2><ul>"
                 + bullet(f"年龄段：{_g(pre, 'age', '—')}　训练阶段：{_g(pre, 'stage', '—')}")
                 + bullet(f"本次重点：{_g(pre, 'focus', '—')}　低龄难度预期：{_g(pre, 'kid_difficulty', '—')}")
                 + "</ul>")
    b.append("<p>复盘口径：对照技术要点逐项核对，只写画面可辨事实；看不清或未出现的动作如实标注，不推测、不硬下结论。</p>")
    b.append(f"<p>复盘规则版本：{esc(load_rule_version())}</p>")
    ch1 = chapter("一、基本信息", "".join(b), open_default=True)

    # 2 总体印象
    b = []
    if issues:
        b.append(f"<p>本场可辨片段中，记录到亮点 {len(lights)} 项、待加强 {len(probs)} 项。</p>")
        high = [i for i in probs if _g(i, "priority", "") == "高"]
        if high:
            focus = "、".join(dict.fromkeys(_g(i, "dimension", "") for i in high if _g(i, "dimension", "")))
            b.append(f"<p>最需优先巩固的方向：{esc(focus)}</p>")
        else:
            b.append("<p>优先巩固方向以技术维度核查表为准。</p>")
    else:
        b.append("<p>本场素材远景 / 遮挡 / 模糊导致可辨维度不足，未形成确定性结论，详见待复核示意帧与受限备注。</p>")
    ch2 = chapter("二、总体印象", "".join(b))

    # 3 分段复盘
    b = []
    ph_by_video = {}
    for p in placeholders:
        ph_by_video.setdefault(_g(p, "video", ""), []).append(p)
    limited_by_video = {}
    for x in (_g(meta, "limited", []) or []):
        lm = re.match(r"视频(\d+)", str(x))
        if lm:
            limited_by_video.setdefault("视频" + lm.group(1), []).append(str(x))

    def seg_block(items, heading=None, ph_items=None, limited_items=None):
        ph_items = ph_items or []
        limited_items = limited_items or []
        out = []
        if heading:
            out.append(f"<h2>{esc(heading)}</h2>")
        if limited_items:
            out.append("<h3>本段受限说明</h3><ul>" + "".join(bullet(x) for x in limited_items) + "</ul>")
        if lights_in := [i for i in items if _is_light(i)]:
            out.append("<h3>可见亮点</h3><ul>")
            for it in lights_in:
                out.append(bullet(_g(it, "observation", ""), lead=f"{_g(it, 'interval', '')} {_g(it, 'dimension', '')}"))
                card = _g(it, "card", {})
                if _g(card, "file", ""):
                    out.append(figure(batch_dir, _g(card, "file"),
                                      f"{_g(it, 'id', '')} 亮点截图（{_g(it, 'interval', '')}）", approved, adopted))
            out.append("</ul>")
        if probs_in := [i for i in items if not _is_light(i)]:
            out.append("<h3>待加强</h3><ul>" + "".join(
                bullet(_g(it, "observation", ""), lead=f"{_g(it, 'interval', '')} {_g(it, 'dimension', '')}")
                for it in probs_in) + "</ul>")
        if ph_items:
            out.append("<h3>待复核示意帧（受限帧，动作细节以原片慢放为准）</h3>")
            out += [placeholder_figure(p, batch_dir, approved, adopted) for p in ph_items]
        if not items:
            out.append("<p>本段素材可辨细节不足，未形成确定性结论；下列清单为待慢放复核方向，不据此下动作结论。</p>")
            out.append("<h3>慢放复核清单（需在原片暂停 / 逐帧确认）</h3><ul>"
                       + "".join(bullet(x) for x in SEGMENT_CHECKLIST) + "</ul>")
            out.append("<h3>居家基础定型练习（低龄可做）</h3><ul>"
                       + "".join(bullet(x) for x in SEGMENT_HOME) + "</ul>")
        return "".join(out)

    if len(vids) >= 2:
        by_video = {}
        for it in issues:
            by_video.setdefault(_video_of(it), []).append(it)
        for v in vids:
            vid = _g(v, "id", "")
            b.append(seg_block(by_video.get(vid, []), heading=vid,
                               ph_items=ph_by_video.get(vid, []),
                               limited_items=limited_by_video.get(vid, [])))
    else:
        first_id = _g(vids[0], "id", "") if vids else ""
        b.append(seg_block(issues, ph_items=placeholders,
                           limited_items=limited_by_video.get(first_id, [])))
    limited = _g(meta, "limited", []) or []
    if limited:
        b.append("<h2>受限说明（汇总）</h2><ul>" + "".join(bullet(x) for x in limited) + "</ul>")
    ch3 = chapter("三、分段复盘", "".join(b))

    # 4 跨段共性
    b = []
    if len(vids) >= 2:
        if lights:
            b.append("<h3>反复出现的优点</h3><ul>" + "".join(
                bullet(_g(it, "observation", ""), lead=f"{_g(it, 'interval', '')} {_g(it, 'dimension', '')}")
                for it in lights) + "</ul>")
        else:
            b.append("<h3>反复出现的优点</h3><p>本批无证据充分的亮点条目，未跨段归纳优点；待慢放复核后补充。</p>")
        if probs:
            b.append("<h3>反复出现的待加强项</h3><ul>" + "".join(
                bullet(_g(it, "observation", ""), lead=f"{_g(it, 'interval', '')} {_g(it, 'dimension', '')}")
                for it in probs) + "</ul>")
        else:
            b.append("<h3>反复出现的待加强项</h3><p>本批无证据充分的待加强条目，未跨段归纳问题；待慢放复核后补充。</p>")
        slow = [i for i in issues if ("不足" in str(_g(i, "evidence_level", "")) or "未观察" in str(_g(i, "evidence_level", "")))]
        if slow:
            b.append("<h3>需慢放复核</h3><ul>" + "".join(
                bullet(_g(i, "evidence_level", ""), lead=_g(i, "interval", "")) for i in slow) + "</ul>")
        else:
            b.append("<h3>需慢放复核</h3><p>九维度中多数为证据不足·建议慢放复核，出拳回收、防守反应为本次未观察到；逐项状态见第五部分技术维度核查表，不跨段下结论。</p>")
    ch4 = chapter("四、跨段共性归纳", "".join(b))

    # 5 核查表
    cl_map = {_g(c, "dimension"): c for c in checklist}
    rows = []
    for dim in CHECKLIST_DIMS:
        c = cl_map.get(dim)
        if c:
            rows.append([dim, _g(c, "status", ""), _g(c, "interval", ""),
                         _g(c, "evidence_level", ""), _g(c, "note", "")])
        else:
            rows.append([dim, "本次未观察到", "", "", "本批素材未出现或未可辨该维度动作"])
    ch5 = chapter("五、技术维度核查表", table_html(["技术维度", "状态", "依据时间码", "证据充分度", "备注"], rows))

    # 6 待改进点
    b = []
    if not probs:
        b.append("<p>本场未形成证据充分的待改进结论；待慢放复核后再列具体纠正。待复核示意帧已在第三部分分段复盘配图。</p>")
    for it in probs:
        b.append(render_issue(it, batch_dir, approved, adopted))
    ch6 = chapter("六、待改进点（按优先级）", "".join(b))

    # 7 训练建议
    ch7 = chapter("七、下一阶段训练建议", table_html(TRAINING_HEADERS, training_rows(probs)))

    # 8 进步跟踪
    ch8 = chapter("八、进步跟踪", "<p>本场为首场复盘，暂无前后对照；下次复盘先核对上一阶段达标项是否保持。</p>")

    # 9 受限与备注
    b = []
    if limited:
        b.append("<ul>" + "".join(bullet(x) for x in limited) + "</ul>")
    cleanup = _g(meta, "cleanup", {}) or {}
    bg_removed = bool(_g(cleanup, "background_removed", False))
    bg_faded = bool(_g(cleanup, "background_faded", False))
    subj_enh = bool(_g(cleanup, "subject_enhanced", True))
    inpaint = bool(_g(cleanup, "generative_inpaint", False))
    if bg_removed or bg_faded:
        parts = []
        if bg_removed:
            parts.append("背景场边人员、杂物与围栏残留已生成式移除")
        if bg_faded:
            parts.append("背景做了程序化压淡（降饱和、轻模糊、略压暗）")
        b.append(f"<p>修图与清理边界：{esc('；'.join(parts))}，远景沙袋保留作环境；背景配色未更换，主体轮廓与清晰度未受清理损伤。</p>")
    else:
        b.append("<p>修图与清理边界：背景场边人员、教练、货架护具堆与沙袋保留在画面中，未做生成式移除，也未做背景压淡；背景配色未更换，主体轮廓与清晰度未受清理损伤。</p>")
    _enh = "主体做局部对比度与轮廓锐化。" if subj_enh else "主体未做局部增强。"
    if inpaint:
        b.append(f"<p>双方头盔、护胸、护腿与出拳手臂完整入镜、动作清晰可辨；{esc(_enh)}"
                 "出拳拳套、起腿小腿等运动部位保留源帧固有拖影。被遮挡区域为生成式自然补全，站姿 / 配色 / 肢体属存疑，细微动作与配色以原片慢放为准，不据此编造结论。</p>")
    else:
        b.append(f"<p>双方头盔、护胸、护腿与出拳手臂完整入镜；{esc(_enh)}"
                 "出拳拳套、起腿小腿等运动部位保留源帧固有拖影。本批未做 AI 补像素与生成式补全，看不清的手位、拳路以原片慢放为准，不据此编造结论。</p>")
    if _g(cleanup, "note", ""):
        b.append(f"<p>清理说明：{esc(_g(cleanup, 'note'))}</p>")
    b.append("<p>本报告为训练技术复盘，不构成医疗 / 损伤判断；身体不适或疼痛请咨询专业医师。</p>")
    ch9 = chapter("九、观察受限与备注", "".join(b))

    title = "搏击实战复盘报告"
    sub = "；".join(f"{_g(v, 'id', '')} {_g(v, 'duration', '—')}s" for v in vids) or "本批素材"
    head = (
        "<style>"
        "body{font-family:-apple-system,'PingFang SC','Microsoft YaHei',sans-serif;max-width:960px;margin:0 auto;padding:24px;color:#1a1a1a;line-height:1.65;}"
        "h1{font-size:22px;text-align:center;}h2{font-size:16px;margin-top:18px;}h3{font-size:14px;margin-top:12px;}"
        "details.chapter{border:1px solid #e5e5e5;border-radius:10px;margin:12px 0;padding:0 16px;background:#fff;}"
        "details.chapter summary{cursor:pointer;font-weight:600;font-size:16px;padding:14px 0;}"
        ".chapter-body{padding-bottom:14px;}figure{margin:12px 0;text-align:center;}img{max-width:100%;border-radius:8px;}"
        "figcaption{font-size:12px;color:#555;margin-top:6px;}table{border-collapse:collapse;width:100%;font-size:13px;margin:10px 0;}"
        "th,td{border:1px solid #ddd;padding:6px 8px;vertical-align:top;}th{background:#f2f2f2;}ul{margin:6px 0;}"
        ".meta{color:#444;font-size:13px;}.kid{color:#2a6;font-size:13px;}"
        "</style>"
    )
    html_doc = (
        f"<!doctype html><html lang='zh-CN'><head><meta charset='utf-8'>"
        f"<meta name='viewport' content='width=device-width,initial-scale=1'>"
        f"<title>{esc(title)}</title>{head}</head><body>"
        f"<h1>{esc(title)}</h1><p class='meta' style='text-align:center;'>批次：{esc(_g(meta, 'batch', '未命名'))}　{esc(sub)}</p>"
        f"{ch1}{ch2}{ch3}{ch4}{ch5}{ch6}{ch7}{ch8}{ch9}"
        "</body></html>"
    )
    return html_doc


def main():
    ap = argparse.ArgumentParser(description="生成同源可折叠 HTML 复盘报告")
    ap.add_argument("batch_dir", help="批次产物目录")
    args = ap.parse_args()
    batch_dir = os.path.abspath(args.batch_dir)
    if not os.path.isdir(batch_dir):
        print(f"[FAIL] 批次目录不存在: {batch_dir}")
        return 1

    batch_name = os.path.basename(batch_dir)
    out_name = f"复盘报告-{batch_name}.html"
    out_path = os.path.join(batch_dir, out_name)
    try:
        doc = render(batch_dir)
        with open(out_path, "w", encoding="utf-8") as f:
            f.write(doc)
        print(f"[ok] HTML 已写入 {out_name}（九章折叠，图片相对路径 {IMG_DIR}/）")
    except Exception as e:  # noqa: BLE001
        print(f"[WARN] HTML 生成失败（不影响 docx 主交付）: {type(e).__name__}: {e}")
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
