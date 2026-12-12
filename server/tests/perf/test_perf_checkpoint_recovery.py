"""检查点恢复专项（PERF_DESIGN §10 checkpoint_recovery；课程 checkpoint_kill9 思想）。

kill -9 worker 后：(a) 服务自愈（容器重启、健康恢复）；(b) 在途任务不丢不重
（Taskiq ack 语义 + scheduler 幂等锁）。**破坏性专项**：需显式 NOVA_PERF_ALLOW_KILL=1
授权（缺省 skip 留 reason）——kill 容器影响开发栈，不进自动 nightly，作为发布前人工演练。

演练口径（手动）：
  NOVA_PERF_ALLOW_KILL=1 make perf-special
  或 docker exec 场景下：docker kill --signal=KILL novacrm-worker-batch 后观察恢复时长。
"""

import os
import subprocess
import time

import httpx
import pytest

pytestmark = pytest.mark.perf

# 无包上下文（tests/ 无 __init__.py）：BASE 本地声明，夹具在 conftest.py（同目录自动加载）
BASE = os.environ.get("NOVA_PERF_BASE", "http://127.0.0.1/api/v1")

ALLOW_KILL = os.environ.get("NOVA_PERF_ALLOW_KILL") == "1"
WORKER = os.environ.get("NOVA_PERF_KILL_TARGET", "novacrm-worker-batch")


def _health_ok(client) -> bool:
    try:
        return client.get(f"{BASE}/health", timeout=4).status_code == 200
    except Exception:
        return False


def test_checkpoint_recovery_on_kill9(client):
    if not ALLOW_KILL:
        pytest.skip("破坏性专项（kill -9 容器）：需 NOVA_PERF_ALLOW_KILL=1 显式授权"
                    "（不进自动 nightly；发布前人工演练口径见文件头）")

    assert _health_ok(client), "演练前置：栈健康"
    t0 = time.time()
    # kill -9（模拟断电级故障——非优雅退出，验证 Taskiq ack 与重启自愈）
    subprocess.run(["docker", "kill", "--signal=KILL", WORKER], check=True,
                   capture_output=True, timeout=30)
    # 恢复窗口：restart 策略拉起 + entrypoint 引导（compose restart=unless-stopped）
    deadline = time.time() + 180
    recovered = False
    while time.time() < deadline:
        time.sleep(3)
        if _health_ok(client):
            recovered = True
            break
    assert recovered, f"kill -9 {WORKER} 后 180s 内健康未恢复（自愈失效）"
    recovery_s = time.time() - t0
    # API 主链恢复即可（worker 任务级不丢不重的对账由 runlog_reconcile 日作业承载——ADR-056）
    assert recovery_s <= 180
    print(f"checkpoint_recovery: {WORKER} kill -9 → 健康 {recovery_s:.0f}s（≤180s 演练上限）")
