#!/usr/bin/env bash
# GATE-0 G0-1：宿主机 DOCKER-USER 出站默认 DROP（OPS §6.1〔O13/O24〕纵深防御层）
#
# 语义：internal 网段（172.30.0.0/24）的容器出站（FORWARD）默认 DROP，仅放行：
#   1. 已建立连接的响应流量
#   2. egress-proxy 自身（内网侧 172.30.0.10 / 外网侧 172.31.0.10）
#   3. internal → egress-proxy（172.30.0.10）的代理访问
# 其余隐式 RETURN（不影响 nginx 对外服务的入向 DNAT 流量；用户自定义链走完自动返回调用链）。
#
# 幂等：重复执行先清理本脚本标记的旧规则（注释 nova-egress-guard）再追加。
# WSL2 重启后规则丢失，需重跑本脚本（可作为登录 shell 钩子或 systemd oneshot）。
set -euo pipefail

IPTABLES="${IPTABLES:-iptables}"
INT_SUBNET="172.30.0.0/24"
PROXY_INT_IP="172.30.0.10"
PROXY_EGRESS_IP="172.31.0.10"

# 清理本脚本此前加的规则（按注释匹配）
while $IPTABLES -D DOCKER-USER -m comment --comment nova-egress-guard 2>/dev/null; do :; done

# 顺序敏感：用 -A 追加，DROP 必须在所有放行规则之后
$IPTABLES -A DOCKER-USER -m conntrack --ctstate ESTABLISHED,RELATED -j RETURN -m comment --comment nova-egress-guard
$IPTABLES -A DOCKER-USER -s "$PROXY_INT_IP" -j RETURN -m comment --comment nova-egress-guard
$IPTABLES -A DOCKER-USER -s "$PROXY_EGRESS_IP" -j RETURN -m comment --comment nova-egress-guard
$IPTABLES -A DOCKER-USER -s "$INT_SUBNET" -d "$PROXY_INT_IP" -j RETURN -m comment --comment nova-egress-guard
# 网内互访放行：bridge-nf-call-iptables=1 时同桥流量也走 FORWARD，不放行会拦掉 api→postgres 等服务互访
$IPTABLES -A DOCKER-USER -s "$INT_SUBNET" -d "$INT_SUBNET" -j RETURN -m comment --comment nova-egress-guard
$IPTABLES -A DOCKER-USER -s "$INT_SUBNET" -j DROP -m comment --comment nova-egress-guard

echo "[egress-guard] DOCKER-USER rules installed:"
$IPTABLES -L DOCKER-USER -n --line-numbers | sed -n '1,10p'
