// 搏击复盘工作台前端；数据由本地 Flask 服务聚合批次目录产物，状态写回目录 JSON。
const $ = (s) => document.querySelector(s);
let BATCH_DIR = "";
let DATA = null;
let currentNode = "1";
let cardFilter = "all";
const collapsedGroups = new Set();
// 定向返工勾选集（前端内存，存成卡文件名；提交时按当前批次现存卡过滤）
const selectedCards = new Set();
// 不合格原因分组固定顺序（与后端 POINT_TAG 对应）；一张卡多标签，跨组重复出现
const TAG_GROUPS = ["遮挡", "残留", "不完整", "占比", "避让"];
// 最近一次脚本结果文案；面板重建后回填，避免被重渲染冲掉
const lastHint = {};
const HINT_EL = { "1": "extractHint", "2": "analyzeHint", "3": "reworkHint", "4": "reportHint" };

// 核查表可选值：status 固定下拉；evidence_level 文本 + 下拉推荐
const CHECKLIST_STATUS_OPTS = ["表现好", "待加强", "本次未观察到", "证据不足·建议慢放复核"];
const CHECKLIST_EVIDENCE_OPTS = ["充分", "一般", "不足·建议慢放复核", "本次未观察到", "证据不足·建议慢放复核"];

// 各环节约束 / 验收标准，口径摘自 references/acceptance-rubric.md、stage-checklist.md；阈值为原文。
// 说明（目标）取后端 node.desc；本常量只承载约束条目与量化验收阈值。
const NODE_BRIEF = {
  "1": {
    constraints: [
      "视频 / 图片清晰可辨、主体可锁定；看不清、被挡归入证据不足，不硬下结论",
      "对照护胸 / 护腿 / 头盔 / 服装 / 拳套锁定主角，排除场边人员",
      "概览帧只用于定位场景，不在概览帧上下结论",
    ],
    acceptance: [
      "每段 id / duration / resolution / fps 非空，状态标注在枚举内（缺元数据 FAIL）",
      "候选时间码 meta.candidates 非空",
      "前置评估四字段（年龄段 / 训练阶段 / 本次重点 / 难度预期）非空，缺省须备注（缺字段 FAIL）",
      "受限素材（远景 / 遮挡 / 模糊 / 竖屏 / 背影）逐条标注原因，未漏标",
      "通过标准：特征卡 + 前置评估 + 候选时间码齐备，交接节点二",
    ],
  },
  "2": {
    constraints: [
      "先排除速度 / 节奏 / 时长造成的表象，再判技术问题",
      "逐关键点对照标准要点；每条结论绑定时间区间、部位与证据帧",
      "证据不足不写成定论；跨段核对不串人",
    ],
    acceptance: [
      "问题结论 ≥1 清晰帧；反复习惯 ≥2 帧",
      "结构化清单必填 12 字段无缺失（缺字段 FAIL）",
      "编号前缀规范（亮点 L… / 问题 P… / 待复核），充分度取值在枚举内",
      "时间区间 + 部位 + 证据帧一一对应，证据帧真实存在（帧缺失 FAIL）",
      "通过标准：字段完整、分档清楚、证据可溯源，交接节点三",
    ],
  },
  "3": {
    constraints: [
      "双方头盔到脚靴、出拳手臂完整；正面遮挡先移除，移除不了换干净帧，换不到降级占位，不靠压淡硬盖",
      "标签优先底部留白带 → 右下 → 左下；不压头盔 / 躯干 / 拳套 / 护腿 / 脚靴，不插两人夹空",
      "保留双方、场地、擂台、沙袋；移除其他人员、锥桶、杂物、货架",
      "失真信号（变色 / 多肢体 / 串人 / 站位调换 / 场景重绘 / 杂物回潮）整张重生或换帧，不硬留废图",
      "问题卡红圈 + 绿箭头；亮点卡仅绿箭头；占位卡只作受限示意、不计合格",
    ],
    acceptance: [
      "取景：双方联合 bbox 四边外扩 20%~50%；头顶上约 10%、脚下一小段、左右 20~30%；宽高比 ≥3:4；主体框距边界 ≥8px",
      "主角高度占比：竖屏 ≥50%；横屏完整优先、占比尽量提高；原生主角高度约 ≥200px（随素材校准）",
      "分辨率：底图宽 ≥1600px；JPG 单卡 ≥500KB；素材受限记 WARN",
      "标签安全边距 12–16px；不超界、不叠压",
      "文案：问题卡两行（当前问题 + 正确做法）、亮点卡单行、占位卡两行（待复核 + 正确做法，不下定论）；备选纠正 ≤2 条",
      "每段精读底图 ≥10 张；成卡合计下限 10、常规 10~15、优秀可 ≤30（16~30 记 WARN 并留痕）；占位卡不计合格",
      "通过标准：清晰度、占比、避让全部达标",
    ],
  },
  "4": {
    constraints: [
      "只纳入合格清单内成卡；待完善意见、内部备注、返工痕迹不进对外展示版",
      "一条一纠正，备选 ≤2；不写“提高意识”类空目标",
    ],
    acceptance: [
      "每段成稿 5~15 页 A4（折算：10~30 图 + 分段正文 800~2000 字）",
      "核查表九维度齐全（缺维度 FAIL）；训练表固定 4 列头、建议项 ≥5 行",
      "教学闭环 WHAT → SO WHAT → NOW WHAT 字段齐全；孩子话字段存在、无术语词",
      "条目与成卡逐一对应，时间码 / 部位 / 证据帧一致",
      "交付物：docx + 单张截图包；批次独立命名不覆盖；默认彩色",
      "通过标准：结构、篇幅、闭环、图文、交付物全部达标方可交付",
    ],
  },
};

const VERDICT = { approved: "合格", staged: "暂存合格", pending: "不合格", review: "待确认" };
const PA_FIELDS = [
  { key: "age", label: "年龄段", type: "input" },
  { key: "stage", label: "训练阶段", type: "input" },
  { key: "focus", label: "本次重点", type: "textarea" },
  { key: "kid_difficulty", label: "低龄难度预期", type: "textarea" },
];

// 健壮 fetch：后端 500 HTML / 非 JSON 时给出可读错误，避免 r.json() 抛 SyntaxError 被静默吞掉
async function fetchJson(url, options) {
  let r, text = "";
  try {
    r = await fetch(url, options);
    text = await r.text();
  } catch (err) {
    throw new Error("网络请求失败：" + (err && err.message || err));
  }
  let data = null;
  if (text) {
    try { data = JSON.parse(text); }
    catch (e) { throw new Error(`响应不是有效数据（HTTP ${r.status}），页面需刷新重试`); }
  }
  if (!r.ok) throw new Error((data && data.error) || `请求失败（HTTP ${r.status}）`);
  return data;
}

async function loadBatch() {
  const dir = $("#batchDir").value.trim();
  if (!dir) return;
  BATCH_DIR = dir;
  try {
    DATA = await fetchJson(`/api/batch?dir=${encodeURIComponent(dir)}`);
    render();
    const reset = $("#btnReset");
    if (reset) { reset.disabled = false; reset.textContent = "清空批次重来"; }
  } catch (err) {
    $("#stat").textContent = "加载失败：" + err.message;
    const reset = $("#btnReset");
    if (reset) reset.disabled = true;
  }
}

function artifactUrl(rel) {
  return `/api/artifact?dir=${encodeURIComponent(BATCH_DIR)}&path=${encodeURIComponent(rel)}`;
}

function counts() {
  const c = { approved: 0, staged: 0, pending: 0, review: 0, total: (DATA.cards || []).length };
  for (const card of DATA.cards) {
    const v = card.verdict || "";
    if (v === "approved") c.approved++;
    else if (v === "staged") c.staged++;
    else if (v === "pending") c.pending++;
    else if (v === "review") c.review++;
  }
  return c;
}

function renderStat() {
  const c = counts();
  $("#stat").textContent = `合格 ${c.approved} / 暂存 ${c.staged} / 不合格 ${c.pending} / 待确认 ${c.review}（共 ${c.total}）`;
}

// 返工按钮计数 / 启用态随三态判定联动：判定后按钮不能停留在旧计数或 disabled
function updateReworkBtn() {
  const rb = $("#btnRework");
  if (!rb) return;
  const c = counts();
  rb.textContent = `整批返工·自动多轮（${c.pending} 张）`;
  rb.disabled = !c.pending;
}

// 勾选返工按钮：仅统计当前批次现存卡中被勾选的数量
function selectedList() {
  const files = new Set((DATA.cards || []).map(x => x.file));
  return (DATA.cards || []).filter(x => selectedCards.has(x.file) && files.has(x.file));
}
function updateSelectedBtn() {
  const sb = $("#btnReworkSelected");
  if (!sb) return;
  const n = selectedList().length;
  sb.textContent = `返工勾选卡（${n} 张）`;
  sb.disabled = !n;
}

// 采纳 / 撤销暂存按钮计数与启用态随判定联动
function updateStagedBtns() {
  const c = counts();
  const adopt = $("#btnAdoptStaged");
  const unstage = $("#btnUnstage");
  if (adopt) { adopt.textContent = `确认采纳暂存（${c.staged} 张）`; adopt.disabled = !c.staged; }
  if (unstage) unstage.disabled = !c.staged;
}

// ---------- 顶部：批次元信息 + 证据链摘要 ----------
function renderMeta() {
  const bar = $("#metaBar");
  if (!DATA) { bar.classList.add("hidden"); return; }
  const videos = (DATA.meta && DATA.meta.videos) || [];
  const tr = DATA.trace || {};
  const videoHtml = videos.map(v => {
    const flags = (v.flags || []).map(f => `<span class="flag">${escapeHtml(f)}</span>`).join("");
    return `<span class="meta-item">${escapeHtml(v.id)}：<b>${escapeHtml(v.duration ? v.duration + "s" : "")}</b> ${escapeHtml(v.resolution || "")}${flags}</span>`;
  }).join("");
  bar.innerHTML = `
    <span class="meta-item">批次：<b>${escapeHtml(DATA.batch || "")}</b></span>
    ${videoHtml}
    <span class="meta-item">证据链：已核 <b>${tr.checked ?? "—"}</b> / 成卡 <b>${tr.cards ?? "—"}</b> / 精读帧 <b>${tr.frames ?? "—"}</b> / 问题 <b>${tr.problem_count ?? 0}</b></span>`;
  bar.classList.remove("hidden");
}

// ---------- 左侧导航 ----------
function navStatus(checks) {
  const st = (checks || []).map(c => c.status);
  if (st.includes("FAIL")) return "fail";
  if (st.includes("WARN")) return "warn";
  if (st.length) return "pass";
  return "none";
}

function navBadge(checks) {
  const st = (checks || []).map(c => c.status);
  if (st.includes("FAIL")) return `<span class="badge FAIL">FAIL</span>`;
  if (st.includes("WARN")) return `<span class="badge WARN">WARN</span>`;
  if (st.length) return `<span class="badge PASS">PASS</span>`;
  return `<span class="badge SKIP">—</span>`;
}

function renderNav() {
  const nav = $("#nav");
  if (!DATA) { nav.innerHTML = ""; return; }
  nav.innerHTML = DATA.nodes.map(n => `
    <div class="nav-item st-${navStatus(n.checks)} ${n.id === currentNode ? "active" : ""}" data-node="${n.id}">
      <span class="seq">${n.id}</span>
      <span class="nav-title">${escapeHtml(n.title.replace(/^节点[一二三四]\s*·\s*/, ""))}</span>
      <span class="nav-badge">${navBadge(n.checks)}</span>
    </div>`).join("");
  nav.querySelectorAll(".nav-item").forEach(el => {
    el.addEventListener("click", () => {
      currentNode = el.dataset.node;
      renderNav();
      const target = document.getElementById("node-" + currentNode);
      if (target) target.scrollIntoView({ behavior: "smooth", block: "start" });
    });
  });
}

// ---------- 通用片段 ----------
function checksHtml(checks) {
  if (!checks || !checks.length) return `<div class="hint">暂无闸门记录</div>`;
  return `<div class="checks">` + checks.map(c =>
    `<span class="badge ${c.status}">${c.status} ${escapeHtml(c.id)} ${escapeHtml(c.text)}</span>`
  ).join("") + `</div>`;
}

function outputsHtml(node) {
  if (!node.outputs || !node.outputs.length) return `<div class="hint">暂无产物</div>`;
  return `<div class="outputs">` + node.outputs.map(o => {
    if (o.kind === "video" && o.rel) return `<span class="out-item"><a href="${artifactUrl(o.rel)}" target="_blank">${escapeHtml(o.name)}</a></span>`;
    if ((o.kind === "image" || o.kind === "doc" || o.kind === "archive") && o.rel)
      return `<span class="out-item"><a href="${artifactUrl(o.rel)}" target="_blank">${escapeHtml(o.name)}</a></span>`;
    return `<span class="out-item">${escapeHtml(o.name)}</span>`;
  }).join("") + `</div>`;
}

function previewHtml(node) {
  const items = node.outputs.filter(o => o.kind === "image" || o.kind === "video");
  if (!items.length) return "";
  return `<div class="preview-grid">` + items.map(o => {
    if (o.kind === "video" && !o.rel) {
      return `<div class="preview"><div class="cap">${escapeHtml(o.name)}：原片未在本批目录</div></div>`;
    }
    const tag = o.kind === "video"
      ? `<video src="${artifactUrl(o.rel)}" controls></video>`
      : `<img src="${artifactUrl(o.rel)}" alt="">`;
    return `<div class="preview">${tag}<div class="cap">${escapeHtml(o.name)}</div></div>`;
  }).join("") + `</div>`;
}

// ---------- 节点一：前置评估 ----------
function preassessmentHtml() {
  const pa = DATA.preassessment || {};
  const altKey = (k) => (k === "kid_difficulty" ? "difficulty" : "");
  const val = (k) => escapeHtml(pa[k] || pa[altKey(k)] || "");
  return `<div class="pa-form">` + PA_FIELDS.map(f => `
    <div class="pa-field">
      <label>${escapeHtml(f.label)}</label>
      ${f.type === "textarea"
        ? `<textarea data-pa="${f.key}" rows="2">${val(f.key)}</textarea>`
        : `<input data-pa="${f.key}" value="${val(f.key)}">`}
    </div>`).join("") + `</div>`;
}

// ---------- 节点二：帧缩略 ----------
function frameGroupKey(rel, name) {
  const m = rel.match(/\/(V\d+)\//) || name.match(/^(V\d+)/);
  return m ? m[1] : "其他";
}

function groupFrames(list) {
  const groups = {};
  (list || []).forEach(f => {
    const g = frameGroupKey(f.rel, f.name);
    (groups[g] = groups[g] || []).push(f);
  });
  return groups;
}

function frameGridHtml(list, groupName) {
  return `<div class="frame-group">
    <div class="group-head">${escapeHtml(groupName)} · ${list.length} 张</div>
    <div class="frame-grid">` + list.map(f => `
      <figure style="margin:0">
        <img src="${artifactUrl(f.rel)}" alt="" loading="lazy">
        <figcaption class="fcap">${escapeHtml(f.name)}</figcaption>
      </figure>`).join("") + `</div></div>`;
}

function framesHtml(node) {
  const frames = node.frames || {};
  const detailGroups = groupFrames(frames.detail);
  const overviewGroups = groupFrames(frames.overview);
  const detailHtml = Object.keys(detailGroups).sort().map(g => frameGridHtml(detailGroups[g], "精读帧 · " + g)).join("");
  const overviewCount = (frames.overview || []).length;
  const ovKey = "overview";
  const ovOpen = !collapsedGroups.has(ovKey);
  const overviewHtml = `<div class="frame-group">
    <button class="frame-collapse" data-collapse="${ovKey}">${ovOpen ? "▾ 收起" : "▸ 展开"}概览候选池 · ${overviewCount} 张</button>
    <div class="${ovOpen ? "" : "hidden"}">${Object.keys(overviewGroups).sort().map(g => frameGridHtml(overviewGroups[g], "概览 · " + g)).join("")}</div>
  </div>`;
  return `${detailHtml}${overviewHtml}`;
}

// 核查表四档 → 徽标类别（只读展示，不改判定）
function optsWithCurrent(opts, cur) {
  const list = (!cur || opts.includes(cur)) ? opts : [...opts, cur];
  return list.map(o => `<option value="${escapeHtml(o)}"${o === cur ? " selected" : ""}>${escapeHtml(o)}</option>`).join("");
}

// 核查表（9 维度）一期可编辑：状态 / 区间 / 证据级别 / 备注；维度只读；问题条目 issues 本轮只读
function checklistHtml(list) {
  if (!list || !list.length) return "";
  const rows = list.map(c => `
    <tr data-dimension="${escapeHtml(c.dimension || "")}">
      <td>${escapeHtml(c.dimension || "")}</td>
      <td><select class="cl-status" data-field="status">${optsWithCurrent(CHECKLIST_STATUS_OPTS, c.status || "")}</select></td>
      <td><input class="cl-interval" data-field="interval" type="text" value="${escapeHtml(c.interval || "")}" placeholder="视频1 00:12–00:14"></td>
      <td><input class="cl-evidence" data-field="evidence_level" type="text" list="cl-evidence-opts" value="${escapeHtml(c.evidence_level || "")}"></td>
      <td><textarea class="cl-note" data-field="note" rows="2">${escapeHtml(c.note || "")}</textarea></td>
    </tr>`).join("");
  return `<div class="zone">
    <div class="zone-head"><div class="block-title">核查表（${list.length} 维度）</div><button class="btn" id="btnSaveChecklist">保存核查表</button></div>
    <table class="review-table cl-table"><thead><tr><th>维度</th><th>状态</th><th>区间</th><th>证据级别</th><th>备注</th></tr></thead><tbody>${rows}</tbody></table>
    <datalist id="cl-evidence-opts">${CHECKLIST_EVIDENCE_OPTS.map(o => `<option value="${escapeHtml(o)}">`).join("")}</datalist>
  </div>`;
}

// 问题 / 亮点清单条目只读视图：编号维度部位、区间、现象、正确做法、孩子话、对应成卡
function issuesHtml(list) {
  if (!list || !list.length) return "";
  const cards = list.map(it => {
    const card = it.card || {};
    const head = [it.id, it.dimension, it.body_part].filter(Boolean).map(escapeHtml).join(" · ");
    const meta = [it.interval ? "区间：" + it.interval : "", it.evidence_level ? "证据：" + it.evidence_level : "",
      card.file ? "成卡：" + card.file : ""].filter(Boolean).map(escapeHtml).join("｜");
    return `<div class="review-card">
      <div class="meta">
        <div class="dim">${head}</div>
        <div class="note">${meta}</div>
        ${it.observation ? `<div class="note">现象：${escapeHtml(it.observation)}</div>` : ""}
        ${it.standard_action ? `<div class="note">正确做法：${escapeHtml(it.standard_action)}</div>` : ""}
        ${it.drill ? `<div class="note">练习方法：${escapeHtml(it.drill)}</div>` : ""}
        ${it.acceptance ? `<div class="note">达标检查：${escapeHtml(it.acceptance)}</div>` : ""}
        ${it.kid_line ? `<div class="note">孩子话：${escapeHtml(it.kid_line)}</div>` : ""}
      </div>
    </div>`;
  }).join("");
  return `<div class="zone">
    <div class="zone-head"><div class="block-title">问题 / 亮点清单（${list.length} 条）</div></div>
    <div class="card-grid">${cards}</div>
  </div>`;
}

// ---------- 节点三：成卡 ----------
// 返工动作标签：草稿就绪 / 保留 / 受阻；受阻原因如实带出，不硬造画面
function rwLabel(c) {
  switch (c.rework_action) {
    case "resampled": return `草稿就绪 → 待页面确认`;
    case "kept": return "保留当前帧";
    case "blocked": return `受阻：${c.rework_reason || "本地无框可依，待近景素材或云端清理"}`;
    default: return "";
  }
}

// 六点验收台账徽标：overall ∈ PASS/WARN/FAIL/未核验；无台账字段不显示
const ACCEPT_CLASS = { PASS: "PASS", WARN: "WARN", FAIL: "FAIL", "未核验": "SKIP" };
const ACCEPT_TEXT = { PASS: "验收合格", WARN: "验收受限", FAIL: "验收不达标", "未核验": "待L2复核" };
function acceptanceBadge(c) {
  const v = c.acceptance_overall || "";
  if (!v) return "";
  const cls = ACCEPT_CLASS[v] || "SKIP";
  return `<span class="badge ${cls}">${escapeHtml(ACCEPT_TEXT[v] || v)}</span>`;
}

// 返工台账状态徽标：adopted/open/blocked/stagnant/exhausted
const ROUND_TAG = {
  adopted: ["rw-adopted", "已采纳"],
  open: ["rw-open", "待处理"],
  blocked: ["rw-blocked", "受阻"],
  stagnant: ["rw-stagnant", "停滞"],
  exhausted: ["rw-exhausted", "超轮次"],
};
function roundsBadge(c) {
  const s = c.rework_status || "";
  if (!s || !ROUND_TAG[s]) return "";
  const [cls, label] = ROUND_TAG[s];
  const round = c.rework_last_round ? ` · 第${c.rework_last_round}轮` : "";
  return `<span class="rework-tag ${cls}">${escapeHtml(label)}${round}</span>`;
}

// 不合格原因标签：多标签；pending_tags（未核验）对应标签标“待复核”，不算已判不合格
function tagChips(c) {
  const tags = c.tags || [];
  if (!tags.length) return "";
  const pending = new Set(c.pending_tags || []);
  return tags.map(t => {
    const cls = pending.has(t) ? "tag-chip tag-pending" : "tag-chip";
    const tip = pending.has(t) ? "·待复核" : "";
    return `<span class="${cls}">${escapeHtml(t)}${tip}</span>`;
  }).join("");
}

// 本地已达上限徽标：停滞 / 超轮次卡 → 建议人工送云端擦除补全（不自动调云）
function limitBadge(c) {
  if (!c.local_limit) return "";
  return `<span class="rework-tag rw-cloud-limit" title="本地返工停滞 / 达轮次上限，再循环已无法改进">建议云端</span>`;
}

// 节点三台账汇总条：验收四态 + 返工五态与收敛标记；台账缺失返回空串
function ledgerSummaryHtml(node) {
  const acc = node.acceptance || {};
  const rc = node.rework_rounds || {};
  const accC = acc.counts || {};
  const rdC = rc.counts || {};
  const hasAcc = ["PASS", "WARN", "FAIL", "未核验"].some(k => accC[k]);
  const hasRc = Object.keys(rdC || {}).length > 0;
  if (!hasAcc && !hasRc) return "";
  const badges = [];
  if (hasAcc) {
    badges.push(`<span class="badge PASS">验收 PASS ${accC.PASS || 0}</span>`);
    badges.push(`<span class="badge WARN">受限 ${accC.WARN || 0}</span>`);
    badges.push(`<span class="badge FAIL">不达标 ${accC.FAIL || 0}</span>`);
    badges.push(`<span class="badge SKIP">待复核 ${accC["未核验"] || 0}</span>`);
  }
  if (hasRc) {
    badges.push(`<span class="rework-tag rw-adopted">采纳 ${rdC.adopted || 0}</span>`);
    badges.push(`<span class="rework-tag rw-open">待处理 ${rdC.open || 0}</span>`);
    badges.push(`<span class="rework-tag rw-blocked">受阻 ${rdC.blocked || 0}</span>`);
    if (rdC.stagnant) badges.push(`<span class="rework-tag rw-stagnant">停滞 ${rdC.stagnant}</span>`);
    if (rdC.exhausted) badges.push(`<span class="rework-tag rw-exhausted">超轮次 ${rdC.exhausted}</span>`);
    badges.push(rc.converged
      ? `<span class="badge PASS">返工收敛</span>`
      : `<span class="badge SKIP">未收敛</span>`);
  }
  return `<div class="stage-summary ledger-summary">${badges.join("")}</div>`;
}

function draftCompareHtml(c) {
  if (c.rework_action !== "resampled" || !c.draft) return "";
  return `
    <div class="draft-compare">
      <figure class="draft-cell">
        <img src="${artifactUrl(c.src)}" alt="原卡" loading="lazy">
        <figcaption>原卡</figcaption>
      </figure>
      <figure class="draft-cell">
        <img src="${artifactUrl(c.draft)}" alt="返工草稿" loading="lazy">
        <figcaption>返工草稿</figcaption>
      </figure>
    </div>
    <div class="draft-actions">
      <button class="btn adopt-btn" data-adopt="${escapeHtml(c.file)}">采用草稿</button>
      <button class="btn keep-btn" data-keep="${escapeHtml(c.file)}">保留原卡</button>
    </div>`;
}

// 半自动云端清理图对照：受阻卡会话内清理落 cloud.png 后，在此与原卡并排复核
function cloudCompareHtml(c) {
  if (!c.cloud) return "";
  return `
    <div class="draft-compare">
      <figure class="draft-cell">
        <img src="${artifactUrl(c.src)}" alt="原卡" loading="lazy">
        <figcaption>原卡</figcaption>
      </figure>
      <figure class="draft-cell">
        <img src="${artifactUrl(c.cloud)}" alt="云端清理" loading="lazy">
        <figcaption>云端清理</figcaption>
      </figure>
    </div>
    <div class="draft-actions">
      <button class="btn adopt-cloud" data-adopt-cloud="${escapeHtml(c.file)}">采用云端图</button>
      <button class="btn keep-btn" data-keep="${escapeHtml(c.file)}">保留原卡</button>
    </div>`;
}

// 下区返工卡：主图取处理后新图（草稿优先，其次云端清理图），无新图则保留原卡
function reworkMainImage(c) {
  if (c.draft) return { url: c.draft, alt: "返工草稿" };
  if (c.cloud) return { url: c.cloud, alt: "云端清理" };
  return { url: c.src, alt: "成卡" };
}

// 下区返工卡：采纳新图 / 保留原卡；无新图不出采纳按钮
function reworkActionsHtml(c) {
  if (c.draft) return `<div class="draft-actions">
      <button class="btn adopt-btn" data-adopt="${escapeHtml(c.file)}">采用草稿</button>
      <button class="btn keep-btn" data-keep="${escapeHtml(c.file)}">保留原卡</button>
    </div>`;
  if (c.cloud) return `<div class="draft-actions">
      <button class="btn adopt-cloud" data-adopt-cloud="${escapeHtml(c.file)}">采用云端图</button>
      <button class="btn keep-btn" data-keep="${escapeHtml(c.file)}">保留原卡</button>
    </div>`;
  return "";
}

function verdictHtml(c) {
  return `
      <div class="verdict">
        <button class="v-ok ${c.verdict === "staged" ? "active" : ""}" data-v="staged">暂存合格</button>
        <button class="v-bad ${c.verdict === "pending" ? "active" : ""}" data-v="pending">不合格</button>
        <button class="v-hold ${c.verdict === "review" ? "active" : ""}" data-v="review">待确认</button>
      </div>
      <input class="reason-input" placeholder="改进意见 / 理由（可选）" value="${escapeHtml(c.reason || "")}">`;
}

// 上区合格卡：去顶部重复大图，保留下方并排对照（原卡 / 云端清理）；无新图卡只留文字
function approvedCardHtml(c) {
  return `
    <div class="review-card" data-file="${escapeHtml(c.file)}">
      <div class="meta">
        <div class="dim">${escapeHtml(c.dimension || c.kind)}</div>
        <div class="note">${escapeHtml(c.note || c.visible_detail || "")}</div>
        <div class="tag-row">${tagChips(c)}</div>
        ${c.verdict === "approved" ? `<div class="rework-tag rw-resampled">已采纳合格</div>` : ""}
        ${c.rework_action ? `<div class="rework-tag rw-${c.rework_action}">${escapeHtml(rwLabel(c))}</div>` : ""}
        ${acceptanceBadge(c)}${roundsBadge(c)}${limitBadge(c)}
      </div>
      ${draftCompareHtml(c)}
      ${cloudCompareHtml(c)}
      ${verdictHtml(c)}
    </div>`;
}

// 下区返工对照卡：只展示处理后新图，去掉重复原图；问题描述与改进意见自动带出
function reworkCardHtml(c) {
  const img = reworkMainImage(c);
  const checked = selectedCards.has(c.file) ? "checked" : "";
  return `
    <div class="review-card" data-file="${escapeHtml(c.file)}">
      <label class="card-check"><input type="checkbox" class="card-check-box" data-file="${escapeHtml(c.file)}" ${checked}> 选中标返</label>
      <img src="${artifactUrl(img.url)}" alt="${escapeHtml(img.alt)}" loading="lazy">
      <div class="meta">
        <div class="dim">${escapeHtml(c.dimension || c.kind)}</div>
        <div class="note">${escapeHtml(c.note || c.visible_detail || "")}</div>
        <div class="tag-row">${tagChips(c)}</div>
        ${c.verdict === "approved" ? `<div class="rework-tag rw-resampled">已采纳合格</div>` : ""}
        ${c.rework_action ? `<div class="rework-tag rw-${c.rework_action}">${escapeHtml(rwLabel(c))}</div>` : ""}
        ${acceptanceBadge(c)}${roundsBadge(c)}${limitBadge(c)}
      </div>
      ${reworkActionsHtml(c)}
      ${verdictHtml(c)}
    </div>`;
}

function cardHtml(c) {
  const isApproved = c.verdict === "approved" || c.verdict === "staged";
  return isApproved ? approvedCardHtml(c) : reworkCardHtml(c);
}

function cardGrid(list) {
  if (!list.length) return `<div class="hint">暂无成卡</div>`;
  return `<div class="card-grid">` + list.map(cardHtml).join("") + `</div>`;
}

// 待处理卡按不合格原因分组：一卡多标签，跨组重复出现；无标签归“台账待生成”
function groupedCardsHtml(list) {
  if (!list.length) return `<div class="hint">当前筛选暂无卡片</div>`;
  const byGroup = {};
  const ungrouped = [];
  for (const c of list) {
    const tags = c.tags || [];
    if (!tags.length) { ungrouped.push(c); continue; }
    for (const t of tags) (byGroup[t] = byGroup[t] || []).push(c);
  }
  let html = "";
  for (const g of TAG_GROUPS) {
    const arr = byGroup[g];
    if (!arr || !arr.length) continue;
    html += `<div class="frame-group">
      <div class="group-head">${escapeHtml(g)} · ${arr.length} 张</div>
      <div class="card-grid">${arr.map(cardHtml).join("")}</div>
    </div>`;
  }
  if (ungrouped.length) {
    html += `<div class="frame-group">
      <div class="group-head">未分类 · 台账待生成 · ${ungrouped.length} 张</div>
      <div class="card-grid">${ungrouped.map(cardHtml).join("")}</div>
    </div>`;
  }
  return html;
}

function cardsHtml(cards) {
  if (!cards.length) return `<div class="hint">暂无成卡</div>`;
  const visible = (c) => {
    if (cardFilter === "all") return true;
    return (c.verdict || "") === cardFilter;
  };
  const list = cards.filter(visible);
  return groupedCardsHtml(list);
}

// 闸门卡级标记区：展示 FAIL/WARN 未达标成卡与来源检查项；并入返工走现有 pending 链路
function gateMarkHtml(marks) {
  if (!marks || !marks.length) return "";
  const rows = marks.map(m => {
    const badge = `<span class="badge ${m.status}">${m.status}</span>`;
    const src = (m.sources || []).map(s => escapeHtml(s.label || s.id || "")).filter(Boolean).join("、");
    const detail = (m.details || []).join("；");
    return `<div class="review-card" data-file="${escapeHtml(m.file)}">
      <div class="meta">
        <div class="dim">${badge} ${escapeHtml(m.file)}</div>
        <div class="note">${src ? escapeHtml(src) : ""}${detail ? `<br>${escapeHtml(detail)}` : ""}</div>
      </div>
    </div>`;
  }).join("");
  return `<div class="zone gate-mark-zone">
    <div class="zone-head"><div class="block-title">闸门标记待处理（${marks.length}）</div></div>
    <div class="card-grid">${rows}</div>
    <div class="actions" style="margin-top:12px">
      <button class="btn" id="btnGateMark">并入返工（置为不合格）</button>
      <span class="hint">仅把闸门标记且尚未合格 / 暂存的卡置为不合格；已合格、暂存卡不受影响。</span>
    </div>
  </div>`;
}

// 已合格区：approved / staged；返工对照区：其余（pending / review / 未判定）
function splitApproved(cards) {
  const approved = cards.filter(c => c.verdict === "approved" || c.verdict === "staged");
  const rest = cards.filter(c => !(c.verdict === "approved" || c.verdict === "staged"));
  return { approved, rest };
}

function filterBarHtml() {
  const c = counts();
  const items = [
    ["all", `全部 ${c.total}`],
    ["approved", `已合格 ${c.approved}`],
    ["staged", `暂存 ${c.staged}`],
    ["pending", `不合格 ${c.pending}`],
    ["review", `待确认 ${c.review}`],
  ];
  return `<div class="card-toolbar">` + items.map(([k, label]) =>
    `<button class="filter-chip ${cardFilter === k ? "active" : ""}" data-filter="${k}">${label}</button>`
  ).join("") + `</div>`;
}

// ---------- 面板装配：四环节纵向平铺 ----------
function nodeBlock(node, extra) {
  const brief = NODE_BRIEF[node.id] || { constraints: [], acceptance: [] };
  const el = document.createElement("section");
  el.className = "node";
  el.id = "node-" + node.id;
  el.innerHTML = `
    <div class="node-head">
      <div class="node-head-left">
        <span class="head-dot st-${navStatus(node.checks)}"></span>
        <h2>${escapeHtml(node.title)}</h2>
      </div>
      <div class="node-head-right">${navBadge(node.checks)}</div>
    </div>
    <div class="brief">
      <div class="brief-row">
        <div class="block-title">环节说明</div>
        <div class="desc">${escapeHtml(node.desc)}</div>
      </div>
      <div class="brief-row">
        <div class="block-title">约束</div>
        <div class="rules">${brief.constraints.map(r => `<span class="chip">${escapeHtml(r)}</span>`).join("")}</div>
      </div>
      <div class="brief-row">
        <div class="block-title">验收标准（量化阈值）</div>
        <ul class="accept-list">${brief.acceptance.map(a => `<li>${escapeHtml(a)}</li>`).join("")}</ul>
      </div>
      <div class="brief-row">
        <div class="block-title">闸门实时状态</div>
        ${checksHtml(node.checks)}
      </div>
    </div>
    <div class="node-body">${extra ? extra() : outputsHtml(node)}</div>`;
  return el;
}

function bodyFor(node) {
  if (node.id === "1") {
    return `
      <div class="bar-upload">
        <label class="btn">上传图片 / 视频
          <input type="file" id="uploader" multiple accept="image/*,video/*" hidden>
        </label>
        <span class="hint">文件写入批次目录 inputs/，页面可预览</span>
      </div>
      <div class="actions" style="margin-bottom:12px">
        <button class="btn" id="btnExtract">开始概览抽帧</button>
        <span class="hint" id="extractHint">对 inputs 内视频逐段抽一级概览帧（整帧缩小、不裁）；概览帧只用于定位，不下结论</span>
      </div>
      <div><div class="block-title">前置评估</div>${preassessmentHtml()}</div>
      ${previewHtml(node)}`;
  }
  if (node.id === "2") {
    return `
      <div class="actions" style="margin-bottom:12px">
        <button class="btn" id="btnAnalyze">帧索引 / 主体识别</button>
        <button class="btn" id="btnRecommend">推荐精读候选</button>
        <span class="hint" id="analyzeHint">对概览帧做场景 / 近重复索引，对精读帧做主体占比 / 绳压 / 清晰度识别</span>
      </div>
      ${framesHtml(node)}
      ${issuesHtml(node.issues)}
      ${checklistHtml(node.checklist)}
      ${outputsHtml(node)}`;
  }
  if (node.id === "3") {
    const c = counts();
    const { approved, rest } = splitApproved(node.cards);
    const round = node.backup_round || 0;
    const marks = node.gate_mark || [];
    const pendingN = (node.acceptance && node.acceptance.counts && node.acceptance.counts["未核验"]) || 0;
    const limitFiles = node.cloud_limit || [];
    const limitCards = (node.cards || []).filter(x => limitFiles.includes(x.file));
    const limitListHtml = limitCards.map(x =>
      `<div class="note">${escapeHtml(x.file)}${(x.tags || []).length ? "（" + escapeHtml(x.tags.join("、")) + "）" : ""}</div>`).join("");
    return `
      <div class="stage-summary">
        <span class="badge PASS">已合格 ${c.approved}</span>
        <span class="badge WARN">暂存 ${c.staged}</span>
        <span class="badge FAIL">不合格 ${c.pending}</span>
        <span class="badge SKIP">待确认 ${c.review}</span>
        ${pendingN ? `<span class="badge SKIP">待 L2 复核 ${pendingN}</span>` : ""}
        ${round ? `<span class="badge SKIP">返工/备份第 ${round} 轮</span>` : ""}
      </div>
      ${ledgerSummaryHtml(node)}
      ${gateMarkHtml(marks)}
      <div class="zone">
        <div class="zone-head"><div class="block-title">已合格（合格 ${c.approved} / 暂存 ${c.staged}）</div></div>
        ${cardGrid(approved)}
      </div>
      <div class="zone rework-zone">
        <div class="zone-head"><div class="block-title">本轮返工对照（不合格 ${c.pending} / 待确认 ${c.review}）</div></div>
        ${filterBarHtml()}
        ${cardsHtml(rest)}
        <div class="actions" style="margin-top:16px">
          <button class="btn" id="btnRework" ${c.pending ? "" : "disabled"}>整批返工·自动多轮（${c.pending} 张）</button>
          <button class="btn" id="btnReworkSelected" disabled>返工勾选卡（0 张）</button>
          <span class="hint" id="reworkHint">整批自动循环至多 3 轮：帧池重选 → 本地草稿，收敛 / 停滞两轮 / 超限 / 受阻即停转人工；采用前对照原卡，原卡自动备份可回退；擦除类杂物仍需人工送云端清理</span>
        </div>
        <div class="actions" style="margin-top:12px">
          <button class="btn primary" id="btnAdoptStaged" ${c.staged ? "" : "disabled"}>确认采纳暂存（${c.staged} 张）</button>
          <button class="btn" id="btnUnstage" ${c.staged ? "" : "disabled"}>撤销暂存（退回待确认）</button>
          <button class="btn" id="btnPass">放行合格清单（${c.approved} 张）</button>
          <button class="btn" id="btnDownloadReview">下载判定清单</button>
        </div>
        <span class="hint">暂存合格不进入最终清单；采纳后才计入合格清单并回流报告。待确认卡不阻断。</span>
      </div>
      ${limitCards.length ? `<div class="zone cloud-limit-zone">
        <div class="zone-head"><div class="block-title">建议送云端（本地已达上限 · ${limitCards.length} 张）</div></div>
        <div class="note">以下卡本地返工停滞 / 达轮次上限，再循环已无法改进；建议人工送云端擦除补全，工作台不自动调用云端。</div>
        ${limitListHtml}
      </div>` : ""}`;
  }
  return `
    <div class="actions">
      <button class="btn primary" id="btnReport">生成复盘报告（docx + 截图包）</button>
      <button class="btn" id="btnShowcase">导出对外展示版 HTML</button>
      <span class="hint" id="reportHint">复用 build_report.py，按合格清单回流插图</span>
    </div>
    ${outputsHtml(node)}`;
}

function renderPanel() {
  const app = $("#app");
  app.innerHTML = "";
  DATA.nodes.forEach(node => app.appendChild(nodeBlock(node, () => bodyFor(node))));
  bindEvents();
  updateSelectedBtn();
  // 面板重建后回填最近一次脚本结果提示
  Object.keys(HINT_EL).forEach(n => {
    const el = document.getElementById(HINT_EL[n]);
    if (el && lastHint[n]) el.textContent = lastHint[n];
  });
}

function render() {
  renderStat();
  renderMeta();
  renderNav();
  renderPanel();
}

// ---------- 状态收集与写回 ----------
function collectState() {
  const cards = {};
  document.querySelectorAll(".review-card").forEach(card => {
    const file = card.dataset.file;
    const active = card.querySelector(".verdict button.active");
    const verdict = active ? active.dataset.v : "";
    if (!verdict) return; // 未判定的卡不写入清单
    const reason = card.querySelector(".reason-input").value.trim();
    cards[file] = { verdict, reason };
  });

  // 前置评估：从表单读取；保留未在表单出现的已有字段
  const preassessment = { ...(DATA.preassessment || {}) };
  document.querySelectorAll("[data-pa]").forEach(inp => {
    preassessment[inp.dataset.pa] = inp.value.trim();
  });
  return { cards, preassessment };
}

async function saveState() {
  const state = collectState();
  try {
    return await fetchJson(`/api/state?dir=${encodeURIComponent(BATCH_DIR)}`, {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify(state),
    });
  } catch (err) {
    console.error("状态保存失败:", err);
    return { cards: {}, approved: [] };
  }
}

// 核查表写回：收集表格行（维度只读），POST /api/checklist；issues 条目本轮不编辑
async function saveChecklist() {
  const rows = [];
  document.querySelectorAll(".cl-table tbody tr").forEach(tr => {
    const dim = (tr.dataset.dimension || "").trim();
    if (!dim) return;
    const row = { dimension: dim };
    tr.querySelectorAll("[data-field]").forEach(el => { row[el.dataset.field] = el.value.trim(); });
    rows.push(row);
  });
  if (!rows.length) { alert("核查表为空，无需保存。"); return { ok: false }; }
  const r = await fetchJson(`/api/checklist?dir=${encodeURIComponent(BATCH_DIR)}`, {
    method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ checklist: rows }),
  });
  return { ok: !!r.ok, updated: r.updated || 0, appended: r.appended || 0 };
}

// 批量变更判定态：按 DATA 直接构造 cards 写回，不经 DOM active 读取（已合格卡按钮无 active）
async function bulkSetVerdict(fromVerdict, toVerdict) {
  const targets = (DATA.cards || []).filter(c => (c.verdict || "") === fromVerdict);
  if (!targets.length) return { ok: false, count: 0 };
  const cards = {};
  for (const c of targets) cards[c.file] = { verdict: toVerdict, reason: c.reason || "" };
  const r = await fetchJson(`/api/state?dir=${encodeURIComponent(BATCH_DIR)}`, {
    method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ cards }),
  });
  targets.forEach(c => { c.verdict = toVerdict; });
  return { ok: !!r.ok, count: targets.length, approved: r.approved };
}

// 闸门标记并入返工：标记卡置为不合格（pending），不覆盖已合格 / 暂存卡；写回后刷新
async function adoptGateMarks() {
  const node3 = (DATA.nodes || []).find(n => n.id === "3");
  const marks = (node3 && node3.gate_mark) || [];
  const markFiles = new Set(marks.map(m => m.file));
  const targets = (DATA.cards || []).filter(c =>
    markFiles.has(c.file) && !["approved", "staged"].includes(c.verdict || ""));
  if (!targets.length) { alert("闸门标记卡均已处理或不在成卡清单中。"); return; }
  const cards = {};
  for (const c of targets) cards[c.file] = { verdict: "pending", reason: c.reason || "闸门标记待复核" };
  await fetchJson(`/api/state?dir=${encodeURIComponent(BATCH_DIR)}`, {
    method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ cards }),
  });
  targets.forEach(c => { c.verdict = "pending"; });
  loadBatch();
}

// 触发节点脚本链路（节点二索引/识别、节点三返工、节点四报告）
async function runNode(node, body) {
  return fetchJson("/api/run", {
    method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ dir: BATCH_DIR, node, ...(body || {}) }),
  });
}

// 闸门判定计数短文案；未跑出记录时返回空串，不影响主提示
function gateText(j) {
  const g = (j && j.gate) || {};
  const c = g.counts || {};
  if (!g.ran) return "";
  const bits = [];
  if (c.FAIL) bits.push(`FAIL ${c.FAIL}`);
  if (c.WARN) bits.push(`WARN ${c.WARN}`);
  if (c.SKIP) bits.push(`SKIP ${c.SKIP}`);
  if (c.PASS) bits.push(`PASS ${c.PASS}`);
  return bits.length ? `；闸门：${bits.join(" / ")}` : "";
}

// 自动多轮循环停止原因（后端 stop_reason）：收敛 / 定向单轮 / 停滞转人工 / 超限降级 / 受阻 / 达上限
function stopReasonText(j) {
  const sr = (j && j.stop_reason) || "";
  if (!sr || sr === "converged") return "；已收敛";
  if (sr === "single") return "；定向单轮";
  if (sr === "round_limit") return "；达轮次上限仍未收敛，转人工";
  if (sr.startsWith("manual:")) {
    const map = { stagnant: "停滞两轮无进展，转人工", exhausted: "达轮次上限，转离线降级占位", blocked: "受阻待近景帧" };
    const parts = sr.slice(7).split(",").map(k => map[k] || k);
    return "；" + parts.join("、");
  }
  return "";
}

function bindEvents() {
  // 三态判定
  document.querySelectorAll(".verdict button").forEach(btn => {
    btn.addEventListener("click", () => {
      const wrap = btn.closest(".verdict");
      wrap.querySelectorAll("button").forEach(b => b.classList.remove("active"));
      btn.classList.add("active");
      saveState().then(r => { if (r.ok) { syncLocalData(); renderStat(); updateReworkBtn(); updateStagedBtns(); updateSelectedBtn(); } });
    });
  });
  // 理由：先同步到前端 DATA（返工清单读取 reason），再写回后端
  document.querySelectorAll(".reason-input").forEach(inp => {
    inp.addEventListener("change", () => {
      const cardEl = inp.closest(".review-card");
      const c = (DATA.cards || []).find(x => x.file === cardEl?.dataset.file);
      if (c) c.reason = inp.value.trim();
      saveState();
    });
  });
  // 草稿 / 云端图对照：采用（备份原卡后覆盖）/ 保留原卡
  async function adoptCard(btn, f, kind) {
    btn.disabled = true;
    try {
      const j = await runNode("3", { action: "adopt", file: f, kind });
      if (j && j.ok) { alert(`已采用，原卡已备份，可回退。${gateText(j)}`); }
      else { alert("采用失败：" + (j && (j.error || j.message) || "未知错误")); btn.disabled = false; }
    } catch (err) { alert("采用失败：" + (err && err.message || err)); btn.disabled = false; }
    loadBatch();
  }
  document.querySelectorAll(".adopt-btn").forEach(btn =>
    btn.addEventListener("click", () => adoptCard(btn, btn.dataset.adopt, "draft")));
  document.querySelectorAll(".adopt-cloud").forEach(btn =>
    btn.addEventListener("click", () => adoptCard(btn, btn.dataset.adoptCloud, "cloud")));
  document.querySelectorAll(".keep-btn").forEach(btn => btn.addEventListener("click", () => {
    btn.disabled = true;
    alert("已保留原卡；草稿不覆盖原卡。");
    loadBatch();
  }));
  // 前置评估
  document.querySelectorAll("[data-pa]").forEach(inp => {
    inp.addEventListener("change", () => saveState());
  });
  // 状态筛选
  document.querySelectorAll(".filter-chip").forEach(chip => {
    chip.addEventListener("click", () => {
      cardFilter = chip.dataset.filter;
      renderPanel();
    });
  });
  // 概览折叠
  document.querySelectorAll("[data-collapse]").forEach(btn => {
    btn.addEventListener("click", () => {
      const k = btn.dataset.collapse;
      collapsedGroups.has(k) ? collapsedGroups.delete(k) : collapsedGroups.add(k);
      renderPanel();
    });
  });
  // 节点一：概览抽帧（手动触发；抽帧成功后前端自动串联节点二索引/识别）
  const extract = $("#btnExtract");
  if (extract) extract.addEventListener("click", async () => {
    extract.disabled = true;
    lastHint["1"] = "正在抽概览帧…";
    $("#extractHint").textContent = lastHint["1"];
    let j = null;
    try {
      j = await runNode("1", {});
      if (j.skipped) {
        lastHint["1"] = j.message || j.skipped;
      } else if (j.ok) {
        const s = j.summary || {};
        lastHint["1"] = `概览抽帧完成：${s.videos || 0} 段，共 ${s.frames || 0} 帧，已自动索引 / 识别${gateText(j)}`;
        await runAnalyze();
      } else {
        const errs = (j.results || []).map(r => r.stderr || r.error).filter(Boolean).join("；");
        lastHint["1"] = "抽帧未完成：" + (errs || j.error || "");
      }
    } catch (err) {
      lastHint["1"] = "抽帧未完成：" + (err && err.message || err);
    } finally {
      $("#extractHint").textContent = lastHint["1"];
      extract.disabled = false;
    }
  });
  // 上传
  const uploader = $("#uploader");
  if (uploader) uploader.addEventListener("change", async () => {
    const fd = new FormData();
    [...uploader.files].forEach(f => fd.append("files", f));
    await fetch(`/api/upload?dir=${encodeURIComponent(BATCH_DIR)}`, { method: "POST", body: fd });
    loadBatch();
  });
  // 放行：保存当前判定，回报最终合格清单数量
  const pass = $("#btnPass");
  if (pass) pass.addEventListener("click", async () => {
    const r = await saveState();
    if (r.ok) alert(`已保存合格清单（${r.approved.length} 张），可进入下一环节。`);
  });
  // 确认采纳暂存：staged → approved（计入最终合格清单，回流报告）
  const adoptStaged = $("#btnAdoptStaged");
  if (adoptStaged) adoptStaged.addEventListener("click", async () => {
    adoptStaged.disabled = true;
    try {
      const r = await bulkSetVerdict("staged", "approved");
      if (r.ok) { alert(`已采纳 ${r.count} 张暂存卡，计入合格清单。`); loadBatch(); }
      else { alert("采纳失败：当前无暂存卡。"); adoptStaged.disabled = false; }
    } catch (err) { alert("采纳失败：" + (err && err.message || err)); adoptStaged.disabled = false; }
  });
  // 撤销暂存：staged → review（退回待确认，不进合格清单）
  const unstage = $("#btnUnstage");
  if (unstage) unstage.addEventListener("click", async () => {
    unstage.disabled = true;
    try {
      const r = await bulkSetVerdict("staged", "review");
      if (r.ok) { alert(`已将 ${r.count} 张暂存卡退回待确认。`); loadBatch(); }
      else { alert("撤销失败：当前无暂存卡。"); unstage.disabled = false; }
    } catch (err) { alert("撤销失败：" + (err && err.message || err)); unstage.disabled = false; }
  });
  // 报告
  const report = $("#btnReport");
  if (report) report.addEventListener("click", async () => {
    report.disabled = true;
    lastHint["4"] = "正在生成报告…";
    $("#reportHint").textContent = lastHint["4"];
    let j = null;
    try {
      j = await runNode("4", {});
      lastHint["4"] = j.ok ? `报告已生成，见下方输出物${gateText(j)}` : ("未生成：" + (j.message || j.stderr || j.error || ""));
    } catch (err) {
      lastHint["4"] = "未生成：" + (err && err.message || err);
    } finally {
      $("#reportHint").textContent = lastHint["4"];
      report.disabled = false;
    }
    if (j && j.ok) loadBatch();
  });
  // 节点二：帧索引 / 主体识别（抽成可复用函数，供节点一抽帧成功后自动串联调用）
  async function runAnalyze() {
    const analyzeBtn = $("#btnAnalyze");
    if (analyzeBtn) analyzeBtn.disabled = true;
    lastHint["2"] = "正在索引 / 识别…";
    const hint2 = $("#analyzeHint");
    if (hint2) hint2.textContent = lastHint["2"];
    let j = null;
    try {
      j = await runNode("2", {});
      let parts = [];
      if (j.results) {
        parts = Object.entries(j.results).map(([k, v]) =>
          v.skipped ? `${k}：${v.skipped}` : (v.ok ? `${k}：完成` : `${k}：失败`));
      }
      lastHint["2"] = j.ok
        ? parts.join("；") + gateText(j)
        : ("未完成：" + (j.error || JSON.stringify(j.results || {})));
    } catch (err) {
      lastHint["2"] = "未完成：" + (err && err.message || err);
    } finally {
      if (hint2) hint2.textContent = lastHint["2"];
      if (analyzeBtn) analyzeBtn.disabled = false;
    }
    if (j && j.ok) loadBatch();
    return j;
  }
  const analyze = $("#btnAnalyze");
  if (analyze) analyze.addEventListener("click", runAnalyze);
  // 节点二：精读候选推荐（仅从概览索引选候选帧回抽，不跑索引 / 识别）
  const recommend = $("#btnRecommend");
  if (recommend) recommend.addEventListener("click", async () => {
    recommend.disabled = true;
    lastHint["2"] = "正在推荐精读候选…";
    const hint2 = $("#analyzeHint");
    if (hint2) hint2.textContent = lastHint["2"];
    let j = null;
    try {
      j = await runNode("2", { action: "recommend" });
      const s = j.summary || {};
      lastHint["2"] = j.ok
        ? `精读候选：新增 ${s.new || 0} 张，已存在跳过 ${s.skipped || 0} 张（候选仍需人工复核）${gateText(j)}`
        : ("未完成：" + (j.error || JSON.stringify(j.results || {})));
    } catch (err) {
      lastHint["2"] = "未完成：" + (err && err.message || err);
    } finally {
      if (hint2) hint2.textContent = lastHint["2"];
      recommend.disabled = false;
    }
    if (j && j.ok) loadBatch();
  });
  // 节点二：保存核查表（一期只写回核查表四字段，issues 条目保持只读）
  const saveCl = $("#btnSaveChecklist");
  if (saveCl) saveCl.addEventListener("click", async () => {
    saveCl.disabled = true;
    try {
      const r = await saveChecklist();
      if (r.ok) { alert(`核查表已保存：更新 ${r.updated} 行${r.appended ? `，新增 ${r.appended} 行` : ""}。`); loadBatch(); }
      else { alert("核查表未保存。"); }
    } catch (err) {
      alert("核查表保存失败：" + (err && err.message || err));
    } finally { saveCl.disabled = false; }
  });
  // 节点三：返工不合格卡
  const gateMark = $("#btnGateMark");
  if (gateMark) gateMark.addEventListener("click", adoptGateMarks);
  // 共用返工：targets 为待返工卡对象清单；targeted=true 定向单轮（传 cards），
  // targeted=false 整批自动多轮循环（不传 cards，由后端按台账判轮次）
  async function runReworkCards(targets, btn, opts) {
    const targeted = !!(opts && opts.targeted);
    if (!targets.length) {
      lastHint["3"] = "无不合格卡需要返工。";
      const h = $("#reworkHint"); if (h) h.textContent = lastHint["3"];
      return;
    }
    if (btn) btn.disabled = true;
    lastHint["3"] = "正在处理不合格卡草稿…";
    const hint = $("#reworkHint"); if (hint) hint.textContent = lastHint["3"];
    let j = null;
    try {
      const payload = { action: "rework" };
      if (targeted) {
        payload.cards = targets.map(c => ({
          file: c.file, video: c.video, frame: c.frame,
          dimension: c.dimension, reason: c.reason, note: c.review_note || "",
        }));
      }
      j = await runNode("3", payload);
      if (j.skipped) {
        lastHint["3"] = j.message || "无不合格卡。";
      } else if (j.ok && j.summary) {
        const rounds = j.rounds_run ? `（共 ${j.rounds_run} 轮）` : "";
        lastHint["3"] =
          `返工完成${rounds}：就绪 ${j.summary.resampled} / 保留 ${j.summary.kept} / 受阻 ${j.summary.blocked}${stopReasonText(j)}；草稿回页面复核${gateText(j)}`;
      } else {
        const runs = (j.run && [j.run.cards, j.run.draft]) || [];
        const errs = runs.map(r => r && r.stderr).filter(Boolean).join("；");
        lastHint["3"] = "返工未完成：" + (errs || j.error || "");
      }
    } catch (err) {
      lastHint["3"] = "返工未完成：" + (err && err.message || err);
    } finally {
      const h2 = $("#reworkHint"); if (h2) h2.textContent = lastHint["3"];
      if (btn) btn.disabled = false;
    }
    loadBatch();
  }
  const rework = $("#btnRework");
  if (rework) rework.addEventListener("click", () => {
    const pending = (DATA.cards || []).filter(c => (c.verdict || "") === "pending");
    // 整批：自动多轮循环（不传 cards，由后端按台账判轮次）
    runReworkCards(pending, rework, { targeted: false });
  });
  // 勾选定向返工：只返工勾选集中现存卡，单轮不循环
  const reworkSelected = $("#btnReworkSelected");
  if (reworkSelected) reworkSelected.addEventListener("click", () => {
    runReworkCards(selectedList(), reworkSelected, { targeted: true });
  });
  // 复选框勾选状态维护
  document.querySelectorAll(".card-check-box").forEach(box => {
    box.addEventListener("change", () => {
      const f = box.dataset.file;
      if (box.checked) selectedCards.add(f); else selectedCards.delete(f);
      updateSelectedBtn();
    });
  });

  // 下载判定清单 card-review.json
  const dlReview = $("#btnDownloadReview");
  if (dlReview) dlReview.addEventListener("click", async () => {
    let st = { cards: {}, approved: [], preassessment: {} };
    try { st = await fetchJson(`/api/state?dir=${encodeURIComponent(BATCH_DIR)}`); }
    catch (err) { console.error("读取判定清单失败:", err); }
    const payload = {
      schema_version: "1.0", batch: DATA.batch, exported_at: new Date().toISOString(),
      approved: st.approved || [], cards: st.cards || {}, preassessment: st.preassessment || {},
    };
    downloadFile("card-review.json", JSON.stringify(payload, null, 2), "application/json;charset=utf-8");
  });

  // 导出对外展示版 HTML（仅合格卡，剥离理由 / 内部备注；图片内嵌 base64 离线可看）
  const showcase = $("#btnShowcase");
  if (showcase) showcase.addEventListener("click", exportShowcase);
}

// ---------- 导出：清单 JSON / 对外展示版 HTML ----------
function downloadFile(name, text, mime) {
  const blob = new Blob([text], { type: mime || "application/json;charset=utf-8" });
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = name;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(a.href);
}

async function toDataUrl(url) {
  const blob = await (await fetch(url)).blob();
  return new Promise(resolve => {
    const fr = new FileReader();
    fr.onload = () => resolve(fr.result);
    fr.readAsDataURL(blob);
  });
}

async function exportShowcase() {
  // 对外版只出合格结论 / 亮点卡；受限占位卡不进对外展示
  const approved = (DATA.cards || []).filter(
    c => (c.verdict || "") === "approved" && c.role !== "placeholder"
  );
  if (!approved.length) { alert("暂无合格结论卡可导出对外展示版。"); return; }
  const figs = [];
  for (const c of approved) {
    let img = "";
    try { img = await toDataUrl(artifactUrl(c.src)); } catch (e) { img = ""; }
    const cap = [c.dimension, c.video].filter(Boolean).join(" · ") || c.file || "复盘图";
    // 对外版口径对齐后端快照：仅维度 · 视频 + 标准动作要点；剥离 note / reason / 待复核细节
    const detail = c.standard_action || "";
    figs.push(`<figure>${img ? `<img src="${img}">` : ""}` +
      `<figcaption>${escapeHtml(cap)}${detail ? `<br>${escapeHtml(detail)}` : ""}</figcaption></figure>`);
  }
  const feat = (DATA.meta && DATA.meta.subject_features) || "";
  const html = `<!DOCTYPE html><html lang="zh-CN"><head><meta charset="utf-8">` +
    `<title>${escapeHtml(DATA.batch || "复盘")} 展示版</title>` +
    `<style>body{font-family:-apple-system,"PingFang SC",sans-serif;max-width:960px;margin:0 auto;padding:24px}` +
    `figure{margin:24px 0}img{max-width:100%;border-radius:8px}` +
    `figcaption{color:#555;font-size:13px;margin-top:6px}</style></head><body>` +
    `<h1>${escapeHtml(DATA.batch || "复盘")}</h1>${feat ? `<p>${escapeHtml(feat)}</p>` : ""}` +
    figs.join("") + `</body></html>`;
  downloadFile((DATA.batch || "复盘") + "-展示版.html", html, "text/html;charset=utf-8");
}

// 判定后把结果同步回本地 DATA，避免重渲染丢状态；无选中按钮时保留原判定态（已合格卡不清空）
function syncLocalData() {
  document.querySelectorAll(".review-card").forEach(card => {
    const file = card.dataset.file;
    const active = card.querySelector(".verdict button.active");
    const verdict = active ? active.dataset.v : null;
    const reason = card.querySelector(".reason-input").value.trim();
    const c = (DATA.cards || []).find(x => x.file === file);
    if (c) { if (verdict !== null) c.verdict = verdict; c.reason = reason; }
  });
}

function escapeHtml(s) {
  return String(s == null ? "" : s).replace(/[&<>"']/g, m =>
    ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[m]));
}

$("#btnLoad").addEventListener("click", loadBatch);
$("#batchDir").addEventListener("keydown", e => { if (e.key === "Enter") loadBatch(); });

// 整批清空重来：先备份到 reset-backup-时间戳，再清空目录其余条目；弹窗二次确认防误删
$("#btnReset").addEventListener("click", async () => {
  if (!BATCH_DIR) { alert("请先加载批次目录。"); return; }
  const confirmed = confirm(
    "将整批清空：抽帧、成卡、问题清单、报告及已上传视频副本都会移除；\n" +
    "系统会先备份到 reset-backup-时间戳 目录，页面内不可撤销。\n\n确认继续清空？"
  );
  if (!confirmed) return;
  const btn = $("#btnReset");
  const original = btn.textContent;
  btn.disabled = true;
  btn.textContent = "清除中…";
  try {
    const j = await fetchJson(`/api/reset?dir=${encodeURIComponent(BATCH_DIR)}`, { method: "POST" });
    if (j && j.ok) {
      alert(`已清空并备份到 ${j.backup}（共 ${(j.removed || []).length} 项）。可重新上传视频开始新一轮。`);
      await loadBatch();
    } else {
      alert("清空失败：" + (j && (j.error || j.message) || "未知错误"));
      btn.disabled = false; btn.textContent = original;
    }
  } catch (err) {
    alert("清空失败：" + (err && err.message || err));
    btn.disabled = false; btn.textContent = original;
  }
});

// 支持 URL 携带 ?dir=批次目录 直接加载
(function () {
  const q = new URLSearchParams(location.search);
  const d = q.get("dir");
  const nd = q.get("node");
  if (nd && ["1", "2", "3", "4"].includes(nd)) currentNode = nd;
  if (d) { $("#batchDir").value = d; loadBatch(); }
})();
