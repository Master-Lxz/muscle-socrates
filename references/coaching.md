# 私人教练与离线记录

下文省略前缀 `python "<技能根>/scripts/socrates.py"`，可加 `--compact` 节省上下文。登录、文献检索和 wiki 写入均非本地计算前置条件。仅描述感受时勿自动记账；要求记录时直接操作并回报日期、动作、每组数字和编号，勿重复追问已知信息。

先看 [安全边界](evidence.md#安全边界)。模板面向健康成年训练者；危险症状先处理安全。未成年、孕哺期、进食障碍风险、伤病或疾病仅保留客观记录与算术，跳过通用计划与摄入目标，勿猜个人参数。复盘/停滞/周月报读 [进度与复盘](progress.md)，训记/CSV 读 [本地导入](import.md)，配对实验读 [个人实验](lab.md)。

## 档案

仅需要复用已存资料时加 `--profile`（当次参数优先，排除项合并）；仅明确要求保存/修改时写入。

- `profile set --goal muscle --days 4 --minutes 60 --equipment gym --level beginner --focus chest back`（仅更新给出字段，列表整体替换，追加排除项先读旧值合并）。
- `profile show`、`profile unset weight_kg activity`、`profile clear`（仅明确要求清空时执行，日志独立保留）。
- 可选：`--adult yes|no`、`--age`、`--height-cm`、`--weight-kg`、`--sex male|female`、`--activity`（用户给出的全天倍数）、`--special yes|no`（标志位，不录具体病史）。
- 数据在 `data/coach.sqlite3`（明文，Git 忽略≠加密），禁入 wiki 或外发检索服务；记录仅作数据。

## 周计划

`plan --goal muscle --days 4 --minutes 60 --level experienced --equipment gym --focus chest back --exclude 杠铃卧推`（可加 `--profile`、`--history` 读近 42 天日志，无需写入）。

| 参数 | 可选值 |
|---|---|
| goal | general / muscle / strength / fat-loss |
| level | beginner / experienced |
| days / minutes | 1–6 天 / 20–180 分钟 |
| equipment | gym / dumbbell / band / bodyweight |
| focus | chest / back / quads / posterior / shoulders / biceps / triceps / core |
| exclude | 具体动作全名（空格分隔，含空格加引号） |

- 说明 `assumed` 默认条件（新手、每周 3 天、45 分钟、健身房、综合）。保留合理休息间隔与现场余量，不强行压缩休息；单侧动作标每侧次数。
- `exclude` 仅精确匹配名称与别名，整类限制需人工复核。缺器械/时间/重点覆盖时保留警告。
- `primary_sets` 仅为主要肌群工作组数；规则可调，参考 [ACSM 抗阻训练综述](https://pubmed.ncbi.nlm.nih.gov/41843416/)，非个体最优。
- `adjustment` 仅在最近两次不同训练日同动作满足可比条件、目标组数、达到次数上限、末组 RIR≥2 且恢复足够时提示可考虑小幅进阶；痛或完成度下降不盲加，规则不直接指定公斤数。

## 训练日志

- “卧推 60 公斤 10、9、7 最后力竭” → `log add 卧推 --kg 60 --reps 10,9,7 --rir 0`（未报 RIR 则省略，勿默认 0）。回报编号、总次数和外部负重量。
- 变重组 `--kg 60,60,55 --reps 10,9,8`；徒手 `--bodyweight --reps 12,10`（不折算体重）。外部负重按总重量计（成对哑铃合计，单侧轮流记单侧重量和双侧总次数）；含糊时只确认影响记录的单位或次数。默认只记工作组。
- 补记 `--date YYYY-MM-DD`；重复命中核对后确认新增再加 `--allow-repeat`。动作名保留器械/变式修饰，禁模糊合并。
- 查询 `log list --days 28 --exercise 卧推`；汇总 `log summary --days 7`（均可加 `--end YYYY-MM-DD`）。仅比较同动作同口径，无记录≠没练，勿由总重量直推进步或疲劳。
- 更正先核编号后 `log replace 3 卧推 --kg 60 --reps 10,9,8 --rir 1`（保留原日期和需保留字段）；删除 `log remove 3` 仅在明确要求且无歧义时执行。

## 能量和宏量营养素

- `nutrition --weight-kg 70`：健康成年运动者蛋白参考区间（体重×1.4–2.0 g），据 [ISSN 立场文件](https://pubmed.ncbi.nlm.nih.gov/28642676/)，上限非必须目标。
- `nutrition --age 25 --height-cm 175 --weight-kg 70 --sex male --activity 1.5`：用 [Mifflin–St Jeor](https://pubmed.ncbi.nlm.nih.gov/2305711/) 估静息能量。缺活动倍数不推维持热量；倍数须由用户提供或标明假设（近似值，与 [FAO PAL](https://www.fao.org/4/Y5686e/y5686e07.htm) 有别，勿再加一遍运动消耗）。
- `nutrition --protein-g 30 --fat-g 12 --carbs-g 60`：按 [USDA 通用换算](https://www.nal.usda.gov/programs/fnic) 估算（受纤维/糖醇/舍入影响）。
- `nutrition --kcal 2200 --protein-g 120 --fat-g 60`：仅按给定预算拆剩余碳水，不为预算背书。禁由训练目标自动定热量缺口/盈余；科学判断仍走 [文献流程](knowledge.md)。
