"""Taskiq broker 定义（从 worker.main 拆出，W3.4 文件大小棘轮口径）。

两个 broker 实例的由来（taskiq 0.13 没有「标签→队列」路由，队列由 broker 实例的
queue_name 决定，见 worker/main.py 文档头）：
- broker / file_broker：交互队列与解析隔离队列（file-worker 容器）；
- standard_broker / batch_broker：B-W04 三档（〔O10/O31〕）worker-standard / worker-batch
  容器各消费同名队列。
"""
from __future__ import annotations

from taskiq_redis import ListQueueBroker

from infra.config import get_settings

FILE_QUEUE = "file-worker"


def make_broker(queue_name: str | None = None) -> ListQueueBroker:
    # socket_timeout=None：redis-py 8 阻塞池默认 5s 读超时，会打断 brpop 长阻塞（worker 崩溃循环根因，
    # 2026-11-22 修复——此前 worker 静默 crash-loop，接 scheduler 调度后才暴露）
    kwargs: dict = {"url": get_settings().valkey_url, "socket_timeout": None}
    if queue_name:
        kwargs["queue_name"] = queue_name
    return ListQueueBroker(**kwargs)


broker = make_broker()               # 交互队列（默认队列名 taskiq，与存量部署一致）
file_broker = make_broker(FILE_QUEUE)  # 解析隔离队列（仅 file-worker 容器消费）
standard_broker = make_broker("standard")
batch_broker = make_broker("batch")

__all__ = ["FILE_QUEUE", "batch_broker", "broker", "file_broker", "make_broker", "standard_broker"]
