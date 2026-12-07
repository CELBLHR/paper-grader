# paper_grading 工作区约定

> 适用于**所有在此目录工作的 agent**（判分、前端、批改、文档、脚本都算）。
> 只写会改变行为的规矩；运维/上线一律看 `deploy/`。与全局 `AGENTS.md` 冲突时本文件优先。

## 1. 这是什么、东西都在哪

竞赛技术报告自动批改：**上传安装包 → 只读 zip 识别主报告 → 人工确认 → AI 逐篇批改 → 硬校验 → 报告/汇总/打包**。
架构与实测数据见 `README.md`，服务端细节见 `service/README.md`。

| 目录 | 内容 | 能否改 |
|---|---|---|
| `config/` | `paths.py`：所有路径的唯一来源 | ✅ |
| `grader/` | 判分内核（core / agent / single / rubrics / policies） | ❌ 只读 |
| `service/` | FastAPI 服务端 + React 前端（`frontend/dist` 已入库） | ✅ 改完跑测试 |
| `deploy/` | 部署、nginx、systemd、冒烟、备份、运维手册 | ✅ |
| `data/` | **私有数据**：inputs / products / deliveries / design / archive / transcripts | ❌ 只读 |
| `.agents/skills/batch-grade/` | 批量批改 skill | ✅ |
| `build/` | 临时产物、截图、打包、凭证 | ✅ 唯一可随便删 |

**要办事先读对应文档，别猜**：判分方法 → `grader/docs/DECISIONS.md`；评分细则 → `grader/rubrics/`；
部署上线 → `deploy/README.md`；线上排障 / 备份恢复 → `deploy/运维手册.md`；批量批改 → `.agents/skills/batch-grade/SKILL.md`。

## 2. 硬约束

**不许乱删。** 禁止：

```bash
for x in $(ls ...); do ... "$x" ... done      # 目标由目录内容决定
rm -rf <通配符或没核对过的路径>
find <路径> -delete / -exec rm
git clean -fdx
python -m app.cli storage --clean --yes       # 没先跑不带 --yes 的演算
```

允许：一次一个对象、**写明确切名字/编号**、先不带 `--yes`（或 `--dry-run`）看清要删什么。
判据：**如果你没法在命令里一眼看出会删哪几个具体东西，就别执行**。批量清理是用户的决定，先问。

**参赛材料是未公开材料。** `data/` 里是真实论文、评分与对话记录：不得外传、不得贴进外部服务或公开仓库；
对外交付用占位（`示例学校` / `C001`）。不要提交 `.env`、`data/`、`build/`、任何含口令/Key 的文件。

**花钱的事问用户。** 真跑批改是钱：单篇 ≈ $0.02、2–4 分钟，113 篇 ≈ $12。冒烟、`test_*`、`--limit 0` 不花钱。
评分口径、档位阈值、是否跑全量、要不要对外发布 —— 都不是 agent 拍板的事。

## 3. 环境（照做，别踩）

- Python 用绝对路径 `F:\miniconda3\envs\dsh-agent\python.exe`（PATH 上的 `python` 可能是别的）；
- 前端构建：`service/frontend` 下 `npm run build`，先设 `TEMP`/`TMP` 到 `build\tmp`；
- `.sh` 与 `deploy/grader.service` 必须 **LF**（`.gitattributes` 已固定，CRLF 会让安装脚本和 systemd 直接失效）；
- PowerShell 内联命令**别写中文**；复杂 bash 落成 `.sh` 再 `scp` 上去跑，别塞进 `ssh '...'`；
- 写配置文件别用 `Set-Content`/`Out-File`（带 BOM，YAML 会炸）。

## 4. 改完要验

- **服务端**：`cd service` 后跑 `test_storage` / `test_reports` / `test_webrun` / `test_m1`（不花钱）；
  `test_api`、`test_pipeline` 需要私有名单，缺了会**跳过**——跳过 ≠ 通过，汇报要说清。
- **前端**：改 `frontend/src` 必须 `npm run build`，并把 `dist` 与源码**同一提交**（服务器不装 node）。
- **判分内核**：不改。要验内核行为用 `grader/ops/` 下现成脚本。

## 5. 提交与汇报

一个改动一个提交，说明「改了什么 / 为什么 / 怎么验的」。
汇报时严格区分「我验证过的」（能指回命令输出、文件行号、截图）与「我推断的」；数字给来源；
**出了破坏性操作立刻说**，附已恢复/未恢复清单；每完成一个可验证的小步就给结论。

## 6. 运维 / 上线

一切见 `deploy/README.md`（部署、更新通道、线上架构）与 `deploy/运维手册.md`（排障、备份、恢复、红线）。
服务器 git 走 HTTPS 不稳（GnuTLS），用 `deploy/setup-ssh-remote.sh` 切 SSH over 443；临时更新走 bundle。
其中**同一硬约束**：线上台账一次只删一个批次，绝不遍历。
