#!/usr/bin/env python3
"""crypt.py 的回归自测（改加密格式或分块逻辑后必跑）：各尺寸往返一致；篡改 / 截断 / 尾部追加 / 文件头损坏一律被拒且不留文件。

用法：python3 crypt_selftest.py     （需要本机 python3装有 cryptography）"""

import os
import secrets
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
CRYPT = os.path.join(HERE, "crypt.py")
MIB = 1024 * 1024


def main() -> int:
    d = tempfile.mkdtemp(prefix="novacrm-crypt-selftest-")
    key = os.path.join(d, "k")
    with open(key, "wb") as f:
        f.write(secrets.token_bytes(32))
    src, encf, back = (os.path.join(d, n) for n in ("s", "s.enc", "b"))
    ok = True
    for n in (0, 1, 8 * MIB - 1, 8 * MIB, 8 * MIB + 1, 20 * MIB + 7):
        data = secrets.token_bytes(n)
        with open(src, "wb") as f:
            f.write(data)
        subprocess.run([sys.executable, CRYPT, "enc", "--key", key, "--in", src, "--out", encf], check=True)
        with open(encf, "rb") as f:
            good = f.read()
        subprocess.run([sys.executable, CRYPT, "dec", "--key", key, "--in", encf, "--out", back], check=True)
        with open(back, "rb") as f:
            same = f.read() == data

        def rejected(mutate) -> bool:
            b = bytearray(good)
            mutate(b)
            with open(encf, "wb") as f:
                f.write(bytes(b))
            if os.path.exists(back):
                os.remove(back)
            r = subprocess.run([sys.executable, CRYPT, "dec", "--key", key, "--in", encf, "--out", back],
                               capture_output=True)
            return r.returncode != 0 and not os.path.exists(back) and not os.path.exists(back + ".part")

        checks = {
            "篡改中部": rejected(lambda b: b.__setitem__(len(b) // 2, b[len(b) // 2] ^ 1)),
            "逐字节篡改(小文件)": all(rejected(lambda b, i=i: b.__setitem__(i, b[i] ^ 0xFF)) for i in range(len(good)))
            if n <= 1 else True,
            "截断结尾": rejected(lambda b: b.__delitem__(slice(len(b) - 40, None))),
            "尾部追加": rejected(lambda b: b.extend(b"\x00" * 30)),
            "文件头损坏": rejected(lambda b: b.__setitem__(0, ord("X"))),
        }
        ok = ok and same and all(checks.values())
        print(f"  {n:>9} 字节: 往返一致={same} " + " ".join(f"{k}={v}" for k, v in checks.items()))
    print("crypt 自测", "PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
