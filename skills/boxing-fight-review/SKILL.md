---
name: boxing-fight-review
description: 少儿搏击、散打、拳击实战录像的教练视角复盘：输入几段视频并指定分析对象（可附截图），抽帧扫描、识别主体、按教练视角核查技术动作、梳理亮点与待改进点，生成红圈绿箭头标注截图与 Word 复盘报告。当用户上传搏击/散打/拳击对练或实战视频，要求分析动作、指出技术问题、配训练建议、做复盘标注截图或复盘报告时使用；不用于赛事解说、赔率分析或伤病诊断。
---

# 搏击实战复盘（主调度）

## Overview

把一段或多段实战录像，转成一份教练视角、可帮 7 岁左右低龄队员提升的复盘产物：Word 报告（亮点 + 技术维度核查表 + 按优先级排序的问题 + 训练建议表）+ 一组标注截图（红圈标问题位置、绿箭头指正确位置、说明文字、时间码）。

适用少儿业余训练场景；只做技术动作复盘，不做伤病、医疗判断。整条 **输入 → 分析 → 标注 → 报告** 流程可在后续批次反复套用。

三条基本原则：

- **专业视角**：按九维度逐项核查（见 `analysis/references/technical-checklist.md`），不靠自由发挥；每条判断对应可核对的规则条目。
- **最小干预**：不改护具配色与动作；裁剪突出双方，前景遮挡者移除；背景场边人员与锥桶 / 货架 / 护具堆 / 座椅 / 围栏杂物优先移除，远景沙袋保留作环境，只留干净场地与双方主体，生成式不可用时退回压淡兜底；清理不损伤主体；命中失真信号（变色 / 多肢体 / 白边假线 / 站位调换 / 场景重绘 / 杂物回潮）整张重生或换帧，二次重生仍不通过才退回裁剪 + 压淡。
- **儿童可理解**：点评用 7 岁能听懂的正向短句，一次一个要点，专业词配大白话。

两条证据与纠正纪律：

- **证据可溯源**：每条结论绑定时间区间、身体部位与证据帧；看不清 / 被挡的归入"证据不足"或"未观察到"，不硬下结论。
- **一条一纠正**：一条问题只给一条首选纠正，备选不超过两条；标签不堆叠多个要求。

## 任务启动协作契约

> 批次开工前先走完本契约；环节内的开场—收尾节奏见 `common/references/boxing-workflow-cadence.md`，技术判据、阈值与反例见各 references，本节不重复定义。

- **需求澄清**：开工前逐条核对需求；歧义、模糊、缺失或与既有口径冲突处先向用户提问，可多轮直到 100% 清楚；不凭推测补需求，不替用户拍板。
- **复述确认**：复述需求理解、用户目的、要解决的问题与可行性，经用户确认后再进入执行。
- **方案先行**：每类改动先列方案（需求 → 方案 → 落点 → 影响面 → 回滚），确认后再动手；同类改动合并为一次，坚持必须、最小化，不影响其他功能与既有成果，不削弱既有批次产物与回归样例。
- **分步回告**：按步先列方案 → 执行 → 如实回告结果；客观真实，不编造、不偷懒、不推测；证据可溯源与隐私红线沿用既有纪律（见上"两条证据与纠正纪律"及清理 / 隐私口径）。

## 编排结构与调度

单体目录内按环节拆为 1 个主调度模块 + 4 个子模块 + 1 个公共层；子模块由主调度编排，**不设独立调用入口**。

| 模块 | 职责 | 目录 |
|---|---|---|
| 主调度 | 流程顺序、返工 / 重来调度、本地工作台；不产出环节内结论 | `orchestrator/` |
| ① 输入 | 素材侦察、概览抽帧、主体识别 → 主角特征卡 + 候选时间码 | `input/` |
| ② 抽帧分析 | 精读核实、九维核查、结构化清单 | `analysis/` |
| ③ 图片标注 | 裁剪清理、主体增强、叠加标注成卡（返工循环主要发生在此） | `cards/` |
| ④ 生成报告 | 成稿、篇幅核对、交付 | `report/` |
| 公共层 | 跨节点共用闸门脚本、schema、核查清单、回归样例，共享一份 | `common/` |

**调度规则**：

- 流程顺序固定 ①→②→③→④，不自动跳步；工作台是人工操作主入口，大模型按本文件顺序引导。
- 每个环节完成后过验收闸门（`common/scripts/check_gate.py` 硬规则 + 环节清单）；自检不通过优先走定向返工（③走 `cards/scripts/rework_cards.py` / `rework_draft.py` 闭环；②④无独立返工脚本，由大模型按未过项改产物），定位不到再整环节重跑。
- 业务次数不设上限；兜底：单轮超时、同一未过项连续无进展自动转人工暂停、人工可随时叫停；存疑转人工拍板后继续。

## 四节点流水线与闸门

每个节点执行完先过 `common/references/stage-checklist.md` 对应清单，达标再进入下一节点。检查点分【自动】【半自动】【主观】三类，走 L1 客观自动 → L2 规则复核 → L3 用户拍板三级漏斗；自动项由 `common/scripts/check_gate.py` 跑硬规则，不通过即回退重做，检查记录写入批次 `stage-checklist.md`。

**环节开场—收尾节奏**：两级工序（节点级 + 节点内子步骤级），每道工序开工前先显式声明环节名、目标、核心约束与引用规范，收工后逐项验收并报分级结论（FAIL 回退 / WARN 记录继续 / L3 存疑暂停待拍板）；开场与验收同时在对话输出并落痕。模板、14 个子步骤清单与落痕格式见 `common/references/boxing-workflow-cadence.md`。

### 节点一 · 输入（素材与主体）

- **目标**：把用户给的视频与指定对象，整理成可分析的素材基线。
- **输入**：一段或多段实战/对练视频；用户指定的分析对象（主角）；可附参考截图。
- **动作**：素材侦察（时长 / 分辨率 / 帧率、机位与遮挡）；概览抽帧（分级限速，概览帧只定位不下结论）；主体识别（对照护胸 / 护腿 / 头盔 / 服装 / 拳套锁定主角，排除场边人员）。
- **产物（交接给节点二）**：主角特征卡 + 前置评估（年龄、训练阶段、本次重点、低龄难度预期）+ 候选时间码清单。
- 完整 IO 契约见 `input/SKILL.md`；口径详见 `input/references/identification-and-bounds.md`。

### 节点二 · 抽帧分析（教练视角核查）

- **目标**：基于可辨画面证据，得出准确、可溯源、对症的技术结论。
- **输入**：节点一产物（主角特征 + 候选时间码）。
- **动作**：精读核实（区分真问题 / 好片段 / 误判）；关键点先行；清单先行（先按 `common/references/issue-schema.md` 字段填结构化清单，再据此成文）。
- **产物（交接给节点三）**：结构化问题清单（亮点 L1…、问题 P1…）+ 九维度核查结论。
- 完整 IO 契约见 `analysis/SKILL.md`；核查口径见 `analysis/references/technical-checklist.md`。

### 节点三 · 图片处理与标注文字

- **目标**：把分析结论转成清晰、突出、不压人的标注截图。
- **输入**：节点二产物（清单 + 维度结论）。
- **动作**（执行序不可颠倒：先清理增强，最后叠加标注）：取景裁剪 → 本地程序化清理 → 云端混元 mask 局部消除（唯一通道）→ 主体增强 → 叠加标注。
- **产物**：标注卡（单张截图），每段下限 10、常规 10~15、素材优秀可 ≤30。
- **收尾验收**：依次跑 `card_acceptance.py`（六点台账）→ `check_gate.py`（闸门）→ `evidence_trace.py`（证据链，必跑）；FAIL 阻断、未核验不放行。
- 完整 IO 契约见 `cards/SKILL.md`；清理与失真退回规则见 `cards/references/cleanup-guide.md`；标注规范见 `cards/references/annotation-spec.md`。

### 节点四 · 生成报告

- **目标**：把标注卡与结论写成结构齐全、闭环完整、图文一致的专业报告。
- **输入**：节点三产物（标注卡）+ 节点二清单。
- **动作**：按固定结构成稿 → 篇幅核对 → `check_delivery_package.py`（交付集台账）→ 交付；逐图核对图文一致。
- **产物**：Word 复盘报告 + 截图包。
- 完整 IO 契约见 `report/SKILL.md`；报告结构与教学口径见 `report/references/report-template.md`。

## 批次产物目录

每批复盘按阶段落盘，目录与脚本配置一致；换帧后旧证据帧、旧成卡同步删除，不新旧同包混入交付。

| 目录 / 文件 | 内容 | 节点 |
|---|---|---|
| `frames/overview/` | 一级概览帧，只用于定位，不在概览帧上下结论 | 节点一 |
| `frames/detail/` | 二级精读帧、换帧密帧 | 节点二 |
| `clean1200/` | 归一化后的干净底图（叠加标注前，宽 ≥1600px；目录名为历史沿用名，非 1200px 基准） | 节点三 |
| `clean_local/` | 阶段一本地程序化底图 + G1 检查记录（取景 / 锐化 / 残留登记） | 节点三 |
| `cloud/` | 阶段二云端生成式清理图 + G2 逐帧定档表（采用云端 / 本地兜底 / 残留 WARN）；废图留档 | 节点三 |
| `base_final/` | 混合批次定档底图归集（云端图 + 兜底帧汇集，供标注 / 报告脚本按帧名读取） | 节点三 |
| `标注截图/` | 最终成卡 | 节点三 |
| `issue-batch.md` | 批次结构化清单（人读） | 节点二 |
| `issue-batch.json` | 批次结构化清单（机器读，闸门脚本数据源） | 节点二 |
| `stage-checklist.md` | 四节点检查留痕（逐项打勾、回退记录、L3 待拍板清单） | 全程 |
| `gate-report.json` / `gate-report.md` | L1 自动闸门校验结果（脚本生成） | 全程 |
| `card-acceptance.json` / `acceptance-report.md` | 节点三逐张六点验收台账（L1 回填 + L2 留痕位）与汇总 | 节点三 |
| `rework-rounds.json` / `rework-rounds-report.md` | 多轮返工台账（逐轮动作 / 采纳 / 计数）与收敛判据汇总 | 节点三 |

帧命名 `视频号_秒.jpg`（如 `v1_26.jpg`；抽帧在半秒时落整秒，如 46.5s 存为 `v2_46s.jpg`，便于下游按整秒解析）；成卡命名规范见 `cards/references/annotation-spec.md`。

## 模块资源导航

### ① 输入 · `input/`

| 资源 | 用途 |
|---|---|
| `input/references/input-requirements.md` | 输入准入门槛、必需 / 可选输入、缺失处置分支 |
| `input/references/identification-and-bounds.md` | 主体识别清单、口径边界、观察受限备注写法 |
| `input/scripts/extract_frames.sh` | 两级抽帧：分级限速概览扫描 + 精读单帧命令模板 |
| `input/scripts/frame_index.py` | 概览 / 密帧帧级索引：场景帧差、近重复标注、`frames.json`、候选预算子采样（只标注不删帧） |
| `input/scripts/probe_metadata.py` | A1 元数据归一化：本地 ffprobe 为主，可选外部 probe 回包并入，输出对齐 `meta.videos[]`；scene/helmet 人工登记 |

### ② 抽帧分析 · `analysis/`

| 资源 | 用途 |
|---|---|
| `analysis/references/technical-checklist.md` | 九维度核查表：标准要点、典型问题、给孩子的说法、练习手段、达标项、优先级、drill 分级渐进、拳种词表、术语对照 |

### ③ 图片标注 · `cards/`

| 资源 | 用途 |
|---|---|
| `cards/references/card-workflow.md` | 成卡工作流总览：需求拆解 → 目标定义 → 选帧/裁剪/移除/增强/标注 → 检验标准 → 返工回退闭环 |
| `cards/references/cleanup-guide.md` | 两层绳判定、最小干预取景、背景人员与杂物移除 / 压淡兜底、主体锐化档位、换帧决策、翻车对策、多轮返工交付流程、补全边界 |
| `cards/references/annotation-spec.md` | 标注图形元素、三类文案口径、儿童语言规则、落位优先级与安全边距、坐标定位法、分辨率与主体占比规格 |
| `cards/references/cloud-cleanup-candidates.md` | 云端清理候选档记录 |
| `cards/scripts/annotate_cards.py` | PIL 标注脚本模板（红圈 / 箭头 / 标签 / 时间码 / 安全边距）；内含参照样例 |
| `cards/scripts/rework_cards.py` | 返工闭环拾取：读 `rework-list.json` → 备份旧卡 → 现有帧池重选打分 → 回写 `rework-result.json` |
| `cards/scripts/rework_draft.py` | 本地再处理草稿闭环：基于底图本地重绘草稿，人工确认后 adopt |
| `cards/scripts/cloud_erase.py` | 腾讯混元局部消除适配器骨架：TC3 签名 v3 + 灰度 mask + base64 落盘；凭证环境变量 / 私有 env 读取，缺凭证 / 失败落本地兜底，不伪造结果 |

### ④ 生成报告 · `report/`

| 资源 | 用途 |
|---|---|
| `report/references/report-template.md` | 报告固定结构、分段复盘与跨段归纳、篇幅图数保底、核查表、训练建议表、教学闭环、排版规则、交付检查清单 |
| `report/scripts/build_report.py` | python-docx 报告生成骨架（训练表、核查表、条目引导行、孩子话字段） |

### 公共层 · `common/`

| 资源 | 用途 |
|---|---|
| `common/references/issue-schema.md` | 问题条目字段表（含成因 / 时机）、规则条目结构、三步推理、四档分档、独立核对四步法、反模式清单 |
| `common/references/drill-library.md` | 问题—纠正—训练参照库：九维度典型问题 → 首选纠正 → drill 三级 → 达标项；仅作参照，结论以可见证据为准 |
| `common/references/external-sources.md` | 外部来源台账、纳入分档、备查清单与排除记录 |
| `common/references/cloud-tool-boundaries.md` | 云端现成工具边界口径与分级接入：A 只读 / B 改写 / C 守住 / D 暂缓排除，含档位要点与回退路径（阶段 1 仅文档口径，脚本未接自动调用） |
| `common/references/review-workbench.md` | 复核工作台流程：页面分工、card-review.json 结构、合格清单回流节点四、对外展示版剥离口径 |
| `common/references/stage-checklist.md` | 四节点检查清单、三分类与三级漏斗、留痕格式、回退规则 |
| `common/references/acceptance-rubric.md` | 验收总表：四节点七列标准、阈值基准、分级阻断与回退 |
| `common/references/requirement-audit-checklist.md` | 需求符合度客观自查表：最新需求逐条对照现状口径、覆盖状态、口径差异备查与建议方案（不改规则/脚本/阈值） |
| `common/references/boxing-workflow-cadence.md` | 环节开场—收尾输出契约：两级工序模板、14 子步骤清单、分级处置与落痕格式 |
| `common/references/deployment-env.md` | 正本仓 / 远端备份 / 运行环境三角色边界、git 进出分界、运行环境依赖清单、重置恢复步骤 |
| `common/scripts/check_gate.py` | L1 自动闸门：字段 / 计数 / 一致性 / 卡片尺寸大小命名 / 交付物存在性校验，输出 gate-report |
| `common/scripts/card_acceptance.py` | 节点三逐张六点台账：L1 可判项回填六项，L2 视觉项留"未核验"位；FAIL 阻断、未核验不放行，输出 card-acceptance.json / acceptance-report.md |
| `common/scripts/rework_rounds.py` | 多轮返工台账聚合：逐轮动作 / 采纳 / 计数，停滞两轮转人工、达 3 轮降级占位，输出 rework-rounds.json / rework-rounds-report.md |
| `common/scripts/regression_baseline.py` | 回归基线对比：当前闸门结果与 `common/examples/regression-baseline.json` 快照对比，输出新增 FAIL / WARN |
| `common/scripts/batch_summary.py` | 批次留痕汇总：按节点汇总 PASS/WARN/FAIL、条目/占位计数与非 PASS 清单 |
| `common/scripts/evidence_trace.py` | 证据链回溯核对（节点三交付前必跑）：条目 ↔ 证据帧 ↔ 成卡 ↔ 时间码存在性与对应，输出 trace-report |
| `common/scripts/check_delivery_package.py` | 节点四交付集校验（交付前必跑）：登记 / 现存 / 交付成卡一致性，缺卡 / 备份草稿混入记 FAIL、游离卡记 WARN，输出 delivery-check.json / delivery-check.md |
| `common/scripts/detect_subjects.py` | 主体识别规则主干（HSV 绳色分级、清晰度、占比、贴边）+ 可选 MobileNet-SSD；①③复用 |
| `common/scripts/_legacy/build_review_html.py` | 【已归档】旧纯静态页方案，已被 Flask 工作台取代，仅存档可回退，不接入工作台链路 |

### 主调度 · `orchestrator/`

| 资源 | 用途 |
|---|---|
| `orchestrator/scripts/workbench_server.py` | 本地 Flask 复盘工作台（仅 127.0.0.1）：四节点看板、节点三成卡三态判定写回 card-review.json、上传预览、节点四报告生成下载 |
| `orchestrator/scripts/launch.sh` | 工作台启动脚本 |
| `orchestrator/scripts/workbench/` | 工作台前端（index.html / style.css / app.js） |
| `orchestrator/references/third_party_review/` | 既有只读第三方评审子模块（只读 + 写报告，不改产物） |

## 关键提醒

- 标注文案说"前置动作 / 正确姿势"，不说"结果应该是什么"；每条动作必须能拆成可练习、可核对的方法。
- 每条结论绑定时间区间、部位与证据帧；看不清、被挡的不写成结论，标"证据不足·建议慢放复核"。
- 一条问题只给一条首选纠正，备选不超过两条；标签不堆叠多个要求。
- 成因只作教练参考，不进孩子话、不进标签；证据不足不写成定论。
- 核对左右手 / 腿对称与拳后回防、对手起腿反应的时机；先排除节奏快慢造成的表象。
- 最小干预：不换背景配色、不改护具动作；双方完整入镜、动作清晰，背景人员与杂物移除或压淡、远景沙袋保留作环境，只留干净场地突出双方，主体轮廓与清晰度不受损伤；命中失真信号整张重生或换帧，二次重生仍不通过才退回裁剪 + 压淡。
- 截图文字按 **正下方 → 右下角 → 左下角 → 上方背景横条** 落位（下方被占满时拼底部留白带）；绝不压双方头盔 / 躯干 / 拳套 / 护腿 / 脚靴，标签与队员轮廓留安全边距不贴边；主体做局部对比度 + 轮廓锐化，出现白边假线条即重生 / 换帧。
- 对孩子说话：正向指令、短句、一次一要点、具体表扬；不横向比较、不用讽刺。
- 低龄适配：由简到繁、技术先于对抗；不要求高难度腾空腿法与大幅度劈腿；练习手段优先空手可做。
- 默认彩色打印，保留原护具配色，标注红圈 / 绿箭头沿用 `cards/references/annotation-spec.md`；用户明确选择黑白时，再转灰度 / 压淡背景、黑字白底、动作清晰。
- 换帧保留动作特征：起腿、贴身等唯一瞬间动作帧不换，静态部分锐化清楚、运动拖影在备注声明；换帧后时间码、图题、证据帧、标注坐标一并更新。
- 修图后必须复核护具颜色、动作、肢体数量；被绳遮挡区域允许生成式补全，补全得到的配色 / 站姿 / 肢体属推测还原并标注存疑、不据此下技术结论；硬失真（串人 / 多肢体 / 动作重塑 / 场景重绘 / 护具严重变色 / 绳段残留不清）仍重生或退回，细节以原片慢放为准。
- 脚本是模板，运行前按当前视频的机位裁剪框、主体配色、卡片清单改配置；先 `py_compile` / `bash -n` 自检。

## 迭代收尾（每轮执行完成后执行）

每轮任务完成后，按公共规范执行留档、复盘、归因、沉淀与封版。

本 Skill 私有记录（不共享）：
- `common/examples/`：固定回归样例（输入 + 参考输出）
- `CHANGELOG.md`：每轮改动与复盘记录（只追加）
- `backlog.md`：遗留排队项

执行要点：
1. 先固定当前版本作为回滚基线（目录副本 + 哈希清单）；
2. 一次只改一类问题，改完跑同一批回归样例对比，确认无回退；
3. 复盘结论按三分类落库：可固化规则进 scripts/references，偏好红线进约定段，待观察项进 backlog；
4. 封版标准：回归集达标 + 核心场景无回退；遗留项进 P1/P2，不以"完美"为准。
