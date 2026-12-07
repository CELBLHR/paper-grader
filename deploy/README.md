# 部署到阿里云（杭州 · 2C4G 演示机）

目标：把系统跑在 `http://<公网IP>:8000/`，**不需要域名、不需要备案**。

> **为什么用 8000 端口**：大陆地域（杭州）用 80/443 + 域名提供服务必须 ICP 备案，
> 要域名、要审核周期。非标端口 + IP 直连不需要备案，演示最省事。

---

## 当前线上环境（2026-12-07 实际部署，以此为准）

| 项 | 实测值 |
|---|---|
| 公网 IP | `121.41.165.74` |
| 系统 | Ubuntu 22.04.5 LTS / 内核 5.15 / **2 核 3.5 GB / 40 GB（可用 33 GB）** |
| 访问地址 | `http://121.41.165.74:8000/app/` |
| 架构 | 外网 → **nginx:8000（HTTP Basic Auth）** → app `127.0.0.1:8001`（uvicorn） |
| 代码 | `/opt/paper_grading`，`origin` = GitHub，但**这台机器直连 GitHub 拉不动代码**（见下） |
| 口令 | Basic Auth：用户 `paper`，哈希在 `/etc/nginx/.htpasswd`；应用登录口令在 `/etc/systemd/system/grader.service` 的 `GRADER_WEB_PASSWORD` |
| 防火墙 | 服务器本机 `ufw` 才是真正的闸门（安全组只是外层）：只放行 22 / 80 / 443 / **8000** |
| 宝塔面板 | 机器出厂自带，已 `disable` + 停进程（文件留在 `/www`，可 `systemctl enable --now bt` 回滚） |

**为什么 app 只监听 127.0.0.1:8001**：如果 app 还挂在 `0.0.0.0:8000`，别人可以直接打内部端口绕过 nginx 的 Basic Auth。门禁只有在"没有旁路"时才成立。

**Basic Auth 的真实定位**：挡扫描器与爬虫的"门帘"，**不是保密手段**——明文 HTTP 下密码是 base64，能被抓包看到。要真正保密，优先用安全组/ufw **限源 IP**，或上 HTTPS（需域名 + 备案）。

---

## 从仓库部署（推荐，但先确认服务器能拉 GitHub）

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

### ⚠️ 先测这 30 秒，再决定用哪条路

```bash
cd /tmp && timeout 30 git clone --depth 1 https://github.com/CELBLHR/paper-grader.git _probe
```

| 结果 | 说明 | 走哪条路 |
|---|---|---|
| 成功 | 出网正常 | 上面的 `git clone` + `git pull` |
| `GnuTLS recv error` / `Operation too slow` / 卡住 | **杭州这台机器实测就是这种**：`git ls-remote` 能过（小请求），但拉代码的大流量被掐 | 走下面的 **bundle 兜底** |

**实测教训**：`git ls-remote` 通 ≠ 能 clone。小请求能过，几 MB 的 pack 传输会被中断，所以别用 `ls-remote` 判断。

### 服务器拉不动 GitHub 时的更新方式（bundle 兜底，本机操作）

在**本机**（能推 GitHub 的开发机）执行：

```powershell
cd F:\2026_08_10\paper_grading
git push origin main
git bundle create build\tmp\paper-grader.bundle --all
scp build\tmp\paper-grader.bundle root@121.41.165.74:/root/
ssh root@121.41.165.74 "cd /opt/paper_grading && git pull --ff-only /root/paper-grader.bundle main && sudo systemctl restart grader"
```

bundle 里带完整提交历史，拉完 `git log` 与 GitHub 完全一致，`origin` 仍指向 GitHub（等哪天出网恢复就能直接 `git pull`）。

---

## 0. 服务器要求

| 项 | 值 |
|---|---|
| 镜像 | **Ubuntu 22.04 LTS 64 位**（自带 Python 3.10，代码需要 3.10+） |
| 规格 | 2 vCPU / 4 GB（实测 3.5 GB 可用，够） |
| 系统盘 | 40 GB 以上（用后可用 33 GB） |
| 地域 | 杭州（已确认） |
| 端口 | **两层都要放行 22 与 8000**：阿里云安全组 + 服务器本机 `ufw` |
| 备注 | 出厂镜像可能自带宝塔面板（`bt` 服务 + 8888 端口）。本项目用不上，建议 `systemctl disable --now bt` 并关掉 8888/888/20/21/35741/39000:40000 这些空端口 |

---

## 1. 上传并解压（仅在没有网络、只能传包时使用）

> 现在首选 **git clone / bundle**（见文首）。tar 包只在整机隔离时用。
> 注意 `deploy/pack.py` 必须在**仓库根目录**跑，否则包内会出现多余的目录层级
> （历史包 `paper-grader-20261207.tar.gz` 就是错的：`grader/`、`service/` 被套进了
> `paper_grading/02_系统/`，解压后 `install.sh` 找不到 `service/requirements.txt`）。

在**你自己的电脑**上：

```powershell
# 打包（在项目根目录）
F:\miniconda3\envs\dsh-agent\python.exe deploy\pack.py

# 上传（把 <IP> 换成 <公网IP>）
scp build\deploy\paper-grader-YYYYMMDD.tar.gz root@<公网IP>:/root/
```

在**服务器**上：

```bash
mkdir -p /opt
tar -xzf /root/paper-grader-YYYYMMDD.tar.gz -C /opt
ls /opt/paper_grading/service/requirements.txt    # 必须先确认这个文件在，否则包是坏的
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

# 只监听本机回环：外面只留 nginx 那一道门（详见文首架构）
sudo sed -i 's/--host 0\.0\.0\.0 --port 8000/--host 127.0.0.1 --port 8001/' \
  /opt/paper_grading/deploy/grader.service

sudo cp /opt/paper_grading/deploy/grader.service /etc/systemd/system/grader.service
sudo systemctl daemon-reload
sudo systemctl enable --now grader
```

### 4.5 nginx 反向代理 + Basic Auth（外网唯一入口）

```bash
sudo apt-get install -y nginx apache2-utils
sudo htpasswd -c /etc/nginx/.htpasswd paper          # 交互式设置密码
sudo chown root:www-data /etc/nginx/.htpasswd && sudo chmod 640 /etc/nginx/.htpasswd
sudo rm -f /etc/nginx/sites-enabled/default
```

`/etc/nginx/conf.d/paper_grading.conf`：

```nginx
server {
    listen 8000;
    server_name _;
    client_max_body_size 2G;        # 略高于 GRADER_MAX_UPLOAD_GB(1.5)
    proxy_read_timeout 3600s;
    proxy_send_timeout 3600s;
    proxy_request_buffering off;    # 1.5GB 包流式转发，不落 nginx 临时盘
    auth_basic "paper grading";
    auth_basic_user_file /etc/nginx/.htpasswd;
    location / {
        proxy_pass http://127.0.0.1:8001;
        proxy_http_version 1.1;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header Connection "";
    }
}
```

```bash
sudo nginx -t && sudo systemctl enable --now nginx && sudo systemctl reload nginx
```

> `proxy_request_buffering off` 别漏：默认 nginx 会先把整个包收下来落盘再转发，40 GB 盘扛不了几批。

### 4.6 放行端口（**两层都要**）

```bash
sudo ufw allow 8000/tcp && sudo ufw status    # 服务器本机防火墙
```

阿里云控制台 → 安全组 → 入方向 → 8000/TCP（外层）。**两层缺一不可**：2026-12-07 上线时就遇到过"安全组开了、`ufw` 没开"，表现为外网连 8000 一直等到超时（被丢包），而不是"连接被拒绝"。

---

## 5. 验证

1. 浏览器打开 **http://<公网IP>:8000/app/**
2. 先弹 Basic Auth 框（账号 `paper`），再是应用自己的口令登录页
3. 应看到批次列表 + 顶部「磁盘可用 / 原始包 / 抽取报告 / agent 归档」

命令行验证（`8001` 是 app 内网口，`8000` 是 nginx）：

```bash
curl -s http://127.0.0.1:8001/healthz                      # {"ok":true,"db":true}
curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:8000/app/          # 期望 401
curl -s -o /dev/null -w '%{http_code}\n' -u paper:口令 http://127.0.0.1:8000/app/   # 期望 200
```

---

## 6. 打不开怎么查

| 现象 | 原因 | 处理 |
|---|---|---|
| 浏览器**一直转圈到超时** | 包被丢：`ufw` 没放行（或安全组没放行） | `sudo ufw status`；阿里云安全组入方向加 8000/TCP |
| **连接被拒绝** | 服务没起来 | `sudo systemctl status grader`、`journalctl -u grader -n 50` |
| 弹 Basic Auth 框但输对也进不去 | `.htpasswd` 权限/属主不对，nginx 读不到 | `ls -l /etc/nginx/.htpasswd`（应 root:www-data 640） |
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

**首选 bundle 路线**（见文首「服务器拉不动 GitHub 时的更新方式」），一条命令即可：

```powershell
git push; git bundle create build\tmp\paper-grader.bundle --all
scp build\tmp\paper-grader.bundle root@121.41.165.74:/root/
ssh root@121.41.165.74 "cd /opt/paper_grading && git pull --ff-only /root/paper-grader.bundle main && sudo bash deploy/install.sh && sudo systemctl restart grader"
```

改动涉及依赖时 `install.sh` 必须重跑（它会补装 `requirements.txt` 里新增的包）。

整机隔离、只能传包时（**更新前先备份台账**）：

```bash
sudo systemctl stop grader
sudo cp -r /opt/paper_grading/data/products /root/backup-产物-$(date +%m%d)
cd /opt && sudo tar -xzf /root/paper-grader-YYYYMMDD.tar.gz -C /opt
cd /opt/paper_grading && sudo bash deploy/install.sh
sudo systemctl start grader
```

> 更新包**不含** `data/products`（运行数据），所以覆盖不会丢库和报告。

---

## 附：如果以后要域名 + HTTPS

现在 8000 已经是「nginx + Basic Auth」的结构，上加 HTTPS 只需给同一个 server 块加 `listen 443 ssl` 与证书，`proxy_pass` 保持不变（仍指 `127.0.0.1:8001`）。

需要：域名 + **ICP 备案**（大陆地域必须）+ 80/443 放行。

```nginx
server {
    listen 443 ssl;
    server_name your.domain.com;
    ssl_certificate     /etc/nginx/ssl/your.domain.com.pem;
    ssl_certificate_key /etc/nginx/ssl/your.domain.com.key;
    client_max_body_size 2G;
    proxy_read_timeout 3600s;
    proxy_send_timeout 3600s;
    proxy_request_buffering off;
    location / {
        proxy_pass http://127.0.0.1:8001;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_http_version 1.1;
        proxy_set_header Connection "";
    }
}
```

上了 HTTPS 之后，Basic Auth 才有真正的保密意义（明文 HTTP 下它只是门帘）。
