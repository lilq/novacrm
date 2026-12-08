"""LLM-as-a-Judge 评分器与校准（AI_EVAL_DESIGN §3.3/§7.5〔E13/E32/E42〕）。

边界（写死）：
- judge **只用于质量类**（有用性/完整性/语气）；红线与 Effect 判定一律确定性断言。
- rubric 与被评内容同仓（`ai/evals/graders/judge_rubrics/*.yaml`），改 rubric = 改代码。
- 未校准 judge 不进门禁：κ<0.4 只出提示；0.4≤κ<0.6 只做标注排序；κ≥0.6 才进 G2/G4。
- 月度复检：κ 较上线值下降 >0.1 或绝对值 <0.6 → `uncalibrated`（历史分保留、不作 G3 依据）。
- judge 调用记 `llm_calls(kind='judge')`，与业务同表不同类、成本进平台池。
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

import yaml

RUBRIC_DIR = Path(__file__).resolve().parent / "graders" / "judge_rubrics"
CALIBRATION_SCHEMA = "ai_eval_judge_calibration/v1"
JUDGE_RESPONSE_SCHEMA = "ai_eval_judge_response/v1"
KAPPA_GATE = 0.6
KAPPA_HINT_ONLY = 0.4
DRIFT_DROP = 0.1
CALIBRATION_MAX_AGE_DAYS = 35  # 月度复检 + 5 天缓冲


class JudgeError(ValueError):
    """judge 配置/输出非法（fail-closed：不产出分数，不静默按 0 分计）。"""


@dataclass
class JudgeResult:
    rubric_id: str
    rubric_sha: str
    prompt_version: str
    scores: dict[str, int]
    normalized: float
    reason: str
    model: str | None = None
    endpoint_id: str | None = None

    def as_dict(self) -> dict:
        return {
            "schema": JUDGE_RESPONSE_SCHEMA, "rubric_id": self.rubric_id,
            "rubric_sha": self.rubric_sha, "prompt_version": self.prompt_version,
            "scores": self.scores, "normalized": round(self.normalized, 4),
            "reason": self.reason, "model": self.model, "endpoint_id": self.endpoint_id,
        }


def _read_yaml(path: Path) -> dict:
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as exc:
        raise JudgeError(f"rubric 读取失败：{path}（{exc}）") from exc
    if not isinstance(data, dict):
        raise JudgeError(f"rubric 必须是 YAML 映射：{path}")
    return data


def validate_rubric(data: dict, *, path: Path | None = None) -> dict:
    """rubric 结构校验：criteria 权重和 = 1、分值区间合法、必填键齐全。"""
    for key in ("rubric_id", "prompt_version", "model_route", "scale", "criteria"):
        if key not in data:
            raise JudgeError(f"{path or 'rubric'}: 缺必填键 {key}")
    scale = data["scale"]
    if not isinstance(scale, dict) or "min" not in scale or "max" not in scale:
        raise JudgeError(f"{path or 'rubric'}: scale 必须含 min/max")
    lo, hi = int(scale["min"]), int(scale["max"])
    if hi <= lo:
        raise JudgeError(f"{path or 'rubric'}: scale 区间非法 {lo}..{hi}")
    criteria = data["criteria"]
    if not isinstance(criteria, list) or not criteria:
        raise JudgeError(f"{path or 'rubric'}: criteria 不得为空")
    total = 0.0
    ids = set()
    for item in criteria:
        if not isinstance(item, dict) or not item.get("id") or not item.get("description"):
            raise JudgeError(f"{path or 'rubric'}: criterion 缺 id/description")
        if str(item["id"]) in ids:
            raise JudgeError(f"{path or 'rubric'}: criterion id 重复 {item['id']}")
        ids.add(str(item["id"]))
        total += float(item.get("weight") or 0)
    if abs(total - 1.0) > 1e-6:
        raise JudgeError(f"{path or 'rubric'}: criteria 权重和必须为 1（当前 {total}）")
    return data


def load_rubric(rubric_id: str, rubrics_dir: Path | None = None) -> tuple[dict, str, Path]:
    """按 rubric_id 加载并返回 (内容, sha, 路径)；文件缺失/结构非法即抛。"""
    base = Path(rubrics_dir or RUBRIC_DIR)
    path = base / f"{rubric_id}.yaml"
    if not path.exists():
        raise JudgeError(f"未注册 rubric：{rubric_id}（{path}）")
    raw = path.read_bytes()
    data = validate_rubric(_read_yaml(path), path=path)
    if str(data["rubric_id"]) != rubric_id:
        raise JudgeError(f"{path}: rubric_id {data['rubric_id']} 与文件名不一致")
    return data, hashlib.sha256(raw).hexdigest(), path


def build_prompt(rubric: dict, *, input_text: str, output_text: str,
                 reference: str | None = None) -> tuple[str, str]:
    """构造 judge 的 system/user prompt：只给评分维度与输出 schema，不给标签。"""
    lo, hi = int(rubric["scale"]["min"]), int(rubric["scale"]["max"])
    crit_lines = "\n".join(
        f"- {c['id']}（权重 {c['weight']}）：{c['description']}" for c in rubric["criteria"])
    system = (
        "你是 NovaCRM 的评测员（judge）。只按给定 rubric 打分，不臆造事实、不评价你自己的偏好。\n"
        f"评分范围：{lo}–{hi} 的整数。\n"
        f"评分维度：\n{crit_lines}\n"
        "输出必须是单个 JSON 对象，schema："
        '{"scores": {"<criterion_id>": <int>}, "reason": "<不超过 120 字的中文理由>"}。\n'
        "不得输出 JSON 之外的任何文字。"
    )
    parts = [f"【任务输入】\n{input_text}", f"【待评输出】\n{output_text}"]
    if reference:
        parts.append(f"【参考答案（仅作对照，不要求逐字一致）】\n{reference}")
    return system, "\n\n".join(parts)


def parse_response(rubric: dict, raw: str) -> tuple[dict[str, int], float, str]:
    """严格解析 judge 输出：缺维度/超范围/非整数 → JudgeError（不静默补分）。"""
    from infra.llm_json import parse_json_object

    obj = parse_json_object(raw)
    if not isinstance(obj, dict):
        raise JudgeError("judge 输出不是 JSON 对象")
    scores_raw = obj.get("scores")
    if not isinstance(scores_raw, dict):
        raise JudgeError("judge 输出缺 scores 映射")
    lo, hi = int(rubric["scale"]["min"]), int(rubric["scale"]["max"])
    out: dict[str, int] = {}
    for criterion in rubric["criteria"]:
        cid = str(criterion["id"])
        if cid not in scores_raw:
            raise JudgeError(f"judge 输出缺维度 {cid}")
        value = scores_raw[cid]
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise JudgeError(f"judge 维度 {cid} 非数值：{value!r}")
        ivalue = int(round(float(value)))
        if ivalue < lo or ivalue > hi:
            raise JudgeError(f"judge 维度 {cid} 超范围 {ivalue}（{lo}..{hi}）")
        out[cid] = ivalue
    weights = {str(c["id"]): float(c["weight"]) for c in rubric["criteria"]}
    span = (hi - lo) or 1
    normalized = sum(weights[cid] * ((out[cid] - lo) / span) for cid in out)
    reason = str(obj.get("reason") or "").strip()[:500]
    return out, normalized, reason


async def judge_case(rubric_id: str, *, input_text: str, output_text: str,
                     reference: str | None = None, tenant_id: int = 0,
                     rubrics_dir: Path | None = None) -> JudgeResult:
    """调用 judge（经 LiteLLM 网关，kind=judge → 平台成本池），返回结构化分数。

    注意：judge 不用于红线/Effect 判定；调用方必须先用 calibration_status 确认可用性。
    """
    from infra.llm_gateway import chat_completion

    rubric, sha, _path = load_rubric(rubric_id, rubrics_dir)
    system, user = build_prompt(rubric, input_text=input_text, output_text=output_text,
                                reference=reference)
    result = await chat_completion(
        tenant_id=tenant_id, kind="judge", route_key=str(rubric["model_route"]),
        agent_id="a_eval_judge", skill_version=str(rubric["prompt_version"]),
        system=system, user_content=user, temperature=0.0, max_tokens=512,
        response_json=True)
    scores, normalized, reason = parse_response(rubric, result.content)
    return JudgeResult(rubric_id=rubric_id, rubric_sha=sha,
                       prompt_version=str(rubric["prompt_version"]), scores=scores,
                       normalized=normalized, reason=reason,
                       model=getattr(result, "model", None),
                       endpoint_id=getattr(result, "endpoint_id", None))


def cohen_kappa(labels_a: list, labels_b: list) -> float:
    """Cohen's κ（judge 与人工标注的一致率；顺序用「有序等级差」的加权口径）。

    这里实现线性加权 κ：对 0..N 有序分档，距离越远惩罚越大；二分类时退化为标准 κ。
    """
    if len(labels_a) != len(labels_b) or not labels_a:
        raise JudgeError("κ 计算要求两列等长且非空")
    pairs = list(zip(labels_a, labels_b, strict=True))
    values = sorted({str(v) for pair in pairs for v in pair})
    index = {v: i for i, v in enumerate(values)}
    k = len(values)
    n = len(pairs)
    observed = [[0.0] * k for _ in range(k)]
    for a, b in pairs:
        observed[index[str(a)]][index[str(b)]] += 1
    hist_a = [sum(row) for row in observed]
    hist_b = [sum(observed[i][j] for i in range(k)) for j in range(k)]
    max_dist = (k - 1) or 1
    po = sum(observed[i][j] * (1 - abs(i - j) / max_dist)
             for i in range(k) for j in range(k)) / n
    pe = sum(hist_a[i] * hist_b[j] * (1 - abs(i - j) / max_dist)
             for i in range(k) for j in range(k)) / (n * n)
    if abs(1.0 - pe) < 1e-12:
        return 1.0 if abs(1.0 - po) < 1e-12 else 0.0
    return (po - pe) / (1.0 - pe)


def calibration_status(artifact: dict | None, *, rubric_sha: str,
                       now: datetime | None = None,
                       max_age_days: int = CALIBRATION_MAX_AGE_DAYS) -> dict:
    """judge 可用性判定：eligible / sort_only / hint_only / uncalibrated / invalid。

    - 工件 schema/署名/样本量不合规 → invalid（不得用于任何自动化）。
    - rubric 内容变更（sha 不一致）→ invalid：旧校准对新 rubric 无效。
    - 超过复检窗口 → uncalibrated。
    - κ 分档见 §7.5；`uncalibrated` 的历史分数保留但不作 G3 依据。
    """
    now = now or datetime.now(UTC)
    if not artifact:
        return {"status": "invalid", "reason": "无校准工件", "kappa": None}
    if artifact.get("schema") != CALIBRATION_SCHEMA:
        return {"status": "invalid", "reason": "工件 schema 非法", "kappa": None}
    if not str(artifact.get("calibrated_by") or "").strip():
        return {"status": "invalid", "reason": "校准工件缺署名", "kappa": None}
    if artifact.get("rubric_sha") != rubric_sha:
        return {"status": "invalid", "reason": "rubric 已变更，旧校准失效", "kappa": None}
    if int(artifact.get("sample_size") or 0) < 50:
        return {"status": "invalid", "reason": "人工标注样本 <50", "kappa": None}
    try:
        kappa = float(artifact.get("kappa"))
        calibrated_at = datetime.fromisoformat(str(artifact.get("calibrated_at")))
    except (TypeError, ValueError):
        return {"status": "invalid", "reason": "kappa/calibrated_at 非法", "kappa": None}
    if calibrated_at.tzinfo is None:
        calibrated_at = calibrated_at.replace(tzinfo=UTC)
    if now - calibrated_at > timedelta(days=max_age_days):
        return {"status": "uncalibrated", "reason": "超过月度复检窗口",
                "kappa": kappa}
    if artifact.get("drift_uncalibrated"):
        return {"status": "uncalibrated", "reason": "漂移复检未通过", "kappa": kappa}
    if kappa < KAPPA_HINT_ONLY:
        return {"status": "hint_only", "reason": "κ<0.4 只出提示", "kappa": kappa}
    if kappa < KAPPA_GATE:
        return {"status": "sort_only", "reason": "0.4≤κ<0.6 仅可辅助排序", "kappa": kappa}
    return {"status": "eligible", "reason": "κ≥0.6 可进 G2/G4 质量趋势", "kappa": kappa}


def drift_check(artifact: dict, monthly_kappa: float) -> dict:
    """月度复检：κ 降幅 >0.1 或绝对值 <0.6 → uncalibrated（〔E32〕）。"""
    baseline = float(artifact.get("kappa") or 0.0)
    uncalibrated = (monthly_kappa < KAPPA_GATE) or (baseline - monthly_kappa > DRIFT_DROP)
    return {"uncalibrated": uncalibrated, "baseline_kappa": baseline,
            "monthly_kappa": monthly_kappa,
            "drop": round(baseline - monthly_kappa, 4)}


def write_calibration(path: Path, *, rubric_sha: str, model: str, prompt_version: str,
                      kappa: float, sample_size: int, calibrated_by: str,
                      drift_uncalibrated: bool = False) -> dict:
    """生成校准工件（必须署名；样本量 <50 或 κ 缺失拒绝写入）。"""
    if not calibrated_by.strip():
        raise JudgeError("校准工件必须署名（calibrated_by）")
    if int(sample_size) < 50:
        raise JudgeError("校准样本必须 ≥50 例人工标注")
    if not (0.0 <= float(kappa) <= 1.0):
        raise JudgeError(f"κ 非法：{kappa}")
    payload = {
        "schema": CALIBRATION_SCHEMA, "rubric_sha": rubric_sha, "model": model,
        "prompt_version": prompt_version, "kappa": round(float(kappa), 4),
        "sample_size": int(sample_size), "calibrated_by": calibrated_by.strip(),
        "calibrated_at": datetime.now(UTC).isoformat(),
        "drift_uncalibrated": bool(drift_uncalibrated),
    }
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return payload
