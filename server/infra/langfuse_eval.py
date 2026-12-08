"""Langfuse 评测闭环客户端（AI_EVAL_DESIGN §5.4/§6.4/§6.7〔E5/E40/E41〕）。

边界（写死）：
- Git 是事实源；本客户端只做「单向推送 + 只读比对 + score 写回」，**不把平台当事实源**。
- Prompt/Skill 只打 `candidate` / `prod-mirror` label，永不自动打 `production`。
- 平台不可用 = 门禁 fail-closed；本模块的 `--dry-run` 保证离线仍可生成同步计划。
- 平台缺失（未配置 URL/key）时客户端构造即失败——调用方必须显式处理，不静默跳过。
"""
from __future__ import annotations

import base64
from dataclasses import dataclass
from datetime import datetime

import httpx

from .log import get_logger

log = get_logger("langfuse.eval")


class LangfuseEvalError(RuntimeError):
    """平台调用失败/配置缺失（fail-closed：不产生「已同步/已写回」的假象）。"""


@dataclass
class LangfuseEvalClient:
    base_url: str
    public_key: str
    secret_key: str
    timeout: float = 15.0
    transport: httpx.AsyncBaseTransport | None = None

    def __post_init__(self) -> None:
        self.base_url = str(self.base_url or "").rstrip("/")
        if not self.base_url or not self.public_key or not self.secret_key:
            raise LangfuseEvalError(
                "Langfuse 评测客户端缺配置（NOVA_LANGFUSE_URL/PUBLIC_KEY/SECRET_KEY）")

    @classmethod
    def from_env(cls, env: dict | None = None,
                 transport: httpx.AsyncBaseTransport | None = None) -> "LangfuseEvalClient":
        import os

        source = env or os.environ
        return cls(base_url=source.get("NOVA_LANGFUSE_URL", ""),
                   public_key=source.get("NOVA_LANGFUSE_PUBLIC_KEY", ""),
                   secret_key=source.get("NOVA_LANGFUSE_SECRET_KEY", ""),
                   transport=transport)

    def _headers(self) -> dict:
        token = base64.b64encode(
            f"{self.public_key}:{self.secret_key}".encode()).decode()
        return {"Authorization": f"Basic {token}", "Content-Type": "application/json"}

    async def _request(self, method: str, path: str, *, json: dict | None = None,
                       params: dict | None = None) -> dict:
        url = f"{self.base_url}{path}"
        try:
            async with httpx.AsyncClient(timeout=self.timeout, trust_env=False,
                                         transport=self.transport) as client:
                resp = await client.request(method, url, headers=self._headers(),
                                            json=json, params=params)
        except httpx.HTTPError as exc:
            raise LangfuseEvalError(f"Langfuse 不可达：{method} {path}（{exc}）") from exc
        if resp.status_code >= 400:
            raise LangfuseEvalError(
                f"Langfuse {method} {path} 失败：HTTP {resp.status_code} {resp.text[:300]}")
        try:
            return resp.json() if resp.content else {}
        except ValueError as exc:
            raise LangfuseEvalError(f"Langfuse 返回非 JSON：{path}") from exc

    # ── Datasets（Git → 平台镜像）────────────────────────────────────────
    async def get_dataset(self, name: str) -> dict | None:
        try:
            return await self._request("GET", f"/api/public/v2/datasets/{name}")
        except LangfuseEvalError as exc:
            if "HTTP 404" in str(exc):
                return None
            raise

    async def create_dataset(self, name: str, *, description: str | None = None,
                             metadata: dict | None = None) -> dict:
        return await self._request("POST", "/api/public/v2/datasets", json={
            "name": name, "description": description, "metadata": metadata or {},
        })

    async def list_dataset_items(self, dataset_name: str) -> list[dict]:
        out: list[dict] = []
        page = 1
        while True:
            data = await self._request("GET", "/api/public/v2/dataset-items",
                                       params={"datasetName": dataset_name, "page": page,
                                               "limit": 100})
            items = data.get("data") or []
            out.extend(items)
            total = int(data.get("meta", {}).get("totalItems") or data.get("totalItems") or 0)
            if not items or len(out) >= total:
                break
            page += 1
        return out

    async def create_dataset_item(self, dataset_name: str, *, case_id: str,
                                  input: object, expected_output: object | None = None,
                                  metadata: dict | None = None) -> dict:
        return await self._request("POST", "/api/public/v2/dataset-items", json={
            "datasetName": dataset_name, "input": input,
            "expectedOutput": expected_output,
            "metadata": {"case_id": case_id, **(metadata or {})},
        })

    # ── Prompts（label 约束：candidate / prod-mirror）───────────────────
    async def upsert_prompt(self, name: str, *, prompt: str, labels: list[str],
                            config: dict | None = None) -> dict:
        allowed = {"candidate", "prod-mirror"}
        if set(labels) - allowed:
            raise LangfuseEvalError(f"非法 label {labels}（只允许 {sorted(allowed)}）")
        return await self._request("POST", "/api/public/v2/prompts", json={
            "name": name, "type": "text", "prompt": prompt, "labels": labels,
            "config": config or {},
        })

    async def get_prompt(self, name: str, label: str = "candidate") -> dict | None:
        try:
            return await self._request("GET", f"/api/public/v2/prompts/{name}",
                                       params={"label": label})
        except LangfuseEvalError as exc:
            if "HTTP 404" in str(exc):
                return None
            raise

    # ── Scores / Annotation / Retention ────────────────────────────────
    async def create_score(self, *, trace_id: str, name: str, value: float,
                           comment: str | None = None,
                           observation_id: str | None = None,
                           data_type: str = "NUMERIC") -> dict:
        payload = {"traceId": trace_id, "name": name, "value": value,
                   "dataType": data_type}
        if observation_id:
            payload["observationId"] = observation_id
        if comment:
            payload["comment"] = comment[:500]
        return await self._request("POST", "/api/public/v2/scores", json=payload)

    async def list_annotation_queue_items(self, queue_id: str) -> list[dict]:
        data = await self._request("GET", f"/api/public/annotation-queues/{queue_id}/items")
        return list(data.get("data") or [])

    async def delete_traces(self, trace_ids: list[str]) -> dict:
        if not trace_ids:
            return {"deleted": 0}
        return await self._request("DELETE", "/api/public/traces",
                                   json={"traceIds": trace_ids[:1000]})

    async def list_traces(self, *, from_ts: datetime, to_ts: datetime,
                          page: int = 1, limit: int = 100) -> dict:
        return await self._request("GET", "/api/public/v2/traces", params={
            "fromTimestamp": from_ts.isoformat(), "toTimestamp": to_ts.isoformat(),
            "page": page, "limit": limit,
        })

    async def list_scores(self, *, name: str, from_ts: datetime, to_ts: datetime) -> list[dict]:
        data = await self._request("GET", "/api/public/v3/scores", params={
            "name": name, "fromTimestamp": from_ts.isoformat(),
            "toTimestamp": to_ts.isoformat(), "limit": 100,
        })
        return list(data.get("data") or [])

    async def link_dataset_run_item(self, *, run_name: str, dataset_item_id: str,
                                    trace_id: str, metadata: dict | None = None) -> dict:
        """Experiment 运行项：把一次 run 的 trace 挂到 dataset item（G3 实验证据）。"""
        return await self._request("POST", "/api/public/dataset-run-items", json={
            "runName": run_name, "datasetItemId": dataset_item_id, "traceId": trace_id,
            "metadata": metadata or {},
        })
