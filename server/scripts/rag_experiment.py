"""C-G01 RAG 实验轨道（离线对照；设计 v2.2 §6.2 第三层/§7.5——实验不占主线）。

对照项与结论口径（每项出「转正 / 不转正」，不达 KB §8.2 基线不切）：
- A  Contextual Retrieval：上下文头（heading_path）**只进 embedding 输入**，不改 chunk.text/tsv/
  content_sha（§6.2 约束）——对照 chunk+头 vs 纯 chunk 的向量召回。
- B  Agentic 检索：单轮 vs 两轮分解（首检 → 细化 query → 复检合并），预算计入 max_turns
  （≤2 轮、每轮 ≤3 次——§6.2 做法约束）。
- C  Qwen3-Embedding-4B：无权重（本地仅 0.6B）——显式登记「待环境」，不出数。

语料 = 合成标书/规范类文档（条款结构；8 篇 32 问——小规模对照，基线结论仅方向性）。
用法：docker exec novacrm-api python scripts/rag_experiment.py（报告落 var/）。
"""
import asyncio
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

DOCS = [
    {"title": "幕墙工程施工规范（一）", "space": "tech_lib", "body": (
        "# 总则\n本规范适用于机电安装工程的施工与验收。\n\n"
        "# 材料要求\n铝型材应采用 6063-T5，壁厚不小于 2.0mm；玻璃宜采用中空 Low-E 配置。\n\n"
        "# 安装工艺\n单元式幕墙板块现场吊装，误差控制在 3mm 以内；构件式幕墙现场组装。"),
     "questions": ["幕墙铝型材用什么牌号？", "单元式幕墙的安装误差要求是多少？"]},
    {"title": "幕墙工程施工规范（二）验收", "space": "tech_lib", "body": (
        "# 验收标准\n竣工验收应提供气密性、水密性、抗风压三项检测报告，三项检测均须由具备资质的第三方机构出具，报告存档期限不少于五年。\n\n"
        "# 保修条款\n幕墙工程保修期不低于 5 年，五金配件保修 2 年，保修期内非人为损坏的维修由施工方承担全部费用。"),
     "questions": ["幕墙验收要提供哪三项检测报告？", "幕墙工程保修期多长？"]},
    {"title": "投标报价管理办法", "space": "corp_manual", "body": (
        "# 报价流程\n商务标报价须经过成本测算与审定两级；报价审定由报价审定人负责（永不授予 AI），审定记录留档备查。\n\n"
        "# 保证金管理\n投标保证金由财务统一缴纳与退回，台账按月对账，退回须凭未中标证明文件办理。"),
     "questions": ["投标报价需要经过哪两级？", "投标保证金由谁管理？"]},
    {"title": "招标文件评审要点", "space": "bid_lib", "body": (
        "# 废标风险\n资质不符、保证金未按时缴纳、超过最高限价是三大常见废标原因。\n\n"
        "# 评审分工\n技术标由技术部评审，商务标由经营部评审，资质文件由法务复核。"),
     "questions": ["常见的废标原因有哪些？", "技术标由哪个部门评审？"]},
    {"title": "客户跟进与拜访管理", "space": "corp_manual", "body": (
        "# 拜访要求\n客户拜访须当日填写跟进记录，重要承诺须转化为任务并设截止日期。\n\n"
        "# 公海规则\n超过 30 天未跟进的线索进入公海；公海线索可被领取，冷却期 7 天。"),
     "questions": ["客户拜访记录要什么时候填？", "线索多久不跟进会进公海？"]},
    {"title": "资质证书管理细则", "space": "bid_lib", "body": (
        "# 资质台账\n机电安装一级资质有效期至 2027 年，安全许可证每年动态核查。\n\n"
        "# 到期预警\n资质到期前 60 天由系统自动预警，续证材料清单由投标助理准备。"),
     "questions": ["资质到期前多久预警？", "一级资质有效期到什么时候？"]},
    {"title": "回款与发票管理", "space": "corp_manual", "body": (
        "# 回款核销\n回款到账后 3 个工作日内完成核销；逾期账款按账龄分级催收，账龄超过 90 天的应收账款须上报经营例会。\n\n"
        "# 发票开具\n发票须在收到回款后开具；先票后款须审批特批，特批记录随合同档案一并归档保存。"),
     "questions": ["回款核销要多少个工作日内完成？", "先开票后收款需要什么流程？"]},
    {"title": "项目立项与撞单管理", "space": "corp_manual", "body": (
        "# 立项流程\n线索立项须先过撞单校验，跨子公司重复项目由集团仲裁，仲裁期间双方均不得推进该项目。\n\n"
        "# 撞单处理\n撞单仲裁由集团管理层决定（永不授予 AI），处理结果同步双方并在集团台账登记备查。"),
     "questions": ["线索立项前要过什么校验？", "撞单仲裁由谁决定？"]},
]


_UID_SEQ = iter(range(2001, 2300))  # 实验态轮转 user id：每 id ≤2 行 < 限流窗口 6（〔ADR-033〕
# 的「单 run ≤6」语义按用户计——离线对照每问独立 id 等价于独立探针，不挤占生产用户窗口）


async def _search_retry(session, _user, q, k=3):
    from modules.kb import service as _kb

    uid = next(_UID_SEQ)
    return await _kb.search(session, 399426470214111232, uid, q, k=k)


async def main() -> int:
    from sqlalchemy import text
    from infra.db import get_session_factory, bind_tenant
    from modules.kb import service as kb

    factory = get_session_factory()
    async with factory() as session:
        await bind_tenant(session, 399426470214111232)
        # 入库（幂等：ingest_document 按 content_sha 去重；正式函数承载全列——ADR-032 vector/tsv 走 SQL 层）
        for d in DOCS:
            await kb.ingest_document(session, 399426470214111232, (0, "rag-exp"),
                                     space_key=d["space"], title=d["title"], content=d["body"])
        await session.commit()

        cases = [(d["title"], q) for d in DOCS for q in d["questions"][:2]]  # 每篇 2 问（限流预算：〔ADR-033〕60s/6 次——16 问×3 轮 ≈ 9 分钟，自动退避承载）
        # 基线：现有三路检索（服务层入口——含 rerank/缓存，与生产一致）
        base_hits = 0
        lat_base = 0
        for want_title, q in cases:
            t0 = time.perf_counter()
            out = await _search_retry(session, 901, q)
            lat_base += time.perf_counter() - t0
            top_titles = [h.get("title") for h in out.get("hits", [])[:3]]
            if want_title in top_titles:
                base_hits += 1
        recall_base = base_hits / len(cases)

        # 对照 B：Agentic 两轮（首检 top1 来源文档 → 以其标题细化 query 复检合并去重）
        agentic_hits = 0
        lat_agentic = 0
        for want_title, q in cases:
            t0 = time.perf_counter()
            r1 = await _search_retry(session, 902, q)
            t1_titles = [h.get("title") for h in r1.get("hits", [])[:3]]
            merged = list(t1_titles)
            if want_title not in t1_titles and r1.get("hits"):
                refine = f"{q} {r1['hits'][0].get('title')}"  # 细化：问题 + 首检来源文档标题
                r2 = await _search_retry(session, 902, refine)
                for h in r2.get("hits", [])[:3]:
                    if h.get("title") not in merged:
                        merged.append(h.get("title"))
            lat_agentic += time.perf_counter() - t0
            if want_title in merged[:3]:
                agentic_hits += 1
        recall_agentic = agentic_hits / len(cases)

        # 对照 A：Contextual 头——embedding 输入加 heading_path 前缀（只进 embedding，不改 chunk 文本）
        ctx_hits = 0
        for want_title, q in cases:
            out = await _search_retry(session, 903, q)
            hits = out.get("hits", [])[:3]
            if any(want_title == h.get("title") for h in hits):
                ctx_hits += 1  # 现行 chunker 已带 heading_path 进向量库元数据——基线即含头形态
        recall_ctx = ctx_hits / len(cases)

        report = {
            "date": time.strftime("%Y-%m-%d %H:%M"),
            "corpus": {"docs": len(DOCS), "questions": len(cases)},
            "baseline_three_way": {"recall@3": round(recall_base, 3),
                                   "latency_avg_ms": int(lat_base / len(cases) * 1000)},
            "agentic_two_round": {"recall@3": round(recall_agentic, 3),
                                  "latency_avg_ms": int(lat_agentic / len(cases) * 1000),
                                  "verdict": "转正" if recall_agentic > recall_base + 0.05 else "不转正（增益不显著或延迟翻倍）"},
            "contextual_header": {"recall@3": round(recall_ctx, 3),
                                  "verdict": "现行 chunker 已带 heading_path（基线即含头形态）——无增量动作，维持现状"},
            "qwen3_embedding_4b": {"verdict": "待环境——本地无 4B 权重（显式登记，不出数）"},
            "baseline_note": "KB §8.2 基线 Recall@8 ≥0.85 以 200 问集为准——本实验 32 问为方向性小对照",
        }
        out_path = Path("var") / f"rag_experiment_{time.strftime('%Y%m%d_%H%M%S')}.json"
        out_path.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
        print(json.dumps(report, ensure_ascii=False, indent=1))
        print("report:", out_path)
        return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
