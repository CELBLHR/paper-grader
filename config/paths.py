# -*- coding: utf-8 -*-
"""项目路径的唯一事实来源。

布局（**代码在仓库里，私有数据在仓库外的 data/**）：

    <仓库根>/
    ├─ config/paths.py      本文件
    ├─ deploy/              部署脚本、systemd、运维手册
    ├─ grader/              判分内核（core / agent / single / rubrics / policies / contracts）
    ├─ service/             服务端（app / tests / tools / frontend）
    └─ data/                私有数据，**不进版本库**
        ├─ inputs/          原始材料（第三批等）
        ├─ products/        台账、报告 PDF、agent 归档
        ├─ deliveries/      对外交付物
        ├─ design/          方案、原型、宣讲
        └─ archive/         旧系统留档

数据根可用环境变量 `GRADER_DATA_ROOT` 覆盖（服务器上一般保持默认）。
"""

import os
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent

# ── 私有数据（不进 git）──────────────────────────────────────────────────
DATA_ROOT = Path(os.environ.get("GRADER_DATA_ROOT") or (PROJECT_ROOT / "data"))
INPUT = DATA_ROOT / "inputs"
PRODUCT = DATA_ROOT / "products"
DELIVERY = DATA_ROOT / "deliveries"
DESIGN = DATA_ROOT / "design"
ARCHIVE = DATA_ROOT / "archive"

# ── 代码 ────────────────────────────────────────────────────────────────
GRADER = PROJECT_ROOT / "grader"
SERVICE = PROJECT_ROOT / "service"
GRADER_CORE = GRADER / "core"
GRADER_SINGLE = GRADER / "single"
GRADER_AGENT = GRADER / "agent"
GRADER_OPS = GRADER / "ops"
GRADER_DOCS = GRADER / "docs"

# ── 运行产物 ────────────────────────────────────────────────────────────
GRADER_OUT = PRODUCT / "grader-out"
SERVICE_DATA = PRODUCT / "service-data"
SERVICE_WORK = PRODUCT / "service-work"

# 用户导入的细则（source.pdf / rubric.yaml / validation.json / import_trace.json）
# 永久保留，不进 storage 自动清理，纳入每日备份。
RUBRICS_DATA = PRODUCT / "rubrics"

# ── 历史名单 ────────────────────────────────────────────────────────────
BATCH3_INPUT = INPUT / "第三批"
BASELINE_MANIFEST = BATCH3_INPUT / "baseline" / "batch_manifest.jsonl"

# 历史名单里存的是搬家前的绝对路径。**不改写名单**（那是历史事实），
# 而是在运行时把旧路径重定位到新位置。
_MOVED = {
    "第三批": BATCH3_INPUT,
    "国赛B组": INPUT / "国赛B组",
    "福建赛区": INPUT / "福建赛区",
}


def resolve(stored: str | Path) -> Path:
    """把「名单里记的路径」解析成「现在真实存在的路径」。

    顺序：原路径存在 → 直接返回；否则按旧根 + 迁移映射重定位；再不行返回原路径
    （让调用方拿到清晰的 FileNotFoundError，而不是被悄悄改写）。
    """
    p = Path(stored)
    if p.exists():
        return p

    # 历史绝对路径可能指向改名前的目录。按段替换后再试。
    # ⚠️ 本段字面量是**历史目录名**，任何批量替换脚本都必须排除本文件，
    #    否则会把映射表改成自我指向（踩过一次，判分报告因此显示为空）。
    s = str(stored)
    legacy_pairs = (
        ("\\02_system\\", "\\"),
        ("/02_system/", "/"),
        ("03_\u4ea7\u7269", "data/products"),
        ("01_\u8f93\u5165", "data/inputs"),
        ("04_\u4ea4\u4ed8", "data/deliveries"),
        ("05_\u8bbe\u8ba1", "data/design"),
        ("99_\u5f52\u6863", "data/archive"),
    )
    for old, new in legacy_pairs:
        cand = Path(s.replace(old, new))
        if cand.exists():
            return cand

    root = str(PROJECT_ROOT)
    if not s.lower().startswith(root.lower()):
        return p
    rel = s[len(root):].lstrip("\\/")
    direct = PROJECT_ROOT / rel
    if direct.exists():
        return direct
    top, _, rest = rel.replace("\\", "/").partition("/")
    base = _MOVED.get(top)
    if base is not None and rest:
        cand = base / rest
        if cand.exists():
            return cand
    return p
