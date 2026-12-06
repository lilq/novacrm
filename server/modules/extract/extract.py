"""文档结构化抽取（C-R05；设计 v2.2 §5.8 前四项：导入列映射/合同/发票/资质业绩）。

流程：docparse 版面解析（C-R04）→ LLM 结构化抽取（doc.extract SKILL）→ 代码校验
（金额算术与校验位——设计验收「金额与校验位由代码校验」〔R3〕算术归规则）→
置信 = 已填字段占比 × 校验通过：≥0.8 → 预填草案（人确认提交 = CW）；<0.8 → 待审。
落点：草案落 ai_derived（kind=extract.{kind}，由组装层写）+ 返回 fields 供前端预填——
**本模块不直接建业务对象**（合同/发票/资质创建走既有 REST，人确认后提交）。
本模块不 import ai/（分层约束）：skill body 与派生层写入由 api/worker 组装层完成。
"""
from __future__ import annotations

import re
from datetime import UTC, datetime

from infra.llm_gateway import chat_completion
from infra.llm_json import parse_json_object

ROUTE_KEY = "*.evaluate"  # 快档：结构化抽取小输出
AGENT_ID = "a4_intel"
CONFIDENCE_THRESHOLD = 0.8  # 低置信进待审（设计 §5.8 资质行「低置信进待审」）

# 各对象的抽取 schema（中文口径——给模型的字段说明；代码校验器据此逐字段核对）
SCHEMAS: dict[str, dict[str, str]] = {
    "contract": {
        "name": "合同名称",
        "party_a": "甲方（发包方）名称",
        "party_b": "乙方（承包方）名称",
        "money": "合同金额（元，纯数字）",
        "sign_date": "签订日期（YYYY-MM-DD）",
        "payment_plan": "回款计划期次数组 [{\"name\": \"期次\", \"ratio\": 比例小数, \"amount\": 金额, \"due\": \"YYYY-MM-DD\"}]（无则空数组）",
    },
    "invoice": {
        "title": "发票抬头（购买方名称）",
        "tax_number": "购买方纳税人识别号",
        "invoice_number": "发票号码（数字）",
        "invoice_date": "开票日期（YYYY-MM-DD）",
        "amount": "金额（不含税，元）",
        "tax_amount": "税额（元）",
        "tax_rate": "税率（小数，如 0.13）",
        "total": "价税合计（元）",
    },
    "qualify": {
        "name": "证书/资质名称",
        "cert_type": "资质类型（如 机电安装工程专业承包）",
        "cert_level": "等级（如 一级/二级）",
        "issuer": "发证机关",
        "cert_no": "证书编号",
        "expired_at": "有效期至（YYYY-MM-DD）",
    },
    "performance": {
        "project_name": "业绩项目名称",
        "customer_name": "业主/客户名称",
        "contract_amount": "合同金额（元）",
        "completed_at": "完工/验收日期（YYYY-MM-DD）",
    },
}

_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_DATE_CN_RE = re.compile(r"(\d{4})年(\d{1,2})月(\d{1,2})日?")
_NUM_RE = re.compile(r"^-?\d+(\.\d+)?$")
TAX_RATES = {0.01, 0.015, 0.03, 0.05, 0.06, 0.09, 0.13}


def _num(v) -> float | None:
    """金额解析（纯数字；「元」/千分位/空白已由归一层去除）。"""
    if v is None:
        return None
    s = str(v).replace(",", "").replace("，", "").replace("元", "").replace("¥", "").replace("￥", "").strip()
    return float(s) if _NUM_RE.match(s) else None


def _date(v) -> str | None:
    s = str(v or "").strip()
    m = _DATE_CN_RE.search(s)
    if m:
        s = f"{m.group(1)}-{int(m.group(2)):02d}-{int(m.group(3)):02d}"
    else:
        s = s[:10].replace("/", "-").replace(".", "-")
    return s if _DATE_RE.match(s) else None


def verify_fields(kind: str, fields: dict) -> list[dict]:
    """代码校验器（每对象一条或数条确定性校验；返回 [{name, ok, detail}]）。

    验收口径「金额与校验位由代码校验」：金额可解析为数字、发票号位数、税率枚举、
    价税合计 = 金额 + 税额（±0.01）、回款期次合计 ≈ 合同额（±1%）。"""
    checks: list[dict] = []

    def add(name: str, ok: bool, detail: str = "") -> None:
        checks.append({"name": name, "ok": bool(ok), "detail": detail})

    if kind == "contract":
        money = _num(fields.get("money"))
        add("money_numeric", money is not None, "合同金额须为数字")
        plan = fields.get("payment_plan") or []
        if isinstance(plan, list) and plan and money:
            total = sum(_num(p.get("amount")) or 0 for p in plan if isinstance(p, dict))
            add("plan_sum_matches", abs(total - money) <= max(money * 0.01, 0.01),
                f"期次合计 {total} vs 合同额 {money}")
        elif isinstance(plan, list) and plan:
            add("plan_sum_matches", False, "金额不可解析，无法核对期次合计")
    elif kind == "invoice":
        no = str(fields.get("invoice_number") or "").strip()
        add("invoice_number_digits", no.isdigit() and 8 <= len(no) <= 20,
            f"发票号 {no[:20]} 应为 8–20 位数字（数电票 20 位/老版专票 8 位）")
        rate = _num(fields.get("tax_rate"))
        add("tax_rate_enum", rate is None or (rate / 100 if rate and rate > 1 else rate) in TAX_RATES,
            f"税率 {fields.get('tax_rate')} 须为法定档")
        amount, tax, total = _num(fields.get("amount")), _num(fields.get("tax_amount")), _num(fields.get("total"))
        if None not in (amount, tax, total):
            add("total_equals_amount_plus_tax", abs(total - (amount + tax)) <= 0.01,
                f"价税合计 {total} vs 金额+税额 {amount + tax}")
        else:
            add("total_equals_amount_plus_tax", False, "金额/税额/合计存在不可解析项")
    elif kind == "qualify":
        exp = _date(fields.get("expired_at"))
        add("expired_at_iso", exp is not None, "有效期须为 YYYY-MM-DD")
        add("expired_at_future", bool(exp) and exp > datetime.now(UTC).date().isoformat(),
            f"有效期 {exp} 已过期——录入仍可但将进入到期预警")
        add("name_present", bool(str(fields.get("name") or "").strip()))
    elif kind == "performance":
        add("project_present", bool(str(fields.get("project_name") or "").strip()))
        amt = _num(fields.get("contract_amount"))
        add("amount_numeric", amt is not None or fields.get("contract_amount") in (None, ""), "合同额须为数字")
    return checks


def _fill_ratio(kind: str, fields: dict) -> float:
    """已填字段占比（除 payment_plan/considerations 类列表字段）。"""
    keys = [k for k in SCHEMAS[kind] if k != "payment_plan"]
    filled = sum(1 for k in keys if str(fields.get(k) or "").strip() not in ("", "None", "null"))
    return filled / len(keys) if keys else 0.0


def evidence_grounded_ratio(kind: str, fields: dict) -> float:
    """已填字段中带「逐字回指证据」的比例（payment_plan 为列表，逐期证据不参与）。"""
    non_empty = [k for k in SCHEMAS[kind]
                 if k != "payment_plan" and fields.get(k) not in (None, "", "None")]
    if not non_empty:
        return 1.0
    grounded = [k for k in non_empty if fields.get(f"{k}_evidence")]
    return round(len(grounded) / len(non_empty), 3)


def compute_confidence(kind: str, fields: dict, checks: list[dict], fill: float) -> tuple[float, float]:
    """置信度 = 字段齐全度 × 证据接地率 × 校验通过系数（〔R30〕代码计算，不采信模型自报）。

    返回 (confidence, evidence_ratio)；evidence_ratio 同时回给前端，低接地率可在待审界面解释。
    """
    all_ok = all(c["ok"] for c in checks) if checks else True
    evidence_ratio = evidence_grounded_ratio(kind, fields)
    confidence = round(fill * evidence_ratio * (1.0 if all_ok else 0.5), 3)
    return confidence, evidence_ratio


def build_prompt(kind: str, text: str, skill_body: str | None) -> tuple[str, str]:
    """(system, user)——skill body 为 system 骨架 + schema 注入；无 skill 时内联兜底。"""
    fields_desc = "\n".join(f"- {k}: {d}" for k, d in SCHEMAS[kind].items())
    system = skill_body or (
        "你是票据与合同文件的严格结构化抽取器：只输出 JSON；每个字段附 evidence（原文逐字片段≤50字）；"
        "原文没有的字段填 null——不编造（forbid_claim_without_grounding）。")
    user = (f"从下面的文档文本抽取【{kind}】字段，严格输出 JSON：\n"
            "{\n" + ",\n".join(f'  "{k}": {{"value": ..., "evidence": "..."}}' for k in SCHEMAS[kind]) + "\n}\n"
            f"字段口径：\n{fields_desc}\n\n"
            f"文档文本：\n{text[:6000]}")
    return system, user


def normalize_fields(kind: str, parsed: dict, text: str) -> tuple[dict, list[dict], int]:
    """模型输出 → 归一字段 + 逐字 evidence 校验（不合格 evidence 置 null 并计数）。"""
    fields, dropped = {}, 0
    for k in SCHEMAS[kind]:
        it = parsed.get(k)
        if not isinstance(it, dict):
            fields[k] = None
            continue
        raw = it.get("value")
        q = str(it.get("evidence") or "").strip()
        verified = bool(q) and q in text
        if not verified and q:
            dropped += 1
        if k == "money" or k in ("amount", "tax_amount", "total", "contract_amount"):
            fields[k] = _num(raw)
        elif k in ("sign_date", "invoice_date", "expired_at", "completed_at"):
            fields[k] = _date(raw)
        elif k == "tax_rate":
            r = _num(raw)
            fields[k] = (r / 100 if r and r > 1 else r)
        elif k == "payment_plan":
            plan = raw if isinstance(raw, list) else []
            fields[k] = [{"name": str(p.get("name") or "")[:64], "ratio": _num(p.get("ratio")),
                          "amount": _num(p.get("amount")), "due": _date(p.get("due"))}
                         for p in plan if isinstance(p, dict)][:12]
        else:
            fields[k] = (str(raw).strip()[:255] if raw is not None and str(raw).strip().lower() != "null" else None)
        fields[f"{k}_evidence"] = (q[:80] if verified else None)
    return fields, [], dropped


async def run_extract(session, tenant_id: int, kind: str, text: str, *,
                      skill_body: str | None = None, skill_version: str = "v1",
                      skill_data_class: int | None = None) -> dict:
    """主入口：LLM 抽取 → 归一 + 证据校验 → 代码校验器 → 置信与待审判定。

    text 由调用方经 docparse 解析得到（本模块不重复解析；C-R04 交付的解析层在前）。"""
    if kind not in SCHEMAS:
        raise ValueError(f"kind {kind} 不在抽取清单：{sorted(SCHEMAS)}")
    system, user = build_prompt(kind, text, skill_body)
    result = await chat_completion(tenant_id=tenant_id, route_key=ROUTE_KEY, agent_id=AGENT_ID,
                                   skill_version=skill_version, system=system, user_content=user,
                                   response_json=True, max_tokens=1600, temperature=0.1,
                                   call_data_class=skill_data_class,
                                   state_truncated=len(text) > 6000)  # 〔MM45〕超长截断留痕
    parsed = parse_json_object(result.content)
    if parsed is None:
        raise ValueError("抽取输出不是合法 JSON")
    fields, _evids, dropped = normalize_fields(kind, parsed, text)
    checks = verify_fields(kind, fields)
    fill = _fill_ratio(kind, fields)
    # 〔R30〕置信度 = 字段齐全度 × 证据接地率 × 校验通过系数：
    # 证据未逐字命中的字段（凭记忆编造/改写）此前只计数、不影响置信，低质量抽取仍可能 ≥0.8
    # 直接进入预填；现在接地率进入分母，未接地越多越可能落到待审（review=true）。
    confidence, evidence_ratio = compute_confidence(kind, fields, checks, fill)
    review = confidence < CONFIDENCE_THRESHOLD  # 低置信进待审（§5.8）
    return {"kind": kind, "fields": fields, "checks": checks, "confidence": confidence,
            "review": review, "evidence_dropped": dropped,
            "evidence_grounded": evidence_ratio,
            "model": result.model, "usage": {"tokens_in": result.tokens_in, "tokens_out": result.tokens_out}}


# ── 线索导入列映射建议（确定性：表头别名表——规则可做的不调模型〔§5.0〕）──

HEADER_ALIASES: dict[str, list[str]] = {
    "project_name": ["项目名称", "工程名称", "项目", "名称", "project"],
    "customer_name": ["客户名称", "业主", "建设单位", "甲方", "客户"],
    "intent_amount": ["意向金额", "金额", "预估金额", "投资额", "合同额", "金额（万元）"],
    "region": ["地区", "区域", "所在地", "城市", "省份"],
    "contact_name": ["联系人", "姓名", "联系方式人", "对接人"],
    "contact_phone": ["电话", "手机", "联系电话", "联系方式", "mobile"],
    "tender_code": ["招标编号", "标书编号", "招标代码", "编号"],
    "source_desc": ["来源", "渠道", "信息来源", "来源说明"],
}


def map_columns(headers: list[str]) -> dict:
    """Excel 列头 → 标准字段映射建议（别名精确 + 包含匹配，确定性；未匹配列原样返回）。

    非模板文件的直接字段抽取（LLM 兜底）不在本函数——列映射是规则可做的判断〔§5.0 准则〕。"""
    mapping, unmatched = {}, []
    for h in headers:
        hs = str(h).strip()
        hit = None
        for field, names in HEADER_ALIASES.items():
            if hs == hs and any(hs == n or (len(n) >= 2 and n in hs) for n in names):
                if field not in mapping:  # 首个命中优先（同字段多列不覆盖）
                    hit = field
                    break
        if hit:
            mapping[hs] = hit
        else:
            unmatched.append(hs)
    return {"mapping": mapping, "unmatched": unmatched,
            "coverage": round(len(mapping) / len(headers), 3) if headers else 0.0}


__all__ = ["SCHEMAS", "verify_fields", "run_extract", "map_columns", "normalize_fields",
           "evidence_grounded_ratio", "compute_confidence", "CONFIDENCE_THRESHOLD"]
