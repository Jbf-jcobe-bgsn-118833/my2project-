#!/usr/bin/env python3
"""
多轮返工台账与收敛判据（节点三图片环节多轮提质）。

用途：把节点三返工各轮（帧池重选 / 本地草稿 / 云端回灌 / 采纳）聚合为跨轮台账
`rework-rounds.json`，记录每轮不合格卡、返工动作、采纳结果与计数；按收敛判据
标出停滞卡（连续两轮无进展）、超轮次卡（达上限仍不合格）与当前收敛状态。

不改既有返工 / 采纳逻辑：本脚本只读取 rework-list.json、rework-result.json、
card-review.json、rework-backup/ 与已有台账做聚合，不覆盖成卡、不触发返工。

收敛判据（与 review-workbench.md / card-workflow.md 口径一致）：
  - 单卡最多 `round_limit`（默认 3）轮；
  - 连续 `max_stagnant_rounds`（默认 2）轮动作为 kept / blocked 且未采纳、无新草稿，
    记停滞（stagnant），转人工 / L3 暂停，不再自动追轮；
  - 达轮次上限仍未采纳 → exhausted，降级受限占位卡并注明，不硬留废图；
  - 收敛：无 open / blocked / exhausted 卡（停滞转人工处置后再判收敛）。

动作口径（沿用 rework-result.json）：
  resampled 已出草稿 / 换帧待确认；kept 当前帧已是最优；blocked 帧池 / 本地无达标帧；
  adopted 已人工采纳效果图；cloud_needed 需近景帧或云端清理。

用法：
    python3 rework_rounds.py <批次目录> [--round-limit 3] [--max-stagnant 2]

退出码：exhausted / 阻断 → 1；仍有 open / blocked / stagnant 待人工 → 2；收敛 → 0。

自检: python3 -m py_compile rework_rounds.py
"""
import argparse
import glob
import json
import os
import re
import sys
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
REWORK_LIST = "rework-list.json"
RESULT_FILE = "rework-result.json"
STATE_FILE = "card-review.json"
ROUNDS_FILE = "rework-rounds.json"
REPORT_MD = "rework-rounds-report.md"
BACKUP_ROOT = "rework-backup"

STAGNANT_ACTIONS = {"kept", "blocked"}
ADOPTED, OPEN, BLOCKED, STAGNANT, EXHAUSTED = "adopted", "open", "blocked", "stagnant", "exhausted"


def read_json(path, default=None):
    if not os.path.exists(path):
        return default
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (json.JSONDecodeError, OSError, UnicodeDecodeError, ValueError):
        return default


def backup_rounds(batch_dir):
    """扫描 rework-backup/round-N，返回 {轮次: [备份卡文件名]}。"""
    root = os.path.join(batch_dir, BACKUP_ROOT)
    rounds = {}
    if not os.path.isdir(root):
        return rounds
    for d in os.listdir(root):
        m = re.match(r"^round-(\d+)$", d)
        if not m:
            continue
        rnd = int(m.group(1))
        sub = os.path.join(root, d)
        if os.path.isdir(sub):
            rounds[rnd] = sorted(os.listdir(sub))
    return dict(sorted(rounds.items()))


def collect_listed_cards(data):
    """issue-batch.json 归集卡文件名（结论卡 + 占位卡）。"""
    files = []
    for it in (data or {}).get("issues", []):
        cf = (it.get("card") or {}).get("file")
        if cf:
            files.append(cf)
    for ph in (data or {}).get("placeholders", []):
        if ph.get("file"):
            files.append(ph["file"])
    return list(dict.fromkeys(files))


def build_current_round(batch_dir, result, state, list_doc):
    """把当前返工产物归并为一轮快照；无返工产物返回 None。"""
    results = result.get("results", []) if result else []
    pending = list_doc.get("rework", []) if list_doc else []
    if not results and not pending:
        return None

    pending_by = {p.get("file"): p for p in pending}
    results_by = {r.get("file"): r for r in results}
    files = list(dict.fromkeys([r.get("file") for r in results] + [p.get("file") for p in pending]))

    state_cards = (state or {}).get("cards", {})
    entries = []
    for f in files:
        if not f:
            continue
        r = results_by.get(f, {})
        p = pending_by.get(f, {})
        st = state_cards.get(f, {}) if isinstance(state_cards.get(f), dict) else {}
        adopted = bool(st.get("adopted")) or st.get("verdict") == "approved"
        entries.append({
            "file": f,
            "video": r.get("video") or p.get("video", ""),
            "action": r.get("action", ""),
            "draft": r.get("draft", ""),
            "cloud_needed": bool(r.get("cloud_needed")),
            "adopted": adopted,
            "adopted_kind": st.get("adopted_kind", ""),
            "reason": r.get("reason") or p.get("reason", ""),
            "note": p.get("note") or st.get("review_note") or st.get("note", ""),
            "current_metrics": r.get("current_metrics"),
            "recommended_metrics": r.get("recommended_metrics"),
        })
    counts = {
        "pending": len(entries),
        "adopted": sum(e["adopted"] for e in entries),
        "resampled": sum(e["action"] == "resampled" for e in entries),
        "kept": sum(e["action"] == "kept" for e in entries),
        "blocked": sum(e["action"] == "blocked" for e in entries),
        "cloud_needed": sum(e["cloud_needed"] for e in entries),
    }
    return {
        "source": "current",
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "pending": [{"file": e["file"], "video": e["video"], "reason": e["reason"], "note": e["note"]}
                    for e in entries],
        "results": entries,
        "counts": counts,
    }


def merge_history(rounds, listed, state, max_stag):
    """按卡聚合跨轮 history，判停滞 / 状态。"""
    cards = {}
    state_cards = (state or {}).get("cards", {})
    for f in listed:
        st = state_cards.get(f, {}) if isinstance(state_cards.get(f), dict) else {}
        cards[f] = {"history": [], "verdict": st.get("verdict", ""),
                     "adopted": bool(st.get("adopted"))}

    for rnd, rdoc in enumerate(rounds, start=1):
        for e in rdoc.get("results", []):
            f = e.get("file")
            if not f:
                continue
            cards.setdefault(f, {"history": [], "verdict": "", "adopted": False})
            cards[f]["history"].append({
                "round": rdoc.get("round", rnd),
                "action": e.get("action", ""),
                "draft": e.get("draft", ""),
                "adopted": bool(e.get("adopted")),
                "cloud_needed": bool(e.get("cloud_needed")),
                "metrics": {
                    "current": e.get("current_metrics"),
                    "recommended": e.get("recommended_metrics"),
                },
            })

    summary = {ADOPTED: [], OPEN: [], BLOCKED: [], STAGNANT: [], EXHAUSTED: []}
    for f, entry in cards.items():
        hist = sorted(entry["history"], key=lambda h: h["round"])
        stagnant = 0
        for h in hist:
            if h["action"] in STAGNANT_ACTIONS and not h["adopted"] and not h["draft"]:
                stagnant += 1
            else:
                stagnant = 0
        entry["stagnant_rounds"] = stagnant
        entry["last_round"] = hist[-1]["round"] if hist else 0

        if entry["adopted"] or entry["verdict"] == "approved":
            entry["status"] = ADOPTED
            summary[ADOPTED].append(f)
        elif stagnant >= max_stag:
            entry["status"] = STAGNANT
            summary[STAGNANT].append(f)
        elif hist and hist[-1]["action"] == "blocked":
            entry["status"] = BLOCKED
            summary[BLOCKED].append(f)
        elif hist:
            entry["status"] = OPEN
            summary[OPEN].append(f)
        else:
            entry["status"] = OPEN
            summary[OPEN].append(f)

    # 超轮次判定：达上限仍未采纳
    for f, entry in cards.items():
        if entry["status"] != ADOPTED and entry["last_round"] >= ROUND_LIMIT:
            entry["status"] = EXHAUSTED
            summary[EXHAUSTED].append(f)
            summary[OPEN] = [x for x in summary[OPEN] if x != f]
            summary[BLOCKED] = [x for x in summary[BLOCKED] if x != f]
            summary[STAGNANT] = [x for x in summary[STAGNANT] if x != f]
    return cards, summary


def render_report(batch, cards, summary, rounds, limit, max_stag, converged):
    lines = ["# 多轮返工台账汇总 · " + batch, "",
             f"- 轮次上限：{limit} 轮 / 卡；停滞阈值：连续 {max_stag} 轮无进展转人工",
             f"- 已记录轮次：{len(rounds)}；成卡：{len(cards)}",
             f"- 状态：已采纳 {len(summary[ADOPTED])} / 待处理 {len(summary[OPEN])} / "
             f"受阻 {len(summary[BLOCKED])} / 停滞 {len(summary[STAGNANT])} / "
             f"超轮次 {len(summary[EXHAUSTED])}",
             f"- 收敛：{'是' if converged else '否'}", ""]

    def group(title, key, note):
        if summary[key]:
            lines.extend([f"## {title}", ""])
            for f in summary[key]:
                e = cards[f]
                extra = f"（第 {e['last_round']} 轮，停滞 {e['stagnant_rounds']} 轮）" if key in (STAGNANT, EXHAUSTED) else ""
                lines.append(f"- {f}{extra}：{note}")
            lines.append("")

    group("超轮次（降级受限占位卡并注明，不再追轮）", EXHAUSTED, "达轮次上限仍未达标，转人工 / 降级占位")
    group("停滞（连续两轮无进展，转人工 / L3 暂停）", STAGNANT, "kept / blocked 重复，无新草稿或采纳")
    group("受阻（帧池 / 本地无达标帧，需近景帧或云端清理）", BLOCKED, "blocked，cloud_needed 视台账标注")
    group("待处理（仍在返工循环内）", OPEN, "未采纳，进入下一轮返工")
    group("已采纳", ADOPTED, "草稿 / 云端图已人工采纳")

    lines += ["## 判据",
              "- resampled 出草稿 / 换帧待确认；kept 当前帧最优；blocked 无达标帧；adopted 已采纳。",
              "- 连续两轮 kept/blocked 且未采纳、无新草稿 → 停滞转人工；达上限未采纳 → 超轮次降级。",
              "- 未核验 / 受阻卡不写正面技术结论；受限细节以原片慢放为准。"]
    return "\n".join(lines)


def main():
    ap = argparse.ArgumentParser(description="多轮返工台账与收敛判据")
    ap.add_argument("batch_dir")
    ap.add_argument("--round-limit", type=int, default=3, help="单卡轮次上限（默认 3）")
    ap.add_argument("--max-stagnant", type=int, default=2, help="连续无进展轮次阈值（默认 2）")
    args = ap.parse_args()

    global ROUND_LIMIT
    ROUND_LIMIT = args.round_limit
    max_stag = args.max_stagnant

    batch_dir = os.path.abspath(args.batch_dir)
    if not os.path.isdir(batch_dir):
        print(f"[FAIL] 批次目录不存在: {batch_dir}")
        return 1

    data = read_json(os.path.join(batch_dir, "issue-batch.json"), {})
    list_doc = read_json(os.path.join(batch_dir, REWORK_LIST), {})
    result = read_json(os.path.join(batch_dir, RESULT_FILE), {})
    state = read_json(os.path.join(batch_dir, STATE_FILE), {})
    existing = read_json(os.path.join(batch_dir, ROUNDS_FILE), {}) or {}

    listed = collect_listed_cards(data)
    backup = backup_rounds(batch_dir)

    # 历史轮次：已有台账 rounds 保留；backup-only 轮次列证据卡名（细节缺快照不编造）
    rounds = existing.get("rounds", [])
    existing_rounds = {r.get("round") for r in rounds}
    for rnd, files in backup.items():
        if rnd not in existing_rounds:
            rounds.append({
                "round": rnd, "source": "backup-only",
                "results": [{"file": f, "action": "kept", "adopted": False,
                             "note": "历史轮次备份，缺当轮快照，动作细节以备份目录为准"}
                            for f in files],
                "counts": {"pending": len(files)},
            })
    rounds.sort(key=lambda r: r.get("round", 0))

    # 当前轮快照（幂等：同轮覆盖，不重复追加）
    current = build_current_round(batch_dir, result, state, list_doc)
    if current:
        cur_round = result.get("round") or (max([r.get("round", 0) for r in rounds], default=0) + 1)
        current["round"] = cur_round
        rounds = [r for r in rounds if r.get("round") != cur_round]
        rounds.append(current)
        rounds.sort(key=lambda r: r.get("round", 0))

    cards, summary = merge_history(rounds, listed, state, max_stag)
    converged = not (summary[OPEN] or summary[BLOCKED] or summary[EXHAUSTED] or summary[STAGNANT])

    out = {
        "schema_version": "1.0",
        "batch": os.path.basename(batch_dir),
        "round_limit": ROUND_LIMIT,
        "max_stagnant_rounds": max_stag,
        "rounds": rounds,
        "cards": cards,
        "summary": {k: v for k, v in summary.items()},
        "converged": converged,
    }
    with open(os.path.join(batch_dir, ROUNDS_FILE), "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)

    md = render_report(out["batch"], cards, summary, rounds, ROUND_LIMIT, max_stag, converged)
    with open(os.path.join(batch_dir, REPORT_MD), "w", encoding="utf-8") as f:
        f.write(md)

    print(f"返工台账：{len(cards)} 卡 / {len(rounds)} 轮；采纳 {len(summary[ADOPTED])} / "
          f"待处理 {len(summary[OPEN])} / 受阻 {len(summary[BLOCKED])} / "
          f"停滞 {len(summary[STAGNANT])} / 超轮次 {len(summary[EXHAUSTED])}；"
          f"收敛 {'是' if converged else '否'}")
    if summary[EXHAUSTED]:
        print(f"[FAIL] 超轮次卡 {len(summary[EXHAUSTED])} 张，需降级占位")
        return 1
    if summary[STAGNANT] or summary[BLOCKED] or summary[OPEN]:
        print("[HOLD] 未收敛，停滞 / 受阻 / 待处理卡转人工或下一轮返工")
        return 2
    print("[PASS] 返工循环收敛")
    return 0


if __name__ == "__main__":
    sys.exit(main())
