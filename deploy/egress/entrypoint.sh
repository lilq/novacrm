#!/bin/sh
# egress-proxy 入口：私网/链路本地段拒绝 + 仅 https:443 + resolve-then-connect（Smokescreen 内建）
# 注：--deny-range 与 ACL 双层生效（纵深防御）；resolver 用本机 /etc/resolv.conf。
exec /usr/local/bin/smokescreen \
  --listen-ip 0.0.0.0 \
  --listen-port 8080 \
  --timeout 10s \
  --egress-acl-file /etc/smokescreen/smokescreen.acl.yaml \
  --deny-range 10.0.0.0/8 \
  --deny-range 172.16.0.0/12 \
  --deny-range 192.168.0.0/16 \
  --deny-range 127.0.0.0/8 \
  --deny-range 169.254.0.0/16 \
  --deny-range ::1/128 \
  --deny-range fc00::/7 \
  --deny-address 169.254.169.254 \
  --expose-prometheus-metrics \
  --prometheus-listen-ip 0.0.0.0 \
  --prometheus-port 9810 \
  2>&1
