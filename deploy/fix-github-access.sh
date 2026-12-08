#!/usr/bin/env bash
# 缓解「git 走 HTTPS 不稳」：固定 github.com 的可用 IP + 让 git 用 HTTP/1.1。
#
# ⚠️ 这只是**碰运气**，不是通道。2026-12-07 实测：加上这两项之后 `git fetch` 仍 6 次全失败
#    （`GnuTLS recv error (-110)`），只有某一次窗口里克隆成功过。
#    同期 `curl` 拉 codeload tar.gz 3/3 成功、1.65 MB/s —— 说明不是带宽/封锁，
#    是 **git 用的 GnuTLS 与这条链路不合**。
#
# ✅ 稳定方案（已采用）：SSH over 443，见 deploy/setup-ssh-remote.sh，实测 fetch 6/6
# ✅ 应急方案：bundle 通道（本机 git bundle → scp → git pull），见 deploy/README.md
#
# 本脚本仍保留，因为：DNS 把 github.com 指到不通 IP 是**独立**的问题，修它至少能让
# curl / pip / 其他 HTTPS 客户端正常工作。
set -u

MARK="# paper-grader: github.com IP pin"
CANDIDATES="20.205.243.166 140.82.121.3 140.82.112.3 20.27.177.113 20.233.83.145"
REPO="${1:-/opt/paper_grading}"

echo "== 1. 挑一个能用的 github.com IP（8 秒超时）=="
GOOD=""
for ip in $CANDIDATES; do
  code=$(curl -sS -o /dev/null -m 8 --resolve "github.com:443:$ip" -w "%{http_code}" https://github.com/ 2>/dev/null || echo 000)
  printf '   %-16s -> %s\n' "$ip" "$code"
  if [ "$code" = "200" ] || [ "$code" = "301" ] || [ "$code" = "302" ]; then
    GOOD="$ip"
    break
  fi
done

if [ -z "$GOOD" ]; then
  echo "  ✗ 候选 IP 全不可用；不动 /etc/hosts。可用 deploy/pack + bundle 兜底。"
  exit 1
fi
echo "  ✓ 采用 $GOOD"

echo
echo "== 2. 写 /etc/hosts（只动自己那一行，先备份）=="
BAK="/root/hosts.bak-$(date +%Y%m%d-%H%M%S)"
cp /etc/hosts "$BAK"
echo "  备份：$BAK"
grep -v "$MARK" /etc/hosts > /tmp/hosts.new
printf '%s\n%s github.com\n' "$MARK" "$GOOD" >> /tmp/hosts.new
install -m 644 /tmp/hosts.new /etc/hosts
rm -f /tmp/hosts.new
getent hosts github.com | head -2

echo
echo "== 3. 让 git 走 HTTP/1.1（修 HTTP/2 帧被打断）=="
git config --global http.version HTTP/1.1
echo "  git 全局 http.version = $(git config --global --get http.version)"

echo
echo "== 4. 验证：能不能真的和远端对话 =="
if [ -d "$REPO/.git" ]; then
  cd "$REPO" || exit 1
  echo -n "  git ls-remote origin HEAD -> "
  timeout 60 git ls-remote origin HEAD 2>&1 | head -1
  echo -n "  git fetch --dry-run -> "
  timeout 120 git fetch origin --dry-run 2>&1 | tail -1 || true
else
  echo "  （$REPO 不是 git 仓库，跳过）"
fi

echo
echo "完成。回滚方式："
echo "  1) 删掉 /etc/hosts 中带「$MARK」标记的两行（或 cp $BAK /etc/hosts）"
echo "  2) git config --global --unset http.version"
