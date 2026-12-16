# -*- coding: utf-8 -*-
"""SQLite 数据层：建库、连接、迁移。

为什么用 SQLite：单机单实例、无外部依赖、可直接拷走备份。
后端的并发瓶颈在模型 API（20–30 并发），不在数据库，SQLite 完全够。

三张表：
  batches  一个批次 = 一个赛事的一个赛道 + 一套细则 + 一次上传
  teams    每队一行，带状态机、产物路径、分数、校验结论
  events   审计流水，任何状态变化都留一条（谁、何时、从什么到什么、为什么）
"""

import sqlite3
from pathlib import Path

SCHEMA_VERSION = 5

DDL = """
CREATE TABLE IF NOT EXISTS schema_meta (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS batches (
    id            TEXT PRIMARY KEY,           -- b20261126-01
    name          TEXT NOT NULL,
    event         TEXT,
    track         TEXT,
    rubric_id     TEXT NOT NULL,
    policy_id     TEXT NOT NULL,
    fact_version  TEXT NOT NULL,
    image_budget  INTEGER,                    -- NULL = 按上下文动态预算
    status        TEXT NOT NULL DEFAULT 'created',
    notes         TEXT,
    created_at    TEXT NOT NULL,
    updated_at    TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS teams (
    batch_id      TEXT NOT NULL REFERENCES batches(id) ON DELETE CASCADE,
    code          TEXT NOT NULL,
    school        TEXT,
    source_path   TEXT,
    source_type   TEXT,                       -- pdf | docx | doc
    selected_file TEXT,                       -- 识别阶段选定的主报告文件名

    status        TEXT NOT NULL DEFAULT 'discovered',
    attempts      INTEGER NOT NULL DEFAULT 0,
    worker_id     TEXT,
    claimed_at    TEXT,
    claimed_from  TEXT,                       -- 认领前的状态，进程崩溃时据此回滚
    error         TEXT,
    failed_stage  TEXT,                       -- normalize | grade，决定重试回到哪一步

    n_pages       INTEGER,
    image_need    INTEGER,
    image_sent    INTEGER,
    words         INTEGER,
    font_status   TEXT,                       -- pass | fail | unknown
    total         REAL,
    band          TEXT,
    verify        TEXT,                       -- pass | fail
    tokens        INTEGER,
    secs          REAL,
    steps         INTEGER,                    -- agent 步数（中位 34，范围 14–66）
    usd           REAL,                       -- 本篇费用（美元）
    result_json   TEXT,                       -- agent 原始结果：run_dir/trace_path/report_path/billing/...

    -- 人工复核（v5 新增）：AI 原报告 report.md 永不覆盖，这里存人工覆盖
    manual_json   TEXT,                       -- JSON：{reviewer,note,at,items,sections}
    manual_by     TEXT,                       -- 复核人（可空）
    manual_at     TEXT,                       -- 复核时间（ISO UTC）

    created_at    TEXT NOT NULL,
    updated_at    TEXT NOT NULL,
    PRIMARY KEY (batch_id, code)
);

CREATE TABLE IF NOT EXISTS events (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    batch_id    TEXT NOT NULL,
    code        TEXT,                         -- NULL 表示批次级事件
    action      TEXT NOT NULL,
    from_status TEXT,
    to_status   TEXT,
    actor       TEXT,
    payload     TEXT,                         -- JSON 字符串
    created_at  TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_teams_status ON teams(batch_id, status);
CREATE INDEX IF NOT EXISTS idx_events_batch ON events(batch_id, created_at);

-- 评分细则登记表（v4 新增）。
-- 细则正文在 YAML 文件里（内置 grader/rubrics/<id>.yaml；导入 data/products/rubrics/<id>/rubric.yaml），
-- 本表只存元信息、状态与校验结论，供列表/下拉/引用保护查询。
CREATE TABLE IF NOT EXISTS rubrics (
    id             TEXT PRIMARY KEY,                  -- rYYYYMMDD-NN | 内置 intl-2026-r1
    name           TEXT NOT NULL,                     -- 给老师看的中文名
    event          TEXT,
    track          TEXT,
    edition        TEXT,
    total          INTEGER,
    policy_id      TEXT,
    source         TEXT NOT NULL DEFAULT 'imported',  -- builtin | imported
    status         TEXT NOT NULL DEFAULT 'draft',     -- draft | active | archived
    source_file    TEXT,
    valid          INTEGER NOT NULL DEFAULT 0,
    checks_summary TEXT NOT NULL DEFAULT '[]',        -- JSON 字符串数组（仅启用中的检查项）
    created_at     TEXT NOT NULL,
    updated_at     TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_rubrics_status ON rubrics(status);
"""


def connect(db_path) -> sqlite3.Connection:
    """打开（并按需初始化）数据库。"""
    p = Path(db_path)
    p.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(p), timeout=30, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA busy_timeout=30000")
    init_schema(conn)
    return conn


def init_schema(conn: sqlite3.Connection) -> None:
    """建表并（在不高于代码版本时）原地升级。"""
    conn.executescript(DDL)
    row = conn.execute("SELECT value FROM schema_meta WHERE key='version'").fetchone()
    if row is None:
        conn.execute("INSERT INTO schema_meta(key, value) VALUES('version', ?)",
                     (str(SCHEMA_VERSION),))
        return
    v = int(row["value"])
    if v == SCHEMA_VERSION:
        return
    if v > SCHEMA_VERSION:
        raise RuntimeError(
            f"数据库 schema 版本 {v} 高于代码的 {SCHEMA_VERSION}；"
            "请升级代码，不要用旧代码打开新库")
    migrate(conn, v)


def migrate(conn: sqlite3.Connection, from_version: int) -> None:
    """把旧库原地升到 SCHEMA_VERSION。

    事务内完成；DDL 用的都是 IF NOT EXISTS，重复执行安全。
    v3 → v4：新增 rubrics 表；历史批次/队伍/事件一行都不动。
    v4 → v5：teams 加人工复核三列（manual_json / manual_by / manual_at）。
    """
    conn.execute("BEGIN IMMEDIATE")
    try:
        if from_version < 4:
            # rubrics 表已由上面的 DDL 幂等建好，这里只抬版本号。
            pass
        if from_version < 5:
            cols = {r[1] for r in conn.execute("PRAGMA table_info(teams)")}
            for col in ("manual_json", "manual_by", "manual_at"):
                if col not in cols:
                    conn.execute(f"ALTER TABLE teams ADD COLUMN {col} TEXT")
        conn.execute("UPDATE schema_meta SET value=? WHERE key='version'",
                     (str(SCHEMA_VERSION),))
        conn.execute("COMMIT")
    except Exception:
        conn.execute("ROLLBACK")
        raise


def reset(db_path) -> None:
    """开发用：删库重建。"""
    p = Path(db_path)
    for suffix in ("", "-wal", "-shm"):
        f = Path(str(p) + suffix)
        if f.exists():
            f.unlink()
