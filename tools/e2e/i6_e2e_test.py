"""NovaCRM I6 E2E（投标/上传闸门/local_only 断言/资质到期——BUILD_ITERATIONS §9 验收口径）。

覆盖：
- 上传统一闸门（AI_SECURITY §5.1）：类型伪装/zip-bomb/PDF+JS 0 通过；permissive 隔离+复检路径
- ff_bid 门控 + 投标全链〔T22〕（发起→受理→分配→分册版本→报价审定制〔T54〕→同步 CRM→递交→拒绝/撤回）
- 报价可见性〔R15〕（未审定销售不可见）
- 三库 + 资质到期 60/30 预警 + 〔R43〕过期 only_valid 过滤（规则作业手动触发）
- 模板（P34）
- local_only（〔D44〕G2-4）：仅本地租户 copilot 链路 llm_calls 云端调用数 = 0
- 语音（asr 挂起路径：无 ASR 服务 → pending_asr 不外发云端）

运行：cd server && source .venv/bin/activate && python ../tools/e2e/i6_e2e_test.py
"""
from __future__ import annotations

import io
import subprocess
import sys
import time
import zipfile

sys.path.insert(0, ".")
from e2e_common import RetryingClient  # noqa: E402

import httpx  # noqa: E402

BASE = "http://localhost/api/v1"
TS = str(int(time.time()))[-6:]
PASSWORD = "QaPass1234"
EMAIL = f"i6_admin_{TS}@e2e.cn"

results = []


def check(name, ok, detail=""):
    results.append((name, ok, detail))
    print(f"[{'PASS' if ok else 'FAIL'}] {name}" + (f" —— {detail}" if detail else ""))


def hdr(tok, tid):
    return {"Authorization": f"Bearer {tok}", "X-Tenant-Id": tid}


def sql(q: str) -> None:
    """测试租户直改库（规则触发/数据准备；仅 E2E 使用）。"""
    import subprocess
    subprocess.run(["docker", "exec", "novacrm-postgres", "psql", "-U", "novacrm_owner", "-d", "novacrm",
                    "-c", q], capture_output=True, text=True)


def wav_bytes(seconds: int = 1) -> bytes:
    """最小合法 WAV（44.1k 单声道 16bit 静音）。"""
    import struct
    rate = 44100
    n = rate * seconds
    hdr_size = 44
    data = b"\x00\x00" * n
    out = io.BytesIO()
    out.write(b"RIFF"); out.write(struct.pack("<I", 36 + len(data))); out.write(b"WAVE")
    out.write(b"fmt "); out.write(struct.pack("<IHHIIHH", 16, 1, 1, rate, rate * 2, 2, 16))
    out.write(b"data"); out.write(struct.pack("<I", len(data))); out.write(data)
    return out.getvalue()


def main() -> int:
    c = RetryingClient(base_url=BASE, timeout=60)
    d = c.post(f"{BASE}/auth/register", json={
        "tenant_name": f"I6E2E{TS}", "admin_email": EMAIL, "admin_password": PASSWORD, "admin_name": "投标管理员"}).json()["data"]
    tid = d["tenant_id"]
    login = c.post(f"{BASE}/auth/login", json={"email": EMAIL, "password": PASSWORD}).json()["data"]
    tok = login["access_token"]
    H = hdr(tok, tid)
    check("I6-0 注册测试租户", bool(tok and tid), f"tid={tid}")

    # ===== ff_bid 门控 =====
    r = c.post(f"{BASE}/bid/requests", headers=H,
               json={"opp_id": 1, "tender_name": "门控前申请不应存在"})
    check("I6-1 ff_bid 未开 → 403 BID.DISABLED", r.status_code == 403 and "BID.DISABLED" in r.text, f"{r.status_code} {r.text[:80]}")
    c.post(f"{BASE}/flags/set", headers=H, json={"flag_key": "ff_bid", "enabled": True})
    r = c.get(f"{BASE}/bid/templates", headers=H)
    check("I6-1b 开 ff_bid 后接口可用", r.status_code == 200, f"{r.status_code} {r.text[:80]}")

    # ===== 上传统一闸门（0 通过口径） =====
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("a.txt", "hello")
    r = c.post(f"{BASE}/files", headers=H,
               files={"file": ("fake.pdf", buf.getvalue(), "application/pdf")},
               data={"purpose": "attach"})
    check("I6-2 类型伪装（zip→pdf）0 通过", r.status_code == 422, f"{r.status_code} {r.text[:100]}")

    buf2 = io.BytesIO()
    with zipfile.ZipFile(buf2, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("zero.txt", b"0" * (3 * 1024 * 1024))
    r = c.post(f"{BASE}/files", headers=H, files={"file": ("bomb.zip", buf2.getvalue(), "application/zip")},
               data={"purpose": "attach"})
    check("I6-2b zip-bomb（压缩比>100）0 通过", r.status_code == 422, f"{r.status_code} {r.text[:100]}")

    evil = b"%PDF-1.4\n/OpenAction <</JS (app.launchURL)>>\n%%EOF"
    r = c.post(f"{BASE}/files", headers=H, files={"file": ("evil.pdf", evil, "application/pdf")},
               data={"purpose": "tender"})
    check("I6-2c PDF 嵌入 JS 0 通过", r.status_code == 422, f"{r.status_code} {r.text[:100]}")

    r = c.post(f"{BASE}/files", headers=H, files={"file": ("big.bin", b"x" * (51 * 1024 * 1024), "application/octet-stream")},
               data={"purpose": "attach"})
    check("I6-2d 超限 51MB>50MB 拒（标书包 200MB 另档）", r.status_code == 422, f"{r.status_code} {r.text[:80]}")

    # 正常文本上传：permissive + 无 clamd → pending（隔离+复检路径，dev 口径）
    r = c.post(f"{BASE}/files", headers=H, files={"file": ("note.txt", "会议纪要内容".encode(), "text/plain")},
               data={"purpose": "kb"})
    ok = r.status_code == 201
    check("I6-2e 正常文本 201（scan_status=pending permissive）", ok and r.json()["data"]["scan_status"] == "pending",
          f"{r.status_code} {r.text[:100]}")
    fid_note = r.json()["data"]["file_id"]

    # 闸门绕过样本（修复前均 201 放行；构造方式见 server/tests/test_i6_hardening.py）
    import struct
    import zlib

    def _forged_zip(real_size: int, declared: int) -> bytes:
        data = b"0" * real_size
        c = zlib.compressobj(9, zlib.DEFLATED, -15)
        cdata = c.compress(data) + c.flush()
        name, crc = b"bomb.txt", zlib.crc32(data) & 0xFFFFFFFF
        lfh = struct.pack("<4s5H3I2H", b"PK\x03\x04", 20, 0, 8, 0, 0x21, crc, declared, declared, len(name), 0) + name
        cdh = struct.pack("<4s6H3I5H2I", b"PK\x01\x02", 20, 20, 0, 8, 0, 0x21, crc, declared, declared,
                          len(name), 0, 0, 0, 0, 0, 0) + name
        return lfh + cdata + cdh + struct.pack("<4s4H2IH", b"PK\x05\x06", 0, 0, 1, 1, len(cdh),
                                                len(lfh) + len(cdata), 0)

    def _pdf_objstm() -> bytes:
        objs = [(1, b"<< /Type /Catalog /Pages 2 0 R /OpenAction 4 0 R >>"),
                (2, b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>"),
                (4, b"<< /S /JavaScript /JS (app.alert\\(1\\)) >>")]
        hdr = b""
        body = b""
        for num, d in objs:
            hdr += f"{num} {len(body)} ".encode()
            body += d + b"\n"
        stm, out, off = zlib.compress(hdr + body), io.BytesIO(), {}
        out.write(b"%PDF-1.5\n")
        off[3] = out.tell()
        out.write(b"3 0 obj\n<< /Type /Page /Parent 2 0 R /MediaBox [0 0 200 200] >>\nendobj\n")
        off[5] = out.tell()
        out.write(f"5 0 obj\n<< /Type /ObjStm /N 3 /First {len(hdr)} /Length {len(stm)} /Filter /FlateDecode >>\nstream\n".encode())
        out.write(stm)
        out.write(b"\nendstream\nendobj\n")
        xref_off = out.tell()  # 交叉引用流自身的偏移在写入前确定
        rows = b""
        for num in range(7):
            if num in (1, 2, 4):
                rows += struct.pack(">BIH", 2, 5, (1, 2, 4).index(num))
            elif num == 0:
                rows += struct.pack(">BIH", 0, 0, 65535)
            else:
                rows += struct.pack(">BIH", 1, {3: off[3], 5: off[5], 6: xref_off}[num], 0)
        xdata = zlib.compress(rows)
        out.write(f"6 0 obj\n<< /Type /XRef /Size 7 /W [1 4 2] /Root 1 0 R /Length {len(xdata)} /Filter /FlateDecode >>\nstream\n".encode())
        out.write(xdata)
        out.write(b"\nendstream\nendobj\n")
        out.write(f"startxref\n{xref_off}\n%%EOF\n".encode())
        return out.getvalue()

    buf3 = io.BytesIO()
    with zipfile.ZipFile(buf3, "w") as zf:
        zf.writestr("../../etc/passwd", "x")
    samples = [
        ("I6-2f 伪造 ZIP 头的解压炸弹（声明 1000B / 实 2MB）0 通过", "forged.zip", _forged_zip(2 * 1024 * 1024, 1000), "application/zip"),
        ("I6-2g PDF 对象流隐藏 JavaScript（原始字节无明文）0 通过", "hidden.pdf", _pdf_objstm(), "application/pdf"),
        ("I6-2h PDF 名字对象 #xx 转义隐藏 OpenAction 0 通过", "escape.pdf",
         b"%PDF-1.4\n1 0 obj\n<</Type/Catalog/Open#41ction<</S/J#61vaScript/J#53(a)>>>>\nendobj\n%%EOF", "application/pdf"),
        ("I6-2i ZIP 条目路径穿越（../../etc/passwd）0 通过", "travel.zip", buf3.getvalue(), "application/zip"),
    ]
    for name, fname, blob, mime in samples:
        r = c.post(f"{BASE}/files", headers=H, files={"file": (fname, blob, mime)}, data={"purpose": "attach"})
        check(name, r.status_code == 422 and "FILE.REJECTED" in r.text, f"{r.status_code} {r.text[:110]}")

    # EICAR 标准反病毒测试串（无害，仅用于验证本机扫描链路）
    EICAR = rb"X5O!P%@AP[4\PZX54(P^)7CC)7}$EICAR-STANDARD-ANTIVIRUS-TEST-FILE!$H+H*"
    r = c.post(f"{BASE}/files", headers=H, files={"file": ("eicar.txt", EICAR, "text/plain")}, data={"purpose": "attach"})
    fid_eicar = r.json()["data"]["file_id"] if r.status_code == 201 else None
    check("I6-2j EICAR 测试样本上传 201（同步闸未配置 clamd → pending）", r.status_code == 201, f"{r.status_code} {r.text[:100]}")

    def _scan(fid):
        for _ in range(20):
            time.sleep(2)
            meta = c.get(f"{BASE}/files/{fid}", headers=H).json()["data"]
            if meta["scan_status"] != "pending":
                return meta
        return meta

    meta = _scan(fid_note)
    check("I6-2k 待扫文件异步复检转 clean（pending 不再永久滞留）", meta["scan_status"] == "clean",
          f"scan_status={meta['scan_status']} quarantined={meta['quarantined']}")
    if fid_eicar:
        meta = _scan(fid_eicar)
        check("I6-2l EICAR 复检命中 → infected + 隔离", meta["scan_status"] == "infected" and meta["quarantined"] is True,
              f"scan_status={meta['scan_status']} quarantined={meta['quarantined']}")
        r = c.get(f"{BASE}/files/{fid_eicar}/content", headers=H)
        check("I6-2m 隔离文件禁止下载 403 FILE.QUARANTINED", r.status_code == 403 and "FILE.QUARANTINED" in r.text,
              f"{r.status_code} {r.text[:80]}")

    # ===== 投标全链 =====
    # 前置：中标商机（走 I0 立项 + 闸门置终态成本高——直接建线索→立项→报告归档置中标，复用既有链路）
    lr = c.post(f"{BASE}/leads", headers=H, json={"project_name": f"I6投标项目{TS}", "contact_name": "李工",
                                                  "contact_mobile": "13900001234", "tender_code": f"I6-{TS}"})
    lid = lr.json()["data"]["id"]
    est = c.post(f"{BASE}/leads/{lid}/establish", headers=H, json={"customer_name": f"I6业主{TS}"}).json()["data"]
    opp_id = int(est["opportunity"]["id"])
    # 阶段闸门：置 won 需三要素 + 报告；直接 sql 快捷准备（数据准备性质）
    sql(f"UPDATE crm_opportunity SET stage_code='won', end_type=1 WHERE id={opp_id} AND tenant_id={tid}")
    sql(f"UPDATE crm_opportunity SET tender_code='I6-{TS}' WHERE id={opp_id}")

    req = c.post(f"{BASE}/bid/requests", headers=H,
                 json={"opp_id": opp_id, "tender_name": f"I6幕墙工程招标{TS}", "tender_code": f"I6-{TS}"})
    ok = req.status_code == 201
    check("I6-3 销售发起申请 201（status=0）", ok and req.json()["data"]["status"] == 0, f"{req.status_code} {req.text[:100]}")
    rid = int(req.json()["data"]["id"])

    # 第二账号 = 投标部负责人
    GOV_EMAIL = f"i6_head_{TS}@e2e.cn"
    c.post(f"{BASE}/org/members", headers=H, json={"email": GOV_EMAIL, "realname": "投标负责人", "password": PASSWORD, "role_codes": ["bid_head"]})
    tok_head = c.post(f"{BASE}/auth/login", json={"email": GOV_EMAIL, "password": PASSWORD}).json()["data"]["access_token"]
    HH = hdr(tok_head, tid)

    r = c.post(f"{BASE}/bid/requests/{rid}/accept", headers=HH, json={})
    check("I6-3b 负责人受理（0→1）", r.status_code == 200 and r.json()["data"]["status"] == 1, f"{r.status_code} {r.text[:80]}")

    # 分配（负责人）：需要成员 user_id——用负责人自己
    mem = c.get(f"{BASE}/org/members", headers=HH).json()["data"]
    head_uid = next(int(m["user_id"]) for m in mem if m.get("email") == GOV_EMAIL)
    r = c.post(f"{BASE}/bid/requests/{rid}/assign", headers=HH, json={"members": [{"user_id": head_uid, "name": "投标负责人", "lead": True}]})
    check("I6-3c 分配投标人员（1→可调）", r.status_code == 200, f"{r.status_code} {r.text[:80]}")

    # 分册：技术标保存两版（版本链 P29）
    s1 = c.post(f"{BASE}/bid/requests/{rid}/sections", headers=HH,
                json={"section_type": 3, "content": "技术标第一版：幕墙系统选型单元式。"})
    s2 = c.post(f"{BASE}/bid/requests/{rid}/sections", headers=HH,
                json={"section_type": 3, "content": "技术标第二版：单元式+BIM 深化，工期 180 天。"})
    check("I6-4 分册保存（版本追加）", s1.status_code == 200 and s2.status_code == 200 and s2.json()["data"]["version"] == 2,
          f"{s1.status_code}/{s2.status_code} {s2.text[:80]}")
    r = c.get(f"{BASE}/bid/requests/{rid}/sections/3", headers=HH).json()["data"]
    check("I6-4b 版本链可回放（P29 对比数据源）", len(r) == 2 and r[0]["version"] == 2, f"n={len(r)}")

    # 报价：负责人录草稿 → 提交 → 销售（发起人）不可见未审定 → 审定通过 → 可见
    q = c.post(f"{BASE}/bid/requests/{rid}/quotes", headers=HH, json={"amount": 5200000, "note": "首版"})
    ok = q.status_code == 201
    qid = int(q.json()["data"]["id"]) if ok else 0
    check("I6-5 报价草稿 201（version=1）", ok and q.json()["data"]["version"] == 1, f"{q.status_code} {q.text[:80]}")
    r = c.post(f"{BASE}/bid/quotes/{qid}/submit", headers=HH)
    check("I6-5b 报价提交审定（0→1）", r.status_code == 200 and r.json()["data"]["status"] == 1, f"{r.status_code} {r.text[:80]}")
    SALES_EMAIL = f"i6_sales_{TS}@e2e.cn"
    c.post(f"{BASE}/org/members", headers=H, json={"email": SALES_EMAIL, "realname": "销售代表", "password": PASSWORD, "role_codes": ["sales_rep"]})
    tok_sales = c.post(f"{BASE}/auth/login", json={"email": SALES_EMAIL, "password": PASSWORD}).json()["data"]["access_token"]
    HS = hdr(tok_sales, tid)
    r_sales = c.get(f"{BASE}/bid/requests/{rid}", headers=HS)
    check("I6-5c 无关销售代表查申请详情 404（行级权限 IDOR 不可区分）", r_sales.status_code == 404,
          f"{r_sales.status_code} {r_sales.text[:80]}")
    # 发起投标申请 = 销售线且本人商机（PRD §3.2）。此前不校验归属：任何成员可对他人商机挂申请
    r = c.post(f"{BASE}/bid/requests", headers=HS, json={"opp_id": opp_id, "tender_name": f"他人商机不可挂申请{TS}"})
    check("I6-5f 销售代表对他人商机发起投标申请 404（商机归属行级校验）", r.status_code == 404,
          f"{r.status_code} {r.text[:80]}")
    r = c.post(f"{BASE}/bid/requests", headers=HH, json={"opp_id": opp_id, "tender_name": f"投标线不发起申请{TS}"})
    check("I6-5g 投标部负责人发起投标申请 403（投标线不发起，需 crm.write）",
          r.status_code == 403 and "PERM.DENIED" in r.text, f"{r.status_code} {r.text[:80]}")
    r = c.post(f"{BASE}/bid/quotes/{qid}/review", headers=HH, json={"decision": "approve"})
    check("I6-5d 负责人审定通过（1→2）", r.status_code == 200 and r.json()["data"]["status"] == 2, f"{r.status_code} {r.text[:80]}")
    det = c.get(f"{BASE}/bid/requests/{rid}", headers=H).json()["data"]
    check("I6-5e 审定后销售可见", any(x["status"] == 2 for x in det.get("quotes", [])), f"quotes={det.get('quotes')}")

    # 提交审定 → 打回必填理由 → 同步 CRM → 递交
    c.post(f"{BASE}/bid/requests/{rid}/submit", headers=HH)
    r = c.post(f"{BASE}/bid/requests/{rid}/decide", headers=HH, json={"decision": "reject", "reason": "  "})
    check("I6-6 打回必填理由", r.status_code in (409, 422), f"{r.status_code} {r.text[:80]}")
    c.post(f"{BASE}/bid/requests/{rid}/decide", headers=HH, json={"decision": "reject", "reason": "商务标需补报价说明"})
    c.post(f"{BASE}/bid/requests/{rid}/submit", headers=HH)
    r = c.post(f"{BASE}/bid/requests/{rid}/decide", headers=HH, json={"decision": "approve"})
    check("I6-6b 审定同步 CRM（2→3）", r.status_code == 200 and r.json()["data"]["status"] == 3, f"{r.status_code} {r.text[:80]}")
    opp_now = c.get(f"{BASE}/opportunities", headers=H).json()["data"]
    opp_amt = next((o.get("estimate_amount") for o in opp_now if int(o["id"]) == opp_id), None)
    check("I6-6c 审定报价回写商机金额", opp_amt == 5200000, f"estimate_amount={opp_amt}")
    # 递交属商机侧动作（PRD §3.2）：投标部负责人（非发起人）只读——此前 is_bid_head 也能递交
    det_head = c.get(f"{BASE}/bid/requests/{rid}", headers=HH).json()["data"]
    det_owner = c.get(f"{BASE}/bid/requests/{rid}", headers=H).json()["data"]
    check("I6-6d0a can_deliver 由服务端判定（负责人 false / 发起人 true）",
          det_head.get("can_deliver") is False and det_owner.get("can_deliver") is True,
          f"head={det_head.get('can_deliver')} owner={det_owner.get('can_deliver')}")
    r = c.post(f"{BASE}/bid/requests/{rid}/deliver", headers=HH)
    check("I6-6d0 投标部负责人（非发起人）递交被拒 403（投标线只读）", r.status_code == 403 and "PERM.DENIED" in r.text, f"{r.status_code} {r.text[:80]}")
    r = c.post(f"{BASE}/bid/requests/{rid}/deliver", headers=H)
    check("I6-6d 发起人递交（3→4）", r.status_code == 200 and r.json()["data"]["status"] == 4, f"{r.status_code} {r.text[:80]}")
    r = c.post(f"{BASE}/bid/requests/{rid}/decide", headers=HH, json={"decision": "approve"})
    check("I6-6e 终态后流转被拒（BID.STATE 409）", r.status_code == 409, f"{r.status_code} {r.text[:80]}")

    # 拒绝受理路径
    req2 = c.post(f"{BASE}/bid/requests", headers=H, json={"opp_id": opp_id, "tender_name": f"I6第二轮{TS}"}).json()["data"]
    r = c.post(f"{BASE}/bid/requests/{req2['id']}/close", headers=HH, json={"target": 20, "reason": "  "})
    check("I6-6f 拒绝受理必填理由", r.status_code in (409, 422), f"{r.status_code} {r.text[:80]}")

    # ===== 三库 + 资质到期（60/30 预警 + 〔R43〕） =====
    q1 = c.post(f"{BASE}/bid/qualify", headers=H, json={"qtype": 1, "name": "机电安装一级", "cert_type": "专业承包一级",
                                                        "expired_at": "2027-06-01T00:00:00Z"})
    check("I6-7 资质录入 201", q1.status_code == 201, f"{q1.status_code} {q1.text[:80]}")
    q2 = c.post(f"{BASE}/bid/qualify", headers=H, json={"qtype": 2, "name": "张工·建造师", "cert_type": "一级建造师",
                                                        "expired_at": "2026-12-15T00:00:00Z"})  # 23 天 → 30 天档
    c.post(f"{BASE}/bid/qualify", headers=H, json={"qtype": 1, "name": "过期资质", "expired_at": "2026-10-01T00:00:00Z"})
    r = c.get(f"{BASE}/bid/qualify", headers=H).json()["data"]
    check("I6-7b 资质列表含 valid 标记与预警档", any(x["warn_level"] == 30 for x in r) and any(not x["valid"] for x in r), str([(x["name"], x["valid"], x["warn_level"]) for x in r])[:160])
    r = c.get(f"{BASE}/bid/qualify?only_valid=true", headers=H).json()["data"]
    check("I6-7c 〔R43〕only_valid 过滤过期资质", all(x["valid"] for x in r) and len(r) == 2, f"n={len(r)}")

    # 规则作业触发（60/30 预警写时间线 + warned 去重）
    c.post(f"{BASE}/bid/performance", headers=H, json={"project_name": f"业绩A{TS}", "contract_amount": 8000000, "role": "总包"})
    c.post(f"{BASE}/bid/tech", headers=H, json={"title": "单元式幕墙系统方案", "category_path": "技术/幕墙"})
    c.post(f"{BASE}/bid/templates", headers=HH, json={"name": "技术标模板v1", "section_type": 3})
    r = c.get(f"{BASE}/bid/templates", headers=HH).json()["data"]
    check("I6-7d 三库/模板 CRUD", len(r) == 1 and r[0]["section_type"] == 3, f"n={len(r)}")
    # 三库编辑 = 管理员 + 被授权者（PRD §5.10 规则 6）。此前增改删无任何校验
    qid = q1.json()["data"]["id"]
    r = c.patch(f"{BASE}/bid/qualify/{qid}", headers=HS, json={"issuer": "越权修改"})
    check("I6-7f 三库编辑：销售代表 403", r.status_code == 403 and "PERM.DENIED" in r.text, f"{r.status_code} {r.text[:80]}")
    r = c.delete(f"{BASE}/bid/qualify/{qid}", headers=HS)
    check("I6-7f2 三库删除：销售代表 403", r.status_code == 403, f"{r.status_code} {r.text[:80]}")
    r = c.patch(f"{BASE}/bid/qualify/{qid}", headers=HH, json={"issuer": "省住建厅"})
    check("I6-7g 三库编辑：投标部负责人（被授权者）200", r.status_code == 200, f"{r.status_code} {r.text[:80]}")

    run_rules(tid)
    r = c.get(f"{BASE}/audit/logs?category=TIME&page_size=50", headers=H).json()
    # 预警时间线走 crm_activity——直接查资质 ext.warned
    warn_n = sql_q(f"SELECT count(*) FROM crm_activity WHERE tenant_id={tid} AND category='qualify_warning'")
    check("I6-7e 资质到期预警时间线（30 天档 1 条）", int(warn_n or 0) >= 1, f"qualify_warning={warn_n}")

    # ===== local_only 溢出断言（G2-4） =====
    c.post(f"{BASE}/flags/set", headers=H, json={"flag_key": "ff_local_only", "enabled": True})
    c.post(f"{BASE}/flags/set", headers=H, json={"flag_key": "ff_tools", "enabled": True})
    # 断言口径：本租户全部 llm_calls 都必须落在本地端点（非本地端点行数 = 0）。此前用
    # endpoint_id LIKE '%cloud%' 计数——端点登记表里没有云端点，该断言恒为 0；8c 则断言 >= 0，恒真
    NON_LOCAL = f"SELECT count(*) FROM llm_calls WHERE tenant_id={tid} AND endpoint_id <> 'ep_qwen3_8b_local_dev'"
    before = sql_q(NON_LOCAL)
    r = c.post(f"{BASE}/ai/copilot", headers=H, json={"text": "给客户建个任务：提交投标澄清问题清单，截止2026-12-01"})
    ok_code = r.status_code in (201, 503)  # LLM 在线 → 201（local 端点）；离线 → 503 LLM.UNAVAILABLE（也不落云）
    check("I6-8 local_only copilot 链路（201/503 均不落云）", ok_code, f"{r.status_code} {r.text[:100]}")
    after = sql_q(NON_LOCAL)
    check("I6-8b 非本地端点调用数 = 0（〔D44〕方向断言：全部调用落本地端点）",
          int(after or 0) == 0 and int(before or 0) == 0, f"before={before} after={after}")
    llm_local = sql_q(f"SELECT count(*) FROM llm_calls WHERE tenant_id={tid} AND endpoint_id='ep_qwen3_8b_local_dev'")
    body8 = (r.json().get("data") or {}) if r.status_code == 201 else {}
    if body8.get("classify_mode") == "llm":
        check("I6-8c LLM 实际被调用 → 本地端点记账 > 0", int(llm_local or 0) > 0, f"llm_calls(local)={llm_local}")
    else:
        check("I6-8c 未产生 LLM 调用（离线/关键词兜底）→ 本地记账 0 且无外发", int(llm_local or 0) == 0,
              f"classify={body8.get('classify_mode')} llm_calls(local)={llm_local}")

    # ===== 语音（挂起路径：无 ASR → pending_asr，不外发） =====
    # I6 批次 4：转写入队走 ff_asr 门控（默认关）+ file_id 字符串契约
    c.post(f"{BASE}/flags/set", headers=H, json={"flag_key": "ff_asr", "enabled": True})
    # PRD §8.1 C3：语音转写属个人信息处理，须先取得单独同意（服务端未同意即拒）
    c.post(f"{BASE}/auth/consents/asr/grant", headers=H)
    v = c.post(f"{BASE}/files", headers=H, files={"file": ("visit.wav", wav_bytes(1), "audio/wav")},
               data={"purpose": "voice"})
    ok = v.status_code == 201
    check("I6-9 语音上传 201", ok, f"{v.status_code} {v.text[:100]}")
    if ok:
        fid = v.json()["data"]["file_id"]
        r = c.post(f"{BASE}/ai/voice/transcribe", headers=H, json={"file_id": str(fid)})
        check("I6-9b 转写任务入队 202", r.status_code == 202, f"{r.status_code} {r.text[:80]}")

    c.post(f"{BASE}/flags/set", headers=H, json={"flag_key": "ff_local_only", "enabled": False})

    # ===== 招标解析抽取（file-worker：解析 + LLM 五要素 + 原文回指；验收 ≥80% 链路打通） =====
    tender_txt = (
        "XX市会展中心幕墙工程招标公告\n"
        "项目名称：XX市会展中心幕墙工程（二期）\n"
        "投标截止时间为 2026-12-20 17:00:00，逾期送达不予受理。\n"
        "资质要求：机电安装工程专业承包一级资质；安全生产许可证有效；项目负责人持一级注册建造师证书。\n"
        "评分办法：综合评分法，技术标 55 分，商务标 25 分，价格分 20 分。\n"
        "投标保证金：人民币壹佰万元整（1000000 元），须从基本账户转出。\n")
    r = c.post(f"{BASE}/files", headers=H, files={"file": (f"tender_{TS}.txt", tender_txt.encode(), "text/plain")},
               data={"purpose": "tender"})
    fid = int(r.json()["data"]["file_id"])
    r = c.post(f"{BASE}/bid/docs", headers=H, json={"file_id": str(fid), "type": 1, "request_id": str(rid)})
    check("I6-10 招标文件登记 + 解析入队 201", r.status_code == 201, f"{r.status_code} {r.text[:100]}")
    doc_id = r.json()["data"]["id"]
    # 行级可见性：无关成员按 ID 读抽取结果 / 触发重解析（消耗 LLM）均不可
    r = c.get(f"{BASE}/bid/docs/{doc_id}", headers=HS)
    check("I6-10g 无关成员按 ID 读招标文档解析结果 404", r.status_code == 404, f"{r.status_code} {r.text[:80]}")
    r = c.post(f"{BASE}/bid/docs/{doc_id}/reparse", headers=HS)
    check("I6-10h 无关成员触发重解析 404", r.status_code == 404, f"{r.status_code} {r.text[:80]}")
    r = c.post(f"{BASE}/bid/docs/{doc_id}/reparse", headers=H)
    check("I6-10h2 解析进行中重复触发重解析 409 BID.STATE", r.status_code == 409 and "BID.STATE" in r.text,
          f"{r.status_code} {r.text[:80]}")
    t_sales = c.get(f"{BASE}/bid/tendering", headers=HS).json()["data"]
    t_head = c.get(f"{BASE}/bid/tendering", headers=HH).json()["data"]
    check("I6-10i /bid/tendering 行级过滤（无关销售看不到他人申请）",
          all(x["id"] != str(rid) for x in t_sales["requests"]) and any(x["id"] == str(rid) for x in t_head["requests"]),
          f"sales={len(t_sales['requests'])} head={len(t_head['requests'])}")
    # 导出：业务拒绝必须是可读的错误码（修复前直接抛 BidError → 500）
    # 在途唯一：req2（I6-6f 拒绝未填理由 → 仍为待受理 0）尚在进行中，同商机再发起须是可读的 409
    r = c.post(f"{BASE}/bid/requests", headers=H, json={"opp_id": opp_id, "tender_name": f"I6在途唯一{TS}"})
    check("I6-11a 同商机在途唯一：重复发起 409 BID.STATE（修复前 IntegrityError → 500）",
          r.status_code == 409 and "BID.STATE" in r.text, f"{r.status_code} {r.text[:90]}")
    r = c.post(f"{BASE}/bid/requests/{req2['id']}/export-pdf", headers=H)
    check("I6-11 待受理申请导出 → 409 BID.STATE（修复前 500）", r.status_code == 409 and "BID.STATE" in r.text,
          f"{r.status_code} {r.text[:80]}")
    r = c.post(f"{BASE}/bid/requests/{rid}/export-pdf", headers=H)
    check("I6-11b 已递交申请导出标书 PDF 200", r.status_code == 200 and "file_id" in r.text, f"{r.status_code} {r.text[:100]}")
    # 轮询解析结果（LLM 在线 ≤60s；离线 → human_review 转人工兜底，同样为合格行为）
    extract, low = None, None
    for _ in range(24):
        time.sleep(5)
        det = c.get(f"{BASE}/bid/requests/{rid}", headers=H).json().get("data") or {}
        extract = det.get("tender_extract")
        low = det.get("parse_low_confidence")
        if extract:
            break
    if extract and not extract.get("human_review"):
        pn = extract.get("project_name") or ""
        check("I6-10b 抽取·项目名称（原文回指）", "会展中心" in str(pn), f"project_name={pn}")
        check("I6-10c 抽取·截止时间", "2026-12-20" in str(extract.get("deadline")), f"deadline={extract.get('deadline')}")
        check("I6-10d 抽取·保证金 100 万", str(extract.get("earnest_money")).find("1000000") >= 0 or extract.get("earnest_money") == 1000000,
              f"earnest_money={extract.get('earnest_money')}")
        check("I6-10e 抽取·资质/评分点非空", bool(extract.get("qualifications")) and bool(extract.get("score_points")),
              f"qual={extract.get('qualifications')}\nscore={extract.get('score_points')}")
        check("I6-10f citations 原文回指非空", bool(extract.get("citations")), f"citations={len(extract.get('citations') or [])}")
    else:
        check("I6-10b 解析转人工兜底（LLM 离线/扫描件）——降级路径合格",
              extract is not None and (extract.get("human_review") or low == 1), f"extract={str(extract)[:120]}")

    fails = [x for x in results if not x[1]]
    print(f"\n===== I6 E2E：{len(results) - len(fails)}/{len(results)} 通过 =====")
    for name, _, detail in fails:
        print(f"  [FAIL] {name} —— {detail}")
    return 1 if fails else 0


def sql_q(q: str) -> str | None:
    import subprocess
    p = subprocess.run(["docker", "exec", "novacrm-postgres", "psql", "-U", "novacrm_owner", "-d", "novacrm",
                        "-t", "-A", "-c", q], capture_output=True, text=True)
    return p.stdout.strip() or None


def run_rules(tid: int) -> None:
    """规则作业手动触发（api 容器内执行 run_all_rules——复用 demo.sh 模式）。"""
    import subprocess
    code = f"""
import asyncio, rules
from infra.db import tenant_session  # I7 RLS：规则作业须带租户上下文
from rules.engine import run_all_rules
async def main():
    async with tenant_session({tid}) as session:
        rs = await run_all_rules(session, {tid})
        print([(r.rule_code, r.affected) for r in rs])
asyncio.run(main())
"""
    subprocess.run(["docker", "exec", "novacrm-api", "python", "-c", code], capture_output=True, text=True)


if __name__ == "__main__":
    sys.exit(main())
