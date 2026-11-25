"""告警通知接收桩（仅演练 / 开发用）：接收 Alertmanager 的 webhook，把每条通知打到标准输出并返回 200。

每条通知一行：ALERT_WEBHOOK <路径> <状态> <告警名,级别 列表>；完整请求体另起一行（JSON，截断到 4000 字符）。
取证方式：docker logs novacrm-alert-sink | grep ALERT_WEBHOOK
生产不要部署本服务——把 NOVA_ALERT_WEBHOOK_URL 指向运维群机器人 / 短信网关适配器。
"""

import json
import sys
from http.server import BaseHTTPRequestHandler, HTTPServer


class Handler(BaseHTTPRequestHandler):
    def do_POST(self) -> None:  # noqa: N802 — http.server 约定的方法名
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        try:
            alerts = json.loads(body or b"{}").get("alerts", [])
            summary = ",".join(f"{a.get('labels', {}).get('alertname')}:{a.get('labels', {}).get('severity')}" for a in alerts)
            status = alerts[0].get("status") if alerts else "-"
        except ValueError:
            summary, status = "(非 JSON)", "-"
        print(f"ALERT_WEBHOOK {self.path} status={status} alerts=[{summary}]", flush=True)
        print("BODY " + body.decode("utf-8", "replace")[:4000], flush=True)
        self.send_response(200)
        self.send_header("Content-Type", "text/plain")
        self.end_headers()
        self.wfile.write(b"ok")

    def log_message(self, *args) -> None:  # 不打印默认访问日志，避免与取证行混在一起
        pass


if __name__ == "__main__":
    HTTPServer(("0.0.0.0", int(sys.argv[1]) if len(sys.argv) > 1 else 8080), Handler).serve_forever()
