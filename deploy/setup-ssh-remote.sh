#!/usr/bin/env bash
# 把服务器的 origin 切到「SSH over 443」，绕开 git 的 GnuTLS 握手问题。
#
# 背景（2026-12-07 实测）：这台机器上 git 走 HTTPS 会大量失败
#   `GnuTLS recv error (-110)` / `curl 16 Error in the HTTP2 framing layer`，
# 而 curl（OpenSSL）拉 codeload 的 tar.gz 三次全成功、1.65 MB/s——
# 说明不是带宽或被封，是 **git(GnuTLS) 与这条链路的组合不稳**。
# SSH 协议不经过 TLS，走 ssh.github.com:443 可以绕开。
#
# 前置：GitHub 仓库 Settings → Deploy keys 里已加入 /root/.ssh/paper_grader_deploy.pub
# 用法：sudo bash deploy/setup-ssh-remote.sh [仓库目录]
set -u

REPO="${1:-/opt/paper_grading}"
KEY=/root/.ssh/paper_grader_deploy
SSHCONF=/root/.ssh/config
MARK="# paper-grader: github over ssh:443"

if [ ! -f "$KEY" ]; then
  echo "缺少部署密钥 $KEY —— 先跑：ssh-keygen -t ed25519 -f $KEY -N '' -C 'paper-grader deploy'"
  exit 1
fi

echo "== 1. 写 ~/.ssh/config（只加自己那段，先备份）=="
mkdir -p /root/.ssh && chmod 700 /root/.ssh
[ -f "$SSHCONF" ] && cp "$SSHCONF" "/root/ssh_config.bak-$(date +%H%M%S)"
# 删掉旧的本工具段落（到下一个空行为止），再追加
if [ -f "$SSHCONF" ]; then
  awk -v m="$MARK" 'BEGIN{skip=0} $0==m{skip=1;next} skip&&$0==""{skip=0;next} !skip' "$SSHCONF" > /tmp/sshconf.new
  mv /tmp/sshconf.new "$SSHCONF"
fi
cat >> "$SSHCONF" <<CONF
$MARK
Host github.com
    HostName ssh.github.com
    Port 443
    User git
    IdentityFile $KEY
    IdentitiesOnly yes
CONF
chmod 600 "$SSHCONF"
echo "  已写入 $SSHCONF"

echo
echo "== 2. 验证 SSH 能不能认到 GitHub =="
timeout 20 ssh -T -o BatchMode=yes -o StrictHostKeyChecking=accept-new -i "$KEY" git@github.com 2>&1 | head -2

echo
echo "== 3. 把 origin 换成 SSH =="
cd "$REPO" || exit 1
git remote set-url origin ssh://git@github.com/CELBLHR/paper-grader.git
git remote -v | head -2

echo
echo "== 4. 实测 fetch / pull =="
timeout 120 git fetch origin 2>&1 | tail -3
echo -n "  ls-remote -> "; timeout 60 git ls-remote origin HEAD 2>&1 | head -1
echo -n "  status    -> "; git status -sb | head -1

echo
echo "完成。回滚：git remote set-url origin https://github.com/CELBLHR/paper-grader.git，并删掉 $SSHCONF 里带「$MARK」的段落。"
