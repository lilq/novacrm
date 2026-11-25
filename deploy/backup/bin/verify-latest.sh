#!/usr/bin/env bash
# 每日解密校验（OPS §5〔O7〕）：对最新一份全量备份做「解密 + 认证 + 归档可读」检查。
# 备份只有能被解密和读取才算备份；校验失败以非 0 退出，交给 cron / 告警通道（AES-256-GCM 认证失败 = 文件损坏或被篡改）。
set -euo pipefail
HERE="$(cd "$(dirname "$0")/.." && pwd)"
DATA_DIR="${NOVA_BACKUP_DIR:-$HERE/data}"
KEY_FILE="${NOVA_BACKUP_KEY_FILE:?请设置 NOVA_BACKUP_KEY_FILE（密钥文件路径）}"
LATEST="$(ls -1d "$DATA_DIR"/full/*/ 2>/dev/null | sort | tail -1)"
[ -n "$LATEST" ] || { echo "FAIL 没有任何全量备份：$DATA_DIR/full"; exit 1; }
ENC="$LATEST/base.tar.gz.enc"
[ -f "$ENC" ] || { echo "FAIL 最新备份缺少密文文件：$ENC"; exit 1; }
# 校验和与**备份时清单里记录的值**一致 → 解密认证通过 → 归档内有 PG_VERSION 与 global/pg_control
SHA="$(sed -n 's/^sha256=//p' "$LATEST/manifest.txt" 2>/dev/null)"
[ -n "$SHA" ] || { echo "FAIL 最新备份缺少清单或清单无校验和：$LATEST"; exit 1; }
echo "$SHA  $ENC" | sha256sum -c --quiet - || { echo "FAIL 密文校验和与清单不符（文件损坏或被改动）：$ENC"; exit 1; }
LISTING="$(python3 "$HERE/bin/crypt.py" dec --key "$KEY_FILE" --in "$ENC" --out - | tar -tzf -)" \
  || { echo "FAIL 解密/认证失败或归档损坏：$ENC"; exit 1; }
grep -qx "PG_VERSION" <<<"$LISTING" && grep -qx "global/pg_control" <<<"$LISTING" \
  || { echo "FAIL 归档缺少数据库必备文件：$ENC"; exit 1; }
echo "OK $(basename "$LATEST" /) 解密与归档校验通过（$(wc -l <<<"$LISTING") 个文件，$(stat -c %s "$ENC") 字节密文）"
