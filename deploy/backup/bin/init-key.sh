#!/usr/bin/env bash
# 生成备份加密密钥（32 字节，AES-256）。只在首次部署运行一次；密钥丢失 = 所有备份不可恢复——
# 务必把密钥文件另行离线备份（密码管理器 / KMS），不要与备份放在同一台机器、不要入库。
set -euo pipefail
KEY="${1:?用法: init-key.sh <密钥文件路径>}"
[ -e "$KEY" ] && { echo "密钥文件已存在，拒绝覆盖：$KEY"; exit 2; }
(umask 077 && openssl rand 32 > "$KEY")
echo "已生成 $KEY（$(stat -c %s "$KEY") 字节，权限 $(stat -c %a "$KEY")）——请立即离线另存一份"
