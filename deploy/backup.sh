#!/usr/bin/env bash
# 每日备份：台账（SQLite）+ 交付 PDF。
# SQLite 是 WAL 模式，**必须用 .backup**，直接 cp 可能拿到半个事务（手册 §5 的老规矩）。
# 用法：bash deploy/backup.sh [APP_DIR] [DEST]
#       默认 /opt/paper_grading -> /root/backups，保留最近 7 份
set -eu

APP="${1:-/opt/paper_grading}"
DEST="${2:-/root/backups}"
KEEP=7
STAMP="$(date +%Y%m%d-%H%M)"
DB="$APP/data/products/service-data/grader.db"
PY="$APP/.venv/bin/python"

mkdir -p "$DEST"

if [ ! -f "$DB" ]; then
  echo "[$(date '+%F %T')] 没有台账文件，跳过：$DB"
  exit 0
fi

# 1. 台账（在线热备，不锁库）
"$PY" - "$DB" "$DEST/grader-$STAMP.db" <<'PY'
import sqlite3
import sys

src, dst = sys.argv[1], sys.argv[2]
s = sqlite3.connect(src)
d = sqlite3.connect(dst)
s.backup(d)
d.close()
s.close()
print("台账已备份 ->", dst)
PY

# 2. 交付 PDF（很小，压一下）
if [ -d "$APP/data/products/service-work" ]; then
  tar -czf "$DEST/service-work-$STAMP.tar.gz" -C "$APP/data/products" service-work 2>/dev/null || true
fi

# 3. 只留最近 $KEEP 份
ls -1t "$DEST"/grader-*.db 2>/dev/null | tail -n +$((KEEP + 1)) | xargs -r rm -f
ls -1t "$DEST"/service-work-*.tar.gz 2>/dev/null | tail -n +$((KEEP + 1)) | xargs -r rm -f

echo "[$(date '+%F %T')] 备份完成，当前占用：$(du -sh "$DEST" | cut -f1)"
ls -1t "$DEST" | head -3
