#!/usr/bin/env python3
"""
rework_draft.py — 返工草稿：对不合格成卡基于底图做本地再处理，出草稿到 rework-stage，不覆盖成卡。

流程:
  1. 读 rework-list.json（工作台导出的不合格清单）；
  2. 读 issue-batch.json 与批次 run_cards.py 的成卡配置，按 file 匹配；
  3. 有主体框的卡：复用 annotate_cards 的裁剪 / 压淡 / 锐化 / 重标注，
     输出草稿 rework-stage/<out>/draft.png；无主体框的远景占位卡：本地无框可依，
     记 blocked（待近景帧 / 云端清理），不硬造；
  4. 写 rework-result.json：action resampled / kept / blocked、draft 路径、reason、note 旁注。

边界:
  - 只在已有底图与本地规则上重绘；背景人员 / 沙袋 / 边绳等擦除需云端模型，当前未接通；
  - 草稿不覆盖成卡，人工在页面确认后再 adopt；不接模型视觉结论，最终以人工复核为准。
"""
import argparse
import ast
import json
import os
import sys
from datetime import datetime

SCRIPTS_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, SCRIPTS_DIR)
import annotate_cards as ac  # noqa: E402

BATCH_LIST = "rework-list.json"
RESULT_FILE = "rework-result.json"
STAGE_DIR = "rework-stage"
CARD_DIR = "标注截图"
SRC_DIR = "clean1200"


def literal(node):
    """ast 字面量转 Python 原生对象（list / dict / str / num / bool / None / tuple）。"""
    if isinstance(node, ast.Constant):
        return node.value
    if isinstance(node, ast.List):
        return [literal(e) for e in node.elts]
    if isinstance(node, ast.Tuple):
        return tuple(literal(e) for e in node.elts)
    if isinstance(node, ast.Dict):
        return {literal(k): literal(v) for k, v in zip(node.keys, node.values)}
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
        return -literal(node.operand)
    raise ValueError("unsupported literal: " + type(node).__name__)


def load_runner_cards(batch_dir):
    """从批次 run_cards.py 提取 CARDS 列表，按 out 建索引。"""
    runner = os.path.join(batch_dir, "run_cards.py")
    if not os.path.isfile(runner):
        return {}
    tree = ast.parse(open(runner, encoding="utf-8").read())
    cards = {}
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(getattr(t, "id", "") == "CARDS" for t in node.targets):
            for elt in node.value.elts:
                cfg = {}
                for k, v in zip(elt.keys, elt.values):
                    cfg[literal(k)] = literal(v)
                if "out" in cfg:
                    cards[cfg["out"]] = cfg
    return cards


def read_json(path, default):
    if not os.path.exists(path):
        return default
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return json.load(f)
    except (json.JSONDecodeError, OSError, UnicodeDecodeError, ValueError):
        return default


def load_issue_map(batch_dir):
    data = read_json(os.path.join(batch_dir, "issue-batch.json"), {})
    m = {}
    for it in data.get("issues", []):
        card = it.get("card") or {}
        if card.get("file"):
            m[card["file"]] = card
    for ph in data.get("placeholders", []):
        if ph.get("file"):
            m[ph["file"]] = ph
    return m


def main():
    ap = argparse.ArgumentParser(description="返工草稿：当前图本地再处理，出草稿待人工确认")
    ap.add_argument("batch_dir")
    args = ap.parse_args()

    batch_dir = os.path.abspath(args.batch_dir)
    if not os.path.isdir(batch_dir):
        print(f"[error] 批次目录不存在: {batch_dir}", file=sys.stderr)
        sys.exit(2)

    payload = read_json(os.path.join(batch_dir, BATCH_LIST), {})
    rework = payload.get("rework") or []
    runner = load_runner_cards(batch_dir)
    load_issue_map(batch_dir)  # 预留：理由旁注可从 issue 条目补充

    ac.SRC_DIR = os.path.join(batch_dir, SRC_DIR)

    results = []
    for item in rework:
        card = item.get("file", "")
        out = os.path.splitext(card)[0]
        entry = {
            "file": card, "video": item.get("video", ""), "dimension": item.get("dimension", ""),
            "current_frame": item.get("frame", ""), "reason": item.get("reason", ""),
            "note": item.get("note", ""),
        }
        cfg = runner.get(out)
        has_box = bool(cfg and (cfg.get("crop_boxes") or cfg.get("bg_boxes") or cfg.get("sharp_boxes")))

        if not cfg:
            entry.update(action="blocked", draft="",
                         reason="未找到该卡的成卡配置（run_cards），需人工复核")
            results.append(entry)
            continue

        if not has_box:
            entry.update(action="blocked", draft="",
                         reason="远景占位无主体框，本地无法取景 / 压淡；需近景帧或云端清理")
            results.append(entry)
            continue

        # 本地重绘草稿（有主体框）
        stage_sub = os.path.join(batch_dir, STAGE_DIR, out)
        os.makedirs(stage_sub, exist_ok=True)
        draft_cfg = dict(cfg)
        draft_cfg["out"] = "draft"
        ac.OUT_DIR = stage_sub
        try:
            ac.render_card(draft_cfg)
            draft_rel = f"{STAGE_DIR}/{out}/draft.png"
            if os.path.isfile(os.path.join(batch_dir, draft_rel)):
                entry.update(action="resampled", draft=draft_rel,
                             reason="本地重绘草稿就绪，待页面人工确认；擦除类杂物仍需云端清理")
            else:
                entry.update(action="blocked", draft="", reason="草稿生成失败，见脚本日志")
        except Exception as e:  # noqa: BLE001
            entry.update(action="blocked", draft="", reason="草稿生成异常: " + str(e))
        results.append(entry)

    out_doc = {
        "schema_version": "1.0", "batch": os.path.basename(batch_dir),
        "generated_at": datetime.now().isoformat(), "count": len(results),
        "summary": {
            "resampled": sum(r["action"] == "resampled" for r in results),
            "kept": sum(r["action"] == "kept" for r in results),
            "blocked": sum(r["action"] == "blocked" for r in results),
        },
        "results": results,
    }
    with open(os.path.join(batch_dir, RESULT_FILE), "w", encoding="utf-8") as f:
        json.dump(out_doc, f, ensure_ascii=False, indent=1)
    print(json.dumps({"batch": out_doc["batch"], "count": out_doc["count"],
                      "summary": out_doc["summary"]}, ensure_ascii=False))


if __name__ == "__main__":
    main()
