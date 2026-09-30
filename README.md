<div align="center">

# 🏋️ 肌格拉底

### 先看证据，再谈训练

*面向日常训练者的循证健身助手技能：查研究、看动作教学、给出可执行答案。*

[![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![安装](https://img.shields.io/badge/安装-npx%20skills%20add-8A2BE2)](#-安装)
[![数据源](https://img.shields.io/badge/数据源-B站·抖音·三大文献库-FB7299)](#-它能干什么)

“肌格拉底”取意于苏格拉底式追问：这个训练建议，证据在哪里？

</div>

---

## ✨ 它能干什么

| | 功能 | 一句话体验 |
|---|---|---|
| 📚 | **训练与营养问题** | 从 Europe PMC、OpenAlex、Crossref 检索研究；阅读摘要、核验 DOI/PMID，并说明证据强弱与适用边界 |
| 🎬 | **动作教学问题** | 搜索 B 站教学视频，整理字幕、弹幕与评论中的动作要点；有浏览器能力和登录态时可补充抖音来源 |
| ⚖️ | **证据对照** | 区分研究共识、教练经验和证据冲突，不把单个视频或单篇研究包装成定论 |
| 💾 | **本地 wiki** | 查找已有条目，按模板创建或更新条目；沉淀内容仍需按检索与引用规则复核 |
| ⭐ | **UP 主偏好** | 白名单作者优先展示，但不排除其他相关且有质量的内容 |

适合想弄清“怎么练、怎么吃、为什么”的训练者。它不诊断疾病，也不替代医生、注册营养师或合格教练的个体化评估。

## 🧭 工作原理

```text
用户提问
  │
  ├─▶ 知识问题 ──▶ 📚 文献管线（Europe PMC · OpenAlex · Crossref）
  │
  └─▶ 动作问题 ──▶ 🎬 视频管线（B站 API · 抖音浏览器）
                        │
                        ▼
        ⚖️ 互相校验：研究怎么说 vs 博主怎么教
                        │
                        ▼
        🗣️ 回答 —— 结论先行 · 冲突标注 · 健身人口径
                        │
                        ▼
        💾 wiki 沉淀层 —— 越用越厚，先查条目再跑管线
```

知识问题以研究检索为主；动作问题结合教学视频与相关研究。遇到证据不足或来源冲突时，回答会明确标注，而不是强行给出确定结论。

## 🚀 安装

通过 `skills` CLI 安装：

```bash
npx skills add Master-Lxz/muscle-socrates
```

<details>
<summary>没有 Node.js？直接克隆也行</summary>

```bash
git clone https://github.com/Master-Lxz/muscle-socrates.git ~/.agents/skills/muscle-socrates
# ZCode 也支持 ~/.zcode/skills/muscle-socrates
```

</details>

安装后在支持 Agent Skills 的客户端中启用 `muscle-socrates`。首次使用时，技能会按 `config/creators.json` 中的状态确认 UP 主偏好；你可以保留、增删或替换名单。

命令行脚本需要 Python 3.10+，核心功能以标准库为主。B 站搜索和公开视频信息可先尝试匿名使用；登录用于扫码保存会话并获取需要登录态的字幕等内容。抖音路线依赖可用的浏览器能力与登录态，不是必需组件。`qrcode` 在 B 站登录时按需使用，`brotli` 仅个别弹幕数据节点可能需要。

## ⚡ 使用

启用技能后，可直接提问：

> - "肌格拉底，蛋白粉到底有没有用？"
> - "深蹲膝盖要不要过脚尖？凯圣王是怎么教的？"
> - "把卧推写成一个词条"

也可以运行命令行工具（`S` 指技能根目录）：

```bash
python "$S" status                              # 🩺 一键体检：登录态/依赖/wiki/文献源
python "$S" paper "protein intake hypertrophy"  # 📚 三源文献检索
python "$S" verify <DOI或PMID>                  # ✅ 引用硬校验（替换成检索到的真实 ID）
python "$S" bili-search "深蹲 教学" --author 凯圣王
python "$S" bili-fetch BV1xxx BV2yyy            # 🎬 抓素材包（多视频；默认落盘 .cache/）
python "$S" douyin check                        # 📱 抖音登录态
python "$S" whitelist show                      # ⭐ 白名单管理：add/remove/uid/done
python "$S" wiki search "蛋白粉"                 # 💾 查本地沉淀条目
python "$S" wiki create knowledge "蛋白粉与增肌"  # 📝 按模板新建条目
python "$S" safety "训练时胸痛"                 # 🛡️ 检查红旗症状/伪科学风险
```

`wiki` 提供本地条目索引与模板初始化，不会自动证明条目仍然有效；引用仍需实时检索、阅读摘要并通过 `verify`。`safety` 是关键词筛查辅助，不是医学判断；出现胸痛、晕厥、呼吸困难等症状应停止训练并及时就医。

## 📋 一次性初始化

| 平台 | 动作 | 产物 |
|---|---|---|
| 🩺 体检 | `python scripts/socrates.py status` | 查看依赖、登录态、wiki 与文献源连接 |
| 📺 B站（按需） | `python scripts/socrates.py bili-login`，使用 B 站 APP 扫码 | 本地登录态；用于需要登录的内容 |
| 🎵 抖音（按需） | 按 `references/douyin.md` 使用浏览器登录并导出 cookie | `credentials/douyin_cookies.json` |

不需要为了使用知识问答而登录视频平台。Cookie 会过期；重新登录前先确认该功能确实需要。

## 🧠 设计铁律

| | 铁律 | 为什么 |
|---|---|---|
| 🚫 | **零记忆引用** | 每条文献引用来自实时检索，并经 `verify` 校验；校验失败或撤稿时不作为正常证据引用 |
| 🗣️ | **为健身人写作** | 结论先行、可执行优先（剂量/时机/性价比），文献细节一笔带过——回答 ≠ 论文综述 |
| ⚖️ | **研究 vs 博主 对质** | 冲突判定只有三种：一致 / 博主经验 / 冲突；文献明确反对的做法必须提醒 |
| 🛡️ | **安全红线** | 不构成医疗建议；红旗症状建议就医；最低热量红线（男 1500 / 女 1200 大卡）；排毒、燃脂丸、局部减脂直接拒绝 |

<details>
<summary>📂 目录结构</summary>

```text
muscle-socrates/
├── SKILL.md                 # 入口 + 触发路由 + 铁律 + 一行命令速查
├── scripts/
│   ├── socrates.py          # ★ 统一命令行入口（含 wiki/safety）
│   ├── apilib.py            # 公共 HTTP（纯标准库）
│   ├── search_papers.py     # Europe PMC / OpenAlex / Crossref 检索 + OA 全文
│   ├── verify_citations.py  # DOI/PMID 存在性 + 撤稿校验（exit 2 = 硬中断）
│   ├── bili_lib.py          # B站 Cookie 持久化 / wbi 签名 / 弹幕解析
│   ├── bilibili_login.py    # 扫码登录 → credentials/bilibili.json
│   ├── bilibili_search.py   # wbi 签名搜索（白名单自动置顶 + 风控自动重试）
│   ├── bilibili_fetch.py    # 字幕/弹幕爆点/高赞评论素材包（支持多视频）
│   └── douyin_cookies.py    # 抖音 cookie 校验与跨格式转换
├── references/
│   ├── knowledge.md         # 文献管线规范
│   ├── movement.md          # 视频管线规范
│   └── douyin.md            # 抖音浏览器通用方案（不绑定特定浏览器工具）
├── config/creators.json     # UP主白名单（uid 首次命中回填）
└── wiki/                    # 沉淀层：_知识条目模板 / _动作条目模板 + 生成条目
```

</details>

## ⚠️ 安全与免责

- 不构成医疗建议；红旗症状（胸痛、晕厥、持续麻木、关节红肿发热）一律建议就医
- `credentials/` 存放登录凭证，已被 `.gitignore` 排除——**不要提交、不要分享、不要进网盘同步**

## 🌏 已知环境约束

- 开发环境 DNS 拦截了 PubMed E-utilities，文献源用 Europe PMC 替代（功能等价且免 key）
- B站 AI 字幕需扫码登录；抖音搜索有登录墙，浏览器路线为实测正解

---

<div align="center">

**肌格拉底** · 先看证据，再谈训练 · MIT License

</div>
