# 循证知识快答

下文省略前缀 `python "<技能根>/scripts/socrates.py"`，可加 `--compact` 节省上下文。

## 快答步骤

1. **拆主张**：提取人群、干预、对照、结局和时长；核查营销说法时同时搜不支持的证据，允许“尚无足够证据”。
2. **英文检索**：`paper "(protein supplementation OR protein intake) AND (muscle hypertrophy OR muscle mass)" --max 8 --compact`。各组 `OR` 加括号；查看 `source_status`，单源失败可继续或用 `--source europepmc` 等重试，检索失败≠无证据。安全问题补查不良事件。
3. **控制输出并读摘要**：结果大时加 `--out "<临时新文件.json>"`，控制台看 `index` 后按 ID 读 `merged` 中完整 `abstract`。排除 `protocol`、撤稿、勘误；空摘要、截断或仅会议摘要时换源或补全文，禁从标题推断结果。
4. **硬核验**：每条运行 `verify "<DOI或PMID>" --title "<检索题名>" --compact`。仅 `verified` 且摘要支持结论时可用；`partial`/`mismatch`/`retracted`/`not_found` 不作支持证据，`network_error` 如实说明限制，撤稿仅作标明反例。全部不可用时说明无法核验并保留安全提示。
5. **简洁作答**：先给建议与适用条件，配作者、年份、DOI/PMID 可点击链接、检索日期和置信理由。未完成核验禁套用“全部验证通过”。

## 何时深挖

存在明显研究分歧、需对比效应量与偏倚、需核查内置主张库或抓 OA 全文时，再读 [证据评价](evidence.md) 与 [深挖与建库](evidence-deep.md)。需要沉淀或更新 wiki 条目时，按 [入口中的知识库流程](../SKILL.md#引用与知识库) 执行。
