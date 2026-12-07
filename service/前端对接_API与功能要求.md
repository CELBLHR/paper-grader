# 前端对接：接口文档与功能要求

> 给写前端的那条对话。**后端已经在跑，全流程可通**，这份文档定义你怎么调、要做什么。
>
> 标记约定：
> - **✅ 已实现** —— 现在就能调，已验证
> - **✅ 已实现** —— 全部接口均已可用
> - **🖥 服务端渲染页** —— 现有 HTML 页面，用来看交互参考，不要直接复用

---

## 1. 系统是什么

参赛技术报告的**自动批改 + 复核**系统。

```
上传 zip + 队号名单
  → 识别每队的主报告（只读 zip 目录，不解压）
  → 人工确认（这是唯一的人工决策点）
  → agent 逐篇批改（2–4 分钟/篇，后台跑）
  → 出评分报告 + 硬校验
  → 老师看报告 / 下载 / 导出
```

**关键事实（前端必须知道）**

| 事实 | 含义 |
|---|---|
| 批改是**后台长任务** | 点"开始批改"立即返回，之后靠轮询进度 |
| **只有 `status == ok` 才有分数** | 其余一律显示"无分 + 原因"，**绝不能用 0 分填充** |
| 报告是 **Markdown** | 前端自己渲染，或直接链到 PDF |
| 判定过程可回放（trace） | 本迭代**不做**（M2），但数据结构已预留 |

---

## 2. 联调环境

```powershell
# 启动后端（另开窗口，不要关）
cd F:\2026_08_10\paper_grading\.\service
F:\miniconda3\envs\dsh-agent\python.exe -m app.web --port 8765
```

- Base URL：`http://127.0.0.1:8765`
- 登录口令（演示）：`demo2026`

**两种连法（已打通，都验证过）**

| 方式 | 怎么跑 | 说明 |
|---|---|---|
| **A. 前端 dev server** | `cd frontend; npm run dev` → http://127.0.0.1:5173 | `vite.config.ts` 已代理 `/api`、`/batches`、`/teams` 到 8765。页面左下角切「真实后端」 |
| **B. 同域一体** | `npm run build` 后访问 http://127.0.0.1:8765/app/ | 后端自动托管 `frontend/dist`；同源，无需 CORS，下载直链天然可用 |

> **代理注意**：`/api/*` 是接口，`/teams/.../report.pdf`、`/batches/.../export.zip|xlsx`
> 是**下载直链**（不带 `/api` 前缀）。只代理 `/api` 会导致下载返回 index.html。
> 已在 `vite.config.ts` 里补上 `/batches`、`/teams`。

> **轮询注意**：后端 `python -m app.web` 已把 uvicorn `timeout_keep_alive` 放宽到 75 秒
> （默认 5 秒，和 3–5 秒的轮询间隔正好撞上，会偶发 `RemoteDisconnected`）。
> 自己手写 uvicorn 命令时记得加 `--timeout-keep-alive 75`。

**现有 HTML 页面（交互参考）**：`/` 批次列表、`/batches/new` 新建、
`/batches/{batch_id}/identify` 识别确认、`/batches/{batch_id}` 看板、
`/teams/{batch_id}/{code}` 报告详情。

**造测试数据**（含真实论文与故意掺的脏东西）：

```powershell
cd F:\2026_08_10\paper_grading\.\service
F:\miniconda3\envs\dsh-agent\python.exe tools\make_demo_zip.py
# 产出 build\demo\演示安装包.zip 与 演示名单.csv
```

---

## 3. 通用约定

### 3.1 鉴权

- 机制：**签名 Cookie 会话**（`grader_session`），有效期 7 天
- 前端要求：所有请求带 `credentials: 'include'`（fetch）或 `withCredentials = true`（axios）
- 未登录时：
  - 页面接口 → `303` 跳 `/login`
  - `/api/*` → **`401`**，body `{"error": "未登录"}`
- 登录成功后后端下发 Cookie，前端不需要处理 token

**同域部署（推荐）**：前端产物由后端或 nginx 在同一域名下提供，可完全避开 CORS。
若前端单独起 dev server，**不用等我改代码**，启动后端时加一个环境变量即可：

```powershell
$env:GRADER_CORS_ORIGINS = "http://localhost:5173"   # 你的 dev server 地址，多个用逗号分隔
F:\miniconda3\envs\dsh-agent\python.exe -m app.web --port 8765
```

跨域时必须带 Cookie（`credentials: 'include'`），后端已设 `allow_credentials=True`。

### 3.2 数据格式

- 请求/响应：`application/json; charset=utf-8`
- 文件上传例外：`multipart/form-data`
- 时间：ISO 8601 UTC 字符串，如 `2026-12-07T10:44:43+00:00`
- 中文：直接明文，不要转义

### 3.3 错误格式

```json
{ "error": "人能看懂的一句话", "detail": "可选的细节" }
```

| 状态码 | 含义 |
|---|---|
| 400 | 请求有问题（参数错、文件格式不支持） |
| 401 | 未登录 |
| 404 | 批次/队伍/报告不存在 |
| 500 | 后端异常（需要看日志） |

### 3.4 状态枚举（**前端要显示中文，请直接用这张表**）

**批次状态** `batch.status`

| 值 | 中文 | 含义 |
|---|---|---|
| `created` | 已创建 | 刚建 |
| `uploaded` / `identified` | 已识别 | 识别完成，等人确认 |
| `confirmed` | 已确认 | 可开始批改 |
| `running` | 批改中 | 后台在跑 |
| `finished` | 已完成 | 本批跑完 |

**队伍状态** `team.status`（12 个）

| 值 | 中文 | 有无分数 | 谁处理 |
|---|---|---|---|
| `discovered` | 已识别 | 无 | 待确认 |
| `gated` | 待批改 | 无 | 待批改 |
| `converted` | 已归一化 | 无 | 待批改 |
| `graded` | 已批改 | 无 | 流程中 |
| `normalized` | 已标准化 | 无 | 流程中 |
| `verified` | 已校验 | **有** | — |
| `rendered` | 已出 PDF | **有** | — |
| `done` | 完成 | **有** | — |
| `edited` | 人工改分 | **有** | — |
| `failed` | 失败 | 无 | 看 `error` |
| `invalid` | 无效 | 无 | 参赛队补交材料 |
| `missing` | 缺报告 | 无 | 参赛队补交材料 |

> **有分数的判定**：`status ∈ {verified, rendered, done, edited}` 且 `total != null`。
> 不要只看 `total`，因为 `failed` 的队伍可能保留上一次的旧分数。

**字体核验** `font_status`：`pass` / `fail` / `unknown`（`unknown` 不扣分，前端不要显示成"不合格"）

**校验** `verify`：`pass` / `fail` / `null`

### 3.5 分页与排序

当前批次与队伍量级是**几百条以内**，接口一次性返回全量，前端本地筛选即可。
超过 500 条再谈分页（接口预留 `limit`/`offset`）。

---

## 4. 数据模型

### 4.1 Batch（批次）

```json
{
  "id": "b20261207-03",
  "name": "第三批 · 线上答辩3组",
  "event": "逆向工程与创新设计",
  "track": "国际赛道",
  "rubric_id": "intl-2026-r1",
  "policy_id": "default-v2",
  "fact_version": "facts-v4",
  "status": "finished",
  "notes": "来自 演示安装包.zip",
  "created_at": "2026-12-07T02:20:11+00:00",
  "updated_at": "2026-12-07T02:44:43+00:00"
}
```

### 4.2 Team（队伍）

```json
{
  "code": "C001",
  "school": "示例学校",
  "status": "done",
  "total": 60,
  "verify": "pass",
  "font_status": "pass",
  "tokens": 84075,
  "steps": 20,
  "usd": 0.0171,
  "secs": 45.8,
  "error": null
}
```

| 字段 | 类型 | 说明 |
|---|---|---|
| `code` | string | 队号，唯一，如 `C001` |
| `school` | string | 学校（已去掉队号前缀） |
| `status` | enum | 见 3.4 |
| `total` | number \| null | 总分。**只有 `ok` 才有值** |
| `verify` | `"pass"`\|`"fail"`\|null | 硬校验结论 |
| `font_status` | `"pass"`\|`"fail"`\|`"unknown"`\|null | 字体字号核验 |
| `tokens` | number | 本篇消耗 token |
| `steps` | number \| null | agent 步数（中位 34，范围 14–66） |
| `usd` | number \| null | 本篇费用（美元） |
| `secs` | number \| null | 耗时（秒） |
| `error` | string \| null | 失败原因（人话） |

### 4.3 统计 `stats`

```json
{
  "total": 5,
  "by_status": {"done": 4, "missing": 1},
  "done": 4,
  "needs_human": 1,
  "pending": 0
}
```

| 字段 | 含义 |
|---|---|
| `total` | 队伍总数 |
| `by_status` | 各状态计数 |
| `done` | 已出结果（done + edited） |
| `needs_human` | 需人工（failed + invalid + missing） |
| `pending` | 其余（待处理） |

---

## 5. 接口清单

### 5.1 认证

#### POST `/api/login` ✅
> SPA 专用。另有服务端渲染版 `POST /login`（表单 + 303 跳转），前端用不到。

请求 `application/json`
```json
{ "password": "demo2026" }
```

响应 `200`
```json
{ "ok": true }
```
同时 `Set-Cookie: grader_session=...; HttpOnly; SameSite=Lax; Path=/`

口令错误 → `401` `{"error": "口令不正确"}`

#### POST `/api/logout` ✅

响应 `200` `{"ok": true}`，并清除 Cookie。

#### GET `/api/me` ✅

响应 `200`
```json
{ "authenticated": true }
```
未登录 → `401`（前端可据此决定是否跳登录页）

---

### 5.2 批次

#### GET `/api/batches` ✅

响应 `200`：批次数组，**每项已带 `stats`**
```json
[
  {
    "id": "b20261207-03",
    "name": "worker 验证批（1 队）",
    "status": "finished",
    "rubric": "intl-2026-r1",
    "fact_version": "facts-v4",
    "stats": {
      "total": 1, "by_status": {"done": 1},
      "done": 1, "needs_human": 0, "pending": 0
    }
  }
]
```
> 列表页直接用它，不需要为每个批次再发一次请求。

#### POST `/api/batches` ✅　（上传 + 识别，一步完成）
> SPA 专用（返回 JSON）。另有服务端渲染版 `POST /batches` 返回 303 跳转。

请求 `multipart/form-data`

| 字段 | 必填 | 说明 |
|---|---|---|
| `zip_file` | ✅ | 安装包 `.zip` |
| `roster_file` | ✅ | 队号名单 `.csv` / `.xlsx` |
| `name` | | 批次名，空则用文件名 |
| `event` | | 赛事名 |
| `track` | | 赛道名 |

响应 `200`
```json
{
  "batch_id": "b20261208-01",
  "triage": "5 个文件 / 21.8 MB；解压后约 28.5 MB；其中可批改报告 5 份（23.5 MB，节省 18%）；已过滤垃圾 2；已跳过无关大件 1",
  "summary": "包：演示安装包.zip（21.8 MB，5 个文件）\n识别：4 队｜高置信 4｜中 0｜低 0｜需转换 2\n对账：...",
  "identify": { "...见 5.3..." }
}
```

**注意**：识别阶段**不落盘、不建队、不花钱**。前端拿到响应后应跳转到"识别确认"页。

#### GET `/api/batches/{batch_id}` ✅

响应 `200`：Batch 对象 + `stats`
```json
{ "id": "b20261207-03", "name": "...", "status": "finished",
  "rubric_id": "intl-2026-r1", "fact_version": "facts-v4",
  "stats": { "total": 1, "done": 1, "needs_human": 0, "pending": 0, "by_status": {"done": 1} } }
```

#### GET `/api/batches/{batch_id}/teams` ✅

响应 `200`：Team 数组（字段见 4.2）。**看板与报告页都用它。**

查询参数（可选，后端做也行，前端本地筛也行）：`q`、`status`、`sort=code|score_desc|score_asc|status`

#### GET `/api/batches/{batch_id}/identify` ✅

响应 `200`
```json
{
  "triage": "…一句话体检…",
  "scan": {
    "zip": "演示安装包.zip",
    "size_mb": 21.8,
    "total_uncompressed_mb": 28.5,
    "total_entries": 5,
    "report_entries": 5,
    "extras": {"junk": 2, "unsupported": 1}
  },
  "identify": {
    "teams": [
      {
        "code": "C001",
        "dir": "C001示例学校",
        "chosen": "线上答辩3组/C001示例学校/技术报告.pdf",
        "chosen_name": "技术报告.pdf",
        "ext": ".pdf",
        "size": 8650752,
        "score": 70,
        "confidence": "high",
        "reason": "文件名含「技术报告」+50；类型 .pdf +20",
        "n_candidates": 2,
        "candidates": [
          {"path": "线上答辩3组/C001示例学校/技术报告.pdf", "name": "技术报告.pdf", "score": 70},
          {"path": "线上答辩3组/C001示例学校/附件3 仿真分析报告.pdf", "name": "附件3 仿真分析报告.pdf", "score": 20}
        ]
      }
    ],
    "low_confidence": [],
    "no_candidate": [],
    "reconcile": {
      "provided": true,
      "roster_count": 4,
      "identified_count": 4,
      "missing": ["C099"],
      "extra": ["E004"],
      "ok": false
    },
    "stats": {"teams_identified": 4, "high": 4, "medium": 0, "low": 0, "need_convert": 2}
  }
}
```

**`reconcile` 是最重要的字段**：
- `missing`：名单里有、包里没找到 → 会后端标 `missing` 进人工队列
- `extra`：包里有、名单里没有 → **要人确认是不是误收**
- `ok: false` 时前端必须**醒目提示**，不要让人直接点确认

#### POST `/api/batches/{batch_id}/confirm` ✅

请求
```json
{ "overrides": { "C001": "线上答辩3组/C001示例学校/附件3 仿真分析报告.pdf" } }
```
`overrides` 可省略（表示全部按识别结果）。

响应 `200`
```json
{
  "extracted": 4,
  "failed": 0,
  "missing": ["C099"],
  "gated": 4,
  "papers_dir": "…",
  "bytes": 24641536
}
```

**这一刻才真正抽文件**（只抽选中的那几份），之后队伍进入 `gated`，可以开始批改。

#### POST `/api/batches/{batch_id}/run` ✅　（启动后台批改）

请求
```json
{ "concurrency": 10 }
```
`concurrency` 建议 5–20（受本机 socket 限制，实测 20 稳定）。允许 1–30。

响应 `200`
```json
{ "started": true, "reason": "" }
```
已在跑 → `{ "started": false, "reason": "该批次已在批改中" }`（**不是错误**，200）

> **这是异步的**：请求立即返回，之后靠 `progress` 轮询。

#### GET `/api/batches/{batch_id}/progress` ✅　（轮询）

响应 `200`
```json
{
  "batch": "b20261207-03",
  "status": "running",
  "running": true,
  "elapsed_s": 128,
  "error": null,
  "scored": 3,
  "stats": { "total": 4, "by_status": {...}, "done": 3, "needs_human": 0, "pending": 1 }
}
```

**轮询建议**：`running == true` 时每 **3–5 秒** 一次；`false` 时**停止轮询**（不要一直打）。
`error` 非空表示上次运行异常退出，前端应提示。

---

### 5.3 报告与导出

#### GET `/api/teams/{batch_id}/{code}` ✅

响应 `200`
```json
{
  "batch_id": "b20261207-03",
  "team": { "...Team 对象..." },
  "report_markdown": "# 《技术报告》评分报告\n\n## 一、…",
  "has_pdf": true,
  "run_dir": "F:\\…\\data/products\\grader-out\\agent\\runs\\C001\\20261207-023012-ab12"
}
```

- `report_markdown` 为 **null** 表示还没有报告（未出分或文件已删），前端显示"暂无报告"
- 前端用任意 Markdown 库渲染（**必须支持表格**，报告大量用表格）
- `run_dir` 本迭代只用于显示"归档位置"，M2 的 trace 回放会用它

#### GET `/teams/{batch_id}/{code}/report.pdf` ✅

- 不带参数：`Content-Disposition: inline`（浏览器内嵌预览）
- `?dl=1`：`Content-Disposition: attachment`（下载）
- 无报告 → `404`

> 下载建议直接用 `<a href>`，不要走 fetch（省内存、支持浏览器自己的下载管理）。

#### GET `/batches/{batch_id}/export.zip` ✅

整批打包：所有 PDF + `汇总表.csv`。文件名 `<队号>_<学校>_评分报告.pdf`。
无报告 → `404`。

#### GET `/batches/{batch_id}/export.xlsx` ✅

汇总表，列固定为：

`队号 | 学校 | 状态 | 总分 | 校验 | 字体 | 步数 | token | 费用(USD) | 报告`

#### GET `/healthz` ✅

`{"ok": true, "db": true}` —— **不需要登录**，用于探活。

---

## 6. 功能要求（按页面）

> 目标：老师能自己登进来看报告、下载、导出。**不追求功能多，追求不卡壳、不误导。**

### P1 · 登录页

**必须**
- 一个口令输入框 + 进入按钮
- 口令错误时**明确提示**"口令不正确"，不要静默失败
- 回车可提交

**可选**
- 记住上次输入（不要记住口令）

**验收**：输错 → 停留并有提示；输对 → 进入批次列表。

---

### P2 · 批次列表

**数据来源**：`GET /api/batches`（已带 stats）

**每行显示**
| 列 | 内容 |
|---|---|
| 批次号 | `b20261207-03`（等宽字体） |
| 名称 | |
| 状态 | 中文（见 3.4） |
| 队伍数 | `stats.total` |
| 完成 | `stats.done` |
| 待处理 | `stats.pending` |
| 需人工 | `stats.needs_human`，**> 0 时高亮** |
| 操作 | 「查看」；状态是 `identified` 时额外显示「去确认」 |

**必须有**
- 空态：没有一个批次时，显示引导按钮"上传第一批"
- 按创建时间倒序

**验收**：10 个批次时一眼能看出哪个还需人工处理。

---

### P3 · 新建批次

**表单**
- 安装包（`.zip`，必填）
- 队号名单（`.csv`/`.xlsx`，**必填**——没有名单就无法发现漏队）
- 批次名 / 赛事 / 赛道（选填）

**交互硬要求**
1. **上传进度**：6 GB 的包上传很久，必须有百分比进度（用 `XMLHttpRequest.upload.onprogress`）
2. 上传中禁用提交按钮，防重复提交
3. 成功后跳到 P4（识别确认）并带上 `batch_id`
4. 失败（格式错、包损坏）要显示后端返回的 `error`

**验收**：传一个 21 MB 的包，进度条走完、自动跳转，全程无刷新白屏。

---

### P4 · 识别确认页 ⭐ **最重要**

这是整个系统**唯一的人工决策点**，做砸了就会评错对象。

**顶部：输入体检（一段话）**
直接显示 `triage`。

**对账横幅（决定用户是否敢点确认）**

| 情况 | 展示 | 颜色 |
|---|---|---|
| `reconcile.ok == true` | "对账通过：N 队全部对上" | 绿 |
| `missing` 非空 | "名单内有、包里没找到：C099、…"（这些会被标为缺报告） | 橙 |
| `extra` 非空 | "包里有、名单里没有：E004、…（请确认是否误收）" | 橙 |
| `provided == false` | "未提供名单，无法发现漏队" | 橙 |

**中间：识别表**

| 列 | 内容 |
|---|---|
| 队号 | `C001` |
| 队伍目录 | `C001示例学校` |
| 选定报告 | 文件名 + 大小 |
| 置信度 | `high` 绿 / `medium` 橙 / `low` 红 |
| 候选数 | 数字 |
| **依据** | `reason`（一句话，如"文件名含「技术报告」+50；类型 .pdf +20"） |
| **改选** | 候选 > 1 时必须能改（下拉或弹窗） |

**必须有**
- `confidence == low` 的行**整行高亮**
- `no_candidate` 的队伍单独列出："这 N 队没有找到可批改的报告"
- 每个多候选队伍都能改选（这是纠错的唯一手段）

**底部**
- 「确认按此批改」按钮
- 按钮旁说明："确认后只抽取选中的 N 份报告，然后进入待批改"

**验收**：拿到一个故意做错的识别结果（比如把仿真报告选成主报告），能在页面上改回来并确认成功。

---

### P5 · 队列看板

**数据来源**：`GET /api/batches/{id}/teams`

**顶部统计**：队伍 / 完成 / 待处理 / 需人工

**操作区（按状态条件显示）**
- 有 `pending > 0` 时显示「开始批改」+ 并发数输入（默认 10）
- 一直显示：「导出汇总表」「打包下载全部报告」

**批改中**
- 显示"批改进行中（已运行 X 秒）"，**每 3–5 秒轮询** `progress`
- 显示 `scored / total` 进度
- **可以离开页面**（要提示用户：后台会继续跑）

**表格列**：队号（可点进报告页）/ 学校 / 状态 / 得分 / 校验 / 字体 / 步数 / token / 费用 / 报告链接 / 说明

**必须有**
- 搜索框（队号或学校）
- 状态筛选
- 排序（队号 / 分数升降序 / 状态）
- **无分显示"无分"，不是 0**（铁律）
- `failed`/`invalid`/`missing` 行高亮
- 筛选后仍显示"共 N 队，当前显示 M 队"

**验收**：100 队时能找到某一队；有 1 队无效时一眼能看出来。

---

### P6 · 报告详情页

**数据来源**：`GET /api/teams/{bid}/{code}`

**布局**
1. 面包屑返回批次
2. 标题：`C001　示例学校`
3. **元信息条**：状态 / 总分 / 校验 / 字体 / 步数 / token / 费用
4. 操作按钮：下载 PDF、新窗口打开 PDF、导出汇总表
5. **报告正文**（Markdown 渲染）

**必须有**
- Markdown **表格**要正常渲染（报告的核心就是指标表）
- 无报告时：明确提示"暂无报告（可能尚未出分）"，不要空白页
- `error` 非空时显示原因（如"材料无法解析，需补交 PDF"）
- 总分显示规则同 3.4（只有出分状态才显示数字）

**验收**：随便打开一篇，能看到指标明细表、总分、以及为什么这么判的文字。

---

### P7 · （本迭代不做）

| 功能 | 里程碑 |
|---|---|
| trace 回放（它是怎么判的、看了哪些图） | M2 |
| 人工改分、单篇重跑、取消批次 | M3 |
| 多用户账号与权限 | 正式版 |

---

## 7. 跨页面要求

| 项 | 要求 |
|---|---|
| 空态 | 每个列表都要有"还没有内容 + 下一步做什么" |
| 加载态 | 请求中要有可见指示，超过 300ms 才显示骨架/转圈 |
| 错误态 | 后端 `error` 原样显示给用户，不要吞掉 |
| 长任务 | 批改是后台的，离开页面不中断；回来后要能恢复看到进度 |
| 无分铁律 | **任何地方都不许把"无分"显示成 0 分** |
| 单位 | token 用 `k`（如 84k）；费用用 `$0.017` |
| 移动端 | 表格可横向滚动即可，不做专门适配 |

---

## 8. 给前端的技术建议（非强制）

- **同域部署最省事**：`npm run build` 后由后端静态托管或 nginx 反代，可完全避开 CORS
- **不要用 WebSocket**：批改进度用 3–5 秒轮询足够，简单可靠
- **文件下载用 `<a href>`**，不要 fetch + blob（大文件会吃内存）
- **上传用 `XMLHttpRequest`** 而不是 fetch（fetch 没有上传进度）
- Markdown 渲染用 `marked` / `markdown-it`，记得开表格支持
- 状态中文映射直接抄 3.4 的表，不要自己意译

---

## 9. 契约变更规则

- 本文件里**所有接口都已实现并通过契约测试**，前端可以直接调
- 字段名与语义**已冻结**；新增字段允许，删除/改名不会发生；如必须变更，我会先更新这份文档并通知你
- 新增字段是允许的，删除/改名不会发生

---

## 10. 我需要你反馈的三件事

1. **前端用什么栈**（Vue / React / 其他）—— 决定我怎么接静态产物
2. **同域还是跨域**（前端自己起 dev server 的话告诉我端口，我加 CORS）
3. **P4 识别确认页的候选改选**：下拉够用，还是需要弹窗对比？—— 这页信息密度最高
