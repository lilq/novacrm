#!/usr/bin/env python3
"""备份文件的加解密（AES-256-GCM，OPS §5「异地加密 AES-256-GCM」）。

为什么不用 openssl enc：它不支持 GCM 这类认证加密模式（没有完整性校验的加密不足以证明备份未被篡改）。
密钥：32 字节原始密钥文件（bin/init-key.sh 生成，权限 0600，与备份分开放置）。
文件格式：magic(8) || nonce(12) || [ 长度(4) || 密文+认证标签(16) ]*，最后一个块的明文为空（结束标记）。
每块带长度前缀是为了明确分帧：按固定长度读取会把相邻两块粘在一起（首版在此处出过错，已用跨块样本回归）。
解密时任何一块认证失败即报错退出，不产出可用的明文文件。

用法：crypt.py enc --key KEY --in 明文 --out 密文
      crypt.py dec --key KEY --in 密文 --out 明文    （--out - 输出到标准输出）
生产：密钥由 KMS 包裹（信封加密）、密钥分离存放——v1 开发档只做「密钥文件与备份目录分离」。
"""

import argparse
import contextlib
import os
import secrets
import sys

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

MAGIC = b"NOVABK1\x01"
CHUNK = 8 << 20


def _load_key(path: str) -> bytes:
    with open(path, "rb") as f:
        key = f.read()
    if len(key) != 32:
        sys.exit(f"密钥文件须为 32 字节（AES-256），当前 {len(key)} 字节：{path}")
    return key


def enc(key_path: str, src: str, dst: str) -> None:
    """分块加密，每块带 4 字节长度前缀；最后跟一个空明文块作为结束标记。"""
    aead = AESGCM(_load_key(key_path))
    nonce = secrets.token_bytes(12)
    with open(src, "rb") as fin, open(dst + ".part", "wb") as fout:
        fout.write(MAGIC + nonce)
        while True:
            chunk = fin.read(CHUNK)
            ct = aead.encrypt(nonce, chunk, b"fin" if not chunk else b"blk")
            fout.write(len(ct).to_bytes(4, "big") + ct)
            if not chunk:
                break
    os.replace(dst + ".part", dst)  # 只有完整写完才落最终文件名（不会被校验脚本误当成完整备份）


def dec(key_path: str, src: str, dst: str) -> None:
    """按长度前缀逐块解密；任何一块认证失败、缺结束块或多出数据都报错，且不产出可用的明文文件。"""
    aead = AESGCM(_load_key(key_path))
    out = sys.stdout.buffer if dst == "-" else open(dst + ".part", "wb")
    finished = False

    def _run(fin) -> None:
        nonlocal finished
        if fin.read(len(MAGIC)) != MAGIC:
            sys.exit("不是 NovaCRM 备份密文格式")
        nonce = fin.read(12)
        while True:
            head = fin.read(4)
            if not head:
                break                      # 文件到此结束
            if len(head) != 4:
                sys.exit("备份文件不完整（块长度前缀被截断）")
            size = int.from_bytes(head, "big")
            ct = fin.read(size)
            if len(ct) != size:  # 长度前缀不在认证范围内：读到的字节数必须与声明一致，否则视为损坏
                sys.exit("备份文件不完整（密文块被截断）")
            plain = aead.decrypt(nonce, ct, b"fin" if len(ct) == 16 else b"blk")
            if finished or (not plain and len(ct) != 16):
                sys.exit("备份文件格式错误（结束块之后仍有数据）")
            out.write(plain)
            if not plain:
                finished = True

    try:
        with open(src, "rb") as fin:
            _run(fin)
    except BaseException:  # 认证失败 / 文件损坏 / 格式错误：不留任何半成品
        if out is not sys.stdout.buffer:
            out.close()
            with contextlib.suppress(OSError):
                os.remove(dst + ".part")
        raise
    finally:
        if out is not sys.stdout.buffer:
            out.close()
    if not finished:
        sys.exit("备份文件不完整（缺少结束块）——按校验失败处理")
    if dst != "-":
        os.replace(dst + ".part", dst)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("op", choices=("enc", "dec"))
    ap.add_argument("--key", required=True)
    ap.add_argument("--in", dest="src", required=True)
    ap.add_argument("--out", dest="dst", required=True)
    a = ap.parse_args()
    enc(a.key, a.src, a.dst) if a.op == "enc" else dec(a.key, a.src, a.dst)
