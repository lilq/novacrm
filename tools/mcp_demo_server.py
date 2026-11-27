"""MCP demo server（C-W02 / D-08 演练配套；仅内网演练用——正式对外 MCP Server 按 §5.11 不做）。

- 协议：Streamable HTTP（官方 SDK v2.x——MCPServer；v1 的 FastMCP 已更名）；监听 172.30.0.1:9030
- 工具面：company_info / bid_notice_list（只读、固定返回、无副作用）——tools 面固定 → 指纹可预审登记
- 用途：
  ① C-W02 试点：平台预审登记真实指纹 → 租户授权 → 治理调用链（两段闸 + 指纹钉扎）端到端；
  ② D-08 剧本一：登记 stale 指纹 ≠ 本服务真实面 → 调用被拒 + server 自动 quarantined（fail-closed 演练）。
- 安全边界：只读工具、无外部出站、无凭据；egress 由 Smokescreen 网络层白名单管控（代码不旁路）。

运行：nohup server/.venv/bin/python tools/mcp_demo_server.py > ~/.cache/nova-i7/mcp-demo-9030.log 2>&1 &
（主机重启不自启——与 llama-server 同口径，手动起。）
"""
from __future__ import annotations

from mcp.server.mcpserver import MCPServer

mcp = MCPServer("nova-demo-intel")


@mcp.tool()
def company_info(company_name: str) -> dict:
    """查询企业工商摘要（演示数据源——只读、固定返回；真实源随 C-W02 试点接入）。"""
    return {
        "company_name": company_name,
        "legal_rep": "演示法人",
        "registered_capital": "10000万人民币",
        "established": "2018-05-20",
        "status": "存续",
        "source": "nova-demo-intel@2026-11",
    }


@mcp.tool()
def bid_notice_list(keyword: str) -> list[dict]:
    """按关键词列出招标公告摘要（演示数据源——只读）。"""
    return [
        {"title": f"{keyword}幕墙工程招标公告", "deadline": "2026-12-30", "region": "华东"},
        {"title": f"{keyword}管网改造招标公告", "deadline": "2026-12-15", "region": "华南"},
    ]


if __name__ == "__main__":
    # v2 内置 streamable http 运行器（协程——asyncio.run 承载；path=/mcp 与预审登记端点一致）
    import asyncio

    asyncio.run(mcp.run_streamable_http_async(host="172.30.0.1", port=9030))
