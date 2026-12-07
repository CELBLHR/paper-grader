# -*- coding: utf-8 -*-
"""打部署包：把「运行必需的东西」压成一个 tar.gz，上传到服务器解压即可。

只带运行所需的代码与前端产物：
    config/                     路径常量
    deploy/                     安装脚本、systemd、说明
    grader/              判分内核 + 单次链路 + agent 链路 + 细则/策略/契约
    service/             服务端（app + 前端 dist + 依赖清单 + 测试）

刻意不带：
    .env（API Key，服务器上自己写）、__pycache__、node_modules、
    data/inputs（5.4 GB 原始数据）、data/products（运行产物）、data/archive

用法：python deploy/pack.py
"""
import tarfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT_DIR = ROOT / "build" / "deploy"

INCLUDE = [
    "config",
    "deploy",
    "grader/core",
    "grader/single",
    "grader/agent",
    "grader/rubrics",
    "grader/policies",
    "grader/contracts",
    "service/app",
    "service/frontend/dist",
    "service/tests",
    "service/tools",
    "service/requirements.txt",
    "service/README.md",
]
EXCLUDE_DIRS = {"__pycache__", "node_modules", ".git"}
EXCLUDE_FILES = {".env"}
EXCLUDE_SUFFIX = {".pyc", ".pyo"}


def keep(p: Path) -> bool:
    if p.name in EXCLUDE_FILES:
        return False
    if p.suffix in EXCLUDE_SUFFIX:
        return False
    return not any(part in EXCLUDE_DIRS for part in p.parts)


def main():
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d")
    dest = OUT_DIR / f"paper-grader-{stamp}.tar.gz"
    n = 0
    with tarfile.open(dest, "w:gz") as tar:
        for rel in INCLUDE:
            src = ROOT / rel
            if not src.exists():
                print(f"  ! 缺少 {rel}，跳过")
                continue
            files = [src] if src.is_file() else [p for p in src.rglob("*") if p.is_file()]
            for f in files:
                if not keep(f):
                    continue
                arc = Path("paper_grading") / f.relative_to(ROOT)
                tar.add(f, arcname=arc.as_posix())
                n += 1
    size_mb = dest.stat().st_size / 2 ** 20
    print(f"  打包完成：{dest}")
    print(f"  {n} 个文件，{size_mb:.2f} MB")
    print()
    print("  上传到服务器：")
    print(f"    scp {dest} root@<服务器IP>:/root/")
    print("  解压并安装：")
    print("    mkdir -p /opt && tar -xzf /root/%s -C /opt" % dest.name)
    print("    cd /opt/paper_grading && bash deploy/install.sh")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
