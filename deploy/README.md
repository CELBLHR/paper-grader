# 部署到阿里云（杭州 · 2C4G 演示机）

目标：把系统跑在 `http://<公网IP>:8000/`，**不需要域名、不需要备案**。

> **为什么用 8000 端口**：大陆地域（杭州）用 80/443 + 域名提供服务必须 ICP 备案，
> 要域名、要审核周期。非标端口 + IP 直连不需要备案，演示最省事。

---

## 从仓库部署（推荐）

代码在 **https://github.com/CELBLHR/paper-grader**（公开仓库，服务器上不需要任何凭据）。

```bash
sudo apt-get update -y && sudo apt-get install -y git
sudo mkdir -p /opt && cd /opt
sudo git clone https://github.com/CELBLHR/paper-grader.git paper_grading
cd /opt/paper_grading
sudo bash deploy/install.sh
```

**更新版本**（不动数据）：

```bash
cd /opt/paper_grading
sudo git pull
sudo systemctl restart grader
```

> 数据在 `data/`（`git pull` 不会碰它），已被 `.gitignore` 挡住。
> 想改代码后自己推：`git push`（需要写权限）；只部署就用上面的 HTTPS 克隆。

如果服务器无法直连 GitHub（国内常见），用任一种兜底：

```bash
# ① 走 SSH（服务器上放部署密钥）
git clone ssh://git@github.com/CELBLHR/paper-grader.git
# ② 本机打包上传（deploy/pack.py 生成 tar.gz，再 scp 上去解压）
```

---

## 0. 服务器要求

| 项 | 值 |
|---|---|
| 镜像 | **Ubuntu 22.04 LTS 64 位**（自带 Python 3.10，代码需要 3.10+） |
| 规格 | 2 vCPU / 4 GB |
| 系统盘 | 40 GB 以上 |
| 地域 | 杭州（已确认） |
| 安全组 | **放行 22（SSH）与 8000（HTTP）** |

---

## 1. 上传并解压

在**你自己的电脑**上：

```powershell
# 打包（在项目根目录）
F:\miniconda3\envs\dsh-agent\python.exe deploy\pack.py

# 上传（把 <IP> 换成 <公网IP>）
scp build\deploy\paper-grader-20261207.tar.gz root@<公网IP>:/root/
```

在**服务器**上：

```bash
mkdir -p /opt
tar -xzf /root/paper-grader-20261207.tar.gz -C /opt
cd /opt/paper_grading
```

---

## 2. 一键安装

```bash
cd /opt/paper_grading
sudo bash deploy/install.sh
```

它会：装系统依赖 → 建虚拟环境 → 装 Python 依赖 → 建运行目录 → 自检并打印磁盘/内存。

---

## 3. 写 API Key（必做）

```bash
sudo nano /opt/paper_grading/grader/.env
```

内容三行（Key 用你自己的，**不要贴到任何聊天里**）：

```
DEEPSEEK_API_KEY=sk-你的key
DEEPSEEK_BASE_URL=https://api.deepseek.com
DEEPSEEK_MODEL=deepseek-flash
```

---

## 4. 改访问口令并启动

```bash
# 改口令（把 change-me-please 换掉）
sudo sed -i 's/GRADER_WEB_PASSWORD=.*/GRADER_WEB_PASSWORD=你的口令/' \
  /opt/paper_grading/deploy/grader.service

sudo cp /opt/paper_grading/deploy/grader.service /etc/systemd/system/grader.service
sudo systemctl daemon-reload
sudo systemctl enable --now grader
```

看启动日志（**自检信息会打在这里**）：

```bash
sudo journalctl -u grader -n 30 --no-pager
```

正常会看到类似：

```
[启动自检] CPU 2 核 ｜ 内存 3.8 GB ｜ 磁盘 40 GB（可用 32.1 GB）
           单次上传上限：1.5 GB
           磁盘保护阈值：剩余低于 5 GB 拒绝上传
[启动清理] 跳过（没有过期项）
```

---

## 5. 验证

1. 浏览器打开 **http://<公网IP>:8000/app/**
2. 输入口令登录
3. 应看到批次列表 + 顶部「磁盘可用 / 原始包 / 抽取报告 / agent 归档」

命令行验证：

```bash
curl -s http://127.0.0.1:8000/healthz      # {"ok":true,"db":true}
```

---

## 6. 打不开怎么查

| 现象 | 原因 | 处理 |
|---|---|---|
| 浏览器超时 | 安全组没放行 8000 | 阿里云控制台 → 安全组 → 入方向加 8000/TCP |
| 连接被拒 | 服务没起来 | `sudo systemctl status grader`、`journalctl -u grader -n 50` |
| 500 / 空页 | 依赖或路径问题 | 看 journalctl，重点看「启动自检」里的路径与依赖 |
| 能打开但登录失败 | 口令没生效 | 改完 `grader.service` 后要 `daemon-reload` + `restart` |
| 上传很久不动 | 带宽 3–5 Mbps，1 GB 要 20–40 分钟 | 正常；演示请传 2–4 支队的小包（约 2 MB） |

---

## 7. 日常运维

> 下文 `python` 指 venv 里的解释器：`/opt/paper_grading/.venv/bin/python`（systemd 不激活 venv）。

```bash
sudo systemctl restart grader        # 重启
sudo journalctl -u grader -f         # 实时日志
python -m app.cli storage            # 看占用（只体检）
python -m app.cli storage --clean    # 演算清理（不删）
python -m app.cli storage --clean --yes   # 真清理（写审计日志）
```

**清理是自动的**：服务启动时、以及每次上传前（5 分钟节流）按留存策略执行。
默认策略：原始包留 24 小时、抽取报告留最近 3 批、agent 图片留 7 天、trace 留 90 天、PDF 永久。

---

## 8. 更新版本

```powershell
# 本机重新打包并上传
F:\miniconda3\envs\dsh-agent\python.exe deploy\pack.py
scp build\deploy\paper-grader-YYYYMMDD.tar.gz root@<公网IP>:/root/
```

```bash
# 服务器上：先停、备份数据、覆盖代码、再起
sudo systemctl stop grader
sudo cp -r /opt/paper_grading/data/products /root/backup-产物-$(date +%m%d)
cd /opt && sudo tar -xzf /root/paper-grader-YYYYMMDD.tar.gz -C /opt
cd /opt/paper_grading && sudo bash deploy/install.sh
sudo systemctl start grader
```

> 更新包**不含** `data/products`（运行数据），所以覆盖不会丢库和报告。

---

## 附：如果以后要域名 + HTTPS

需要：域名 + **ICP 备案**（大陆地域必须）+ 80/443 放行。然后加一层 nginx：

```nginx
server {
    listen 80;
    server_name your.domain.com;
    client_max_body_size 2G;          # 与 GRADER_MAX_UPLOAD_GB 对齐，略高一点
    proxy_read_timeout 3600s;         # 大包上传/长批改，别用默认 60s
    proxy_send_timeout 3600s;
    location / {
        proxy_pass http://127.0.0.1:8000;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_http_version 1.1;
        proxy_set_header Connection "";
    }
}
```

同时把 `grader.service` 的 `--host 0.0.0.0` 改成 `--host 127.0.0.1`（只让 nginx 访问）。
