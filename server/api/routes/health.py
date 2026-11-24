"""健康检查（OPS 运维底线：启动前健康检查）+ I7 RLS 状态面。"""

from fastapi import APIRouter

from infra.db import rls_status

router = APIRouter(tags=["health"])


@router.get("/health")
async def health():
    """存活探针始终 200；data.rls 供运维与验收断言读取（不因 RLS 未全开而让探针失败——那会掩盖问题）。"""
    return {"code": "OK", "data": {"status": "up", "rls": await rls_status()}}
