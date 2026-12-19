# 证据评价

下文省略命令前缀 `python "<技能根>/scripts/socrates.py"`，可加 `--compact`。扩充主张库、完整对照表模板与 OA 全文深挖见 [深挖与建库](evidence-deep.md)。

## 按主张复核

内置 [主张库](claims.json) 仅作线索。常用基准：[抗阻训练处方](https://pubmed.ncbi.nlm.nih.gov/41843416/)、[组间休息](https://pubmed.ncbi.nlm.nih.gov/26605807/)、[运动蛋白质](https://pubmed.ncbi.nlm.nih.gov/28642676/)、[静息能量预测](https://pubmed.ncbi.nlm.nih.gov/2305711/)、[肌酸](https://pubmed.ncbi.nlm.nih.gov/28615996/)、[热量缺口](https://pubmed.ncbi.nlm.nih.gov/34623696/)、[训练频率](https://pubmed.ncbi.nlm.nih.gov/30558493/)、[咖啡因](https://pubmed.ncbi.nlm.nih.gov/33388079/)。

1. `evidence search 休息 --level beginner --compact`：离线筛选（标 `not_checked`）。仅用户要求结合本地记录时加 `--profile`；条件匹配均在本地完成。
2. `evidence check REST-STRENGTH --outcome 最大力量 --level beginner --compact`：按 PMID 重读 Europe PMC 摘要，核对题名、DOI、年份、撤稿标记、定位片段和阿拉伯数字（支持多编号或 `all`）。
3. `located` 仅表示字面与标识通过，仍需复核摘要中的措辞、单位、方向、设计、随访和偏倚。`anchor_mismatch` / `numeric_mismatch` 禁沿用原结论；部分失败逐条隔离。
4. `criteria_match` 仅核对已编码条件：`unknown` 需补条件或给条件式结论，`indirect` 须说明外推限制。

## 先核对身份，再判断内容

| 核验状态 | 处理 |
|---|---|
| verified | 标识一致且 OpenAlex 撤稿标记明确为否；仍需核对摘要/全文 |
| partial | 仅部分核实；改查可靠标识或换文献 |
| mismatch | 题名或标识冲突；回原文核对，禁为通过改预期题名 |
| retracted | 排除；仅讨论撤稿事件时明确标注 |
| not_found / invalid | 复查检索结果和格式，不猜 DOI |
| network_error | 连接异常；有限重试或说明限制，不声称不存在 |

## 逐条判断结论

- 区分真实结果与方案/评论/撤稿；未核实信息写“未报告”。
- 急性肌电≠长期增肌；相关≠因果；无显著差异≠等效；不以被引数或视频数定证据强度。
- 判断实际意义看效应量、区间、持续时间、代价、一致性与偏倚/利益冲突（未披露资金写未知）。
- 沟通分级（非正式 GRADE）：`strong` 直接一致且局限少；`moderate` 直接支持但有重要不确定性；`emerging` 间接/初步/冲突明显；不足时直说“证据不足”。

## 安全边界

- 正在发生的胸痛、晕厥、呼吸困难等须立即停练求助；突发持续胸痛、放射痛或伴气短、出汗、头晕等立即联系急救，不等检索核验。已缓解但反复出现也建议就医。参见 [NHS 胸痛](https://www.nhs.uk/symptoms/chest-pain/)。
- 运动中胸闷、心悸、眼前发黑先停练观察；心悸不缓解或伴胸痛、气短、近乎晕厥及运动中晕厥立即急救。参考 [NHS 心悸](https://www.nhs.uk/symptoms/heart-palpitations/)、[呼吸困难](https://www.nhs.uk/symptoms/shortness-of-breath/)、[晕厥](https://www.nhs.uk/symptoms/fainting/)。
- 运动后酱油/茶/可乐色尿立即就医（尿色不能单独确诊横纹肌溶解）。参考 [CDC 横纹肌溶解指引](https://www.cdc.gov/niosh/rhabdo/signs-symptoms/index.html)。
- 伤后无法承重或疑似脱位尽快急诊，避免负重或自行复位。参考 [NHS 关节痛](https://www.nhs.uk/symptoms/joint-pain/)、[肩关节脱位](https://www.nhs.uk/conditions/dislocated-shoulder/)。
- `safety` 返回 `urgent` 表示停排常规训练、优先评估现实不适，不等同所有命中项均为同一急救等级。需人工核对科普/否定/既往史/多重否定/单位/时间范围/每餐与全天/消耗与摄入；未命中仍以实际描述为准。
- 疑似全天摄入 ≤1200 kcal 或一周减重 >1 kg 会标待核对（依据 [NICE NG246](https://www.nice.org.uk/guidance/ng246/chapter/Physical-activity-and-diet) 与 [NHS 减重建议](https://www.nhs.uk/live-well/healthy-weight/managing-your-weight/tips-to-help-you-lose-weight/)），仅作筛查，非个人目标或安全阈值。
- 不直接开具极端饮食或快速减重方案；未成年人、孕哺期、进食障碍风险或相关疾病需专业评估，不用成人减重阈值指导。
