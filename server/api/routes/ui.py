"""生成式 UI 协议校验（V3-P1-3）。"""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from ai import ui_protocol
from modules.identity.service import PrincipalContext

from ..deps import require_principal

router = APIRouter(prefix="/ai/ui", tags=["ai-ui"])


@router.get("/protocol")
async def protocol(principal: PrincipalContext = Depends(require_principal)):
    return {"code": "OK", "data": {"version": ui_protocol.PROTOCOL_VERSION,
                                   "components": list(ui_protocol.COMPONENTS),
                                   "max_props_bytes": ui_protocol.MAX_PROPS_BYTES,
                                   "events": ["ai.ui.component", "ai.ui.state", "ai.ui.interrupt"]}}


class ValidateBody(BaseModel):
    components: list[dict] = Field(default_factory=list, max_length=20)


@router.post("/validate")
async def validate(body: ValidateBody, principal: PrincipalContext = Depends(require_principal)):
    results = []
    for spec in body.components:
        ok, errs = ui_protocol.validate_component(spec)
        results.append({"ok": ok, "errors": errs,
                        "component": spec.get("component") if isinstance(spec, dict) else None})
    return {"code": "OK", "data": {"valid": all(r["ok"] for r in results), "results": results}}
