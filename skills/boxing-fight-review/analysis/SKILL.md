# 子模块 ② 抽帧分析（教练视角核查）

> 本子模块由主调度编排，**不设独立调用入口**。

## 输入契约

- **上游产物**：模块①的主角特征卡 + 候选时间码清单。
- **精读帧**：候选时间点取全分辨率单帧放大核对，落 `frames/detail/`。
- **缺失处置**：上游缺主角特征 / 候选时间码 → 回退模块①补齐；精读帧看不清 → 归入"证据不足·建议慢放复核"，不写成结论。
- **引用公共规则**：`common/references/issue-schema.md`（条目字段、三步推理、四档分档、反模式）、`common/references/drill-library.md`（问题—纠正—训练参照库）、`common/references/external-sources.md`（外部来源台账）、`common/references/stage-checklist.md`、`common/references/acceptance-rubric.md`。

## 处理边界

- **本模块做**：精读核实（区分真问题 / 好片段 / 误判）；关键点先行（先逐技术关键点对照标准要点，再汇总整体结论；先排除速度 / 节奏 / 时长造成的表象）；清单先行（先填结构化清单，再据此成文）。
- **本模块不做**：不做图片清理与标注；不写报告正文；不接模型视觉结论替代证据判断。
- **红线口径**：只有精读帧可明确看出的才写成结论；每条结论绑定时间区间、身体部位与证据帧；证据不足不写成定论。

## 输出契约

- **产物路径**：
  - `issue-batch.md`（人读结构化清单）；
  - `issue-batch.json`（机器读，闸门脚本数据源）；
  - 九维度核查结论，交接给模块③。
- **私有规范**：`analysis/references/technical-checklist.md`（九维度核查表：要点 / 典型问题 / 孩子话 / 练习手段 / drill 分级）。
- **闸门校验**：`common/scripts/check_gate.py --stage 2`。
- **交付留痕**：条目字段完整、编号规范（L1… / P1…）、时间区间与证据帧对应；检查记录写入批次 `stage-checklist.md`。
