# -*- coding: utf-8 -*-
"""运行参数集中一处：全部可用环境变量覆盖，默认值按「2C4G / 40GB 演示机」调好。

为什么集中：之前阈值散落在代码里，改一个要翻好几个文件；部署时也说不清"到底限多少"。
"""

import os


def _f(name: str, default: float) -> float:
    raw = os.environ.get(name)
    if raw is None or str(raw).strip() == "":
        return default
    try:
        return float(raw)
    except ValueError:
        return default


def _i(name: str, default: int) -> int:
    return int(_f(name, float(default)))


# ── 上传准入 ────────────────────────────────────────────────────────────
# 单次上传上限。演示机带宽 3–5 Mbps，1.5 GB 已经要传 40 分钟以上，
# 再大就该分组传。真实全量包 5.39 GB 需要把这个值调高。
MAX_UPLOAD_GB = _f("GRADER_MAX_UPLOAD_GB", 1.5)
# 剩余空间低于此值就拒绝上传（40 GB 系统盘，每批留存约 2 GB）
MIN_FREE_GB = _f("GRADER_MIN_FREE_GB", 5.0)

# ── 留存策略（按可重建性分档）───────────────────────────────────────────
# 原始包：确认后基本用不上，占空间最大
KEEP_ZIP_HOURS = _i("GRADER_KEEP_ZIP_HOURS", 24)
# 抽取的报告：重跑的输入，只保留最近 N 个批次
KEEP_PAPERS_BATCHES = _i("GRADER_KEEP_PAPERS_BATCHES", 3)
# agent 归档里的图片：占归档体积 97%，删了最省
KEEP_IMAGES_DAYS = _i("GRADER_KEEP_IMAGES_DAYS", 7)
# trace：可回放的证据，很小，长期保留
KEEP_TRACE_DAYS = _i("GRADER_KEEP_TRACE_DAYS", 90)
# 报告 PDF：交付物，很小，永久保留（设为 0 表示永久）
KEEP_PDF_DAYS = _i("GRADER_KEEP_PDF_DAYS", 0)

# ── 运行其它 ────────────────────────────────────────────────────────────
# 清理检查的节流间隔（秒）：每次上传前最多这么频繁地扫一次盘
CLEAN_INTERVAL_S = _i("GRADER_CLEAN_INTERVAL_S", 300)
# 默认并发（2 核机器，别开大）
DEFAULT_CONCURRENCY = _i("GRADER_CONCURRENCY", 4)

MAX_UPLOAD_BYTES = int(MAX_UPLOAD_GB * 1024 ** 3)
MIN_FREE_BYTES = int(MIN_FREE_GB * 1024 ** 3)


def summary() -> dict:
    """启动自检用：把当前生效的阈值打出来。"""
    return {
        "单次上传上限": f"{MAX_UPLOAD_GB:g} GB",
        "磁盘保护阈值": f"剩余低于 {MIN_FREE_GB:g} GB 拒绝上传",
        "原始包留存": f"{KEEP_ZIP_HOURS} 小时",
        "抽取报告留存": f"最近 {KEEP_PAPERS_BATCHES} 批",
        "agent 图片留存": f"{KEEP_IMAGES_DAYS} 天",
        "agent trace 留存": f"{KEEP_TRACE_DAYS} 天",
        "默认并发": DEFAULT_CONCURRENCY,
    }
