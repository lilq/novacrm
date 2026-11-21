"""健康检查（OPS 运维底线：启动前健康检查）。"""

from fastapi import APIRouter

router = APIRouter(tags=["health"])


@router.get("/health")
async def health():
    return {"code": "OK", "data": {"status": "up"}}
