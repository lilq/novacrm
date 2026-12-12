"""性能合成数据集（PERF_DESIGN §6〔P7〕；SEED=42 幂等，重复执行 golden 逐字节一致）。

三件套（迁移自课程合成数据集方法论，实现为本仓重写）：
1. **生成**：固定 SEED 的确定性生成器；CRM 直插 DB（与 scripts/seed.py 同模式），
   KB 经 modules.kb.ingest_document（向量/tsv 由服务层承载，嵌入后端缺失时如实记录
   pending_embed 并继续——golden 输出与嵌入成功与否解耦）；
2. **黄金判定字段**：每条数据带 expected_facts / expected_flow / expected_branch，
   判定器（tests/perf/judge.py + tools/perf/lib/judge.js）只认这些字段；
3. **物理数据档**：reference / lead100 / lead10k / lead100k / kb10 / kb100 / combined10k——
   「数据量」成为压测变量，档位与 PRD SLA 绑定（列表 <500ms / 详情 <800ms @ 1 万条，
   server/scripts/perf_check.py 口径的显式化）。

影子租户（§6.2）：每档一个独立租户 `PERF影子租户(<tier>)` + 专属账号
`perf-<tier>@nova.cn`——k6 侧 PERF_EMAIL 按档注入；压测数据绝不落业务租户。

用法（容器内）：
  docker exec novacrm-api python scripts/seed_perf.py --tier reference
  docker exec novacrm-api python scripts/seed_perf.py --tier lead10k --force   # 重置该档
  docker exec novacrm-api python scripts/seed_perf.py --precheck --tier reference
  docker exec novacrm-api python scripts/seed_perf.py --replay                 # 判定器幂等回放
golden 落盘：deploy/perf/datasets/<tier>/*.jsonl + deploy/perf/source-manifest.json（SHA-256）。
"""
from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import os
import random
import sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from sqlalchemy import delete, func, select  # noqa: E402

from infra.db import get_session_factory  # noqa: E402
from infra.security import hash_password  # noqa: E402
from infra.snowflake import new_id  # noqa: E402
from modules.crm.models import CrmLead  # noqa: E402
from modules.identity.models import (  # noqa: E402
    SysFeatureFlag, SysMembership, SysMembershipRole, SysRole, SysTenant, SysUser,
)
from modules.identity.service import seed_builtin_roles, seed_default_stage_template  # noqa: E402

# AI 面压测所需租户级开关（ai-kb/ai-copilot/ai-nl2sql/bid stage 的业务前置；
# 缺任一则对应面 403——那是「权限正确」但压不到业务，seed 期一次性开齐）
PERF_FLAGS = ("ff_rag", "ff_tools", "ff_nl2sql", "ff_bid")

SEED = 42
SCHEMA_VERSION = "nova-perf-dataset/v1"
REPO = Path(__file__).resolve().parents[2]  # server/..
# golden 根目录可覆盖（容器内 repo 根未挂载时指向宿主可达路径或容器层暂存；指纹按档块
# 规范化 SHA-256 计算，宿主/容器内容一致即指纹一致——SEED 确定性保证）
PERF_ROOT = Path(os.environ.get("NOVA_PERF_DATA_ROOT") or (REPO / "deploy" / "perf"))
DATASETS_DIR = PERF_ROOT / "datasets"
MANIFEST_PATH = PERF_ROOT / "source-manifest.json"

# 物理数据档（PERF_DESIGN §6.1.3）：数据量 = 压测变量
TIERS: dict[str, dict] = {
    "reference":   {"leads": 100, "kb": 10,  "heavy": False, "note": "CI 门禁快档（make release-gate 默认）"},
    "lead100":     {"leads": 100, "kb": 10,  "heavy": False},
    "lead10k":     {"leads": 10000, "kb": 10, "heavy": False, "note": "PRD SLA 显式档（1 万条）"},
    "lead100k":    {"leads": 100000, "kb": 10, "heavy": True,  "note": "容量上限探测（--allow-heavy）"},
    "kb10":        {"leads": 0, "kb": 10,  "heavy": False},
    "kb100":       {"leads": 0, "kb": 100, "heavy": False},
    "combined10k": {"leads": 10000, "kb": 100, "heavy": False, "note": "混合最接近真实"},
}

# 黄金分支分布（业务对象 × 分支，比例迁移课程合成集：标准为主 + 各类边界分支）
BRANCHES = [
    ("standard", 0.60), ("complex", 0.15), ("abnormal", 0.10),
    ("fuzzy", 0.08), ("concurrent", 0.05), ("longtail", 0.02),
]
PROJECT_TYPES = ["市政道路", "房建总包", "装修装饰", "机电安装", "园林景观", "桥梁工程", "管网改造"]
INDUSTRIES = ["智能制造", "数字经济", "现代服务", "新能源"]

# KB 黄金文档模板（expected_refs：ai-kb stage 判定的引用比对锚）
KB_TEMPLATES = [
    ("kb_gonghai_rules", "客户公海回收规则", "线索超过 30 天未跟进自动回收进公海；公海线索领取后 7 天内必须建立跟进记录，否则再次回收。"),
    ("kb_stage_advance", "商机阶段推进要求", "商机推进到投标阶段必须上传招标文件；推进到合同阶段必须完成审批链，系统保留每次推进的操作留痕。"),
    ("kb_bid_permission", "投标申请权限说明", "投标申请由销售线发起，投标线不发起；发起人必须是商机归属人或租户管理员，撞单待仲裁商机禁止发起投标。"),
    ("kb_contract_flow", "合同签订流程", "合同起草后进入审批链，审批通过生成用印申请；回款计划按里程碑分期，逾期由催收模块自动提醒。"),
    ("kb_lead_assign", "线索分配规则", "新线索按区域与行业路由到对应销售组；无人认领 2 小时后自动进公海池；分配记录全部留痕可追溯。"),
    ("kb_visit_rules", "拜访与外勤要求", "外勤拜访必须签到打卡，轨迹按日分区存储；仅对已授权成员采集轨迹，保留 90 天。"),
    ("kb_quote_policy", "报价政策", "标准折扣上限 15%，超出需商务审批；报价单金额含税口径，与投标报价提示共用同一算术源。"),
    ("kb_data_class", "数据密级说明", "客户联系方式属于 L3 密级，导出需要审计；AI 上下文装配对 L3 以上字段默认脱敏，禁止原文进入模型。"),
    ("kb_undo_window", "AI 动作撤销窗口", "自动写入的动作在 72 小时内可撤销，撤销需填写原因；超窗动作进入审计归档不可撤销。"),
    ("kb_receivables", "回款催收规则", "回款逾期 7 天生成催收任务，30 天升级到经理；催收话术从知识库引用，禁止承诺未经审批的减免。"),
]


def pick_branch(rng: random.Random, i: int) -> str:
    """黄金分支（确定性：先按比例边界分配，余数归 standard）。"""
    acc = 0.0
    x = rng.random()
    for name, p in BRANCHES:
        acc += p
        if x < acc:
            return name
    return "standard"


def gen_leads(rng: random.Random, tier: str, count: int) -> list[dict]:
    """确定性生成 lead 黄金行（不含 DB id——幂等输出与雪花 id 解耦）。"""
    rows = []
    for i in range(count):
        branch = pick_branch(rng, i)
        ptype = PROJECT_TYPES[rng.randrange(len(PROJECT_TYPES))]
        industry = INDUSTRIES[rng.randrange(len(INDUSTRIES))]
        amount = round(rng.random() * 9_000_000 + 100_000, 2) if branch != "abnormal" else None
        status = {"standard": 0, "complex": 1, "abnormal": 3, "fuzzy": 0,
                  "concurrent": 1, "longtail": 2}[branch]
        project_name = f"{ptype}-{industry}-{i:06d}-压测"
        rows.append({
            "lead_unique_code": f"PF{tier[:6].upper()}{i:06d}",
            "project_name": project_name,
            "industry": industry,
            "project_type": ptype,
            "intent_amount": amount,
            "branch": branch,
            "expected_facts": {"project_name": project_name, "industry": industry, "status": status},
            "expected_flow": ["list", "detail", "establish"],
            "expected_branch": branch,
        })
    return rows


def gen_kb(rng: random.Random, count: int) -> list[dict]:
    """确定性生成 KB 黄金文档（模板 × 序号变体；expected_queries 对齐 ai-kb stage 问题集）。"""
    docs = []
    for i in range(count):
        key, base_title, base = KB_TEMPLATES[i % len(KB_TEMPLATES)]
        variant = i // len(KB_TEMPLATES)
        title = f"{base_title}{'（v%d）' % (variant + 1) if variant else ''}"
        content = base + (f"（第 {variant + 1} 版本：本档用于 kb{count} 数据档压测，内容按序号变体扩充。"
                          f"补充条款：本项目类型为 {PROJECT_TYPES[i % len(PROJECT_TYPES)]}，"
                          f"行业为 {INDUSTRIES[i % len(INDUSTRIES)]}，适用档位 {count}。" * (1 + variant))
        docs.append({
            "doc_key": f"{key}-{i:04d}",
            "title": title,
            "space_key": "corp_manual",
            "content": content,
            "content_sha": hashlib.sha256(content.encode()).hexdigest(),
            "expected_queries": [q for q, t in KB_QUERY_MAP if key in t],
            "expected_facts": {"title": title},
        })
    return docs


KB_QUERY_MAP = [
    ("客户公海的回收规则是什么", ("kb_gonghai_rules",)),
    ("商机阶段推进有哪些要求", ("kb_stage_advance",)),
    ("投标申请需要哪些权限", ("kb_bid_permission",)),
    ("合同的签订流程", ("kb_contract_flow",)),
    ("线索分配规则", ("kb_lead_assign",)),
    ("外勤拜访轨迹的采集要求", ("kb_visit_rules",)),
    ("报价折扣上限", ("kb_quote_policy",)),
    ("数据密级与导出", ("kb_data_class",)),
    ("AI 动作撤销窗口", ("kb_undo_window",)),
    ("回款逾期怎么处理", ("kb_receivables",)),
]


def write_golden(tier: str, leads: list[dict], docs: list[dict]) -> dict:
    """golden 逐字节一致落盘（jsonl + ensure_ascii=False + 排序键），返回文件 sha256 表。"""
    tier_dir = DATASETS_DIR / tier
    tier_dir.mkdir(parents=True, exist_ok=True)
    hashes: dict[str, str] = {}
    for name, rows in (("leads.jsonl", leads), ("kb.jsonl", docs)):
        p = tier_dir / name
        body = "".join(json.dumps(r, ensure_ascii=False, sort_keys=True) + "\n" for r in rows)
        p.write_text(body, encoding="utf-8")
        hashes[name] = hashlib.sha256(body.encode()).hexdigest()
    return hashes


def update_manifest(tier: str, hashes: dict[str, str], lead_count: int, kb_count: int) -> None:
    """source-manifest.json（verify-run.py 数据档指纹的事实源；无时间戳字段——保字节稳定）。"""
    manifest: dict = {"schema": SCHEMA_VERSION, "seed": SEED, "tiers": {}}
    if MANIFEST_PATH.exists():
        try:
            manifest = json.loads(MANIFEST_PATH.read_text())
        except ValueError:
            pass
    manifest.setdefault("tiers", {})[tier] = {
        "params": {"leads": lead_count, "kb": kb_count, "seed": SEED},
        "files": hashes,
        "schema": SCHEMA_VERSION,
    }
    MANIFEST_PATH.parent.mkdir(parents=True, exist_ok=True)
    MANIFEST_PATH.write_text(json.dumps(manifest, ensure_ascii=False, sort_keys=True, indent=2))


async def ensure_shadow_tenant(session, tier: str) -> tuple[int, int]:
    """影子租户 + 专属账号（幂等：按租户名/邮箱查重）。返回 (tenant_id, user_id)。"""
    tenant_name = f"PERF影子租户({tier})"
    email = f"perf-{tier}@nova.cn"
    tenant = (await session.execute(select(SysTenant).where(SysTenant.name == tenant_name))).scalar_one_or_none()
    if tenant is None:
        tenant = SysTenant(id=new_id(), name=tenant_name, type=1, status=1, creator_id=0, creator_name="seed_perf")
        session.add(tenant)
        await session.flush()
        user = SysUser(id=new_id(), email=email, password_hash=hash_password("PerfPass1234"),
                       realname="压测账号", creator_id=0, creator_name="seed_perf")
        ms = SysMembership(id=new_id(), tenant_id=tenant.id, user_id=user.id, status=1, creator_id=0, creator_name="seed_perf")
        session.add_all([user, ms])
        await session.flush()
        await seed_builtin_roles(session, tenant.id)
        await seed_default_stage_template(session, tenant.id)
        admin_role = (await session.execute(select(SysRole).where(
            SysRole.tenant_id == tenant.id, SysRole.code == "tenant_admin"))).scalar_one()
        session.add(SysMembershipRole(id=new_id(), tenant_id=tenant.id, membership_id=ms.id,
                                      role_id=admin_role.id, creator_id=0, creator_name="seed_perf"))
        for key in PERF_FLAGS:
            session.add(SysFeatureFlag(id=new_id(), tenant_id=tenant.id, flag_key=key,
                                       enabled=True, updated_by=0))
        await session.commit()
        print(f"seed_perf: tenant={tenant.id}({tenant_name}) user={email}/PerfPass1234 flags={PERF_FLAGS}")
    else:
        user = (await session.execute(select(SysUser).where(SysUser.email == email))).scalar_one_or_none()
        print(f"seed_perf: 影子租户已存在 tenant={tenant.id} user={email}")
    return tenant.id, user.id


async def insert_leads(session, tenant_id: int, user_id: int, tier: str, rows: list[dict],
                       force: bool = False) -> int:
    """直插 CRM 线索（seed.py 同模式；--force 先清档——压测累积的写链数据一并清掉）。"""
    existing = (await session.execute(select(func.count()).select_from(CrmLead).where(
        CrmLead.tenant_id == tenant_id, CrmLead.deleted_at.is_(None)))).scalar_one()
    if existing and (force or existing >= len(rows)):
        await session.execute(delete(CrmLead).where(CrmLead.tenant_id == tenant_id))
        await session.flush()
        if not force:
            print(f"seed_perf: {tier} 清掉 {existing} 条旧线索后按档重灌")
    elif existing:
        print(f"seed_perf: {tier} 已有 {existing} 条线索（少于档位 {len(rows)}），补灌增量")
    from datetime import UTC, datetime, timedelta

    now = datetime.now(UTC)
    lead_cols = set(CrmLead.__table__.columns.keys())
    buf: list[CrmLead] = []
    for i, r in enumerate(rows):
        created = now - timedelta(days=(i % 120), hours=(i % 24))
        kwargs: dict = {
            "id": new_id(), "tenant_id": tenant_id,
            "lead_unique_code": r["lead_unique_code"], "project_name": r["project_name"],
            "source_type": 7, "intent_amount": r["intent_amount"],
            "owner_user_id": user_id, "assigned_at": created,
            "contact_name": f"联系人{i:04d}",
            "status": r["expected_facts"]["status"],
            "creator_id": 0, "creator_name": "seed_perf",
        }
        if "industry" in lead_cols:
            kwargs["industry"] = r["industry"]
        buf.append(CrmLead(**kwargs))
        if len(buf) >= 2000:
            session.add_all(buf)
            await session.commit()
            buf.clear()
    if buf:
        session.add_all(buf)
        await session.commit()
    return len(rows)


async def ingest_kb_docs(tenant_id: int, user_id: int, docs: list[dict]) -> dict:
    """KB 经服务层入库（嵌入后端缺失时 pending_embed 记录，不失败）。"""
    from modules.kb import service as kb_mod

    status = {"ok": 0, "pending_embed": 0}
    factory = get_session_factory()
    for d in docs:
        async with factory() as session:
            try:
                await kb_mod.ingest_document(session, tenant_id,
                                             (user_id, "seed_perf"),
                                             space_key=d["space_key"], title=d["title"],
                                             content=d["content"], doc_type="md", data_class=2)
                await session.commit()
                status["ok"] += 1
            except Exception as exc:  # 嵌入后端不可达等：如实降级，golden 不受影响
                await session.rollback()
                status["pending_embed"] += 1
                if status["pending_embed"] == 1:
                    print(f"seed_perf: KB 嵌入降级（首例原因：{type(exc).__name__}: {str(exc)[:120]}）")
    return status


async def precheck(tier: str) -> int:
    """跑前自检：golden 完整性（分支覆盖 / expected 字段非空 / 文件 sha 与 manifest 一致）。"""
    tier_dir = DATASETS_DIR / tier
    problems: list[str] = []
    if not (tier_dir / "leads.jsonl").exists() or not (tier_dir / "kb.jsonl").exists():
        print(f"precheck: FAIL —— {tier} golden 缺失（先跑 seed_perf.py --tier {tier}）")
        return 1
    branches_seen: set[str] = set()
    leads = [json.loads(l) for l in (tier_dir / "leads.jsonl").read_text().splitlines() if l.strip()]
    for r in leads:
        branches_seen.add(r["expected_branch"])
        for f in ("expected_facts", "expected_flow", "expected_branch"):
            if not r.get(f):
                problems.append(f"leads[{r['lead_unique_code']}] 缺 {f}")
    docs = [json.loads(l) for l in (tier_dir / "kb.jsonl").read_text().splitlines() if l.strip()]
    for d in docs:
        if not d.get("expected_facts") or not d.get("content_sha"):
            problems.append(f"kb[{d['doc_key']}] 缺黄金字段")
    missing = {b for b, _ in BRANCHES} - branches_seen
    if leads and missing:
        problems.append(f"分支覆盖缺口：{sorted(missing)}")
    manifest = json.loads(MANIFEST_PATH.read_text()) if MANIFEST_PATH.exists() else {}
    files = (manifest.get("tiers", {}).get(tier) or {}).get("files", {})
    for name in ("leads.jsonl", "kb.jsonl"):
        if name in files:
            actual = hashlib.sha256((tier_dir / name).read_bytes()).hexdigest()
            if actual != files[name]:
                problems.append(f"{name} sha 与 manifest 不符（防混轮红线）")
    if problems:
        print("precheck: FAIL")
        for p in problems:
            print(f"  - {p}")
        return 1
    print(f"precheck: PASS（leads={len(leads)} kb={len(docs)} branches={len(branches_seen)}）")
    return 0


async def replay(tier: str) -> int:
    """回放校验：同 SEED 重生成 → golden 必须逐字节一致（判定器/生成器幂等的机检）。"""
    rng = random.Random(SEED)
    params = TIERS[tier]
    leads = gen_leads(rng, tier, params["leads"])
    docs = gen_kb(rng, params["kb"])
    ok = True
    for name, rows in (("leads.jsonl", leads), ("kb.jsonl", docs)):
        p = DATASETS_DIR / tier / name
        body = "".join(json.dumps(r, ensure_ascii=False, sort_keys=True) + "\n" for r in rows)
        if p.exists() and p.read_text(encoding="utf-8") != body:
            print(f"replay: FAIL {name} 与既有 golden 不一致（生成器非幂等）")
            ok = False
    if ok:
        print("replay: PASS（SEED=42 重生成逐字节一致）")
    return 0 if ok else 1


async def main() -> int:
    ap = argparse.ArgumentParser(description="性能合成数据集（PERF_DESIGN §6）")
    ap.add_argument("--tier", default="reference", choices=sorted(TIERS))
    ap.add_argument("--force", action="store_true", help="清档重建该档影子租户数据")
    ap.add_argument("--allow-heavy", action="store_true", help="允许 heavy 档（lead100k，单机 8C 建议夜间跑）")
    ap.add_argument("--precheck", action="store_true", help="跑前自检黄金字段完整性（不写库）")
    ap.add_argument("--replay", action="store_true", help="SEED 重生成回放校验（不写库）")
    args = ap.parse_args()

    if args.precheck:
        return await precheck(args.tier)
    if args.replay:
        return await replay(args.tier)

    params = TIERS[args.tier]
    if params["heavy"] and not args.allow_heavy:
        print(f"seed_perf: {args.tier} 为 heavy 档（{params['leads']} 行），需显式 --allow-heavy")
        return 2

    rng = random.Random(SEED)
    leads = gen_leads(rng, args.tier, params["leads"])
    docs = gen_kb(rng, params["kb"])
    hashes = write_golden(args.tier, leads, docs)
    update_manifest(args.tier, hashes, len(leads), len(docs))
    print(f"seed_perf: golden 已落盘 deploy/perf/datasets/{args.tier}/（manifest 已更新）")

    factory = get_session_factory()
    async with factory() as session:
        tenant_id, user_id = await ensure_shadow_tenant(session, args.tier)
        if params["leads"]:
            n = await insert_leads(session, tenant_id, user_id, args.tier, leads, force=args.force)
            print(f"seed_perf: leads 落库 {n} 条（租户 {tenant_id}）")
    if params["kb"]:
        status = await ingest_kb_docs(tenant_id, user_id, docs)
        print(f"seed_perf: kb 入库 ok={status['ok']} pending_embed={status['pending_embed']}"
              + ("（嵌入后端未就绪，KB 检索门禁前需重跑）" if status["pending_embed"] else ""))
    print(f"seed_perf: 完成档={args.tier} 账号=perf-{args.tier}@nova.cn/PerfPass1234 "
          f"（k6 侧 PERF_EMAIL 按此注入）")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
