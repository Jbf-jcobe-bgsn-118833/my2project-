#!/usr/bin/env python3
"""
复盘标注截图模板。
流程: 底图统一缩放到宽 BASE_WIDTH(1600) -> (可选)背景压淡 -> (可选)主体轻锐化 -> 网格定位 -> 按 CARDS 配置画红圈/绿箭头/标签/时间码。
运行前:
  1. 把清理后的干净底图放到 SRC_DIR, 在 CARDS 里填 src / red / arrow / label / chip / lines。
  2. 字体在候选列表中按存在性自动回退; 换环境如仍缺中文字体, 改 FONT_CANDIDATES。
  3. 坐标系基于宽 BASE_WIDTH 的底图; 换图后先在网格上定位, 不要直接照搬旧坐标。
  4. 脚本会自动把非基准宽的底图按比例缩放到基准宽; 修图后人物站位微调, 坐标仍需在新网格复核。
取景与避让口径:
  - 双方头盔/护胸/护腿/出拳手臂完整入镜, 动作清晰可辨; 主角高度竖屏目标 ≥50%、横屏完整优先; 放大不切护具, 不裁成竖长条(宽高比 4:3 上下)。
  - 标签落位: 正下方 -> 右下 -> 左下 -> 上方背景横条; 不压双方头盔/躯干/拳套/护腿, 不插两人中间;
    先画主体外接框, 标签落框外空白; 标签与队员轮廓留 LABEL_MARGIN 安全边距不贴边, 标签之间不叠压; 字号随基准宽等比不缩。
  - 背景人员 / 锥桶 / 货架 / 护具堆 / 座椅 / 围栏杂物移除或压淡, 远景沙袋保留作环境; 只留干净场地与双方主体; 主体轻锐化不出白边假线条, 不损伤主体轮廓; 护具配色与动作不改。
  - 合格/反例对照见 common/examples/README.md。
文案口径:
  - 标签用 7 岁能听懂的正向短句, 一次一个要点; 专业词按 technical-checklist 对照表转孩子话。
  - 三类卡模板: 亮点卡单行"亮点：…"; 问题卡两行"当前问题：… + 正确做法：…"; 占位卡两行"待复核：… + 正确做法：…"(不下定论, 不写错误/不足)。
自检: python3 -m py_compile annotate_cards.py
"""
import math
import os
from PIL import Image, ImageDraw, ImageFont, ImageFilter, ImageEnhance

# ===== 配置区: 按当前任务修改 =====
BASE_WIDTH = 1600              # 底图基准宽(px), 对齐闸门 min_width_px ≥1600; 输出 PNG 高质量
SRC_DIR = "clean1200"          # 修图后的干净底图目录(目录名沿用历史批次)
OUT_DIR = "标注截图"            # 输出目录

# 中文字体候选: (路径, ttc 子字体索引); 按顺序取第一个存在的。
FONT_CANDIDATES = [
    ("/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc", 2),   # Linux
    ("/System/Library/Fonts/STHeiti Medium.ttc", 0),              # macOS
    ("/System/Library/Fonts/STHeiti Light.ttc", 0),              # macOS 备用
]
_font_hit = next(((p, i) for p, i in FONT_CANDIDATES if os.path.exists(p)), None)
if _font_hit is None:
    # 字体全缺时给明确提示，避免 PIL 抛晦涩的 truetype 异常；仍回退首路径，由调用方按提示补字体
    print("[WARN] 未找到可用中文字体候选: " + "; ".join(p for p, _ in FONT_CANDIDATES))
    print("       请在 FONT_CANDIDATES 配置本机中文字体路径，否则标注文字可能无法渲染。")
    FONT_PATH, FONT_INDEX = FONT_CANDIDATES[0]
else:
    FONT_PATH, FONT_INDEX = _font_hit

FONT_SIZE = 36           # 1600 宽基准约 36–38pt; 随 BASE_WIDTH 等比
LINE_H = 50
PAD = 21                 # 标签文字内边距
LABEL_MARGIN = 14        # 标签外框到队员轮廓的安全边距(12–16px@1600 基准, 取中值 14), 定位时在主体外接框外留此距离；与闸门 label_margin_px 同源
EXPAND_H_MIN, EXPAND_H_MAX = 0.20, 0.50   # 横向(左右,按框宽)外扩硬区间; 越界由 crop_to_subject 回调到最近边界, 与闸门横向区间同源
EXPAND_V_MIN, EXPAND_V_MAX = 0.20, 0.30   # 纵向(上、下各边,按框高)外扩硬区间; 上下各留 20%~30%
EXPAND_MIN, EXPAND_MAX = EXPAND_H_MIN, EXPAND_H_MAX   # 旧别名(横向), 兼容外部引用

RED = (224, 48, 48)
GREEN = (46, 158, 68)
DARK = (26, 26, 26)
LABEL_BG = (255, 255, 255)
LABEL_BORDER = (200, 200, 200)
BAND_COLOR = (216, 216, 216)   # 底部留白带底色(接近地面浅灰)

# 每张卡片字段:
#   src:   底图文件名(不含后缀), 位于 SRC_DIR
#   out:   输出文件名(不含后缀), 可省略, 缺省用 src
#   red:   红圈 bbox (x1,y1,x2,y2), 亮点卡省略
#   arrow: (起点(x,y), 终点(x,y))
#   label: (左上 x, 左上 y, 宽度); 可省略, 省略时按 subject_boxes 双框自动落位(避让→留白带兜底)
#   subject_boxes: 可选, 双方主体 bbox 列表, 供自动落位避让判断; 缺省回退 bg_boxes
#   chip:  (x, y); chip_text: "视频1 00:13"
#   lines: 标签文字列表; 问题卡两行(当前问题/正确做法), 亮点卡一行(亮点), 占位卡两行(待复核/正确做法)
#   bg_boxes: 可选, 双方主体 bbox 列表, 框外背景压淡(见 fade_background)
#   sharp_boxes: 可选, 双方主体 bbox 列表, 框内主体轻锐化(见 sharpen_subject)
#   crop_boxes: 可选, 双方主体 bbox 列表(原图坐标), 先按外接框裁剪取景(见 crop_to_subject);
#               裁剪后 red/arrow/label/subject_boxes 等坐标须在裁剪后图网格上重新定位, 不可照搬原图坐标
#   可选元数据(不参与绘制, 供报告条目对应):
#   body_part: 身体部位; interval: 时间区间; evidence: 证据帧文件名;
#   timing: 时机/反应; cause: 成因(教练参考, 不进标签)
#   一条标签只承载一条首选纠正; 备选纠正、成因留在报告正文。
CARDS = [
    {
        "src": "example",
        "red": (560, 490, 800, 610),
        "arrow": ((500, 380), (780, 430)),
        "label": (300, 80, 380),
        "chip": (1060, 20), "chip_text": "视频1 00:13",
        "body_part": "后手 / 下巴", "interval": "视频1 00:13–00:14", "evidence": "example.jpg",
        "timing": "出拳后未及时回防", "cause": "习惯，站位偏远（教练参考）",
        "lines": [
            "当前问题：手套停在胸腹前、位置偏低，下巴与脸颊暴露。",
            "正确做法：后手贴住下巴侧前方，前手抬起护住脸颊，肘贴身、下巴微收。",
        ],
    },
]

# 参照样例: 历史两段实战录像产出的 6 张复盘卡(旧 1200 基准坐标)。
# 换视频后仅作格式与写法参照; 基准宽已升到 BASE_WIDTH=1600, 坐标必须在新图网格上重新定位, 不可照搬。
CARDS_EXAMPLE = [
    {
        "src": "v1_26", "out": "05_亮点主动出拳_视频1-00-26",
        "arrow": ((560, 430), (410, 500)),
        "label": (620, 60, 520), "chip": (20, 20), "chip_text": "视频1 00:26",
        "lines": ["亮点：近距离主动上前出拳，进攻意愿积极；出拳后注意立即收回护架。"],
    },
    {
        "src": "v2_31", "out": "04_亮点抱架到位_视频2-00-31",
        "arrow": ((450, 350), (605, 445)),
        "label": (380, 60, 340), "chip": (1060, 20), "chip_text": "视频2 00:31",
        "lines": ["亮点：手套抬到脸颊与胸前方，侧身站位、肘部贴身，是值得保持的抱架姿势。"],
    },
    {
        "src": "v1_13", "out": "01_抱架偏低_视频1-00-13",
        "red": (540, 470, 820, 620), "arrow": ((500, 380), (780, 430)),
        "label": (300, 80, 380), "chip": (1060, 20), "chip_text": "视频1 00:13",
        "lines": [
            "当前问题：手套停在胸腹前、位置偏低，下巴与脸颊暴露，出拳后没有及时收回护架。",
            "正确做法：后手贴住下巴侧前方，前手抬起护住脸颊，肘贴身、下巴微收，打完立刻回到抱架。",
        ],
    },
    {
        "src": "v2_07", "out": "06_对拳手低_视频2-00-07",
        "red": (420, 280, 640, 510), "arrow": ((800, 300), (660, 300)),
        "label": (800, 100, 360), "chip": (20, 20), "chip_text": "视频2 00:07",
        "lines": [
            "当前问题：互换拳时双手伸在身前、回收慢，脸部护架松。",
            "正确做法：每打完一拳后手立刻回到脸前，护住下巴与肋侧，再准备下一次进攻。",
        ],
    },
    {
        "src": "v2_76", "out": "02_前倾掉手_视频2-01-16",
        "red": (400, 440, 620, 580), "arrow": ((700, 330), (500, 380)),
        "label": (720, 120, 380), "chip": (20, 20), "chip_text": "视频2 01:16",
        "lines": [
            "当前问题：上身前倾压进对手、双手偏低，重心靠前，防守空档大。",
            "正确做法：先屈髋屈膝稳住重心，双手回到脸前，保持距离再出拳，不把身体直接送进拳路。",
        ],
    },
    {
        "src": "v2_49", "out": "03_站姿偏直_横向少_视频2-00-49",
        "red": (440, 520, 660, 700), "arrow": ((720, 430), (540, 500)),
        "label": (720, 100, 380), "chip": (20, 20), "chip_text": "视频2 00:49",
        "lines": [
            "当前问题：双腿较直、重心偏高，前后进退多、左右环绕换角度少。",
            "正确做法：膝盖微弯、重心落在前脚掌，用小步滑步向左、右环绕对手，保持距离，不正面硬顶。",
        ],
    },
]
# ===== 配置区结束 =====


# 成卡分组 → 底图来源目录映射（与 issue-batch.placeholders[].group 对应）。
# 云端擦除回灌帧 / 受限示意帧取云端目录；本地兜底 / 极远景占位帧取本地定稿目录。
CLOUD_GROUPS = {"云端新清", "受限示意"}


def resolve_group_source(group, frame, cloud_dir, local_dir):
    """按分组解析底图来源，返回 (目录, 底图 stem)；找不到返回 (None, None)。

    group 取台账 placeholders[].group：
      - 云端新清 / 受限示意 → cloud_dir/<frame 去后缀>_cloud.jpg
      - 本地兜底 / 极远景占位 → local_dir/<frame>
    批次脚本按本函数分流，避免每批重写目录映射；未知组名回落本地目录兜底。
    """
    stem = os.path.splitext(os.path.basename(frame))[0]
    if group in CLOUD_GROUPS:
        cloud_stem = stem + "_cloud"
        if os.path.isfile(os.path.join(cloud_dir, cloud_stem + ".jpg")):
            return cloud_dir, cloud_stem
        return None, None
    local_stem = stem
    if os.path.isfile(os.path.join(local_dir, local_stem + ".jpg")):
        return local_dir, local_stem
    return None, None


def load_font(size):
    return ImageFont.truetype(FONT_PATH, size, index=FONT_INDEX)


def fade_background(im, boxes, sat=0.45, bright=0.82, blur=11, feather=12):
    """背景压淡兜底、突出双方（生成式移除背景人员与杂物不可用时使用）。boxes 为双方主体 bbox 列表 [(x1,y1,x2,y2), ...]。
    框内保持清晰；框外降饱和、轻模糊、略压暗；mask 羽化避免硬边。纯 PIL 实现。"""
    bg = im.filter(ImageFilter.GaussianBlur(blur))
    bg = ImageEnhance.Color(bg).enhance(sat)
    bg = ImageEnhance.Brightness(bg).enhance(bright)
    mask = Image.new("L", im.size, 0)
    md = ImageDraw.Draw(mask)
    for b in boxes:
        md.rectangle(b, fill=255)
    mask = mask.filter(ImageFilter.GaussianBlur(feather))
    return Image.composite(im, bg, mask)


def sharpen_subject(im, boxes, radius=1.5, percent=140, threshold=3, feather=10):
    """主体局部对比度 + 轮廓锐化、突出动作轮廓。boxes 为双方主体 bbox 列表 [(x1,y1,x2,y2), ...]。
    框内先轻微提对比度(约1.10)再 UnsharpMask; 框外保持; mask 羽化避免硬边。纯 PIL。
    强度上限: 不产生白边假线条、不改护具颜色、不重塑肢体; 失真信号命中整张重生 / 换帧, 二次重生仍不通过才退回裁剪底图。"""
    base = ImageEnhance.Contrast(im).enhance(1.10)
    sharp = base.filter(ImageFilter.UnsharpMask(radius=radius, percent=percent, threshold=threshold))
    mask = Image.new("L", im.size, 0)
    md = ImageDraw.Draw(mask)
    for b in boxes:
        md.rectangle(b, fill=255)
    mask = mask.filter(ImageFilter.GaussianBlur(feather))
    return Image.composite(sharp, base, mask)


def _clamp_expand(value, lo, hi, default=0.35):
    try:
        e = float(value)
    except (TypeError, ValueError):
        return default
    return min(hi, max(lo, e))


def clamp_h(expand):
    """横向(左右,按框宽)外扩钳制到 20%~50%；越界回调最近边界，非数值回退中值 0.35，不抛错。"""
    return _clamp_expand(expand, EXPAND_H_MIN, EXPAND_H_MAX)


def clamp_v(expand):
    """纵向(上下各边,按框高)外扩钳制到 20%~30%；越界回调最近边界，非数值回退中值 0.35，不抛错。"""
    return _clamp_expand(expand, EXPAND_V_MIN, EXPAND_V_MAX)


def clamp_expand(expand):
    """旧入口兼容：按横向区间钳制。"""
    return clamp_h(expand)


def crop_to_subject(im, boxes, expand=0.25, expand_h=None, expand_v=None, ratio_min=0.75, ratio_max=1.33):
    """按双方外接框外扩裁剪取景，突出双方主体。

    boxes: 双方主体 bbox 列表 [(x1,y1,x2,y2), ...]，坐标系为传入原图。
    expand_h / expand_v: 横向(按框宽 20%~50%) / 纵向(上、下各按框高 20%~30%) 外扩比例；
            缺省回退旧参数 expand；传入越界值分别钳制到最近边界，实际采用值见返回流程登记。
    ratio_min / ratio_max: 输出宽高比(w/h)约束，默认 3:4 ~ 4:3，不留竖长条。
    裁剪后仍把头盔到脚靴、出拳手臂完整留在框内；边界不越出原图。
    boxes 为空时原样返回。
    返回 (cropped, crop_box)：crop_box 为原图坐标下最终裁剪框 [x1,y1,x2,y2]，
    供调用方把主体 / 背景 / 锐化框从原图坐标换算到裁剪后网格；无裁剪时为 None。
    """
    expand_h = clamp_h(expand_h if expand_h is not None else expand)
    expand_v = clamp_v(expand_v if expand_v is not None else expand)
    if not boxes:
        return im, None
    W, H = im.size
    x1 = min(b[0] for b in boxes)
    y1 = min(b[1] for b in boxes)
    x2 = max(b[2] for b in boxes)
    y2 = max(b[3] for b in boxes)
    bw, bh = x2 - x1, y2 - y1
    ex, ey = int(bw * expand_h), int(bh * expand_v)
    x1, y1 = max(0, x1 - ex), max(0, y1 - ey)
    x2, y2 = min(W, x2 + ex), min(H, y2 + ey)

    cw, ch = x2 - x1, y2 - y1
    r = cw / ch
    if r < ratio_min:  # 偏窄：左右补宽，补不下则接受现状
        need = int(ch * ratio_min)
        pad = (need - cw) // 2
        x1 = max(0, x1 - pad)
        x2 = min(W, x2 + pad)
    elif r > ratio_max:  # 偏宽：上下补高
        need = int(cw / ratio_max)
        pad = (need - ch) // 2
        y1 = max(0, y1 - pad)
        y2 = min(H, y2 + pad)
    return im.crop((x1, y1, x2, y2)), [x1, y1, x2, y2]


def _shift_scale_box(box, origin, scale, W, H):
    """把原图坐标框换算到裁剪后再归一化缩放的网格；origin=[ox1,oy1,x2,y2] 取左上，越界钳制到图内。"""
    if not box:
        return None
    ox1, oy1 = origin[0], origin[1]
    x1 = round((box[0] - ox1) * scale)
    y1 = round((box[1] - oy1) * scale)
    x2 = round((box[2] - ox1) * scale)
    y2 = round((box[3] - oy1) * scale)
    return [max(0, x1), max(0, y1), min(W, x2), min(H, y2)]


def wrap_text(draw, text, font, max_w):
    lines, cur = [], ""
    for ch in text:
        trial = cur + ch
        if draw.textlength(trial, font=font) <= max_w:
            cur = trial
        else:
            lines.append(cur)
            cur = ch
    if cur:
        lines.append(cur)
    return lines


def _rects_overlap(a, b, margin=0):
    """两矩形是否相交（含安全边距 margin）。"""
    return not (a[2] <= b[0] + margin or b[2] <= a[0] - margin
                or a[3] <= b[1] + margin or b[3] <= a[1] - margin)


def auto_label_position(subjects, lw, lh, W, H, margin=LABEL_MARGIN):
    """标签按双主体框自动落位，优先级 正下方 → 右下 → 左下 → 正上方 → 底部留白带。

    subjects: 双方主体 bbox 列表 [(x1,y1,x2,y2), ...]。
    返回 (lx, ly, band)；band=True 时标签落底部留白带、不压主体。
    非 band 候选与任一主体框（含安全边距）相交即换下一处；四处都不合规才走留白带。
    """
    pad = 24
    cands = [
        ((W - lw) // 2, H - lh - pad, False),  # 正下方居中
        (W - lw - pad, H - lh - pad, False),   # 右下
        (pad, H - lh - pad, False),            # 左下
        ((W - lw) // 2, pad, False),           # 正上方
    ]
    for x, y, band in cands:
        rect = (x, y, x + lw, y + lh)
        if not any(_rects_overlap(rect, s, margin) for s in subjects):
            return x, y, band
    band_h = lh + 48
    return (W - lw) // 2, H + (band_h - lh) // 2, True


def draw_arrow(draw, p1, p2, color, width=6):
    draw.line([p1, p2], fill=color, width=width)
    ang = math.atan2(p2[1] - p1[1], p2[0] - p1[0])
    head_len, head_w = 18, 10
    a1 = ang + math.pi - math.radians(30)
    a2 = ang + math.pi + math.radians(30)
    p3 = (p2[0] + head_len * math.cos(a1), p2[1] + head_len * math.sin(a1))
    p4 = (p2[0] + head_len * math.cos(a2), p2[1] + head_len * math.sin(a2))
    draw.polygon([p2, p3, p4], fill=color)


def render_card(cfg):
    im = Image.open(os.path.join(SRC_DIR, cfg["src"] + ".jpg")).convert("RGB")
    # 可选: 先按双方外接框裁剪取景(裁掉顶部顶棚/彩旗、下方空地面等无关空间), 坐标为原图坐标
    crop_box = None
    if "crop_boxes" in cfg:
        used_h = clamp_h(cfg.get("crop_expand_h", cfg.get("crop_expand", 0.25)))
        used_v = clamp_v(cfg.get("crop_expand_v", cfg.get("crop_expand", 0.25)))
        im, crop_box = crop_to_subject(im, cfg["crop_boxes"], expand_h=used_h, expand_v=used_v)
        cfg["crop_expand_h_used"] = used_h   # 横向实际采用值(钳制后), 供批次登记 expand_h 溯源
        cfg["crop_expand_v_used"] = used_v   # 纵向实际采用值(钳制后), 供批次登记 expand_v 溯源
        cfg["crop_expand_used"] = used_h     # 旧字段兼容: 回填横向值
    # 尺寸归一化: 非基准宽按比例缩放到 BASE_WIDTH, 高度随原比例
    if im.width != BASE_WIDTH:
        h = round(im.height * BASE_WIDTH / im.width)
        im = im.resize((BASE_WIDTH, h), Image.LANCZOS)
    # 紧裁后把各主体框从原图坐标换算到裁剪+归一化后的网格; 非紧裁路径沿用调用方外部换算, 不动
    if crop_box is not None:
        scale = BASE_WIDTH / (crop_box[2] - crop_box[0])
        nh = im.height
        for key in ("crop_boxes", "bg_boxes", "sharp_boxes", "subject_boxes"):
            if key in cfg and cfg[key]:
                cfg[key] = [_shift_scale_box(b, crop_box, scale, BASE_WIDTH, nh) for b in cfg[key]]
    # 可选: 背景压淡, 突出双方主体框内人物; 档位可按 cfg 透传, 缺省走默认值
    if "bg_boxes" in cfg:
        im = fade_background(im, cfg["bg_boxes"],
            sat=cfg.get("fade_sat", 0.45), bright=cfg.get("fade_bright", 0.82),
            blur=cfg.get("fade_blur", 11), feather=cfg.get("fade_feather", 12))
    # 可选: 主体轻锐化, 突出动作轮廓(强度上限见 sharpen_subject)
    if "sharp_boxes" in cfg:
        im = sharpen_subject(im, cfg["sharp_boxes"])
    d = ImageDraw.Draw(im)
    font = load_font(FONT_SIZE)
    chip_font = load_font(26)

    if "red" in cfg:
        d.ellipse(cfg["red"], outline=RED, width=6)
    if "arrow" in cfg:
        draw_arrow(d, cfg["arrow"][0], cfg["arrow"][1], GREEN)

    lw = cfg["label"][2] if "label" in cfg else 420
    wrapped = []
    for ln in cfg["lines"]:
        wrapped += wrap_text(d, ln, font, lw - PAD * 2)
    lh = PAD * 2 + LINE_H * len(wrapped)
    subjects = cfg.get("subject_boxes") or cfg.get("bg_boxes") or []
    w0, h0 = im.size
    if "label" in cfg:
        lx, ly, _ = cfg["label"]
        band = bool(cfg.get("band"))
    else:
        # 未手填标签坐标：按双主体框自动落位，不合规处走底部留白带
        lx, ly, band = auto_label_position(subjects, lw, lh, w0, h0)
    # 底部留白带: 标签落拼接的空白带内, 不压队员; 白带高度按行数自适应, 标签居中
    if band:
        band_h = lh + 48
        canvas = Image.new("RGB", (w0, h0 + band_h), BAND_COLOR)
        canvas.paste(im, (0, 0))
        im = canvas
        d = ImageDraw.Draw(im)
        lx = (w0 - lw) // 2
        ly = h0 + (band_h - lh) // 2
    d.rounded_rectangle([lx, ly, lx + lw, ly + lh], radius=14,
                        fill=LABEL_BG, outline=LABEL_BORDER, width=2)
    ty = ly + PAD
    for ln in wrapped:
        d.text((lx + PAD, ty), ln, font=font, fill=DARK)
        ty += LINE_H

    cx, cy = cfg["chip"]
    cw = int(d.textlength(cfg["chip_text"], font=chip_font)) + 24
    d.rounded_rectangle([cx, cy, cx + cw, cy + 34], radius=10, fill=(0, 0, 0))
    d.text((cx + 12, cy + 6), cfg["chip_text"], font=chip_font, fill=(255, 220, 60))

    os.makedirs(OUT_DIR, exist_ok=True)
    out_name = cfg.get("out", cfg["src"])
    # 默认 PNG 高质量; 若交付 JPG, 单卡不低于 500KB、quality≥92
    im.save(os.path.join(OUT_DIR, out_name + ".png"), optimize=True)
    print("saved", out_name)


if __name__ == "__main__":
    # 新任务用 CARDS; 想复现本次样例可把下一行换成 CARDS_EXAMPLE。
    for card in CARDS:
        render_card(card)
