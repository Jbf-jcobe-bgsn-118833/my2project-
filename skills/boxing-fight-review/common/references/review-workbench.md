# 复核工作台（review-workbench）

> **用途**：出报告前，在本地 Flask 工作台集中多轮复核成卡，合格后再进节点四报告；避免返工滞后到报告之后。工作台入口为 `orchestrator/scripts/workbench_server.py`（启动脚本 `launch.sh`）+ `workbench/` 前端；三态判定写回 `card-review.json`。
> **边界**：工作台面板不接模型做视觉判定、不自动初判；闸门 L1 客观结果由后端聚合回传面板，完整度 / 正面遮挡 / 背景残留 / 清晰度由 L2-local（AI 本地视角）逐张初核留痕，存疑不硬判 PASS；终裁归 L3 用户拍板，AI 不代行终裁。

## 一、使用流程

1. 节点三成卡回填后，依次过 `card_acceptance.py`（六点验收台账）→ `check_gate.py`（闸门）→ `evidence_trace.py`（证据链回溯，必跑），确认无阻断、关联齐备；工作台节点动作后会自动挂对应阶段闸门。
2. 启动本地工作台：`bash orchestrator/scripts/launch.sh`（或 `python3 workbench_server.py --host 127.0.0.1 --port <端口>`），浏览器打开本机回环地址，录入批次目录。
3. 复核方式：人工逐张复核网格，做三态判定——**approved** 合格 / **staged** 暂存合格 / **pending** 不合格 / **review** 待确认；未选状态视为待确认，不计入合格清单。工作台不接模型自动初判（旧静态页方案的"自动初判一轮"按钮未迁入，见 `_legacy/`）。
4. 判**合格**的卡进上区已合格清单；**暂存**可「确认采纳」转 `approved` 计入清单，或「撤销暂存」退回 `review`；判**不合格**的卡点返工按钮，走两路返工——帧池重选 `rework_cards.py` + 本地草稿 `rework_draft.py`，新图回灌批次目录、刷新页面再复核。
5. 合格清单由后端从 `cards` 中 `verdict=approved` 派生，回流节点四；可在前端 Blob 下载 `card-review.json`，复核通过后可「导出对外展示版」只读 HTML。

### 四环节分工与产物回流

四节点平铺时间线，前后环节产物回流下一环节；工作台面板分工见下"页面分工"：

| 环节 | 目标 | 主要产物 | 工作台面板 |
|---|---|---|---|
| 节点一 · 输入（素材与主体） | 素材准入、主角特征锁定、前置评估（年龄段 / 训练阶段 / 本次重点 / 难度预期）、候选时间码 | `inputs/` 原片副本、`preassessment`、候选时间码 | 可操作：上传 + 前置评估表单 |
| 节点二 · 抽帧分析（教练视角核查） | 概览帧定位场景转折，精读帧逐技术关键点对照标准要点，形成结构化清单与证据帧 | `frames/overview`、`frames/detail`、`issue-batch`（核查表 / 问题条目 / 占位卡） | 只读 + 脚本按钮（帧索引 / 主体识别 / 精读候选推荐） |
| 节点三 · 图片处理与标注 | 取景清理（本地程序化 → 云端生成式）→ 归一化 → 标注成卡；不合格卡返工重选 / 重做，全部合格再放行 | 成卡、卡片三态判定、返工结果 `rework-result.json` | 可操作：三态判定 / 返工 / 采纳 |
| 节点四 · 生成报告 | 核查表、问题清单、训练建议、孩子话成稿 | docx 报告、对外展示截图包 / 离线 HTML | 只读 + 报告触发 / 产物下载 |

## 二、页面分工

| 环节 | 状态 | 内容 |
|---|---|---|
| 节点一 / 二 / 四面板 | 只读 | 环节目标 + 闸门 checks 状态（PASS / WARN / FAIL / SKIP 徽标与说明） |
| 节点三成卡网格 | 可操作 | 最终成卡（不展示底图）；闸门 FAIL/WARN 标记提示；三态单选（approved / staged / pending / review）；不合格意见框；返工 / 采纳按钮；合格卡进上区已合格清单 |
| 多轮 | 只显最新 | 判定状态写回后端 `card-review.json`（state），仅保留当前批次最新一轮；旧轮次由返工备份 / 换帧规则处理 |

- **现行工作台口径**：面板只回传闸门 L1 客观结果与 FAIL/WARN 标记，视觉项（完整度 / 正面遮挡 / 背景残留 / 清晰度）由 L2-local 初核留痕（`reviewer=L2-local`，存疑不升 PASS），终裁归 L3 用户；占位卡标"受限示意，不计入合格，细节以原片慢放为准"；脚本不据此自动改判。
- **旧静态页自动初判（已归档，未迁入）**：旧纯静态页曾提供"自动初判一轮"——规则轮判客观硬伤 + 离线 AI 轮读 `ai-review.json` 复判、人工已判不覆盖；该按钮与 `ai-review.json` 读取链路未迁入 Flask 工作台，脚本见 `_legacy/build_review_html.py` 存档。

## 三、card-review.json 结构

```json
{
  "schema_version": "1.0",
  "batch": "批次名",
  "exported_at": "ISO 时间戳",
  "round": 1,
  "approved": ["合格成卡文件名.png"],
  "pending": [{"file": "待完善成卡文件名.png", "note": "改进意见"}]
}
```

- `approved`：合格成卡文件名集合，节点四报告只纳入这些成卡。
- `pending`：不合格成卡 + 意见（`note`）+ 初判理由（`reason`）；返工重做后重新复核、更新清单。

### 本地 Flask 工作台三态扩展（v1.16）

`orchestrator/scripts/workbench_server.py` 起的本地工作台在同一 `card-review.json` 上扩展三态判定，与旧静态页并存、向后兼容：

```json
{
  "schema_version": "1.16",
  "batch": "批次名",
  "approved": ["由 cards 中 verdict=approved 派生"],
  "cards": {
    "成卡文件名.png": { "verdict": "approved|staged|pending|review", "reason": "改进意见/理由", "note": "" }
  },
  "preassessment": { "age": "", "stage": "", "focus": "", "kid_difficulty": "" }
}
```

- `verdict`：`approved` 合格 / `staged` 暂存合格 / `pending` 不合格 / `review` 待确认。待确认既不计合格也不计不合格，不阻断放行；页面不留返工轮次痕迹（磁盘备份回退仍由返工脚本保留）。
- `staged` 暂存中间态：暂存合格**不进**最终合格清单；可「确认采纳暂存」转 `approved` 计入清单，或「撤销暂存」退回 `review`。
- `approved` 列表由 `cards` 中 `verdict=approved` 派生写入，供报告脚本合格清单回流；清单缺失 / 解析失败维持全量插图。
- `preassessment`：节点一前置评估缺口（年龄段 `age` / 训练阶段 `stage` / 本次重点 `focus` / 低龄难度预期 `kid_difficulty`，旧键 `difficulty` 兼容读取）；已有 JSON 带入、页面可补缺口并自动写回。
- 界面结构（v1.17）：左侧四步导航（验收徽标 + 当前高亮）+ 右侧主区；节点一为上传 + 前置评估表单 + 输入预览；节点二为概览/精读帧缩略（精读分组网格、概览候选池折叠）+ 清单产物，面板内「帧索引 / 主体识别」按钮经白名单子进程触发；节点四为报告触发 + 产物下载。深链 `?dir=&node=` 直达。
- 精读候选推荐（节点二「推荐精读候选」按钮，手动触发）：从概览帧索引按规则选候选——排除近重复 / 失败帧，场景转折优先、清晰度降序、时间轴均匀分布，每段默认 15 张；回原片抽原分辨率帧落到 `frames/detail`，命名 `V<n>_<s>s.jpg`。只产出候选，不下结论、不成卡；已有精读帧不覆盖、不删除；索引缺帧率时按帧序号 / 概览帧率兜底估算秒数，素材缺失容错跳过。推荐帧随后仍由「帧索引 / 主体识别」走识别链路。
- 节点三分区（v1.22）：分上下两区——上区「已合格」（`approved` / `staged`），下区「本轮返工对照」（`pending` / `review` / 未判定），下区按状态 chip 筛选；返工按钮仅拾取 `pending` 不合格卡，不触动已合格卡。
- 不合格原因分组（v1.43）：下区待处理卡按五点原因分组——遮挡 / 残留 / 不完整 / 占比 / 避让；一张卡可命中多类，**多标签跨组重复出现**。标签由六点验收台账逐项映射：项3→遮挡、项5→残留、项2→不完整、项1→占比、项4→避让。其中不完整 / 遮挡 / 残留的 WARN 不入组，仅 FAIL / 未核验入组；占比 / 避让的 WARN 也入组。台账未跑或缺记录的卡归「未分类·台账待生成」。未核验项对应标签标「待复核」，**不算已判不合格**，仍需 L2 人工复核回填。
- 定向返工（v1.43）：待处理卡带复选框，「返工勾选卡（N）」只返工勾选集中现存卡；与「整批返工不合格卡」并存。勾选卡按 `file/video/frame/dimension/reason/note` 写 `rework-list.json`，返工脚本按清单过滤，不必整批重跑；已合格 / 暂存卡不受影响。
- 整批自动多轮循环（v1.44）：「整批返工·自动多轮」对所有 `pending` 不合格卡自动循环——每轮本地返工（帧池重选 → 本地草稿）后调 `rework_rounds.py` 刷台账判定；收敛（无 open / blocked / stagnant / exhausted）即停；出现停滞 / 超限 / 受阻即停并转人工，不追轮；仅 open 才进下一轮，单卡上限 3 轮、连续两轮无进展判停滞。回显实际轮次与停止原因（已收敛 / 停滞转人工 / 超限转离线降级 / 受阻待近景 / 达上限）。**勾选定向返工仍为单轮，不进自动循环**。
- 超限处置边界（v1.44）：`exhausted` 卡后端只标注停止、转人工 / 离线降级占位，**不自动替换成卡**；降级替换沿用既有离线 / 人工流程。循环不自动送云端，擦除类杂物仍人工触发。
- 本地已达上限 → 建议送云（v1.43）：返工台账状态为 `stagnant`（连续两轮无进展）或 `exhausted`（达轮次上限仍未采纳）的卡，判为本地再循环已无法改进，卡片打「建议云端」徽标，并在节点三收尾「建议送云端」分区列出；文案为「本地已达上限，建议人工送云端擦除补全」。`blocked` 但仍有待近景帧的卡归「受阻待近景」，不夸大为上限。**工作台不自动调用云端、不展示接口 / 密钥**，云端仍人工触发。
- 边界：服务仅绑定本机回环，只读写指定批次目录；节点二 / 三脚本链路档二已接通（帧索引 / 识别 / 返工），云端图像清理档三候选已调研、待凭证接入（见 `cloud-cleanup-candidates.md`）。

### 返工清单 `rework-list.json`

返工动作拾取 `pending` 不合格卡，后端写 `rework-list.json`，供返工脚本读取：

```json
{
  "schema_version": "1.0", "batch": "批次名", "exported_at": "ISO 时间戳",
  "round": 1, "count": 2,
  "rework": [{"file": "成卡.png", "video": "视频1", "dimension": "抱架与手位",
              "frame": "V1_11s_full.jpg", "reason": "初判理由",
              "note": "人工意见", "suggestion": "建议处理项（离线回填）"}]
}
```

- `frame`：当前源帧文件名，供返工脚本在同视频帧池内定位时间相近候选。
- 离线按 `rework` 清单重做新图，放回 `标注截图/` 后刷新页面再复核；`suggestion` 由离线环节回填，页面不内置重处理。
- 文件放回批次目录后，节点四插图链路读取本清单。

### 返工闭环 `rework_cards.py`（方向甲：固定清单 + 命令拾取）

工作台经后端白名单子进程调用返工脚本；浏览器不直连脚本文件、不跨域。

```
工作台节点三拾取 pending 卡 → 写 rework-list.json（落批次目录）
  → rework_cards.py 拾取：备份旧卡 → 帧池分组重选 → 打分排序 → 回写 rework-result.json
  → 新图经成卡环节（annotate_cards）放回 标注截图/ → 工作台重新加载批次 → 页面复核
  → 达标进合格清单；仍不合格再出一轮清单
```

- **帧池边界**：只在现有 `frames/detail`、`frames/overview` 内重选，不重抽原片；同视频时间相近候选优先。
- **备份回退**：待返工成卡复制到 `rework-backup/round-<n>/`，不删除原卡；`--apply` 时推荐帧暂存 `rework-stage/`，缺省只分析不动成卡。
- **动作口径**：
  - `resampled`：帧池内有真实检出且更优的达标帧，换用；
  - `kept`：当前帧已是帧池最优；
  - `blocked`：帧池无达标帧，保留受限，不硬造清晰画面。
- **判定边界**：规则主干 + 可选 SSD 检出；规则 ROI 兜底帧主体框不可信，脚本标"待人工复核"，不越权下视觉结论；最终以人工复核为准。

`rework-result.json` 结构：

```json
{
  "schema_version": "1.0", "batch": "批次名", "round": 1, "generated_at": "ISO 时间戳",
  "source": "rework-list.json", "count": 3,
  "summary": {"resampled": 0, "kept": 0, "blocked": 3},
  "results": [{"file": "成卡.png", "video": "视频1", "dimension": "抱架与手位",
    "current_frame": "V1_11s_full.jpg", "action": "blocked", "recommended_frame": "",
    "reason": "帧池内无达标帧，保留受限，不硬造画面", "current_score": 80,
    "scores": [{"sec": 11, "frame": "V1_11s_full.jpg", "score": 80,
                "qualified": false, "source": "roi-fallback", "note": "规则ROI兜底，主体框待人工复核"}]}]
}
```

- `source=ssd` 为真实模型检出；`source=roi-fallback` 为规则兜底，需人工复核主体框。

### 返工草稿闭环 `rework_draft.py`（v1.19 r3：当前图本地重绘 → 人工确认 → 备份覆盖）

工作台节点三默认走草稿闭环，作为返工入口；旧 `rework_cards.py` 帧池重选保留不删，供离线换帧场景。

```
节点三拾取 pending 卡 → 写 rework-list.json
  → rework_draft.py：AST 解析批次 run_cards.py CARDS 索引 → 有主体框卡复用 annotate_cards 裁剪 / 压淡 / 锐化 / 重标注出草稿 rework-stage/<out>/draft.png；无框占位卡 blocked
  → 页面原卡 vs 草稿并排，人工「采用草稿 / 保留原卡」
  → 采用：备份原卡 rework-backup/round-<n>/ 后草稿覆盖成卡（可回退）；保留：草稿不覆盖
```

- **草稿边界**：只在已有底图与本地规则上重绘，不换帧；背景人员 / 沙袋 / 边绳等擦除需云端模型，当前未接通，如实标注。
- **动作口径**：`resampled`（草稿就绪待确认）/ `kept`（保留当前帧）/ `blocked`（无主体框本地无框可依，待近景素材或云端清理）。
- **结果字段**：`draft` 为草稿相对路径；`reason` 注明本地重绘状态与云端清理边界；最终采用与否以人工复核为准。

### 两路返工归并回显（`merge_rework_results`）

帧池重选（`rework_cards`）与本地草稿（`rework_draft`）两路结果由后端按成卡文件归并，再回灌到同一张卡片，不在页面分两路展示：

- **归并规则**：以成卡文件名为键合并两路 `results`；草稿有产出（有 `draft`）优先标 `resampled`「草稿就绪待页面确认」，草稿非空字段覆盖帧池重选结果；无草稿沿用帧池重选动作 `kept` / `resampled` / `blocked`。
- **受阻分流**：`blocked` 卡按原因分流 `cloud_needed`（需近景帧 / 云端清理），其余为本地问题。
- **页面回显**：`resampled` 带草稿并排对照（原卡 ↔ 草稿）；云端清理图 `cloud.png` 存在才带出对照（原卡 ↔ 云端清理）；采纳分「采用草稿 / 采用云端图 / 保留原卡」，采纳留痕 `adopted` / `adopted_kind`，备份原卡可回退。

### 云端清理半自动回灌（v1.22：会话内半自动，非后端一键自动）

本地返工链路筛出的受阻待云端卡，单独落 `rework-cloud-list.json`（`cloud_needed=true` 的 `blocked` 卡），供离线 / 会话内清理取用。

```
返工重跑 → 受阻卡分流落 rework-cloud-list.json
  → 会话内逐张清理（帧池推荐帧优先，选不到用现有 clean1200 底图）→ 落 rework-stage/<卡名>/cloud.png
  → 后端检测 cloud.png 存在才带出对照路径；页面「原卡 ↔ 云端清理」并排复核
  → 人工「采用云端图 / 保留原卡」；采用备份原卡后覆盖（可回退），保留则不覆盖
```

- **目录约定**：云端清理图 `rework-stage/<卡名去后缀>/cloud.png`（与草稿 `draft.png` 同层）；失真中间图留档 `cloud-raw.png`，不进成卡。
- **半自动边界**：后端只读取展示与采纳，不做一键自动清理；清理图由会话内逐张处理后入目录。
- **适配器骨架（2026-12-19）**：`cards/scripts/cloud_erase.py` 已落腾讯混元局部消除调用骨架（TC3 签名 v3 / 灰度 mask / base64 落盘 `cloud.png`）；凭证从本机环境变量优先、回退 `~/.boxing-skill.env` 读取，不进仓、不进日志；当前未接工作台一键链路，真实生成待本机凭证填入后三类样片实测。
- **失真止损**：护具变色 / 多肢体 / 串人 / 站位调换 / 场景重绘 / 杂物回潮 / 主体切边任一命中即判废图留档，**不回灌** `cloud.png`，退回本地兜底；运动模糊、差帧不在其上硬修。
- **能力边界**：云端擦除只清背景人员 / 杂物，改善不了远景主体占比偏小与动作不可辨；该部分以原片慢放为准，不据补像素下技术结论。
- **帧名兼容**：选帧正则兼容 `v/V` 大小写、`_full` 可选后缀与概览帧 `f_N.jpg`；概览帧无秒数，不参与时间相近次优排序；候选池以 `__all__` 兜底。

### 多轮返工台账 `rework-rounds.json`

返工循环按轮聚合到 `rework-rounds.json`（脚本 `common/scripts/rework_rounds.py`，只读既有返工 / 采纳产物，不触发返工、不覆盖成卡）：

- **每轮记录**：轮次、不合格（pending）清单及原因、返工动作（`resampled / kept / blocked`）、草稿 / 云端图路径、是否采纳、`cloud_needed` 受阻标记、当轮计数。
- **收敛判据**：单卡最多 3 轮；连续 2 轮 `kept / blocked` 且未采纳、无新草稿记停滞转人工；达上限未采纳记 exhausted，降级受限占位卡注明。
- **状态分组**：`adopted` 已采纳 / `open` 待处理 / `blocked` 受阻 / `stagnant` 停滞 / `exhausted` 超轮次；无 open / blocked / stagnant / exhausted 才算收敛。
- **报告**：`rework-rounds-report.md` 按超轮次 / 停滞 / 受阻 / 待处理 / 已采纳分组列出成卡；退出码：exhausted → 1，未收敛 → 2，收敛 → 0。
- **边界**：历史轮次缺当轮快照时，以 `rework-backup/round-N/` 备份目录为证据，不编造动作细节；工作台前端轮次进度展示后续按此台账挂载（P1）。

## 四、回流口径（节点四）

- `build_report.py` 启动时读取批次目录 `card-review.json`：
  - **有清单**：只纳入 `approved` 内成卡，不在清单内的插图跳过并留痕；
  - **无清单 / 解析失败**：维持现有全量插图行为（向后兼容，不影响既有批次）。
- 不改报告表结构、不改报告模板；清单只是插图过滤分支。
- 报告成稿后、交付前，跑 `check_delivery_package.py`（交付集校验台账 `delivery-check.json`），核对登记 / 现存 / 交付成卡一致；缺卡 / 备份草稿同名混入记 FAIL，游离卡记 WARN。

## 四点五、云端候选验收边界（方向 A，2026-12-19 固化）

- 处理顺序：本地优先 → 达不到送云 → 云端候选回本地验收；验收分层 **L1 本地机器闸门 + L2-local 本地视角初核 + L3 用户拍板留痕**，云端模型不做质量判定。
- 云端擦除图仅作清理候选 / 对照底图；先过失真复核，再与本地底图并排对比、L3 拍板择优，不自动回灌。输出宽低于闸门 `min_width_px=1600` 记 `below_resolution`，留在 `rework-stage/` 候选；受限候选若择优采用，须上采样（LANCZOS）并备注"分辨率受限、细节以原片为准"，放大不补细节、不替代原片证据。
- 适配器默认 `LogoAdd=0`（去除右下 AI 生成标识）；凭证只在本机私有 env，不进对话 / 仓 / 日志。
- L2-local 项仍为 "未核验" 不得放行进报告；云端候选同样过此约束。

## 五、对外展示版口径

- 复核通过后从页面"导出对外展示版"，生成独立只读 HTML（快照内联、图片 base64 内嵌离线可看，Blob 下载）。
- **剥离内容**：待完善意见、`pending` 清单、内部备注 `note`、占位卡不可辨细节 `visible_detail`、返工痕迹。
- **保留内容**：`approved` 成卡图片、图题、维度 / 视频号、标准做法；不含内部复核过程与存疑备注。

## 六、关联脚本与规范

- 工作台服务与前端：`orchestrator/scripts/workbench_server.py`、`orchestrator/scripts/workbench/`（`index.html` / `app.js` / `style.css`）；启动脚本 `orchestrator/scripts/launch.sh`
- 旧静态页快照脚本（已归档）：`common/scripts/_legacy/build_review_html.py`，仅存档可回退
- 返工草稿闭环（默认入口）：`cards/scripts/rework_draft.py`
- 旧帧池重选（离线换帧）：`cards/scripts/rework_cards.py`
- 闸门硬规则：`common/scripts/check_gate.py`
- 证据链回溯：`common/scripts/evidence_trace.py`
- 交付集校验：`common/scripts/check_delivery_package.py`（节点四交付前必跑，台账 `delivery-check.json`）
- 报告自动编排与回流过滤：`report/scripts/build_report.py`（按结构化清单填章节 / 九维核查表 / 训练建议表 / 闭环条目 / 占位卡配图）
- 云端清理候选与可达性调研：`cards/references/cloud-cleanup-candidates.md`
- 条目字段与证据纪律：`common/references/issue-schema.md`；成卡质量标准：`common/references/acceptance-rubric.md`、`cards/references/cleanup-guide.md`
