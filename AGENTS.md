# paper_grading 工作区约定

> 这份文件**对所有在这个目录里干活的 agent 生效**（会话开始时自动加载）。
> 写得短、写得硬：只写会改变行为、并且能被检查的规矩。含糊的"注意安全"不写。
> 与全局 `AGENTS.md`（`$DSH_HOME/AGENTS.md`）冲突时，**本文件优先**。

---

## 0. 第一硬约束：不许乱删东西

这条排在最前面，因为这里出过事故（见 §0.4）。

### 0.1 绝对禁止的写法

```bash
# 全部禁止 —— 一律不要写，也不要"临时用一下"
for b in $(ls .../batches); do python -m app.cli delete "$b" --yes; done
rm -rf <通配符或不确认路径>            # 例：rm -rf .../batches/*
find <路径> -delete / -exec rm
python -m app.cli storage --clean --yes    # 没先跑不带 --yes 的演算
git clean -fdx
```

**理由**：这些写法的共同点是"删除目标由运行时的目录内容决定"。目录里当时有什么，
就不是你能预料的。`app.cli delete` 一次会删库记录 + 抽取的报告 + 交付 PDF 三样。

### 0.2 允许的删除方式（只有这一种）

```bash
# 1) 先看清楚（不带 --yes）
python -m app.cli delete <确切的批次号>
# 2) 确认列表里确实只有目标对象，再执行
python -m app.cli delete <确切的批次号> --yes
```

规则：
- **一次一个批次，写明确切的批次号**，禁止变量、禁止循环、禁止 `$(ls ...)`；
- 批次号必须来自"刚才那条命令自己打印出来的"，或用户明确给出；
- 批量清理是**用户的决定**，不是 agent 的顺手操作。要批量，先停下来问。

### 0.3 数据在哪（碰之前先想清楚）

| 位置 | 内容 | 能不能动 |
|---|---|---|
| 服务器 `/opt/paper_grading/data/products/` | **生产台账 + 交付 PDF + agent 归档** | **只能增，不能删**（除 §0.2 的单个批次） |
| 服务器 `/opt/paper_grading/grader/.env` | API Key | 只改不删 |
| 服务器 `/root/backups/` | 每日备份（保留 7 份） | 只能由 `deploy/backup.sh` 的轮转逻辑删 |
| 本机 `data/` | 私有数据（原始材料、交付、设计、留档） | **只读**，任何删除先问 |
| 本机 `build/` | 临时产物、截图、打包、凭证 | 可删（唯一可以随便删的目录） |

### 0.4 这条规矩的由来（别把它当形式主义）

2026-12-07，部署前端更新时用「遍历 `batches/` 目录逐个 `delete --yes`」清理冒烟批次，
把用户当天验证产生的 **6 个批次 / 15 队**一起删了。救回来的只有成绩与 PDF
（`agent/runs/` 没被删，用 `service/tools/rebuild_db.py` 重建），
**原始安装包、抽取的报告文件、identify.json（候选与置信度）、原批次名永久丢失**。

---

## 1. 职责边界

| | 内容 |
|---|---|
| **可以改** | `service/`、`deploy/`、`config/`、`.gitattributes`、本文件。**改完 `service/` 必须跑测试**（§4） |
| **只读** | `grader/`（判分内核，另一条线维护）。发现内核 bug → 写进回复交用户转达，**不要动** |
| **不是 agent 决定** | 评分口径、阈值大小、跑多少篇、花多少钱、买不买机器 → 问用户 |
| **不碰** | `grader/.env`、本机 `data/`（只读）、`build/` 之外的临时目录 |

判一个 bug 属于谁：分数/扣分/agent 行为 → grader 侧；部署/端口/权限/界面/上传下载 → 这里。

---

## 2. 线上环境与部署

**坐标**：`121.41.165.74`（阿里云杭州，Ubuntu 22.04，2 核 3.5 GB，40 GB 盘）

```
外网 → nginx:8000（登录限流 + 安全响应头 + 根路径 302 到 /app/）
     → app 127.0.0.1:8001（uvicorn，**只监听回环**）
```

- app **绝不能**改回 `--host 0.0.0.0`——那会绕过限流与安全头；
- 登录门禁只有一道：`GRADER_WEB_PASSWORD`（在 `/etc/systemd/system/grader.service`）；
  Basic Auth 已停用，`/etc/nginx/.htpasswd` 保留未启用；
- 端口放行要**两层**：阿里云安全组 + 服务器 `ufw`（漏一层表现为外网超时，不是连接拒绝）；
- 出厂自带的宝塔面板已 `systemctl disable --now bt`（要回滚：`systemctl enable --now bt`）。

### 2.1 更新代码：**不能靠服务器拉 GitHub**

服务器 `git ls-remote` 能通，但拉代码的大流量会被掐
（`GnuTLS recv error` / `Operation too slow`）。**必须走 bundle 通道**：

```powershell
# 本机（F:\2026_08_10\paper_grading）
git push origin main
git bundle create build\tmp\paper-grader.bundle --all
scp build\tmp\paper-grader.bundle root@121.41.165.74:/root/
ssh root@121.41.165.74 "cd /opt/paper_grading && git pull --ff-only /root/paper-grader.bundle main"
```

改了 `service/app/*` 或 `deploy/grader.service` 之后要：
```bash
sudo cp /opt/paper_grading/deploy/grader.service /etc/systemd/system/
sudo systemctl daemon-reload && sudo systemctl restart grader
```
只改 `service/frontend/dist` 不用重启（静态文件按请求读盘）。

### 2.2 部署后必须验（不花钱那套）

```bash
systemctl is-active grader nginx
curl -s http://127.0.0.1:8001/healthz                      # {"ok":true,"db":true}
curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:8000/api/batches   # 401
GRADER_WEB_PASSWORD=... /opt/paper_grading/.venv/bin/python /opt/paper_grading/deploy/smoke.py http://127.0.0.1:8001
```

冒烟会建一个测试批次，**只删它自己打印出来的那个批次号**（见 §0.2）。

---

## 3. 本机环境

| 用途 | 用什么 |
|---|---|
| 跑 Python / 脚本 | `F:\miniconda3\envs\dsh-agent\python.exe`（**绝对路径，别依赖 `python`**） |
| 前端构建 | `F:\NodeJS\npm.cmd run build`，且先把 `TEMP`/`TMP` 指到 `build\tmp` |
| 浏览器截图/量尺寸 | `C:\Program Files\Google\Chrome\Application\chrome.exe` + `--headless=new`，CDP 要带 `--remote-allow-origins=*` |

- 服务器上所有 `python` 都指 `/opt/paper_grading/.venv/bin/python`；
- `install.sh` 的 pip 源顺序是 ustc → 清华 → 官方 PyPI（ustc 会偶发返回空索引）；
- 行尾：`*.sh` 与 `deploy/grader.service` **必须 LF**（`.gitattributes` 已固定）。
  CRLF 会让 `install.sh` 直接 `set: pipefail: invalid option name`、systemd 单元解析失败；
- PowerShell 内联命令里别写中文（会按 GBK 解码报错）。需要写中文脚本就先落成文件再执行；
  命令里带引号的复杂 bash，**一律写 `.sh` 文件 scp 上去跑**，别硬塞进 `ssh '...'`。

---

## 4. 改完代码要跑的测试（不联网、不花钱）

```bash
cd /opt/paper_grading/service      # 或本机 service/
/opt/paper_grading/.venv/bin/python tests/test_storage.py
/opt/paper_grading/.venv/bin/python tests/test_reports.py
/opt/paper_grading/.venv/bin/python tests/test_webrun.py
/opt/paper_grading/.venv/bin/python tests/test_m1.py
/opt/paper_grading/.venv/bin/python tests/test_api.py       # 需私有名单，缺失会自动跳过
/opt/paper_grading/.venv/bin/python tests/test_pipeline.py  # 同上
```

`test_api` / `test_pipeline` 在**服务器上跳过是正常的**（公开仓库不含真实参赛队信息）。
跳过 ≠ 通过，汇报时要说清楚。

---

## 5. 提交与汇报习惯

**提交**：
- 一个改动一个提交，说明"改了什么 / 为什么 / 怎么验的"；
- 改前端源码**必须一起提交 `service/frontend/dist`**（服务器不装 node）；
- **不要提交**：`grader/.env`、`data/`、`build/`、任何含口令/Key 的文件（`.gitignore` 已挡，别绕过）。

**汇报**：
- 严格区分「我验证过的」与「我推断的」：验证过的要能指回命令输出、文件行号、截图；
- 数字不给约数除非标注（例："可用 33.2 GB（df -h 实测）"）；
- **出了破坏性操作立刻说**，附已恢复/未恢复清单与下一步，不要等被发现；
- 每完成一个可验证的小步就给结论，别一口气做完不吭声。

---

## 6. 灾难恢复速查

| 事故 | 救法 |
|---|---|
| 台账被删（`agent/runs/` 还在） | `rebuild_db.py --dry-run` 先看清单 → 确认无误去掉 `--dry-run` 重建 → `--fix-schools` 补校名 |
| 台账被改坏 | 用 `/root/backups/grader-*.db` 覆盖 + 同时删 `-wal`/`-shm` 后重启 |
| 报告 PDF 丢了/旧了 | `service/tools/rebuild_pdfs.py --force`（从 `report.md` 重渲，不调模型） |
| 服务起不来 | `journalctl -u grader -n 50 --no-pager`，重点看「启动自检」与依赖 |
| nginx 502 | `systemctl is-active grader`；`curl 127.0.0.1:8001/healthz` |

详细步骤见 `deploy/运维手册.md`；部署细节见 `deploy/README.md`。
