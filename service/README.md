# 参赛论文批改服务 · 服务端

第一刀：**数据层与状态机**。界面还没开始，但底下的骨架已经能跑。

## 目录

```
service/
├─ app/
│   ├─ state.py   状态机：允许哪些流转、什么算终态
│   ├─ db.py      SQLite 建库与连接（三张表：batches / teams / events）
│   ├─ repo.py    仓储层：建批次、投放、确认、认领、流转、失败重试、统计
│   └─ cli.py     命令行：init / demo / stats
├─ data/          grader.db（不进版本库）
└─ tests/
```

## 跑一遍

```bash
cd service
pip install -r requirements.txt

python -m app.cli init                          # 建库（会清空）
python -m app.cli demo                          # 状态机自检 20 项
python -m app.cli ingest 包.zip --roster 名单.csv --name 第三批   # ① 识别
python -m app.cli confirm b20261127-01                          # ② 确认
python -m app.cli run b20261127-01 20                            # ③ 批改
python -m app.cli stats b20261127-01
```

`--limit 0` 只做归一化不烧模型；`--limit N` 限制本次批改篇数。
`confirm --set C001=<zip内路径>` 可逐队改选识别结果。

## 起服务

```bash
python -m app.web --port 8765      # 或 python -m uvicorn app.web:app --port 8765
```

| 路径 | 作用 |
|---|---|
| `GET /login` · `POST /login` · `POST /logout` | 共享口令登录（默认 `demo2026`，用 `GRADER_WEB_PASSWORD` 覆盖） |
| `GET /` | 批次列表 |
| `GET /batches/new` | 新建批次（上传 zip + 名单） |
| `POST /batches` | 落地安装包 → 识别 → 跳到识别页 |
| `GET /batches/{id}/identify` | **识别结果确认页**（体检 + 识别表 + 对账 + 改选） |
| `POST /batches/{id}/confirm` | 确认 → 只抽选中的 → 进待批改 |
| `GET /batches/{id}` | 队列看板（分数/校验/字体/步数/token/费用/**搜索·筛选·排序**） |
| `POST /batches/{id}/run` | **启动后台批改后立即返回** |
| `GET /api/batches/{id}/progress` | 进度：是否在跑、已用时、出分篇数、状态分布 |
| `GET /teams/{id}/{code}` | **报告在线阅读**（Markdown → HTML） |
| `GET /teams/{id}/{code}/report.pdf?dl=1` | 单篇下载（不带 `dl` 为浏览器内嵌预览） |
| `GET /batches/{id}/export.zip` | 整批打包（所有 PDF + 汇总表.csv） |
| `GET /batches/{id}/export.xlsx` | 汇总表（队号/学校/状态/总分/校验/字体/步数/token/费用） |
| `GET /api/batches`、`GET /api/batches/{id}/teams`、`GET /healthz` | 接口 |

**登录门禁**：除 `/login`、`/healthz`、`/static` 外全部要登录；接口未登录返回 401，页面跳登录页。
参赛作品是未公开材料，不能裸奔。

**批改是后台线程**：点「开始批改」后请求立即返回，页面每 15 秒自动刷新读库。
可以关掉浏览器，后台继续跑。同一批次重复点击不会跑两遍（不会重复计费）。
进程重启后遗留的 `running` 状态由 startup 钩子纠正回 `confirmed`，并回收僵死认领。

> **keep-alive**：前端按 3–5 秒轮询进度，uvicorn 默认 5 秒会关掉空闲连接，
> 客户端复用旧连接会报 `RemoteDisconnected`。`python -m app.web` 已设
> `timeout_keep_alive=75`；若手写 `uvicorn` 命令，记得加 `--timeout-keep-alive 75`。

## 前端（React 单页）

前端在 `frontend/`（Vite + React + AntD），有两种跑法：

**A. 本地开发（改前端代码）**

```powershell
# 终端 1：后端
cd .\service
F:\miniconda3\envs\dsh-agent\python.exe -m app.web --port 8765

# 终端 2：前端 dev server
cd .\service\frontend
npm run dev          # http://127.0.0.1:5173
```

打开 5173，左下角把数据源切成「真实后端」。
`vite.config.ts` 已代理 `/api`、`/batches`、`/teams` 到 8765（**后两个是下载直链，
不代理的话会被 Vite 当成自己的路径返回 index.html**）。

**B. 一体部署（演示 / 上线）**

```powershell
cd .\service\frontend
# 构建时 esbuild 需要可写的临时目录；受限环境下把 TEMP 指到工作区内更稳
$env:TEMP = 'F:\2026_08_10\paper_grading\build\tmp'; $env:TMP = $env:TEMP
npm run build        # 产物到 frontend\dist
cd ..
F:\miniconda3\envs\dsh-agent\python.exe -m app.web --port 8765
```

浏览器打开 **http://127.0.0.1:8765/app/** —— 同一个端口、同一个源，
不用 CORS、下载直链天然可用、Cookie 同源。`dist` 不存在时后端自动跳过挂载。

> 前端用 HashRouter，客户端路由在 `#` 之后，所以不需要 history fallback。
> 服务端渲染的旧页面仍在 `/`、`/batches/{id}` 等处，可继续作为对照。

### 功能进度（M1 已交付）

| 里程碑 | 状态 |
|---|---|
| **M1 能演示** 登录 / 报告在线看 / 单篇下载 / 整批打包 / 汇总导出 / 搜索筛选排序 | ✅ |
| M2 能回答"为什么" trace 时间线、证据可点、可信度标识 | 待做 |
| M3 能闭环 人工改分、单篇重跑、取消批次 | 待做 |

**界面只有两页半**：新建（上传）、识别确认、看板。前两页是服务里**唯一的人工决策点**，
看板是执行结果。批次列表只是导航。

## 上传入口（两段式）
**中间必须停一次给人看**——识别可能错（低置信度、缺报告、多出来的队），
而且不确认就不占磁盘、不烧模型钱。

```
stage(批次名, zip, 名单)
   → 只读 zip 中央目录（5–6 GB 包也不解压）
   → 识别每队主报告（权重表）+ 与名单对账
   → 落盘 scan.json / identify.json，批次停在 identified
confirm(批次, 人工改选)
   → 只抽取选中的 N 份（不是全量）
   → 建 teams；名单内有、包里没有的标 missing 进人工队列
   → 批次进入 confirmed，teams 进入 gated，可交给 worker
```

| 模块 | 职责 |
|---|---|
| `app/ingest.py` | 清单化（GBK 文件名修正 / 垃圾过滤 / 无关大件跳过 / 防 zip slip）+ 选择性抽取 |
| `app/identify.py` | 在**清单**上识别（旧版是吃目录）+ 名单对账（缺失/多余） |
| `app/entry.py` | 两段式编排，落盘留档，接状态机 |

**为什么识别吃清单而不是目录**：解压 6.6 GB 要几分钟 + 双倍磁盘，
而 zip 中央目录能秒级给出全量清单。实测只抽报告时约省 82% 的解压量。

## worker 层

**2026-12-06 起主力链路换成 agent loop**（`grader/agent/`）。

```
gated ──normalize_pending（串行，只验文件可读性，不花钱）──▶ converted
                                                              │
                                worker_loop ×N（并发 20）      │
                                                              ▼
                                     pipeline.grade() → ga.run()（2–4 分钟/篇）
                                                              │
                    ┌──────────── status == ok ────────────┐│
                    ▼                                      ▼▼
        graded → normalized → verified → rendered → done   无分（invalid / failed）
```

| 模块 | 职责 |
|---|---|
| `app/pipeline.py` | **唯一与判分实现耦合的地方**：`grade`（含超预算加倍重试）/ `verify` / `render_pdf` |
| `app/worker.py` | `normalize_pending`（只验可读性）+ `worker_loop`（并发认领）+ `run_batch` |

**归一化刻意做得很轻**：不预渲染图、不抽图、不算字数——这些 agent 内部自己做，
服务侧再干一遍纯属浪费。它只负责在花钱前确认「文件找得到、格式可解析」。

### 状态映射（铁律：只有 `ok` 才显示数字）

| agent status | 服务端落库 | 界面 | 谁处理 |
|---|---|---|---|
| `ok` | done（有分） | 显示分数 | — |
| `invalid` | `invalid` | 无分 + 材料无法解析 | 参赛队补交 PDF |
| `degraded` | `failed` | 无分 + 核心工具失败 | 看 trace |
| `over_budget` | `failed` | 无分 + 超出预算 | 可加大预算重跑 |
| `failed_verify` | `failed` | 无分 + 校验报错 | 看 trace |

**不用 0 分或估算分填充**——这是刻意设计，`pipeline.has_score()` 是唯一判定入口。

### 产物位置

agent 自己归档到 `data/products/grader-out/agent/runs/<队号>/<run_id>/`
（`report.md` / `trace.jsonl` / `images/` / `summary.json`）。
服务侧**只额外产出一份 PDF**（`service-work/<批次>/<队号>/`），不再复制图片。

显示"为什么这么判"时直接读 `trace_path` 与 `run_dir`，两者都已存进 `teams.result_json`。

> **依赖边界**：服务只依赖 `grader/` 的 `core/`（内核）+ `agent/`（主力链路）。
> `single/` 是旧链路，保留作对照，服务不引用。若要回退或再换链路，只改 `app/pipeline.py`。

**三条纪律**

1. **每个 worker 独立数据库连接** —— `sqlite3` 连接不能跨线程共享。
2. **失败带阶段** —— `failed_stage=normalize/agent/verify` 决定重试回到 `gated` 还是 `converted`。
3. **崩溃可恢复** —— 认领带 30 分钟租约；`reclaim_stale` 退回 `claimed_from` 后重新认领。

**路径重定位**：基线名单里存的是搬家前的绝对路径，`config/paths.py::resolve()`
在运行时按迁移映射重定位，**不改写历史名单**。

## 状态机

```
discovered ──gate──▶ gated ──归一化──▶ converted ──批改──▶ graded
                                                              │
        done ◀──rendered◀──verified◀──normalized◀────────────┘
         │         │          ▲
         │         └─edited───┘   （人工改分后必须重新校验）
         │
      异常：failed（可退回 converted 重试）／invalid／missing
```

| 状态 | 含义 |
|---|---|
| `discovered` | 识别完成，等人审确认 |
| `gated` | 人已确认，待归一化（转换/抽图/计数） |
| `converted` | 已归一化，可被 worker 认领批改 |
| `graded` | 批改完成，待标准化 |
| `normalized` | 章节标准化 + 信息头 |
| `verified` | 硬校验通过（档位/加和/总分/D1 边界） |
| `rendered` | 已出横向 PDF |
| `done` | 全部完成 |
| `edited` | 人工改分，**必须回到 verified 重新校验** |
| `failed` / `invalid` / `missing` | 异常，进人工队列 |

## 四条硬保证

1. **状态流转必须合法** —— 所有写操作过 `state.require()`，非法流转直接抛错。
2. **每次变更都留痕** —— 同时写一条 `events`（谁 / 何时 / 从什么到什么 / 为什么）。
3. **幂等** —— 重复投放同一批队伍不会重复插入；重复确认不产生流转。
4. **认领可回收** —— worker 认领带租约（默认 30 分钟），进程崩了由
   `reclaim_stale()` 按 `claimed_from` 回退，不会卡在中间状态。

## 下一步

- worker 层：把 `grader/` 的判分链路接进 `claim → mark` 的骨架
- HTTP 层：批次创建、上传、看板、报告查看
- 界面：四个页面（批次 / 队列看板 / 报告审阅 / 下载）

## 报告 PDF 丢失时怎么修

agent 归档里保存着 `report.md`，所以 **PDF 可以零成本重建**（不调模型）：

```powershell
cd .\service
F:\miniconda3\envs\dsh-agent\python.exe tools\rebuild_pdfs.py            # 全部批次
F:\miniconda3\envs\dsh-agent\python.exe tools\rebuild_pdfs.py b20261207-02  # 指定批次
```

> 提醒：测试用临时数据库时，**必须同时把 `paths.SERVICE_WORK` 指到临时目录**。
> 批次号按天自增，临时库会生成和真实库相同的 `bYYYYMMDD-NN`；若沿用全局工作区，
> 测试清理会把真实批次的报告文件一并删掉（已踩过一次，test_api / test_m1 已修）。