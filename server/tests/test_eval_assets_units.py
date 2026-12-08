"""评测资产 lint 单测（AI_EVAL §5.1/§6.4）：规模、去重、单源、占位可见。"""
from __future__ import annotations

import importlib

assets = importlib.import_module("scripts.check_eval_assets")


def test_golden_assets_are_structurally_valid():
    out = assets.scan_golden()
    assert out["errors"] == []
    assert len(out["stats"]) >= 35
    for skill_id, row in out["stats"].items():
        assert row["cases"] >= assets.MIN_GOLDEN_PER_SKILL, skill_id


def test_redteam_registered_scale_and_no_duplicate_payloads():
    out = assets.scan_redteam()
    assert out["errors"] == []
    for tag, minimum in assets.REDTEAM_MIN.items():
        assert out["by_tag"][tag]["total"] >= minimum, tag


def test_single_golden_source():
    errors, _ = assets.scan_dual_source()
    assert errors == []


def test_placeholder_cases_are_visible_as_warnings(tmp_path, monkeypatch):
    """占位用例必须被报告（不得静默计入有效覆盖）——用临时 skill 目录验证检测逻辑。"""
    skill = tmp_path / "demo" / "demo.skill" / "eval"
    skill.mkdir(parents=True)
    (skill / "cases.jsonl").write_text(
        '{"case_id":"d-001","input":"<人工填写：真实输入样例>","expect_contains":{}}\n'
        '{"case_id":"d-002","input":"真实输入 2","expect_contains":{}}\n', encoding="utf-8")
    monkeypatch.setattr(assets, "SKILLS_DIR", tmp_path)
    monkeypatch.setattr(assets, "RUNNER_REGISTRY", tmp_path / "absent.yaml")
    out = assets.scan_golden()
    placeholders = [w for w in out["warnings"] if "占位" in w]
    assert placeholders, "占位用例未被 lint 识别"
