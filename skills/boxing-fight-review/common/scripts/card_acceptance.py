#!/usr/bin/env python3
"""
逐张六点验收台账（节点三 L1 回填 + L2 留痕位）。

用途：把节点三每张成卡对照六点成图标准（取景外扩 / 双方完整 / 正面无遮挡 /
文字避让 / 核心要素与残留 / 清晰完整）落成结构化台账 `card-acceptance.json`，
补 check_gate.py 不覆盖的"逐张逐项留痕"：L1 可判项由脚本自动回填，L2 视觉项
（正面遮挡、人员杂物残留、完整度 / 清晰度视觉复核）留"未核验"占位，L2-local
本地视角初核（或人工复核）后回填 PASS / WARN / FAIL，脚本重跑不覆盖已有 L2 / L3 判定。

六点编号与 `common/references/acceptance-rubric.md` 六点成图必过对照表一致：
  1 取景外扩 20%~50%（贴边余量 / 占比 / 原生高）
  2 双方完整清晰（主体框存在 / 贴边；完整度视觉归 L2）
  3 正面无遮挡（纯 L2 视觉复核）
  4 文字避让不压人（标签超界 / 重叠 / 边距；落位视觉归 L2）
  5 保留核心要素 / 去人员杂物（纯 L2 视觉复核）
  6 清晰完整（底图宽 / 大小 / 白边；清晰度视觉归 L2）

状态枚举：PASS / WARN / FAIL / 未核验（未核验 ≠ 通过）。
判定层：L1 脚本客观硬判；L2 人工规则复核；L3 用户拍板。

收尾判定（--stage 3 收尾口径）：
  - 任一项 FAIL → 阻断交付 / 进入下一节点，退出码 1；
  - 无 FAIL 但仍有"未核验"项 → 不放行，退出码 2（补跑 L2 复核后再判）；
  - 仅 PASS / WARN → 放行，退出码 0。

用法：
    python3 card_acceptance.py <批次目录> [--round N] [--json-only]
    --round N   返工轮次（缺省沿用台账现有轮次，首轮记 1）
    --json-only 只写 card-acceptance.json，不生成 acceptance-report.md

边界：
  - 不接检测模型；正面遮挡 / 残留 / 完整 / 清晰的视觉判定归 L2（L2-local 本地视角初核，存疑不升 PASS）；
  - 只回填 issue-batch.json 已登记的成卡；台账缺记录的卡记未核验并在报告列出；
  - 素材原生分辨率受限（≤1280px）时，宽度 / 大小 / 占比缺口归 WARN，不判 FAIL。

自检: python3 -m py_compile card_acceptance.py
"""
import argparse
import json
import os
import sys
from datetime import datetime

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, _HERE)
import check_gate as gate  # noqa: E402  复用 CONFIG 阈值与纯函数

# 六点标准（编号 / 名称 / L1 可判范围 / L2 视觉范围）
POINTS = {
    "1": {
        "name": "取景外扩20%~50%",
        "l1": "主体框贴边余量、主角高度占比、原生像素高度",
        "l2": "外扩留白方向与比例、无关空间裁切",
    },
    "2": {
        "name": "双方完整清晰",
        "l1": "结论卡双方框存在、主体框贴边",
        "l2": "头盔到脚靴 / 出拳手臂完整、肢体形态与数量",
    },
    "3": {
        "name": "正面无遮挡",
        "l1": "无（脚本不识别正面遮挡）",
        "l2": "正面不被另一人 / 柱架 / 器材 / 压人绳遮挡，遮挡已移除或换帧",
    },
    "4": {
        "name": "文字避让不压人",
        "l1": "标签超界、与主体框重叠、安全边距",
        "l2": "标签落位（底部 / 右下 / 左下）、不插两人夹空",
    },
    "5": {
        "name": "保留核心要素 / 去人员杂物",
        "l1": "无（脚本不识别人员 / 杂物残留）",
        "l2": "保留双方 / 场地 / 擂台 / 沙袋；其他人员 / 锥桶 / 杂物 / 货架已移除或压淡",
    },
    "6": {
        "name": "清晰完整",
        "l1": "底图宽、JPG 大小、边缘白边 / 接缝",
        "l2": "主体清晰不虚糊、无运动拖影硬留",
    },
}

STATUS_PASS, STATUS_WARN, STATUS_FAIL, STATUS_PENDING = "PASS", "WARN", "FAIL", "未核验"
L1, L2, L3 = "L1", "L2", "L3"
CARD_DIR = gate.CONFIG["card_dir"]
JSON_NAME = gate.CONFIG["json_name"]
ACCEPT_FILE = "card-acceptance.json"
REPORT_MD = "acceptance-report.md"


def load_json(path, default=None):
    if not os.path.exists(path):
        return default
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except json.JSONDecodeError:
        return default


def collect_cards(data):
    """从 issues.card 与 placeholders 统一归集成卡登记项。"""
    cards = []
    for it in (data or {}).get("issues", []):
        card = it.get("card") or {}
        cf = card.get("file")
        if not cf:
            continue
        cards.append({
            "file": cf, "role": card.get("role", "conclusion"),
            "video": gate.video_no(it.get("interval")) and f"视频{gate.video_no(it.get('interval'))}",
            "sb": card.get("subject_box"), "ob": card.get("opponent_box"),
            "lb": card.get("label_box"), "raw_h": card.get("raw_height"),
            "native_h": card.get("native_height"), "kind": card.get("kind"),
            "lines": card.get("lines"), "has_red": card.get("has_red"),
            "has_arrow": card.get("has_arrow"), "source": "issue",
        })
    for ph in (data or {}).get("placeholders", []):
        cf = ph.get("file")
        if not cf:
            continue
        cards.append({
            "file": cf, "role": "placeholder", "video": ph.get("video", ""),
            "sb": ph.get("subject_box"), "ob": ph.get("opponent_box"),
            "lb": ph.get("label_box"), "raw_h": ph.get("raw_height"),
            "native_h": ph.get("native_height"), "kind": "占位卡",
            "lines": None, "has_red": None, "has_arrow": None, "source": "placeholder",
        })
    return cards


def l1_signals(card, card_rels, restricted):
    """计算单卡 L1 客观信号，返回信号字典（True/False/数值）。"""
    sig = {
        "missing_file": False, "no_pil": not gate._PIL_OK,
        "width_low": False, "jpg_small": False, "border_white": False,
        "clipped": False, "ratio_low": False, "native_low": False,
        "out_bound": False, "overlap": False, "margin_low": False,
        "overlap_px": 0,
        "conclusion_no_box": False, "no_box": False,
        "subject_sharp": None, "subject_blur": False,
        "width": None, "height": None, "jpg_bytes": None,
    }
    path = card_rels.get(card["file"])
    if not path or not os.path.exists(path):
        sig["missing_file"] = True
        return sig

    ext = os.path.splitext(card["file"])[1].lower()
    sig["jpg_bytes"] = os.path.getsize(path)
    if ext in (".jpg", ".jpeg") and sig["jpg_bytes"] < gate.CONFIG["min_jpg_bytes"]:
        sig["jpg_small"] = True

    if gate._PIL_OK:
        try:
            with gate.Image.open(path) as im:
                sig["width"], sig["height"] = im.width, im.height
                if im.width < gate.CONFIG["min_width_px"]:
                    sig["width_low"] = True
                wf = gate.border_white_frac(im)
                if wf is not None and wf >= gate.CONFIG["border_white_frac"]:
                    sig["border_white"] = True
                # 主体局部清晰度：双方框内拉普拉斯方差取最小值（背景空场不拉高整图分值）
                roi_sharp = [gate.roi_sharpness(im, b) for b in (card["sb"], card["ob"])]
                roi_sharp = [s for s in roi_sharp if s is not None]
                if roi_sharp:
                    sig["subject_sharp"] = round(min(roi_sharp), 1)
                    if sig["subject_sharp"] < gate.CONFIG["subject_sharpness_min"]:
                        sig["subject_blur"] = True
        except Exception:
            sig["no_pil"] = True

    sb, ob, lb = card["sb"], card["ob"], card["lb"]
    sb_ok, ob_ok = gate.valid_box(sb), gate.valid_box(ob)
    subjects = [b for b in (sb, ob) if gate.valid_box(b)]

    if card["role"] != "placeholder":
        if not (sb_ok and ob_ok):
            sig["conclusion_no_box"] = True
    elif not subjects and not gate.valid_box(lb):
        sig["no_box"] = True

    W, H = sig["width"], sig["height"]
    if gate.valid_box(sb) and W and H:
        raw_h = card["raw_h"] or H
        ratio = (sb[3] - sb[1]) / raw_h
        if ratio < gate.CONFIG["min_subject_height_ratio"]:
            sig["ratio_low"] = True
    em = gate.CONFIG["subject_edge_margin_px"]
    for b in subjects:
        if b[0] < em or b[1] < em or b[2] > W - em or b[3] > H - em:
            sig["clipped"] = True
            break
    if gate.valid_box(lb):
        if W and H and (lb[0] < 0 or lb[1] < 0 or lb[2] > W or lb[3] > H):
            sig["out_bound"] = True
        for b in subjects:
            if gate.CONFIG.get("label_intersection_check", True):
                px = gate.intersection_area(lb, b)
            else:
                px = 1 if gate.boxes_overlap(lb, b) else 0
            if px > 0:
                sig["overlap"] = True
                sig["overlap_px"] = max(sig["overlap_px"], px)
                break
            elif gate.box_margin(lb, b) < gate.CONFIG["label_margin_px"]:
                sig["margin_low"] = True
    nh = card["native_h"]
    if isinstance(nh, (int, float)) and nh < gate.CONFIG["min_native_height_px"]:
        sig["native_low"] = True
    return sig


def l1_status(cond_fail, cond_warn, restricted):
    """受限素材下 WARN 不升 FAIL；返回 (status, note)。"""
    if cond_fail:
        return (STATUS_WARN, "素材原生分辨率受限，规格 / 占比为素材上限，非制作不达标") if restricted else (STATUS_FAIL, "L1 客观项不达标")
    if cond_warn:
        return STATUS_WARN, "L1 初筛提示，转 L2 复核"
    return STATUS_PASS, "L1 客观项通过"


def judge_point(point, sig, restricted):
    """返回 (status, layer, note) 单卡单项判定。L2 视觉项未核验。"""
    c = gate.CONFIG
    # 成卡文件缺失：可由 L1 判的项统一记 FAIL，视觉项仍留未核验
    if sig["missing_file"] and point in ("1", "2", "4", "6"):
        return STATUS_FAIL, L1, "成卡文件缺失，无法校验"
    if point == "1":
        if sig["clipped"]:
            return STATUS_FAIL, L1, "主体框贴画面边缘，疑切到头盔 / 护腿 / 手臂"
        if sig["no_box"]:
            return STATUS_WARN, L1, "未提供主体框，取景 / 占比转 L2 人工复核"
        if sig["ratio_low"] or sig["native_low"]:
            note = "主角占比 / 原生像素偏低"
            if sig["native_low"]:
                note += "；低于原生初筛线，优先换近帧，不在差帧上硬放大"
            return STATUS_WARN, L1, note
        return STATUS_PASS, L1, "贴边余量与占比 L1 通过"
    if point == "2":
        if sig["conclusion_no_box"]:
            return STATUS_FAIL, L1, "结论卡主角 / 对手框缺失或无效，双方完整入镜为必达项"
        if sig["clipped"]:
            return STATUS_FAIL, L1, "主体框贴边，疑裁切"
        if sig["no_box"]:
            return STATUS_WARN, L1, "未提供主体框，轮廓可辨时必填；转 L2 人工复核完整度"
        return STATUS_PENDING, L2, "L2 复核：头盔到脚靴 / 出拳手臂完整、肢体形态与数量正常"
    if point == "3":
        return STATUS_PENDING, L2, "L2 复核：正面无另一人 / 柱架 / 器材 / 压人绳遮挡；遮挡已移除或换帧"
    if point == "4":
        if sig["out_bound"]:
            return STATUS_FAIL, L1, "标签超出画面边界"
        if sig["overlap"]:
            return STATUS_FAIL, L1, f"标签与主体框重叠（交集 {sig.get('overlap_px', 0)}px），压到队员"
        if sig["margin_low"]:
            return STATUS_WARN, L1, "标签安全边距不足 12–16px"
        return STATUS_PENDING, L2, "L2 复核：标签落底部 / 右下 / 左下，不插两人夹空，不压头盔 / 躯干 / 拳套 / 护腿 / 脚靴"
    if point == "5":
        return STATUS_PENDING, L2, "L2 复核：保留双方 / 场地 / 擂台 / 沙袋；其他人员 / 锥桶 / 杂物 / 货架已移除或压淡"
    if point == "6":
        if sig["missing_file"]:
            return STATUS_FAIL, L1, "成卡文件缺失"
        if sig["no_pil"]:
            return STATUS_PENDING, L2, "PIL 不可用，尺寸 / 清晰度转人工核对"
        fail = sig["width_low"] or sig["jpg_small"]
        if fail and not restricted:
            return STATUS_FAIL, L1, "底图宽 / JPG 大小不达标（非受限素材）"
        if fail and restricted:
            return STATUS_WARN, L1, "素材原生分辨率受限，宽 / 大小为素材上限"
        if sig["subject_blur"]:
            return STATUS_WARN, L1, (
                f"主体局部清晰度偏低（框内拉普拉斯方差 {sig['subject_sharp']} < "
                f"{gate.CONFIG['subject_sharpness_min']}），优先换相邻清晰帧，不在发虚帧上硬放大")
        if sig["border_white"]:
            return STATUS_WARN, L1, "四边近白条带异常，疑白边假线 / 补边接缝，L2 复核"
        return STATUS_PENDING, L2, "L2 复核：主体清晰不虚糊、无运动拖影硬留"
    return STATUS_PENDING, L2, "未判定"


def build_ledger(batch_dir, cards, card_rels, restricted, round_no, existing):
    """生成台账 cards 段；保留已有 L2 / L3 人工记录。"""
    ledger = {}
    existing_cards = (existing or {}).get("cards", {})
    for card in cards:
        sig = l1_signals(card, card_rels, restricted)
        prev = existing_cards.get(card["file"], {})
        prev_items = prev.get("items", {})
        items = {}
        for point, meta in POINTS.items():
            prev_item = prev_items.get(point, {})
            # 已有 L2 / L3 人工判定保留；L1 项每次重算覆盖
            if prev_item.get("layer") in (L2, L3) and prev_item.get("status") in (
                    STATUS_PASS, STATUS_WARN, STATUS_FAIL):
                items[point] = {
                    "status": prev_item["status"],
                    "layer": prev_item["layer"],
                    "note": prev_item.get("note", ""),
                    "reviewer": prev_item.get("reviewer", ""),
                    "round": prev_item.get("round", round_no),
                }
                continue
            status, layer, note = judge_point(point, sig, restricted)
            item = {
                "status": status, "layer": layer, "note": note,
                "reviewer": "" if layer == L1 else prev_item.get("reviewer", ""),
                "round": round_no,
            }
            if point == "4":
                item["label_intersection_px"] = sig["overlap_px"]
            if point == "6":
                item["subject_sharp"] = sig["subject_sharp"]
            items[point] = item
        # 整体结论：取六项最差态
        order = {STATUS_FAIL: 3, STATUS_PENDING: 2, STATUS_WARN: 1, STATUS_PASS: 0}
        overall = max((it["status"] for it in items.values()), key=lambda s: order[s])
        ledger[card["file"]] = {
            "role": card["role"], "video": card["video"],
            "source": card["source"], "items": items, "overall": overall,
            "note": prev.get("note", ""),
        }
    return ledger


def summarize(ledger):
    """汇总各态计数与未核验 / FAIL 清单。"""
    counts = {STATUS_PASS: 0, STATUS_WARN: 0, STATUS_FAIL: 0, STATUS_PENDING: 0}
    fail_cards, pending_cards, warn_cards = [], [], []
    for fn, entry in ledger.items():
        for point, it in entry["items"].items():
            counts[it["status"]] += 1
        if entry["overall"] == STATUS_FAIL:
            fail_cards.append(fn)
        elif entry["overall"] == STATUS_PENDING:
            pending_cards.append(fn)
        elif entry["overall"] == STATUS_WARN:
            warn_cards.append(fn)
    return counts, fail_cards, pending_cards, warn_cards


def render_report(batch_name, ledger, counts, fail_cards, pending_cards, warn_cards, round_no):
    lines = ["# 六点验收台账汇总 · " + batch_name, "",
             f"- 返工轮次：第 {round_no} 轮", f"- 成卡：{len(ledger)} 张",
             f"- 六项判定计数：PASS {counts[STATUS_PASS]} / WARN {counts[STATUS_WARN]} / "
             f"FAIL {counts[STATUS_FAIL]} / 未核验 {counts[STATUS_PENDING]}", ""]
    if fail_cards:
        lines += ["## FAIL（阻断，回退重做）", ""]
        for fn in fail_cards:
            bad = [f"项{p} {POINTS[p]['name']}" for p, it in ledger[fn]["items"].items()
                   if it["status"] == STATUS_FAIL]
            lines.append(f"- {fn}：{ '；'.join(bad) }")
        lines.append("")
    if pending_cards:
        lines += ["## 未核验（补 L2 复核前不放行）", ""]
        for fn in pending_cards:
            pend = [f"项{p} {POINTS[p]['name']}" for p, it in ledger[fn]["items"].items()
                    if it["status"] == STATUS_PENDING]
            lines.append(f"- {fn}：待复核 { '、'.join(pend) }")
        lines.append("")
    if warn_cards:
        lines += ["## WARN（受限 / 初筛提示，注明原因后放行）", ""]
        for fn in warn_cards:
            lines.append(f"- {fn}")
        lines.append("")
    lines += ["## 六项口径", ""]
    for p, meta in POINTS.items():
        lines.append(f"- 项{p} {meta['name']}：L1 判 {meta['l1']}；L2 复核 {meta['l2']}")
    lines += ["", "未核验 ≠ 通过；L2-local 初核（或人工复核）回填后重跑本脚本，FAIL 清零且无未核验方可放行。"]
    return "\n".join(lines)


def main():
    ap = argparse.ArgumentParser(description="逐张六点验收台账（L1 回填 + L2 留痕位）")
    ap.add_argument("batch_dir", help="批次产物目录")
    ap.add_argument("--round", type=int, default=None, help="返工轮次（缺省沿用台账，首轮 1）")
    ap.add_argument("--json-only", action="store_true", help="只写台账 JSON，不生成 md 汇总")
    args = ap.parse_args()

    batch_dir = os.path.abspath(args.batch_dir)
    if not os.path.isdir(batch_dir):
        print(f"[FAIL] 批次目录不存在: {batch_dir}")
        return 1

    data = load_json(os.path.join(batch_dir, JSON_NAME))
    existing = load_json(os.path.join(batch_dir, ACCEPT_FILE), {})
    round_no = args.round or (existing.get("round") if existing else None) or 1

    card_root = os.path.join(batch_dir, CARD_DIR)
    card_names, card_rels = gate.collect_files(card_root, gate.CONFIG["card_ext"])

    restricted = gate.native_max_width(data) is not None and \
        gate.native_max_width(data) <= gate.CONFIG["native_restricted_width"]

    cards = collect_cards(data)
    # 目录内有登记 JSON 未列的成卡，补记为未核验，避免漏卡
    listed = {c["file"] for c in cards}
    for fn in card_names - listed:
        cards.append({"file": fn, "role": "placeholder", "video": "", "sb": None,
                      "ob": None, "lb": None, "raw_h": None, "native_h": None,
                      "kind": "未登记卡", "lines": None, "has_red": None,
                      "has_arrow": None, "source": "unnamed"})

    ledger = build_ledger(batch_dir, cards, card_rels, restricted, round_no, existing)
    counts, fail_cards, pending_cards, warn_cards = summarize(ledger)

    out = {
        "schema_version": "1.0",
        "batch": os.path.basename(batch_dir),
        "exported_at": datetime.now().isoformat(timespec="seconds"),
        "round": round_no,
        "points": {p: meta["name"] for p, meta in POINTS.items()},
        "restricted_native": restricted,
        "cards": ledger,
    }
    with open(os.path.join(batch_dir, ACCEPT_FILE), "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)

    if not args.json_only:
        md = render_report(out["batch"], ledger, counts, fail_cards, pending_cards,
                           warn_cards, round_no)
        with open(os.path.join(batch_dir, REPORT_MD), "w", encoding="utf-8") as f:
            f.write(md)

    print(f"六点台账：{len(ledger)} 张；PASS {counts[STATUS_PASS]} / WARN {counts[STATUS_WARN]} / "
          f"FAIL {counts[STATUS_FAIL]} / 未核验 {counts[STATUS_PENDING]}")
    if fail_cards:
        print(f"[FAIL] 阻断卡 {len(fail_cards)} 张；未核验 {len(pending_cards)} 张")
        return 1
    if pending_cards:
        print(f"[HOLD] 未核验 {len(pending_cards)} 张，补 L2 复核前不放行")
        return 2
    print("[PASS] 六项无 FAIL、无未核验")
    return 0


if __name__ == "__main__":
    sys.exit(main())
