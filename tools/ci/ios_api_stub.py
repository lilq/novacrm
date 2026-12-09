"""CI 用的最小后端桩（仅用于云端 iOS “登录→工作台”链路验证，不依赖 DB/Valkey）。

绑定 127.0.0.1:8000；iOS 模拟器与宿主共享 loopback，故 App 访问 127.0.0.1:8000 即可命中。
只覆盖工作台首屏所需接口的最小契约形状（与真实后端 data 结构一致）。
"""
from __future__ import annotations

import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

_TENANT = "400126564722991104"
LOGIN = {"code": "OK", "data": {
    "access_token": "ci-token", "refresh_token": "ci-refresh", "expires_in": 900,
    "mfa_rebind_required": False,
    "user": {"id": "1", "email": "demo@nova.cn", "realname": "演示管理员"},
    "tenants": [{"id": _TENANT, "name": "演示集团", "type": 1, "status": 1}],
}}
SUMMARY = {"code": "OK", "data": {
    "summary": "今日待处理：任务逾期 1 件、今日到期 1 件（CI 桩数据）",
    "order": ["overdue_task", "lead_due"], "reason": "按截止紧急度排序", "degraded": False}}
TODOS = {"code": "OK", "data": [
    {"id": 1, "title": "跟进滨江产业园二期", "deadline": "2026-12-10T00:00:00", "status": 0, "overdue": True},
    {"id": 2, "title": "提交资格预审文件", "deadline": "2026-12-12T00:00:00", "status": 0, "overdue": False}]}
LEADS = {"code": "OK", "data": [
    {"id": 1, "project_name": "滨江产业园标准厂房二期", "status": 3, "stale": False},
    {"id": 2, "project_name": "智汇科创园研发中心", "status": 1, "stale": True}]}
BRIEF = {"code": "OK", "data": [
    {"type": "overdue_task", "obj_type": "crm_task", "obj_id": 1, "title": "跟进滨江产业园二期",
     "reason": "已逾期 1 天", "suggestion": "今日完成或改期"},
    {"type": "lead_due", "obj_type": "crm_lead", "obj_id": 2, "title": "智汇科创园研发中心",
     "reason": "承诺跟进已到期", "suggestion": "电话回访"}]}


class H(BaseHTTPRequestHandler):
    def _send(self, obj: object, code: int = 200) -> None:
        b = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def do_POST(self) -> None:
        if self.path.split("?")[0].endswith("/auth/login"):
            return self._send(LOGIN)
        return self._send({"code": "OK", "data": {}})

    def do_GET(self) -> None:
        p = self.path.split("?")[0]
        if p.endswith("/inbox/summary"):
            return self._send(SUMMARY)
        if p.endswith("/inbox/todos"):
            return self._send(TODOS)
        if "/leads" in p:
            return self._send(LEADS)
        if p.endswith("/brief"):
            return self._send(BRIEF)
        return self._send({"code": "OK", "data": []})

    def log_message(self, *a: object) -> None:  # 静默
        pass


if __name__ == "__main__":
    ThreadingHTTPServer(("127.0.0.1", 8000), H).serve_forever()
