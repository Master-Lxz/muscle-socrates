<div align="center">

# 🏋️ 肌格拉底 · Muscle Socrates

**这条训练建议的依据是什么？它适合我吗？我的记录能验证吗？**

[![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![版本](https://img.shields.io/badge/本地版本-3.5.0-047964)](SKILL.md)

</div>

## 它能干什么

肌格拉底是面向日常训练者的中英文 Agent Skill。可以直接问一句话，也可以单独运行 Python 命令。表中命令省略 `python scripts/socrates.py` 前缀。

| 你想解决的问题 | 支持的功能 | 入口与用法 |
|---|---|---|
| 蛋白粉、肌酸有用吗？ | 检索 Europe PMC、OpenAlex、Crossref，核验 DOI、PMID 与撤稿标记，核对摘要、数值和适用人群；内置肌酸、蛋白粉、热量缺口、训练量/频率、咖啡因等高频主张线索，快答与深挖按需加载 | [快答流程](references/knowledge.md) · [证据评价](references/evidence.md) · [深挖与建库](references/evidence-deep.md) · `paper` / `verify` / `evidence` |
| 深蹲怎么练，两位教练为什么说法不同？ | 查找 B 站教学，按需补充抖音。核对作者、字幕时间点、研究与本人记录，区分作者观点和观众评论 | [动作教学](references/movement.md) · [观点对照](references/debate.md) · `bili-search` / `bili-fetch` / `whitelist` / `debate` |
| 每周四天，只有哑铃，怎么安排胸背？ | 按目标、训练经验、器械、时间和排除项生成计划，管理个人档案，换算能量和营养素 | [私人教练](references/coaching.md) · `profile` / `plan` / `nutrition` |
| 卧推多做了几次，该加重吗？ | 记录组次、负重、末组余力和训练条件，支持 70+ 常见动作中英文别名与历史记录兼容（不同器械与变式不误合并），结合反馈调整训练量，保存、对照或恢复计划版本 | [训练复盘](references/progress.md) · `log` / `review` / `checkin` / `plans` |
| 训记数据能迁移吗？ | 本地预览训记 v2 JSON、逐组 CSV 和原生备份。核对单位、未完成组、重复记录后再导入 | [导入与导出](references/import.md) · `import` / `export` |
| 最近几周的训练与体重有什么变化？ | 生成可展开的离线 HTML 周报、月报，按需加入体重、睡眠与疲劳趋势 | [进度与报告](references/progress.md) · `report` |
| 上午和下午训练，哪个更适合我？ | 预先确定低风险日常变量和观察指标，成对随机安排，检查执行与缺失情况，允许结果不确定 | [Muscle Lab 个人实验](references/lab.md) · `lab` |
| 本人视频中做了几次，哪些位置值得回看？ | 在本机分析深蹲、推举、俯卧撑、弯举与髋铰链的二维角度、候选周期、转折时间和有效覆盖率 | [可选姿态分析](references/pose.md) · `pose` |
| 能把研究和动作要点整理成条目吗？ | 以主题和中英文别名检索，防止重复覆盖，更新前备份，分开记录编辑时间和文献复核时间 | [条目规则](SKILL.md#引用与知识库) · `wiki` |

## 一分钟试用

在项目根目录打开终端。以下命令相互独立，无需登录。前两条只检查或展示信息，后两条用模拟数据新建 HTML 文件，不读取个人档案。

```powershell
python scripts/socrates.py status --offline
python scripts/socrates.py plan --goal muscle --days 4 --minutes 60 --equipment dumbbell --focus chest back
python scripts/socrates.py demo --out 加重判断.html
python scripts/socrates.py report week --demo --wellness --out 周报试用.html
```

打开加重判断页面，切换器械、记录完整度和恢复状态，观察同样的成绩为什么会得到不同建议。用 `python scripts/socrates.py -h` 查看全部命令，子命令也支持 `-h`。任意子命令前后加上 `--compact` 可输出紧凑单行 JSON（保留全部字段），适合 Agent 调用节省上下文。工具每次启动新会话时请直接用 `python "<技能根>/scripts/socrates.py" status --offline`，将占位符换成实际绝对路径。

## 安装与更新

需要 Python 3.10 或更高版本。核心命令使用标准库。使用本地包时解压整个 `muscle-socrates` 文件夹，保留 `SKILL.md`、脚本、参考文件和资源的相对位置。客户端支持时也可直接指定 [SKILL.md](SKILL.md)。

从 GitHub 安装时使用以下方式之一。远端内容取决于仓库已发布的版本，执行 `python scripts/socrates.py --version` 可查看本地版本。

```bash
npx skills add Master-Lxz/muscle-socrates
```

也可以在目标目录不存在时使用 Git。

```bash
git clone https://github.com/Master-Lxz/muscle-socrates.git ~/.agents/skills/muscle-socrates
```

更新已有安装时先保留本地配置、凭证、训练数据和自建条目。旧版直接写入的作者偏好可先另存为 `config/creators.local.json`，此文件优先于 `config/creators.json`。首次视频检索可按需调整偏好。

## 一键体检与可选依赖

- `status --offline` 检查本地登录文件、作者偏好、wiki、SQLite 文件头、可选包与模型 SHA-256，不新建数据库、不安装依赖或下载模型。`status` 还会探测 Europe PMC 连通性。登录文件存在不能保证在线会话有效。
- `coach.state=not_created` 是初次使用时的正常状态。文件头检查不能证明数据库内部完整。姿态分析的 `pose.ready` 仅表示当前解释器能找到 MediaPipe、OpenCV 且模型哈希通过，实际推理仍受系统环境和素材影响。
- B 站可先尝试匿名检索。需要登录态且本人同意时运行 `bili-login`。缺少 `qrcode` 时会显示一次性登录链接并继续等待扫码，可用本机离线工具转成二维码。勿转发链接或提交到在线生成器。需要终端渲染时可自行运行 `python -m pip install qrcode`。部分弹幕压缩格式需要可选的 `brotli`。
- [抖音](references/douyin.md)按需使用已有授权浏览器会话。姿态模型及其依赖不随安装包分发，配置方法见 [姿态分析](references/pose.md)。知识问答和日志不需要视频平台登录。

## 证据、安全与隐私

研究、视频讲解与个人表现分开核实。`verify` 全部通过返回 0，存在未核实项返回 2。书目或数字定位成功后，还须核读研究的实际结论。专业判断遵循[证据与安全边界](references/evidence.md)。

训练计划供健康成年人调整使用。`safety` 只做文本初筛，不能诊断疾病或证明训练安全。正在发生的危险症状应优先处理，不等待检索或扫码。

档案与训练日志使用本地 SQLite，仅在明确要求记录时写入。个人数据和凭证未加密。分享项目前排除 `data/`、`credentials/`、`.cache/`、`config/creators.local.json`、个人条目和备份、会话日志以及私人导出文件。不要把病史或身份信息写进知识库。

## 离线自测

在项目根目录运行 `python -B -I -S -X utf8 -m unittest discover -s tests -v`。测试使用临时目录、模拟响应和合成关节数据。在线服务、真人扫码与本机视频推理需要另行验证。
