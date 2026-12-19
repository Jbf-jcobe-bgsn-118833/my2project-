#!/usr/bin/env python3
"""
【已归档 · legacy】本脚本为旧纯静态页方案，已被本地 Flask 工作台
（`orchestrator/scripts/workbench_server.py` + `workbench/` 前端）取代；
保留存档可回退，不再接入工作台白名单与启动链路。

复核工作台页面快照生成脚本（可选，第三档）。

用途：读批次 `issue-batch.json`、`gate-report.json`，扫描 `标注截图/` 成卡，
把数据一次性内联进一个纯静态 HTML（`review.html`），本地浏览器 file:// 直接打开，
不起常驻服务；图片用相对路径引用。

页面分工（与方案一致）：
  - 节点一 / 二 / 四面板只读展示：环节目标、闸门 checks 状态；
  - 节点三成卡网格可操作：AI 初判仅映射 L1 客观结果，视觉项标“待人工确认”；
    人工单选 合格 / 待完善，待完善填意见；多轮只显最新一轮（状态存 localStorage）；
  - “确认合格清单”导出 `card-review.json`（合格清单 / 待完善清单+意见 / 轮次 / 时间戳）；
  - “导出对外展示版”生成只读独立 HTML，剥离待完善意见与内部备注。

边界：脚本不接模型做视觉判定；无 `card-review.json` 时报告维持现有全量行为（向后兼容）。

用法:
    python3 build_review_html.py <批次目录> [--out review.html]
"""
import argparse
import json
import os
import re
from datetime import datetime

CARD_DIR = "标注截图"
JSON_NAME = "issue-batch.json"
GATE_NAME = "gate-report.json"
# 离线 AI 复核初判结果（可选）：{ "<成卡文件名>": {"verdict":"approved|pending","reason":"..."} }
# 由复核环节 AI 看图后写入批次目录；页面按钮1 规则轮之后套用，缺省为空、向后兼容。
AI_REVIEW_NAME = "ai-review.json"

NODE_GOALS = {
    "1": "节点一 · 输入：素材侦察、主体锁定、前置评估与候选时间码",
    "2": "节点二 · 抽帧分析：精读核实、关键点先行、结构化清单",
    "3": "节点三 · 图片处理：取景清理、主体增强、叠加标注成卡",
    "4": "节点四 · 生成报告：结构成稿、篇幅核对、图文一致交付",
}


def load_json(path):
    if not os.path.exists(path):
        return None
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except json.JSONDecodeError:
        return None


def collect_cards(batch_dir, data, ai_review=None):
    """归集结论卡（issues.card）与占位卡（placeholders），只取最终成卡，不展示底图。"""
    ai_review = ai_review or {}
    cards = []
    for it in (data or {}).get("issues", []):
        card = it.get("card") or {}
        cf = card.get("file")
        if not cf:
            continue
        cards.append({
            "file": cf,
            "src": f"{CARD_DIR}/{cf}",
            "role": card.get("role", "conclusion"),
            "kind": card.get("kind") or ("亮点卡" if str(it.get("id", "")).startswith("L") else "问题卡"),
            "video": re.search(r"视频(\d+)", str(cf)).group(0) if re.search(r"视频(\d+)", str(cf)) else "",
            "dimension": it.get("dimension", ""),
            "interval": it.get("interval", ""),
            "observation": it.get("observation", ""),
            "standard_action": it.get("standard_action", ""),
            "drill": it.get("drill", ""),
            "acceptance": it.get("acceptance", ""),
            "kid_line": it.get("kid_line", ""),
            "evidence_level": it.get("evidence_level", ""),
            "note": "",
            "visible_detail": "",
            "frame": card.get("frame") or card.get("evidence") or "",
            "ai_review": ai_review.get(cf),
        })
    for ph in (data or {}).get("placeholders", []):
        cf = ph.get("file")
        if not cf:
            continue
        cards.append({
            "file": cf,
            "src": f"{CARD_DIR}/{cf}",
            "role": "placeholder",
            "kind": "占位卡",
            "video": ph.get("video", ""),
            "dimension": ph.get("dimension", ""),
            "interval": "",
            "observation": "",
            "standard_action": ph.get("standard", ""),
            "drill": "",
            "acceptance": "",
            "kid_line": "",
            "evidence_level": ph.get("note", ""),
            "note": ph.get("note", ""),
            "visible_detail": ph.get("visible_detail", ""),
            "frame": ph.get("frame", ""),
            "ai_review": ai_review.get(cf),
        })
    # 只保留目录里真实存在的成卡
    existing = {fn for fn in os.listdir(os.path.join(batch_dir, CARD_DIR))} \
        if os.path.isdir(os.path.join(batch_dir, CARD_DIR)) else set()
    return [c for c in cards if c["file"] in existing]


def build_snapshot(batch_dir, data, gate, ai_review=None):
    meta = (data or {}).get("meta", {})
    checks = (gate or {}).get("checks", [])
    by_stage = {k: [] for k in ("1", "2", "3", "4")}
    for c in checks:
        by_stage.setdefault(c.get("stage", "?"), []).append(c)
    gate_summary = {
        "PASS": sum(c["status"] == "PASS" for c in checks),
        "WARN": sum(c["status"] == "WARN" for c in checks),
        "FAIL": sum(c["status"] == "FAIL" for c in checks),
        "SKIP": sum(c["status"] == "SKIP" for c in checks),
    }
    return {
        "batch": os.path.basename(batch_dir),
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "meta": {
            "batch": meta.get("batch", ""),
            "videos": meta.get("videos", []),
            "subject_features": meta.get("subject_features", ""),
            "preassessment": meta.get("preassessment", {}),
            "limited": meta.get("limited", []),
        },
        "checklist": (data or {}).get("checklist", []),
        "cards": collect_cards(batch_dir, data, ai_review),
        "nodes": [{"stage": k, "goal": NODE_GOALS[k], "checks": by_stage.get(k, [])}
                  for k in ("1", "2", "3", "4")],
        "gate_summary": gate_summary,
    }


TEMPLATE = r"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>复盘复核工作台 · __BATCH_NAME__</title>
<style>
  :root{--ink:#1f2329;--sub:#646a73;--line:#e5e6eb;--bg:#f5f6f7;--card:#fff;
        --ok:#2ea121;--warn:#d97706;--fail:#d83931;--blue:#3370ff;}
  *{box-sizing:border-box}
  body{margin:0;font-family:-apple-system,"PingFang SC","Microsoft YaHei",sans-serif;color:var(--ink);background:var(--bg)}
  header{padding:18px 24px;background:var(--card);border-bottom:1px solid var(--line)}
  h1{font-size:18px;margin:0 0 6px}
  .meta{color:var(--sub);font-size:13px}
  .summary{display:flex;gap:16px;margin-top:10px;font-size:13px}
  .badge{display:inline-block;padding:1px 8px;border-radius:10px;font-size:12px}
  .b-PASS{background:#e8f5e6;color:var(--ok)} .b-WARN{background:#fdf1e0;color:var(--warn)}
  .b-FAIL{background:#fdeceb;color:var(--fail)} .b-SKIP{background:#eee;color:var(--sub)}
  main{max-width:1280px;margin:0 auto;padding:20px 24px 120px}
  .node{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:16px 18px;margin-bottom:16px}
  .node h2{font-size:15px;margin:0 0 4px}
  .node .goal{color:var(--sub);font-size:13px;margin-bottom:10px}
  .check{font-size:13px;padding:5px 0;border-top:1px dashed var(--line)}
  .check:first-of-type{border-top:none}
  .check .lab{margin-left:8px}
  .grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(280px,1fr));gap:16px}
  .card{background:var(--card);border:1px solid var(--line);border-radius:12px;overflow:hidden}
  .card img{width:100%;display:block;background:#000}
  .card .body{padding:12px}
  .card .fname{font-size:12px;color:var(--sub);word-break:break-all}
  .card .dim{font-size:13px;margin:4px 0}
  .ai{font-size:12px;color:var(--sub);background:var(--bg);border-radius:8px;padding:8px;margin:8px 0}
  .verdict{display:flex;gap:14px;font-size:13px;margin:8px 0}
  .verdict label{cursor:pointer}
  .note{width:100%;min-height:44px;border:1px solid var(--line);border-radius:8px;padding:8px;font-size:12px;resize:vertical}
  .toolbar{position:fixed;left:0;right:0;bottom:0;background:var(--card);border-top:1px solid var(--line);padding:12px 24px;display:flex;gap:16px;align-items:center}
  .toolbar .stat{font-size:13px;color:var(--sub)}
  button{border:1px solid var(--line);background:var(--card);border-radius:8px;padding:8px 14px;font-size:13px;cursor:pointer}
  button.primary{background:var(--blue);color:#fff;border-color:var(--blue)}
  button:disabled{opacity:.4;cursor:not-allowed}
  .readonly{font-size:12px;color:var(--sub);margin-top:6px}
  .src{display:inline-block;font-size:11px;border-radius:6px;padding:1px 7px;margin-left:6px}
  .src-rule{background:#eef2ff;color:var(--blue)} .src-ai{background:#f3e8ff;color:#7c3aed}
  .src-manual{background:#e8f5e6;color:var(--ok)}
  .approved-box{margin-top:16px;border:1px dashed var(--line);border-radius:12px;padding:12px 14px}
  .approved-box summary{cursor:pointer;font-size:13px;color:var(--sub)}
  .approved-list{display:grid;grid-template-columns:repeat(auto-fill,minmax(220px,1fr));gap:10px;margin-top:10px}
  .approved-item{display:flex;justify-content:space-between;align-items:center;gap:8px;font-size:12px;background:var(--bg);border-radius:8px;padding:8px}
  .approved-item button{padding:3px 8px;font-size:12px}
  .rework-note{font-size:12px;color:var(--fail);margin:6px 0}
  table{border-collapse:collapse;width:100%;font-size:13px}
  th,td{border:1px solid var(--line);padding:6px 8px;text-align:left}
</style>
</head>
<body>
<header>
  <h1>复盘复核工作台 · <span id="batch-name"></span></h1>
  <div class="meta" id="subject"></div>
  <div class="summary" id="gate-summary"></div>
</header>
<main>
  <section id="nodes"></section>
  <section class="node" id="card-node">
    <h2>节点三 · 成卡复核（可操作）</h2>
    <div class="goal">只列准备进报告的最终成卡；规则轮先筛客观硬伤，AI 初判映射离线复核结果，完整度 / 遮挡 / 残留 / 清晰度为视觉项，最终以人工确认为准。合格卡移入下方"已通过"清单，不再占用复核网格。</div>
    <div class="grid" id="card-grid"></div>
    <details class="approved-box" id="approved-box">
      <summary id="approved-summary">已通过 0 张（合格后从网格隐藏）</summary>
      <div class="approved-list" id="approved-list"></div>
    </details>
  </section>
</main>
<div class="toolbar">
  <span class="stat" id="stat"></span>
  <button id="btn-auto" onclick="autoReview()">自动初判一轮（规则 + AI）</button>
  <button id="btn-rework" onclick="exportRework()">导出不合格返工清单</button>
  <button id="btn-export" class="primary" onclick="exportReview()">确认合格清单，进入下一环节</button>
  <button id="btn-show" onclick="exportShowcase()">导出对外展示版（只读）</button>
</div>
<script>
const BATCH = __BATCH_JSON__;
const LS_KEY = "card-review::" + BATCH.batch;
const state = loadState();

function loadState(){
  let s = {cards:{}};
  try{ s = JSON.parse(localStorage.getItem(LS_KEY)) || {cards:{}}; }
  catch(e){ s = {cards:{}}; }
  // 兼容旧记录：缺 source 视为人工判定；规整字段
  for(const f of Object.keys(s.cards||{})){
    const c = s.cards[f];
    c.source = c.source || "manual";
    c.reason = c.reason || "";
    c.note = c.note || "";
  }
  return s;
}
function saveState(){ localStorage.setItem(LS_KEY, JSON.stringify(state)); }

function esc(s){ return String(s==null?"":s).replace(/[&<>"]/g, c=>({"&":"&amp;","<":"&lt;",">":"&gt;","\"":"&quot;"}[c])); }

function render(){
  document.getElementById("batch-name").textContent = BATCH.batch;
  document.getElementById("subject").textContent = BATCH.meta.subject_features || "";
  const gs = BATCH.gate_summary;
  document.getElementById("gate-summary").innerHTML =
    ["PASS","WARN","FAIL","SKIP"].map(k=>`<span class="badge b-${k}">${k} ${gs[k]||0}</span>`).join("");

  const nodes = document.getElementById("nodes");
  nodes.innerHTML = BATCH.nodes.map(n=>{
    const checks = n.checks.map(c=>`<div class="check"><span class="badge b-${c.status}">${c.status}</span><span class="lab">${esc(c.label)}</span><div class="readonly">${esc(c.detail)}</div></div>`).join("") || `<div class="readonly">无闸门记录</div>`;
    const readonly = n.stage!=="3" ? `<div class="readonly">本环节只读展示，不可操作。</div>` : "";
    return `<div class="node"><h2>${esc(n.goal)}</h2>${checks}${readonly}</div>`;
  }).join("");

  const grid = document.getElementById("card-grid");
  const visible = BATCH.cards.filter(c => {
    const st = state.cards[c.file];
    return !st || st.verdict !== "approved";
  });
  const srcName = {manual:"人工", rule:"规则", ai:"AI"};
  grid.innerHTML = visible.map((c,i)=>{
    const st = state.cards[c.file] || {verdict:null,note:"",source:"",reason:""};
    const ai = c.ai_review || null;
    let reason = st.reason || (ai && ai.reason) || "";
    if(!reason){
      reason = c.role==="placeholder"
        ? "受限示意占位卡，不计入合格；画面细节以原片慢放复核为准。"
        : "闸门客观结果见上方节点三面板；完整度、正面遮挡、背景残留、清晰度为视觉项，待人工确认。";
    }
    const srcTag = st.source ? `<span class="src src-${st.source}">${esc(srcName[st.source]||st.source)}</span>` : "";
    return `<div class="card" data-i="${i}">
      <img src="${esc(c.src)}" alt="${esc(c.file)}" loading="lazy">
      <div class="body">
        <div class="fname">${esc(c.file)} ${srcTag}</div>
        <div class="dim">${esc(c.dimension)}${c.video?" · "+esc(c.video):""}</div>
        <div class="ai">${esc(reason)}</div>
        <div class="verdict">
          <label><input type="radio" name="v${i}" ${st.verdict==="approved"?"checked":""} onchange="setVerdict('${esc(c.file)}','approved')"> 合格</label>
          <label><input type="radio" name="v${i}" ${st.verdict==="pending"?"checked":""} onchange="setVerdict('${esc(c.file)}','pending')"> 不合格</label>
        </div>
        <textarea class="note" placeholder="不合格意见 / 改进内容（合格可留空）" onchange="setNote('${esc(c.file)}',this.value)">${esc(st.note)}</textarea>
      </div></div>`;
  }).join("");
  renderApproved();
  refreshStat();
}

function setVerdict(file, verdict){
  state.cards[file] = state.cards[file] || {note:"",reason:""};
  state.cards[file].verdict=verdict; state.cards[file].source="manual";
  saveState(); render();
}
function setNote(file, note){
  state.cards[file] = state.cards[file] || {verdict:null,reason:""};
  state.cards[file].note=note; saveState();
}

// 规则轮：只判客观硬伤，不自动给结论卡下视觉合格结论
function ruleReview(c){
  if(c.role==="placeholder"){
    return {verdict:"pending", reason:"占位受限卡，不计合格；动作细节待原片慢放复核。"};
  }
  return {verdict:null, reason:""};
}

// 按钮1：自动初判一轮（规则轮 → 套用离线 AI 初判）；人工已判过的卡不覆盖
function autoReview(){
  for(const c of BATCH.cards){
    const st = state.cards[c.file];
    if(st && st.source==="manual") continue;   // 人工判定优先，不覆盖
    const rule = ruleReview(c);
    const ai = c.ai_review || null;
    let verdict = rule.verdict, reason = rule.reason, source = "rule";
    if(ai && ai.verdict){
      verdict = ai.verdict; reason = ai.reason || reason; source = "ai";
    }
    if(verdict){
      state.cards[c.file] = state.cards[c.file] || {note:""};
      state.cards[c.file].verdict=verdict;
      state.cards[c.file].reason=reason;
      state.cards[c.file].source=source;
    }
  }
  saveState(); render();
}

function renderApproved(){
  const approved = BATCH.cards.filter(c => (state.cards[c.file]||{}).verdict==="approved");
  document.getElementById("approved-summary").textContent = `已通过 ${approved.length} 张（合格后从网格隐藏，可撤销退回）`;
  document.getElementById("approved-list").innerHTML = approved.map(c=>
    `<div class="approved-item"><span>${esc(c.file)}</span><button onclick="undoApproved('${esc(c.file)}')">撤销</button></div>`
  ).join("");
}
function undoApproved(file){
  const st = state.cards[file];
  if(st){ delete st.verdict; st.source="manual"; st.reason=""; }
  saveState(); render();
}

// 按钮2：导出不合格返工清单（离线重做后放回批次目录，刷新页面再复核）
function exportRework(){
  const rework = BATCH.cards.filter(c=>(state.cards[c.file]||{}).verdict==="pending").map(c=>{
    const st = state.cards[c.file]||{};
    return {file:c.file, video:c.video||"", dimension:c.dimension||"",
            frame:c.frame||"",
            reason: st.reason || (c.ai_review&&c.ai_review.reason) || "",
            note: st.note || "", suggestion: ""};
  });
  const payload = {schema_version:"1.0", batch:BATCH.batch, exported_at:new Date().toISOString(),
                   round:1, count:rework.length, rework};
  download("rework-list.json", JSON.stringify(payload,null,2), "application/json;charset=utf-8");
}

function refreshStat(){
  const cs = Object.values(state.cards);
  const approved = cs.filter(x=>x.verdict==="approved").length;
  const pending = cs.filter(x=>x.verdict==="pending").length;
  const todo = BATCH.cards.length - approved - pending;
  document.getElementById("stat").textContent = `合格 ${approved} / 不合格 ${pending} / 待确认 ${todo}（共 ${BATCH.cards.length}）`;
}

function reviewPayload(){
  const approved=[], pending=[];
  for(const c of BATCH.cards){
    const st=state.cards[c.file];
    if(!st||!st.verdict) continue;
    if(st.verdict==="approved") approved.push(c.file);
    else pending.push({file:c.file, note:st.note||"", reason:st.reason||""});
  }
  return {schema_version:"1.0", batch:BATCH.batch, exported_at:new Date().toISOString(),
          round:1, approved, pending};
}

function download(name, text, mime){
  const blob=new Blob([text],{type:mime||"application/json;charset=utf-8"});
  const a=document.createElement("a"); a.href=URL.createObjectURL(blob); a.download=name;
  document.body.appendChild(a); a.click(); a.remove(); URL.revokeObjectURL(a.href);
}

function exportReview(){
  const p=reviewPayload();
  download("card-review.json", JSON.stringify(p,null,2), "application/json;charset=utf-8");
}

function exportShowcase(){
  const p=reviewPayload();
  const approvedSet=new Set(p.approved);
  const cards=BATCH.cards.filter(c=>approvedSet.has(c.file));
  const rows=cards.map(c=>`<figure><img src="${esc(c.src)}"><figcaption>${esc(c.dimension)}${c.video?" · "+esc(c.video):""}<br>${esc(c.standard_action||"")}</figcaption></figure>`).join("");
  const html=`<!DOCTYPE html><html lang="zh-CN"><head><meta charset="utf-8"><title>${esc(BATCH.batch)} 展示版</title>
<style>body{font-family:-apple-system,"PingFang SC",sans-serif;max-width:960px;margin:0 auto;padding:24px}figure{margin:24px 0}img{max-width:100%;border-radius:8px}figcaption{color:#555;font-size:13px;margin-top:6px}</style></head>
<body><h1>${esc(BATCH.batch)}</h1><p>${esc(BATCH.meta.subject_features||"")}</p>${rows}</body></html>`;
  download(BATCH.batch+"-展示版.html", html, "text/html;charset=utf-8");
}

render();
</script>
</body>
</html>
"""


def main():
    ap = argparse.ArgumentParser(description="生成复核工作台静态页面（第三档）")
    ap.add_argument("batch_dir", help="批次产物目录")
    ap.add_argument("--out", default="review.html", help="输出 HTML 文件名（相对批次目录）")
    args = ap.parse_args()

    batch_dir = os.path.abspath(args.batch_dir)
    if not os.path.isdir(batch_dir):
        print(f"[FAIL] 批次目录不存在: {batch_dir}")
        return 1

    data = load_json(os.path.join(batch_dir, JSON_NAME))
    gate = load_json(os.path.join(batch_dir, GATE_NAME))
    ai_review = load_json(os.path.join(batch_dir, AI_REVIEW_NAME))
    snapshot = build_snapshot(batch_dir, data, gate, ai_review)

    html = TEMPLATE.replace("__BATCH_JSON__", json.dumps(snapshot, ensure_ascii=False))
    html = html.replace("__BATCH_NAME__", esc_html(snapshot["batch"]))

    out_path = os.path.join(batch_dir, args.out)
    with open(out_path, "w", encoding="utf-8") as f:
        f.write(html)
    print(f"复核工作台页面已生成：{out_path}")
    print(f"成卡 {len(snapshot['cards'])} 张；闸门 PASS {snapshot['gate_summary']['PASS']} / "
          f"WARN {snapshot['gate_summary']['WARN']} / FAIL {snapshot['gate_summary']['FAIL']}")
    return 0


def esc_html(s):
    return str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


if __name__ == "__main__":
    raise SystemExit(main())
