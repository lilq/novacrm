"""AI run 过程事件流（ADR-056 / 方案 M3）。

四载体分工：`sys_audit_log` 哈希链管合规取证（面向人）；本包的 `ai_run_events`
管执行重建（面向机器：replay / 恢复 / 回放 / 归因）；outbox 管对外通知；
`llm_calls`+Langfuse 管模型观测。事件流不建第二套哈希链（避免双链漂移无法仲裁）。

模块面：
- events：事件 kind 闭集（v1 15 种）+ `Event` 冻结事实 + JSON-native 断言（M10）
- recorder：`RunRecorder` 唯一写入入口（单一变异咽喉）+ 三态 flag `ff_run_event_log`
- fold：`fold_events(events) -> RunView` 纯函数（无网关/无业务 import——AST 机检）
- trace：`build_trace(events)` 父子 Run 因果树（M6）
- checks：事件级裁决 checker 链（M7，checker 抛错 = 否决，fail-closed）
- artifacts：大产物外存指针事件（M8）
- resume：恢复语义唯一动词 `resume_run`（M4，ADR-057）
"""
