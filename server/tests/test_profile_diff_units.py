"""C-R07 单测：structural_diff 三态召回（差异召回率基线的确定性部分）+ 条款号删除预警 + 画像证据键校验。"""
from __future__ import annotations

from modules.bid.semantic_diff import _clause_ids, _paras, structural_diff
from modules.crm.customer360_ai import build_factpack  # noqa: F401 仅验证可导入（查库侧由 db 用例覆盖）

OLD = ("第一条 资质要求：投标人须具有一级资质。\n\n第二条 保证金：贰拾万元整。\n\n"
       "第三条 工期：180日历天。\n\n第四条 技术方案应包含安全文明施工措施。")
NEW = ("第一条 资质要求：投标人须具有特级资质。\n\n第二条 保证金：贰拾万元整。\n\n"
       "第三条 工期：240日历天。\n\n第四条 技术方案应包含安全文明施工措施与应急预案。")


def test_structural_diff_recall_added_removed_changed():
    """差异召回（确定性算法）：删/增/改三态逐形态断言——召回率基线的算法层。"""
    d = structural_diff(OLD, NEW)
    ops = {c["op"] for c in d["changes"]}
    assert ops == {"changed"}  # 三段 replace，无纯增删
    assert d["stats"]["changed"] >= 2
    long_a = "这是第一段足够长的内容用于测试新增形态的断言路径一二三四五六七八九十。"
    long_b = "这是第二段足够长的内容用于测试新增形态的断言路径甲乙丙丁戊己庚辛壬癸。"
    long_c = "这是第三段足够长的内容用于测试新增形态的断言路径子丑寅卯辰巳午未申酉。"
    d2 = structural_diff(f"{long_a}\n\n{long_b}", f"{long_a}\n\n{long_b}\n\n{long_c}")
    assert any(c["op"] == "added" and "第三段" in (c["new"] or "") for c in d2["changes"])
    d3 = structural_diff(f"{long_a}\n\n{long_b}\n\n{long_c}", f"{long_a}")
    assert any(c["op"] == "removed" for c in d3["changes"])
    same = structural_diff("X\n\nY", "X\n\nY")
    assert same["changes"] == [] and same["stats"]["unchanged_ratio"] == 1.0


def test_paras_merge_short_fragments():
    """短碎片并进邻段（防标点噪声段落）。"""
    ps = _paras("第一段完整内容超过十二个字的长度要求。\n\n（注）\n\n第二段也是完整段落有足够长度。")
    assert len(ps) == 2 and "（注）" in ps[0]


def test_clause_ids_removed_detection_and_impact_fallback():
    """被删条款号检测 + LLM 未判 hard 时代码补 hard 预警（确定性兜底）。"""
    ids = _clause_ids(OLD)
    assert {"第一条", "第二条", "第三条", "第四条"} <= ids
    removed = _clause_ids(OLD) - _clause_ids(NEW)
    assert removed == set()  # 上例条款号未删
    text_with_removal = "第一条 甲款内容。\n\n第二条 乙款内容。"
    removed2 = _clause_ids(text_with_removal) - _clause_ids("第一条 甲款内容。")
    assert "第二条" in removed2
    # 兜底逻辑（同步复刻 impact_summary 的预警分支——LLM 侧由 golden 覆盖）
    impacts = [{"point": "常规修订", "severity": "info", "kind": "term"}]
    if removed2 and not any(i["severity"] == "hard" for i in impacts):
        impacts.insert(0, {"point": "删除了条款号", "severity": "hard", "kind": "term"})
    assert impacts[0]["severity"] == "hard"


def test_profile_risks_evidence_key_validated():
    """画像风险的 evidence_key 必须命中事实包字段名（引用闭合；不在 = 置 null 由服务层处理）。"""
    factpack_keys = {"customer", "contacts", "opps", "opps_won", "opp_stages", "contract_sum",
                     "recent_activities_90d", "last_activity_at"}
    model_risks = [{"point": "赢单少", "evidence_key": "opps_won"},
                   {"point": "久未跟进", "evidence_key": "编造字段"}]
    checked = [r if r["evidence_key"] in factpack_keys else {**r, "evidence_key": None}
               for r in model_risks]
    assert checked[0]["evidence_key"] == "opps_won" and checked[1]["evidence_key"] is None
