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

SCHEMA_VERSION = 3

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
    conn.executescript(DDL)
    cur = conn.execute("SELECT value FROM schema_meta WHERE key='version'")
    row = cur.fetchone()
    if row is None:
        conn.execute("INSERT INTO schema_meta(key, value) VALUES('version', ?)", (str(SCHEMA_VERSION),))
    elif int(row["value"]) != SCHEMA_VERSION:
        raise RuntimeError(
            f"数据库 schema 版本 {row['value']} 与代码 {SCHEMA_VERSION} 不符；"
            "需要迁移（当前只有 v1，请重建或补迁移脚本）"
        )


def reset(db_path) -> None:
    """开发用：删库重建。"""
    p = Path(db_path)
    for suffix in ("", "-wal", "-shm"):
        f = Path(str(p) + suffix)
        if f.exists():
            f.unlink()
