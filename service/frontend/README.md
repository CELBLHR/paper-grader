# 评阅台 · 前端原型

参赛技术报告批改系统的**新前端方案与可交互原型**，对应
`../前端对接_API与功能要求.md`。

- 技术栈：React 18 + Vite + TypeScript + Ant Design 5 + TanStack Query
- 默认跑在**内置演示数据**上，不需要后端，也能完整走一遍
  「上传 → 识别确认 → 开始批改 → 出分 → 看报告」
- 左下角可切换「真实后端（127.0.0.1:8765）」，接口按文档契约实现
- 设计说明见 [`设计方案.md`](./设计方案.md)，效果图见 [`preview/`](./preview)

## 跑起来

```powershell
cd F:\2026_08_10\paper_grading\.\service\frontend
npm install
npm run dev
```

打开 http://127.0.0.1:5173 ，演示口令 **`demo2026`**。

> 本机 npm 已配 `registry.npmmirror.com`。构建时 esbuild 需要子进程和临时目录，
> 若在受限沙箱里跑，把 `TEMP` 指到工作区内（见 `build` 记录）。

生产构建 / 预览：

```powershell
npm run build      # tsc --noEmit + vite build，产物在 dist/
npm run preview    # http://127.0.0.1:4173 ，同样带 /api 代理
```

## 接真实后端

后端照旧：

```powershell
cd F:\2026_08_10\paper_grading\.\service
F:\miniconda3\envs\dsh-agent\python.exe -m app.web --port 8765
```

前端 `npm run dev` 已把 `/api` 代理到 8765（`vite.config.ts`），
在页面左下角把数据源切成「真实后端」即可；Cookie 会话同源，不需要改 CORS。

如果要**同域部署**，把 `dist/` 交给 FastAPI 或 nginx 托管即可。FastAPI 一种接法：

```python
from fastapi.staticfiles import StaticFiles

_DIST = Path(__file__).resolve().parent.parent / "frontend" / "dist"
if _DIST.exists():
    app.mount("/app", StaticFiles(directory=_DIST, html=True), name="console")
```

访问 `http://127.0.0.1:8765/app/`。因为用的是 HashRouter，不需要 history fallback。

> 上面只是接入说明，本次没有改 `app/web.py`。

## 目录

```
frontend/
├─ src/
│  ├─ api/index.ts        接口门面：mock / real 同一签名
│  ├─ mock/               演示数据与可推进的内存状态（确认、批改进度）
│  ├─ pages/              Login / BatchList / NewBatch / Identify / Board / Report
│  ├─ components/         AppShell、PageHeader、Pill、ScoreCell、MarkdownDoc…
│  ├─ lib/                状态中文映射、格式化、TOC
│  ├─ theme.ts            AntD 主题 token
│  ├─ styles.css          设计与布局
│  ├─ App.tsx             路由与登录守卫
│  └─ main.tsx
├─ preview/               评审用效果图（1440 桌面 + 390 移动端）
└─ dist/                  构建产物（gitignore）
```

## 演示数据里刻意放了什么

| 场景 | 在哪看 |
|---|---|
| 对账不一致（名单缺 C099、包内多 E004） | 第四批 → 识别确认 |
| 低置信 + 双份同题（扫描版/电子版） | C004 示例学校 |
| 一个明显选错的候选（仿真报告） | C003 大连交通大学，展开可改选 |
| 无候选队伍 | C006 |
| 失败 / 无效 / 缺报告 | 第三批看板 C006 / C013 / C021 |
| 人工改分 | C009 |
| 批改中（可点开始后观察） | 第二批，或确认第四批后手动开始 |
| 无分不显示 0 | 所有异常行 |
| 报告 Markdown 表格 | 第三批 C001 报告页 |

## 已验证

- `npm run build`：`tsc --noEmit` + Vite 均通过，3351 modules，JS 1.25 MB（gzip 399 KB）
- 用真实 Chrome 走通：识别确认 → 对账风险弹窗 → 确认 → 看板 → 开始批改 → 跑完出分，
  控制台 **0 error**（CDP 脚本测试）
- 1440×1000 / 1440×1200 / 1440×2000 与 390×844 截图；390 宽度下 `scrollWidth = 390`，
  没有横向溢出（表格本身在卡片内横向滚动，符合接口文档要求）

## 未验证

- 没有启动 8765 真实后端做端到端联调（本机当前没有库/数据），真实模式的接口按契约实现，
  但没有真跑过；接上后建议先验登录 401、空批次、上传进度、确认落盘。
- 没有测真实 6 GB 上传与真实 PDF 预览（演示模式只模拟进度和 PDF 链接）。
- 只测了 Chrome；Safari / Firefox 未测。
