"""内网评测 dispatcher（AI_EVAL_DESIGN §6.3/§6.5〔E12〕）。

- 只接受服务账号 token（`NOVA_EVAL_DISPATCH_TOKEN`）；未配置 = 503（fail-closed，不留匿名放行）。
- grader 白名单：assembler / stats / quality（judge）。输入 ≤1 MiB、执行 ≤60s。
- 与本地 runner 共用同一份 grader 代码（避免双实现）；红线/Effect 判定不在此执行。
"""
from __future__ import annotations

import asyncio
import json
import os

from fastapi import APIRouter, Header, HTTPException

router = APIRouter(tags=["internal-eval"])

MAX_PAYLOAD_BYTES = 1024 * 1024
TIMEOUT_S = 60
GRADERS = {"assembler", "stats", "quality"}


async def run_grader(grader: str, payload: dict) -> dict:
    """执行单个 grader；未知 grader 拒绝（白名单）。"""
    if grader == "assembler":
        from ai.evals.graders.assembler import assert_manifest

        failures = assert_manifest(payload.get("manifest") or {},
                                   original_by_ref=payload.get("original_by_ref"),
                                   budget_tokens=payload.get("budget_tokens"))
        return {"scores": [{"name": "cac.manifest", "value": 0.0 if failures else 1.0,
                            "comment": "; ".join(failures[:5])}]}
    if grader == "stats":
        from ai.evals.stats import summarize

        cases = payload.get("cases") or []
        return {"scores": [{"name": "eval.stats", "value": 0.0,
                            "metadata": summarize(cases).as_dict()}]}
    if grader == "quality":
        from ai.evals.judge import judge_case

        rubric = str(payload.get("rubric") or "")
        if not rubric:
            raise HTTPException(status_code=422, detail="quality grader 缺 rubric")
        result = await judge_case(rubric, input_text=str(payload.get("input") or ""),
                                  output_text=str(payload.get("output") or ""),
                                  reference=payload.get("reference"))
        return {"scores": [{"name": "judge.normalized", "value": result.normalized,
                            "comment": result.reason,
                            "metadata": result.as_dict()}]}
    raise HTTPException(status_code=422, detail=f"未知 grader：{grader}")


@router.post("/internal/eval/dispatch")
async def dispatch(body: dict, x_eval_dispatch_token: str | None = Header(default=None)):
    expected = os.environ.get("NOVA_EVAL_DISPATCH_TOKEN", "")
    if not expected:
        raise HTTPException(status_code=503,
                            detail="dispatcher 未启用（NOVA_EVAL_DISPATCH_TOKEN 未配置）")
    if not x_eval_dispatch_token or x_eval_dispatch_token != expected:
        raise HTTPException(status_code=401, detail="dispatcher token 无效")
    grader = str(body.get("grader") or "")
    if grader not in GRADERS:
        raise HTTPException(status_code=422, detail=f"grader 不在白名单：{grader}")
    payload = body.get("payload") or {}
    if len(json.dumps(payload, ensure_ascii=False).encode("utf-8")) > MAX_PAYLOAD_BYTES:
        raise HTTPException(status_code=413, detail="payload 超过 1 MiB")
    try:
        return await asyncio.wait_for(run_grader(grader, payload), timeout=TIMEOUT_S)
    except TimeoutError as exc:
        raise HTTPException(status_code=504, detail=f"grader 超时（>{TIMEOUT_S}s）") from exc
