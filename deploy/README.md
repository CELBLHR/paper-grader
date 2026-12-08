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
| 架构 | 外网 → **nginx:8000（登录限流 + 安全响应头）** → app `127.0.0.1:8001`（**应用登录是唯一的门**） |
| 代码 | `/opt/paper_grading`，`origin` = GitHub，但**这台机器直连 GitHub 拉不动代码**（见下） |
| 口令 | 只有一道：应用登录口令，在 `/etc/systemd/system/grader.service` 的 `GRADER_WEB_PASSWORD` |
| 登录防爆破 | nginx `limit_req` 限 `POST /api/login`：**10 次/分钟，突发 3**，超出直接 **429** |
| 会话 | 12 小时（`GRADER_SESSION_HOURS` 可调），改口令即全员下线 |
| 审计 | 每次登录成功/失败追加一行到 `data/products/service-data/login.log`（含来源 IP、UA） |
| 防火墙 | 服务器本机 `ufw` 才是真正的闸门（安全组只是外层）：只放行 22 / 80 / 443 / **8000** |
| 宝塔面板 | 机器出厂自带，已 `disable` + 停进程（文件留在 `/www`，可 `systemctl enable --now bt` 回滚） |

**为什么 app 只监听 127.0.0.1:8001**：如果 app 还挂在 `0.0.0.0:8000`，任何人都能绕过 nginx 直接打内部端口。门禁只有在"没有旁路"时才成立。

**为什么不再叠一层 Basic Auth**：两层用的是同一种东西（一个共享口令），叠起来只买到"纵深"，却要输两次密码。改成了"单道应用登录 + nginx 限流 + 会话收紧 + 安全头"。
`/etc/nginx/.htpasswd` **保留未删**，想恢复 Basic Auth 只需在 nginx 配置里加两行（见 §4.5 末尾）。

> ⚠️ 仍然存在的残余风险：明文 HTTP 下**抓包就能拿到口令/Cookie**，限流和会话管理防不了这个。
> 要防抓包只有两条路：安全组/ufw **限源 IP**，或上 **HTTPS**（需域名 + 备案）。当前是"接受该风险"的状态。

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

### 服务器怎么从 GitHub 更新（2026-12-08 定论）

**日常就是标准 `git pull`** —— 通道已切成 **SSH over 443**，实测稳定：

| 测法 | 结果 |
|---|---|
| `git fetch origin` × 6 次 | **6 / 6 成功**，平均 **3.7 秒** |
| 完整 `git clone`（170 文件） | **5.6 秒**，`git fsck` 无损坏 |
| 对照组：同一台机走 HTTPS | `git fetch` **0 / 6**，报 `GnuTLS recv error (-110)`；同期 `curl` 拉 codeload tar.gz **3/3**、1.65 MB/s |

**为什么 HTTPS 不行**：不是带宽、也不是"被墙"。codeload 走 curl（OpenSSL）全绿，
而 git 在 Ubuntu 22.04 上链接 **GnuTLS**，与这条链路的组合大面积握手失败。
换 IP、强制 HTTP/1.1 只是碰运气（实测 0/6），别依赖。

**现网配置**（已就位）：

```
git remote  = ssh://git@github.com/CELBLHR/paper-grader.git
~/.ssh/config:
    Host github.com
        HostName ssh.github.com      # 443 端口，不经过 TLS
        Port 443
        User git
        IdentityFile /root/.ssh/paper_grader_deploy
GitHub 侧: 仓库 Deploy keys 里那把只读公钥（对应上面的私钥）
```

一键配置（换机器时用）：`sudo bash deploy/setup-ssh-remote.sh`；
它会写 `~/.ssh/config`、切 `origin`、并实测 fetch。前置：GitHub Deploy keys 里已有该机器的公钥。

> 判断"能不能拉"永远看 `git fetch`，别看 `git ls-remote`（后者走小请求，能过不代表能拉）。

### 仍然保留的兜底：bundle 通道（本机操作）

万一哪天脚本也挑不出可用 IP（或 GitHub 整段不可达），用这个，不依赖服务器出网：

```powershell
cd F:\2026_08_10\paper_grading
git push origin main
git bundle create build\tmp\paper-grader.bundle --all
scp build\tmp\paper-grader.bundle root@121.41.165.74:/root/
ssh root@121.41.165.74 "cd /opt/paper_grading && git pull --ff-only /root/paper-grader.bundle main && sudo systemctl restart grader"
```

> bundle 只快进本地 `main`，**不会更新 `origin/main`**（服务器会显示 `main...origin/main [ahead N]`），
> 出网恢复后跑一次 `git fetch origin` 就对齐了。

**判断能不能拉，别只看 `git ls-remote`**（它走小请求，能过）；看 `git fetch --dry-run` 是否报错。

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

## 4. 写访问口令并启动

**口令不进仓库**：`deploy/grader.service` 用 `EnvironmentFile=-/opt/paper_grading/deploy/grader.local.env`
读取，该文件已被 `.gitignore` 挡住。这样单元文件可以随代码一起 `git pull`，线上口令不会被覆盖。

```bash
# 1) 写本地 env（一次即可，权限收紧）
sudo install -m 600 /dev/null /opt/paper_grading/deploy/grader.local.env
sudo sh -c 'printf "GRADER_WEB_PASSWORD=%s\n" "你的口令" > /opt/paper_grading/deploy/grader.local.env'

# 2) 装单元并启动（单元里已是 127.0.0.1:8001，不用再改端口）
sudo cp /opt/paper_grading/deploy/grader.service /etc/systemd/system/grader.service
sudo systemctl daemon-reload
sudo systemctl enable --now grader
```

> 口令位置变了以后，想改口令只改 `grader.local.env` 再 `systemctl restart grader`——**不要再改单元文件**，
> 否则服务器上会出现 git 本地改动，下次 `git pull` 会冲突（这坑踩过：单元里塞过口令，结果 pull 报本地冲突）。

### 4.5 nginx 反向代理 + 登录限流（外网唯一入口）

```bash
sudo apt-get install -y nginx
sudo rm -f /etc/nginx/sites-enabled/default     # 80 不对外提供默认页
```

`/etc/nginx/conf.d/paper_grading.conf`（**仓库里有源文件**：`deploy/nginx-paper_grading.conf`，直接 `cp` 即可，避免线上配置与文档漂移）：

```bash
sudo cp deploy/nginx-paper_grading.conf /etc/nginx/conf.d/paper_grading.conf
```

```nginx
# 登录限流：按真实来源 IP，10 次/分钟、突发 3。超出直接 429。
# 为什么放 nginx：app 只监听 127.0.0.1，反代后它看到的都是 127.0.0.1，在应用里按 IP 限流是错的。
limit_req_zone $binary_remote_addr zone=login_zone:10m rate=10r/m;

server {
    listen 8000;
    server_name _;
    server_tokens off;              # 不回显 nginx 版本
    client_max_body_size 2G;        # 略高于 GRADER_MAX_UPLOAD_GB(1.5)
    proxy_read_timeout 3600s;
    proxy_send_timeout 3600s;
    proxy_request_buffering off;    # 1.5GB 包流式转发，不落 nginx 临时盘
    limit_req_status 429;

    add_header X-Content-Type-Options nosniff always;
    add_header X-Frame-Options SAMEORIGIN always;      # 防点击劫持
    add_header Referrer-Policy no-referrer always;

    # 裸 IP 进来直接给新版界面；用 302 不用 301（301 会被浏览器长期缓存）
    location = / {
        return 302 /app/;
    }

    location = /api/login {
        limit_req zone=login_zone burst=3 nodelay;
        proxy_pass http://127.0.0.1:8001;
        proxy_http_version 1.1;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header Connection "";
    }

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

**可选：想把 Basic Auth 那层加回来**（`/etc/nginx/.htpasswd` 一直保留着，用户 `paper`）：

```nginx
    auth_basic "paper grading";
    auth_basic_user_file /etc/nginx/.htpasswd;
```

加在 `server {` 里（或只加在 `location /` 里），`nginx -t && systemctl reload nginx` 即可。
重置密码：`sudo htpasswd /etc/nginx/.htpasswd paper`。

### 4.6 放行端口（**两层都要**）

```bash
sudo ufw allow 8000/tcp && sudo ufw status    # 服务器本机防火墙
```

阿里云控制台 → 安全组 → 入方向 → 8000/TCP（外层）。**两层缺一不可**：2026-12-07 上线时就遇到过"安全组开了、`ufw` 没开"，表现为外网连 8000 一直等到超时（被丢包），而不是"连接被拒绝"。

---

## 5. 验证

1. 浏览器打开 **http://<公网IP>:8000/app/**
2. 直接是应用自己的登录页（不再有 Basic Auth 弹框）
3. 输入口令后看到批次列表 + 顶部「磁盘可用 / 原始包 / 抽取报告 / agent 归档」

命令行验证（`8001` 是 app 内网口，`8000` 是 nginx）：

```bash
curl -s http://127.0.0.1:8001/healthz                                  # {"ok":true,"db":true}
curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:8000/app/    # 期望 200（前端外壳本就公开）
curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:8000/api/batches   # 期望 401（接口要登录）
curl -s -o /dev/null -w '%{http_code}\n' -I http://127.0.0.1:8000/app/       # 看安全响应头
# 限流：连打 10 次错口令，应出现 429
for i in $(seq 1 10); do curl -s -o /dev/null -w '%{http_code} ' -X POST \
  -H 'Content-Type: application/json' -d '{"password":"wrong"}' \
  http://127.0.0.1:8000/api/login; done; echo
```

---

## 6. 打不开怎么查

| 现象 | 原因 | 处理 |
|---|---|---|
| 浏览器**一直转圈到超时** | 包被丢：`ufw` 没放行（或安全组没放行） | `sudo ufw status`；阿里云安全组入方向加 8000/TCP |
| **连接被拒绝** | 服务没起来 | `sudo systemctl status grader`、`journalctl -u grader -n 50` |
| 连续快速输错口令后返回 **429** | nginx 登录限流生效（10 次/分钟、突发 3） | 正常防爆破。等 1 分钟；要放宽改 `rate=` |
| 500 / 空页 | 依赖或路径问题 | 看 journalctl，重点看「启动自检」里的路径与依赖 |
| 能打开但登录失败 | 口令没生效 | 改完 `grader.service` 后要 `daemon-reload` + `restart` |
| 上传很久不动 | 带宽 3–5 Mbps，1 GB 要 20–40 分钟 | 正常；演示请传 2–4 支队的小包（约 2 MB） |
| **上传报 502 / 400 且响应为空** | **客户端 VPN 或代理中断了上传**（2026-12-08 实测：开 VPN 时 25 MB 包报 502，关掉后同一台机 200；服务端 access.log 里 0 条 5xx，只记一条 body 没传完的 400） | 关掉 VPN/代理重试 |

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

现在 8000 已经是「nginx → 127.0.0.1:8001」的结构，上加 HTTPS 只需给同一个 server 块加 `listen 443 ssl` 与证书，`proxy_pass` 保持不变。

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

上了 HTTPS 之后，链路上才真正不透明；在此之前，"限流 + 会话收紧"只解决爆破与遗忘退出，解决不了抓包。
