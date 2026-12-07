# 参赛技术报告自动批改系统

给「逆向工程与创新设计」类竞赛批改技术报告：**上传安装包 → 自动识别每队主报告 → 人工确认 → AI 逐篇批改 → 出可下载的评分报告**。

判分不是让模型自由发挥：**能算的都先算好**（页数、字数、字体字号、图片覆盖），模型只负责"看图说话"的部分，交卷后再用硬校验把分数与档位卡死。

---

## 它解决什么问题

人工批改 100 多份技术报告，三个痛点：

| 痛点 | 这里的做法 |
|---|---|
| 标准飘（同一份论文不同人给分差很多） | 细则写成 YAML，分数必须落在档位区间、一级=二级加和、总分≤100，**不过就重判** |
| 黑盒（说不清为什么扣分） | 每一篇留下 `trace.jsonl`：看过哪几页、哪几张图、为什么定这个档 |
| 漏队/评错对象 | 与主办方名单**逐队对账**，缺失和多余都列出来；只抽取确认过的报告 |

---

## 架构

```
上传 zip + 队号名单
      │
      ▼
┌─────────────────┐   只读 zip 中央目录，不解压
│ 导入识别         │   按文件名权重选主报告，与名单对账
└────────┬────────┘
         ▼ 人工确认（唯一的人工决策点，可逐队改选）
┌─────────────────┐   确定性抽取 + 数值计算
│ 归一化           │
└────────┬────────┘
         ▼
┌─────────────────┐   工具循环：读正文/看图/数数/查引用
│ agent 判分       │   交卷 → 硬校验 → 出 Markdown + PDF
└────────┬────────┘
         ▼
      看板 / 报告在线阅读 / 单篇下载 / 整批打包 / 汇总表导出
```

三层配置：

| 层 | 文件 | 作用 |
|---|---|---|
| 判分框架 | `grader/policies/*.yaml` | 跨赛道的评判方法论（定档顺序、封顶下限、缺证据怎么办） |
| 评分细则 | `grader/rubrics/*.yaml` | 赛事 × 届次的具体指标、满分、档位区间 |
| 运行时 | `service/app/settings.py` | 上传上限、留存策略、并发等 |

---

## 目录

```
config/paths.py      所有路径的唯一来源（数据根可用 GRADER_DATA_ROOT 覆盖）
grader/              判分内核：core / agent / single / rubrics / policies / contracts / docs
service/             服务端：FastAPI + SQLite + React 构建产物
deploy/              部署脚本、systemd、运维手册、冒烟测试
data/                私有数据（**不入库**）：inputs / products / deliveries / design / archive
```

**代码在仓库里，数据在 `data/`。** 克隆下来只有代码，跑起来才会在 `data/` 下生成数据目录。

---

## 快速开始（本地）

```bash
# 1. 依赖
cd service
pip install -r requirements.txt

# 2. 状态机自检（不联网、不花钱）
python -m app.cli demo

# 3. 测试（不调模型）
python tests/test_storage.py
python tests/test_reports.py
python tests/test_pipeline.py

# 4. 起服务
python -m app.web --port 8765
# 浏览器打开 http://127.0.0.1:8765/app/ ，口令 demo2026
```

> 需要真实论文才能跑的测试（`test_ingest` / `test_entry` / `test_web` / `test_api`）
> 会**自动跳过**并说明原因——公开仓库不含任何真实参赛队信息。

模型调用要配置 `grader/.env`（**本仓库不含**）：

```
DEEPSEEK_API_KEY=sk-...
DEEPSEEK_BASE_URL=https://api.deepseek.com
DEEPSEEK_MODEL=deepseek-flash
```

---

## 部署

见 [`deploy/README.md`](deploy/README.md)（Ubuntu 22.04，一条 `install.sh`）。
运维排障见 [`deploy/运维手册.md`](deploy/运维手册.md)，上线自检跑 `deploy/smoke.py`（不花钱）。

> 前端 `service/frontend/dist/` **已随仓库提交**，服务器上不需要装 node。

---

## 数据与隐私

- 本仓库**不含**任何真实参赛队、学校、成绩数据。
- 文档、测试与示例里的单位名是**脱敏占位**（`示例学校` / `示例甲大学`）。
- `.env` 与 `data/` 已列入 `.gitignore`，永不提交。

## 关于许可证

**尚未选定开源许可证**（默认保留所有权利）。若要对外复用请先确定 LICENSE。

## 一些实测数字（供参考）

| 项 | 实测 |
|---|---|
| 单篇耗时 | 46–133 秒 |
| 单篇 token | 中位 ≈ 208k |
| 单篇费用 | ≈ $0.02 |
| 113 篇全量 | 约 25–40 分钟 / ≈ $12（20 并发） |
| 5.4 GB 包导入 | 185 秒，服务端内存峰值 67 MB（流式，不整包进内存） |
