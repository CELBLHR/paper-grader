#!/usr/bin/env bash
# 一键安装：系统依赖 + Python 虚拟环境 + 应用依赖
# 用法：sudo bash deploy/install.sh [/opt/paper_grading]
set -euo pipefail

APP_DIR="${1:-/opt/paper_grading}"
# 目录名含中文，必须保证 UTF-8 语言环境，否则 python/bash 处理路径会出错
export LANG=C.UTF-8
export LC_ALL=C.UTF-8
export PYTHONIOENCODING=utf-8

cd "$APP_DIR"

echo "==> [1/5] 安装系统依赖"
apt-get update -y
apt-get install -y python3-venv python3-pip unzip curl ca-certificates

echo "==> [2/5] 创建虚拟环境"
if [ ! -d .venv ]; then
  python3 -m venv .venv
fi
# shellcheck disable=SC1091
. .venv/bin/activate
pip install --upgrade pip -q -i https://mirrors.ustc.edu.cn/pypi/simple

echo "==> [3/5] 安装 Python 依赖"
pip install -q -r "service/requirements.txt" -i https://mirrors.ustc.edu.cn/pypi/simple

echo "==> [4/5] 建运行目录"
mkdir -p data/products/service-data data/products/service-work data/products/grader-out

echo "==> [5/5] 自检"
python - <<'PY'
import os, shutil, sys
from pathlib import Path
sys.path.insert(0, "service")
import paths
print(f"  项目根      : {paths.PROJECT_ROOT}")
print(f"  配置文件    : {paths.GRADER / '.env'} 存在={ (paths.GRADER / '.env').exists() }")
print(f"  前端产物    : {paths.SERVICE / 'frontend' / 'dist'} 存在={ (paths.SERVICE / 'frontend' / 'dist').exists() }")
u = shutil.disk_usage(paths.PROJECT_ROOT)
print(f"  磁盘        : 总 {u.total/2**30:.0f} GB, 可用 {u.free/2**30:.1f} GB")
try:
    import fastapi, uvicorn, fitz, reportlab, docx, yaml, openpyxl, markdown
    print("  依赖        : 全部就绪")
except Exception as e:
    print(f"  依赖        : 缺失 {e}")
print(f"  内存        : {os.sysconf('SC_PAGE_SIZE') * os.sysconf('SC_PHYS_PAGES') / 2**30:.1f} GB")
PY

echo
echo "安装完成。下一步："
echo "  1) 写入 API Key：  nano $APP_DIR/grader/.env"
echo "  2) 设置访问口令：  编辑 deploy/grader.service 里的 GRADER_WEB_PASSWORD"
echo "  3) 启动服务：      systemctl daemon-reload && systemctl enable --now grader"
