# paper_grading 工作区约定

> 适用于**所有在这个目录里工作的 agent**，不限于运维：写判分逻辑、做前端、批改论文、
> 整理文档、跑脚本都按这份来。运维/上线专用的细节不写在这里，见 `deploy/`。
>
> 只写会改变行为、且能被检查的规矩。与全局 `AGENTS.md`（`$DSH_HOME/AGENTS.md`）冲突时本文件优先。

---

## 1. 这个工作区是什么

给「逆向工程与创新设计」类竞赛批改技术报告的**完整系统 + 私有数据**。

```
上传安装包 → 只读 zip 目录识别主报告 → 人工确认 → AI 逐篇批改 → 硬校验 → 报告/汇总/打包
```

| 目录 | 内容 | 谁的地盘 |
|---|---|---|
| `config/paths.py` | 所有路径的唯一来源（数据根可用 `GRADER_DATA_ROOT` 覆盖） | 可改 |
| `grader/` | **判分内核**：core / agent / single / rubrics / policies / contracts | **只读**（另一条线在迭代） |
| `service/` | FastAPI 服务端 + React 前端（`frontend/dist` 已入库） | 可改 |
| `deploy/` | 部署脚本、nginx 配置、systemd 单元、冒烟、备份、运维手册 | 可改 |
| `data/` | **私有数据**：inputs（原始材料）/ products（台账与产物）/ deliveries / design / archive / transcripts | **只读**（见 §2.2） |
| `.agents/skills/batch-grade/` | 批量批改 skill（含 SCHEMA / PROMPT / VERIFY 文档） | 可改 |
| `build/` | 临时产物、截图、打包、凭证 | 唯一可以随便删的目录 |

**权威文档**（别自己猜，先看这些）：

| 想了解 | 读 |
|---|---|
| 系统是什么、实测成本、目录设计 | `README.md` |
| 服务端架构、状态机、两段式上传、产物位置 | `service/README.md` |
| 判分方法论与历史决策、为什么这么定档 | `grader/docs/DECISIONS.md`、`NEXT_AGENT_VERSION.md` |
| 评分细则与报告模板 | `grader/rubrics/`、`data/design/细则与模版/` |
| 怎么部署、线上架构、更新通道 | `deploy/README.md` |
| 线上排障、备份恢复、红线 | `deploy/运维手册.md` |
| 批量批改怎么跑 | `.agents/skills/batch-grade/SKILL.md` |

---

## 2. 硬约束（不可协商）

### 2.1 不许乱删东西

**禁止的写法**——不要写，也不要"临时用一下"：

```bash
for b in $(ls ...); do ... delete "$b" --yes; done   # 目标由目录内容决定
rm -rf <通配符或没核对过的路径>
find <路径> -delete / -exec rm
git clean -fdx
python -m app.cli storage --clean --yes    # 没先跑不带 --yes 的演算
```

共同点：**删除目标由运行时的目录内容决定**。目录里当时有什么，本就不是你能预料的。

**允许的做法**：
- 一次一个对象，**写明确切名字/编号**，不用变量、不循环、不用 `$(ls ...)`；
- 先不带 `--yes`（或 `--dry-run`）跑一遍，看清要删什么，再执行；
- 编号必须来自"刚才那条命令自己打印的"或用户明确给出；
- **批量清理是用户的决定**，不是 agent 的顺手操作。要批量，先停下来问。

判据：如果你没法在命令里一眼看出"到底会删哪几个具体东西"，就别执行。

### 2.2 参赛材料是未公开材料

`data/` 里是真实参赛队的论文、安装包、评分报告与对话记录（`transcripts/`）。

- **不得外传**：不要贴到外部服务、公开渠道、第三方 API；不要写进公开仓库；
- **对外交付要脱敏**：文档与示例用占位（`示例学校` / `示例甲大学` / `C001`），不带真实校名与分数；
- **不要提交** `.env`、`data/`、`build/`、任何含口令/Key 的文件（`.gitignore` 已挡，别绕过）。

### 2.3 改哪、不改哪

| | 说明 |
|---|---|
| **只读** | `grader/`——判分内核由另一条线维护。发现内核 bug 写进回复交用户转达，**不要动**（动了两边冲突） |
| **可改** | `service/`、`deploy/`、`config/`、`.agents/skills/batch-grade/`、本文件。改完 `service/` 必跑测试（§5） |
| **不碰** | `grader/.env`（API Key）、`data/`（只读） |

判一个 bug 属于谁：分数/扣分/agent 行为 → 判分内核侧；部署/端口/权限/界面/上传下载 → 服务侧。

### 2.4 花钱的事要问

模型调用是真金白银：**单篇 ≈ $0.02、2–4 分钟**，113 篇全量 ≈ **$12**。
批量真跑批改前必须问用户跑多少篇。`--limit 0`、冒烟测试、`test_*` 都不花钱，随便跑。

### 2.5 不是 agent 能拍的板

评分口径、档位阈值、要不要跑全量、买不买机器、要不要对外发布 —— 问用户。

---

## 3. 环境（本机踩过的坑，直接照做）

| 用途 | 用什么 |
|---|---|
| 跑 Python / 临时脚本 | `F:\miniconda3\envs\dsh-agent\python.exe`（**绝对路径**，别依赖 `python`——PATH 上的可能是 LibreOffice 自带的） |
| 项目依赖 | `service/requirements.txt`；装包用 `-i https://mirrors.ustc.edu.cn/pypi/simple`，慢就换清华/官方 |
| 前端构建 | `service/frontend` 下 `npm run build`；先把 `TEMP`/`TMP` 指到 `build\tmp`（esbuild 需要可写临时目录） |
| 浏览器截图/量尺寸 | `C:\Program Files\Google\Chrome\Application\chrome.exe --headless=new`；CDP 必须带 `--remote-allow-origins=*` |
| 文档转换 | `F:\Tools\pandoc\pandoc.exe` |

- **行尾**：`*.sh` 与 `deploy/grader.service` 必须 **LF**（`.gitattributes` 已固定）。CRLF 会让安装脚本
  报 `set: pipefail: invalid option name`、systemd 单元解析失败；`.py` 带 CRLF 无妨。
- **PowerShell 内联命令里别写中文**（会按 GBK 解码报「字符串缺少终止符」）。要中文脚本先写成文件；
  带引号的复杂 bash 一律落成 `.sh` 再 `scp` 上去跑，别硬塞进 `ssh '...'`。
- 写配置文件**不要**用 `Set-Content`/`Out-File`（自带 BOM，YAML 会解析异常）。

---

## 4. 数据与产物在哪

本机：

```
data/inputs/            原始材料（第三批、国赛B组、福建赛区）
data/products/          台账 sqlite + 抽取的报告 + agent 归档 + 交付 PDF
  service-data/grader.db          ← 台账（最重要）
  grader-out/agent/runs/<队号>/<run_id>/   report.md / trace.jsonl / images / summary.json
  service-work/<批次>/<队号>/              交付 PDF
data/deliveries/        对外交付物     data/design/ 方案与宣讲     data/archive/ 旧系统留档
```

`data/` **不入版本库**；克隆下来只有代码，跑起来才会在 `data/` 下生成目录。

线上是另一个 clone（`/opt/paper_grading`），数据在它自己的 `data/products/`——
**本机调试不要指向线上数据**；测试用临时库时 `SERVICE_DATA` 与 `SERVICE_WORK` 要**同时**指向临时目录
（批次号只在单库内唯一，撞号会删掉真实报告，历史事故见 `service/README.md` 末尾）。

---

## 5. 改完要验

**服务端**（不联网、不花钱）：

```powershell
# 本机：用 dsh-agent 的解释器（本机没有项目 venv）
cd service
F:\miniconda3\envs\dsh-agent\python.exe tests\test_storage.py
```

```bash
# 服务器：用项目自己的 venv
cd /opt/paper_grading/service
/opt/paper_grading/.venv/bin/python tests/test_storage.py
```

| 测试 | 覆盖 |
|---|---|
| `test_storage` | 存储准入与清理 |
| `test_reports` | 报告表头与 PDF |
| `test_webrun` | 后台批改与进度 |
| `test_m1` | 登录 / 报告 / 下载 / 导出 |
| `test_api` | JSON 接口契约（需私有名单） |
| `test_pipeline` | 判分链路适配层（需私有名单） |

后两个在**没有私有名单的环境会自动跳过**。**跳过 ≠ 通过**，汇报时要说清楚。

**前端**：改 `frontend/src` 必须 `npm run build` 并**把 `dist` 一起提交**（服务器不装 node）。

**判分内核**：不动。要验证内核行为用 `grader/ops/selftest.py` 之类现成脚本，别自己另起一套。

---

## 6. 提交与汇报

**提交**：一个改动一个提交，说明"改了什么 / 为什么 / 怎么验的"；前端源码与 `dist` 同一提交。

**汇报**：
- 严格区分「我验证过的」与「我推断的」——验证过的要能指回命令输出、文件行号、截图；
- 数字要给出来源（"可用 33.2 GB（`df -h` 实测）"），别给没来源的约数；
- **出了破坏性操作立刻说**：附已恢复/未恢复清单和下一步，不要等被发现；
- 每完成一个可验证的小步就给结论，别一口气做完不吭声；
- 用中文，说人话，先结论后证据。

---

## 7. 运维 / 上线（细节见 `deploy/`）

只在需要动线上时才关心；三条最容易踩的：

1. **服务器拉不动 GitHub**（`git ls-remote` 通 ≠ 能 clone，大流量被掐）→ 更新走 bundle 通道，
   命令在 `deploy/README.md`「服务器拉不动 GitHub 时的更新方式」。
2. 线上是 `nginx:8000 → app 127.0.0.1:8001`，app **绝不能**改回 `0.0.0.0`
   （会绕过登录限流与安全头）；改 `deploy/grader.service` 后要同步到 `/etc/systemd/system/` 再 `daemon-reload`。
3. 端口要放行**两层**：阿里云安全组 + 服务器 `ufw`（漏一层表现为外网超时，不是连接拒绝）。

台账被误删、PDF 丢失、服务起不来等恢复步骤，看 `deploy/运维手册.md`（含 `service/tools/rebuild_db.py` 的用法）。
**同一硬约束适用于线上数据**：一次只删一个批次，绝不遍历。
