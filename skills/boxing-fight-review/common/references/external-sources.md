# 外部来源与借鉴溯源

本文件记录为完善本 skill 调研的外部资料、纳入分档与备查清单。纳入成果已落到对应 references / scripts；备查项仅记录方向，本轮不实现。

## 目录
- 纳入台账（A 档：直接落地）
- 轻量纳入（B 档）
- 备查清单（C 档：本轮不实现）
- 已排除 / 未取到

## 一、纳入台账（A 档：直接落地）

| 来源 | 借鉴点 | 落到本 skill |
|---|---|---|
| Fit-o3 / STG-AQA（arXiv 2612.01826） | 错误绑定时间区间、部位框、证据帧与对应纠正；结论分档；质控三步 | `issue-schema.md` 字段表、分档、核对三步；`report-template.md` 证据绑定 |
| pose-form | 部位可见才报问题；一次一条提示；规则字段＝指标 / 阶段 / 阈值 / 严重度 / cue / fix；离线复盘兜底 | `issue-schema.md` 规则条目结构；`technical-checklist.md` 优先级字段 |
| watch-skill | 结论可溯源到帧与时间码；独立校验成立 / 存疑；观察-批评-修正-复核闭环 | `issue-schema.md` 三步推理、核对三步；`report-template.md` 交付清单 |
| NSAQA（CVPR 2024 CVSports，laurenok24/NSAQA） | 规则化、可解释报告：判断写成可逐条核对的规则条目 | `issue-schema.md` 规则条目结构 |
| SportR（ICLR 2026，chili-lab/SportR） | 区分视觉感知、规则判定、视觉 grounding 三步；分步推理标注 | `issue-schema.md` 三步推理顺序 |
| sports-video-coach（mariusCNN/sports-video-coach） | 抽帧分级限速；产物分层（复盘记录→问题页→解说视频）；排版规则；证据必须可见；辅助分工；知识条目带来源；步骤可恢复 | `extract_frames.sh` 两级抽帧；`report-template.md` 排版规则；`SKILL.md` 流水线与上下文控制 |
| Agentic Athlete Profiling（arXiv 2606.28570） | 概览 3×3 网格；结构化字段；自校正闭环 | `issue-schema.md` 字段表；`extract_frames.sh` 网格拼版 |
| Boxing Canada NCCP 绩效分析模型（boxingcanada.org，教练认证手册） | 反思环 WHAT（看到什么）→ SO WHAT（后果/意味着什么）→ NOW WHAT（改怎么做）；先定位上下文再分析；必要时 6 步追根因 | `report-template.md` 教学闭环；`issue-schema.md` 三步推理与 `consequence` 字段 |
| CAC 教练干预模型（Coaching Association of Canada，检测/纠正两阶段） | 观察→找差距（观测 vs 意图）→成因归类（技术/战术/生物力学/心理/环境/装备/能力）；纠正阶段选教学干预、活动修改或对抗干预 | `issue-schema.md` `cause` 成因归类；`drill` 纠正手段选型 |
| TechCoach（arXiv 2411.17130，DAC 关键点感知点评） | 先逐技术关键点推理质量，再汇总整体反馈；分层点评（关键点层 + 实例层） | `issue-schema.md` 规则条目结构；分析顺序先关键点后汇总 |

## 二、轻量纳入（B 档：近零成本补入）

| 来源 | 借鉴点 | 落到本 skill |
|---|---|---|
| FitGuru（atharvachaudhari1/innovhacks4.0_arka） | 先聚合成结构化记录再成文；纠正线索限量；阈值矩阵 | `report-template.md` 清单先行；一条一纠正、备选 ≤2 |
| BoxingVI（Bikudebug/BoxingVI） | 六类拳词表；时序三元组（起, 止, 类别）标注格式 | `technical-checklist.md` 拳种词表 |
| Fitness-AQA（ParitoshParmar/Fitness-AQA） | 动作→部位→错误分层标注思路 | `technical-checklist.md` 维度分层 |
| COACH（arXiv 2512.01853） | 多智能体分工 + 校验；结构化 CoT | 备查思路，未拆 agent；核对三步已吸收 |
| CoachMe（ACL 2025，arXiv 2509.11698） | 时间维 + 身体维两维对比；错误与改进一一对应 | `issue-schema.md` `timing` 时机字段 |
| TechnIQ（younis-y） | 故障→成因→drill 固定查表；左右对称差对比 | `issue-schema.md` `cause` 成因字段；`technical-checklist.md` 左右对照 |
| 武术可解释评估（Nature PMC11697023） | 特征对齐消除速度 / 节奏 / 时长干扰；可解释反馈 | `issue-schema.md` 感知层节奏表象排除 |
| YOLOv8-Pose 武术规范判断（ACM 2025） | 角度-距离规则表带数值区间范例 | `technical-checklist.md` 标准要点量化参照 |
| sports-coach（theneoai/awesome-skills） | 前置评估关卡；反模式清单；drill 具体到组数次数 | `report-template.md` 前置评估；`issue-schema.md` 反模式清单；drill 参照组数 |
| activity-deep-dive（gtapps） | 脚本先算简化 JSON，原始流不进上下文，只解读精简指标 | `SKILL.md` 上下文控制口径 |
| mmaGPT 三遍观察法（mmagpt.app 复盘方法） | 第 1 遍看位置站位、第 2 遍看决策选择、第 3 遍看重复习惯；同一习惯一回合出现 4–5 次即优先纠正 | `technical-checklist.md` 优先级；`issue-schema.md` `priority` 频次依据 |
| Fix-It 三步公式（Lenny 教练教学） | 先肯定做对的（Validate）→定位具体微动错误（Diagnose）→给一条可执行指令（Prescribe） | `report-template.md` 三明治反馈口径 |
| 错误三分类（生物力学 / 时机 / 判断，Lenny 教练教学） | 把差距归到姿势平衡重心、动作时机、场面判断三类，便于对症 | `issue-schema.md` `observation` / `judgment` 标注 |
| AIBA / England Boxing 少儿教学原则（iba.sport、englandboxing.org 教练手册） | 由简到繁；技术先于对抗；游戏化保持兴趣；低龄不做重大力量训练；按年龄成熟度分级 | `technical-checklist.md` 低龄适配；`report-template.md` 训练建议难度 |
| 实战复盘 debrief 四要素（Taylor & Francis 职业拳击复盘研究） | 反思优缺点、视觉辅助与讨论、就技术/策略改变达成一致、设定目标 | `report-template.md` 进步跟踪与达标项 |
| tally 计数与跨次趋势（darce.app 复盘表） | 逐行单次观察保持计数诚实；多次记录并排看趋势，不以单一定性结论代替计数 | `issue-schema.md` 频次记录；`report-template.md` 进步跟踪 |
| （2026-12 调研）watch-skill 深化（oxbshw/watch-skill，MIT，673★） | 校验四态 VERIFIED/FAILED/UNVERIFIED/INCONCLUSIVE，不把"没验"记成"验过"；纠错沉淀本批内 lessons；observe→critique→fix→verify 闭环留痕；证据索引可回查时间戳+帧+部位 | `stage-checklist.md`/`acceptance-rubric.md` 四态留痕字段；`issue-schema.md` 证据可回查要求；闭环记录格式 |
| （2026-12 调研）video-watch（witnesstodark/mr-mak-workspace，MIT，963★，`.agents/skills/video-watch`） | PySceneDetect 场景帧 + 限速帧双轨；`frames.json` 记 index/frame/timestamp/path；快动作相关区间加密；视觉与音频/转写分离；稀疏样本不下逐帧结论 | `extract_frames.sh` 双轨与元数据结构；`issue-schema.md` 时间线字段；口径进 `card-workflow.md` |
| （2026-12 调研）mcp-video-analyzer（guimatheus92，MIT，146★） | 窄窗口 burst 加密采样；dHash+Hamming 近重复去重；OCR 前处理（灰度+2×放大+对比度+锐化）；帧+OCR 统一时间线 | 抽帧去重与时间线结构；可选 OCR 预处理流程（转写本轮排除） |
| （2026-12 调研）track-biomechanics（chenchen830，MIT，Gitee/GitHub） | 三层评估（安全红线→经验区间→个人风格+体感）；coach_notes 沉淀教练口头要求；模型/估算与原图逐帧目视核验、无标尺不写绝对精度；视角 ROI 路由（纵深单人 ROI/侧面紧裁）；竖屏方向自动纠正 | `technical-checklist.md` 三层优先级；`identification-and-bounds.md` 教练提示位；`cleanup-guide.md` 取景 ROI；防幻觉核验口径 |
| （2026-12 调研）教学库细化（Boxing Canada 纠正网格 / AIBA 步法分步 / England Boxing 准入匹配 / IABA 渐进 drill / mmaGPT drill 写法） | 标准要点→典型错误→纠正→drill→达标项固定网格；前后/侧移分步；对练准入与年龄发育匹配；徒手→扶靶→对练渐进；drill 带组数/节拍/对照样板 | `technical-checklist.md` 网格与步法词表；`input-requirements.md` 准入匹配；`report-template.md`/`issue-schema.md` drill 分级与写法 |
| （2026-12 调研）video-screenshot（skills.rest，许可证待定位原始仓库） | 证据帧带 SHA256 哈希留痕；成卡/候选帧预算包上限；时间聚类 + SSIM/dHash 去重；安全闸门与事务回滚 | 抽帧去重/聚类；证据索引哈希；成卡预算上限；回滚留痕 |

## 三、备查清单（C 档：本轮不实现，后续再评估）

| 方向 | 来源 | 说明 |
|---|---|---|
| 左右手区分、出拳计数、延迟去重 | BoxingWithML（iv4n-ga6l/BoxingWithML） | 中价值，需 MediaPipe 姿态统计，留后续 |
| 3D 姿态重建、分级指标可视化 | PoseForge（DataVisards/PoseForge） | 研究向，依赖 GPU / 3D 骨架 |
| DTW 标准模板对齐、关键帧提取 | SportsGPT（arXiv 2512.14121） | 需姿态序列与标准模型库 |
| RAG 训练方案检索 | SportsGPT / SportsRAG | 需知识库与检索链路 |
| 动作打分模型、评分排序 | NSAQA / AQA 类 | 研究向，少儿业余复盘暂不打分 |
| 多智能体编排 | COACH | 本 skill 为单 agent 模板，暂不拆分 |
| 心率 / 卡路里等生物指标 | FitGuru | 与技术复盘无关 |
| 解说视频（出错处暂停 + 圈注 + 字幕） | sports-video-coach | 列为后续可选产物，本轮不做 |
| 极简 SKILL.md 模板 | highlight-reel-scripter（OneWave-AI） | 本 skill 结构已更成熟，仅参考 |
| 体育大模型综述检索入口 | Awesome_Large_Models_In_Sports（Road2Redemption） | 后续调研入口 |
| 双方画像对比、战略计划分层 | MMA-Coach-Assistant（PauloTuppy） | 对手仅参照；策略 / 战术 / drill 分层思路备查 |
| 姿态关键点模型、关节角度图 | GymPose（CaroFernando）、ExeChecker、FST.ai、Pose-Agent | 需姿态模型依赖，留后续 |
| 踢法识别与计数 | TKD 踢法原型、pose-reps | 中价值，需姿态序列统计 |
| 动作评分与 rubric 模型 | FormCoach（arXiv 2508.07501） | 少儿不打分，分级口径已吸收 |
| 康复 / 迟滞状态机告警 | rehab-posture-analysis | 医疗康复场景，不适用 |
| 错误进度曲线、常见错误排行、教练连接与任务指派 | FightLens、Kru（oweeee）、oweeee | 商业 App 形态；进度追踪与教练指派链路备查，本轮不实现 |
| 出拳检测 / 拳种分类模型（YOLOv8、LSTM、MediaPipe、EfficientNet） | Open Boxing AI（eren23）、Boxing_CV（ahmedloug）、ML-Powered VAR（Jhagruth）、RTCSVA（Quinn & Corcoran）、CornerCoach（krish-p577）、boxing-coach（kiankian） | 依赖姿态 / 检测模型，本 skill 离线模板不迁移；镜像站项目据二手摘要记录，未独立核验仓库 |
| 训练计数 / 速度力量量化 | PunchTracker（tblakex01，MoveNet+SQLite） | 需姿态模型与设备；"按个人风格校准"思路已吸收到达标项阶段校准 |
| 自动计分 / 技战术指标模型 | boxing-ai-realtime-scoring（oriek28）、BoxMind（arXiv:2601.11492）、散打识别评分（南京体育学院学报）、RL 散打对抗识别（Sci Rep 2026） | 少儿业余复盘不打分；BoxMind 18 项指标拆解可作九维度对照，模型预测链路不迁移 |
| 出拳标注 / 检测数据集 | boxing-punch-recognition-dataset（serp-ai）、Boxing Punching Detection Dataset（Hongbo Wei / Roboflow） | 训练数据，本 skill 不训练模型，留作后续可能来源 |
| 动捕 / VR / 商业陪练产品 | VR+AI 散打（江西科技师范大学）、武体三维动作库（汤立许团队）、Vision Fit（四川大学锦江学院）、Ring Coach（Titans Grip）、江苏 AI 拳击技战术系统（体科所） | 产品 / 设备 / 非公开系统；游戏化陪练、多周计划、攻防节奏与位移速度等思路已分别吸收或备查 |
| 实战识别准确率反面参考 | JAB AI（Limitnil） | 实测实战准确率差，印证实战判断靠可见证据、不靠模型打分 |
| 已等价覆盖的分析模板 | rate-my-tennis-skill；AI Football Video Analysis（DocsBot）；Post-Game Video Coding Plan（AIOpenLibrary）；比赛影片教练检讨重点（TheAI 学院）；AI 网球私教指南（CSDN） | 红现状 / 绿目标、证据置信度、编码矩阵、开场白、关键点落盘等口径，现有 skill 已等价覆盖，仅留对照 |
| （2026-12 调研）可选姿态模型 rtmlib/RTMPose（Tau-J/rtmlib，Apache-2.0，纯 onnxruntime） | RTMPose-t/s/m 17 关键点，CPU 可跑；**默认模型 openmmlab 实测 403**，需侦察 HF/Qualcomm/modelscope onnx；远景小主体精度存疑；输出仅作定位/角度参照，不自动定论、不打分 | 条件转 B：模型源可达 + 02 批帧检出率达标后，作为 `detect_subjects.py` 可选 PoseDetector；缺失回退规则/人工 |
| （2026-12 调研）MoveNet Lightning/Thunder（TF Lite，Apache-2.0） | 192×192、8.91MB、2.33M 参数，COCO 17 点，ONNX Runtime 支持；RTMPose 不可用时的备选 | C 档备选，待模型源侦察 |
| （2026-12 调研）video_sampler（PyPI） | keyframe 解码 + 门控 + 感知哈希/熵/gzip/buffer/grid 去重；含 CLIP 过滤（重，不用） | 去重/模糊过滤思路参考，不整包引入 |
| （2026-12 调研）climb-lab（linjiw/climb-lab，**AGPL-3.0**，0★） | 骨架叠加/重心力模型/冻结帧纠正/每段 scorecard+drill；2D 单视角数字只作趋势参照；素材门槛（稳机位、全身入镜、主体≥15% 高、侧/背面） | AGPL 传染性 + PyTorch 重，**代码不搬**；仅吸收指标项呈现与素材门槛口径 |
| （2026-12 调研）tennis coach 博客（Gaurav Sarma，MediaPipe 管线） | 抽帧→姿态→关节角度→聚合→标注的分层管线思路 | 依赖 MediaPipe，C 备查 |
| （2026-12 调研）RapidOCR（rapidocr/rapidocrlite，MIT，onnxruntime CPU） | PP-OCRv6 tiny；牌面/计时/铃可选识别；远景小牌面读不准转人工 | B/C 边界：安装与模型获取侦察通过后挂可选 OCR 步骤 |
| （2026-12 调研）DTW 模板对齐 / 拳腿计数 / 跨批趋势档案 | 分别依赖姿态序列+标准库、姿态时序去重、跨批档案链路 | 维持 C/排除：本轮仅本批内闭环；姿态链路落地后再评计数与对齐 |

## 四、已排除 / 未取到

- **DualWield**：实为学习 / 游戏分心工具，与搏击复盘无关，排除。
- **UMAP25、TGMF-Pose、FitPose-Detector、Coach AI（hackthe6ix）**：仓库 raw 链接死链、未取到正文，仅据检索摘要记录，不纳入结论。
- **rehab-posture-analysis（suharvest）、pose-reps（Ramy888）**：raw 链接死链，未取到正文，仅据摘要列入备查。
- **punch-prediction-model（kiing-dom）**：3D CNN 预测下一拳，作者自评很不准确，排除。
- **（2026-12 调研）Fight AI / HitSmart**：商业拳击/MMA 复盘 App，无可复用代码，排除。
- **（2026-12 调研）ACHI 2025 拳击心理状态识别（YOLOv8n+SHAP）**：研究向，心理状态推断不进少儿技术复盘，备查。
- **（2026-12 调研）brag（latent-spaces/brag）**：营销短视频 skill，与复盘无关，排除。

## 备注

- 外部代码 / 数据集多为研究或成人场景，纳入时只取方法、字段与流程口径，不照搬模型依赖与训练数据。
- 本 skill 面向 7 岁少儿业余训练：结论保守、证据优先、正向短句、最小干预、彩色打印为主、黑白备选。
