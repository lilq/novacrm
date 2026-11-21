#!/usr/bin/env bash
# 下载 Smokescreen v0.1.0（Stripe，MIT）并校验官方 SHA256SUMS（TECH 原则 12：引用必须可验证）。
# 用法：在 deploy/egress/ 下执行本脚本后构建镜像（二进制不入 git）。
set -euo pipefail
cd "$(dirname "$0")"
VER=v0.1.0
curl -sL -o smk.tar.gz "https://github.com/stripe/smokescreen/releases/download/${VER}/smokescreen_${VER}_linux_amd64.tar.gz"
curl -sL -o SHA256SUMS "https://github.com/stripe/smokescreen/releases/download/${VER}/SHA256SUMS"
echo "4e1e447449e3cc653dae956208588722b5c8fe8ce894f633adc756a851d1ec46  smk.tar.gz" | sha256sum -c -
tar xzf smk.tar.gz
mv smokescreen_${VER}_linux_amd64/smokescreen ./smokescreen
rm -rf smokescreen_${VER}_linux_amd64 smk.tar.gz SHA256SUMS
chmod +x smokescreen
echo "OK: ./smokescreen"
