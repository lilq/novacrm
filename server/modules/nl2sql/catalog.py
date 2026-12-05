"""NL 问数语义层（A7 a7_analyst）：可查询的只读安全视图 → 列口径。

口径由人定义并评审，不让模型「记住」口径（AI_MEMORY_DESIGN §3.1 第 7 条）。
本文件是 NL 问数**唯一**可查询对象清单：模型给出的 SQL 引用清单外的任何表/视图都会被安全层拒绝
（未审定报价的基表 crm_quote 不在其中——只能经 v_crm_quote_visible，〔R15〕）。
"""

ROUTE_KEY = "qa.nl2sql"  # A-04：问数 SQL 生成（生产代码只引用路由键）
AGENT_ID = "a7_analyst"
SKILL_TAG = "qa.nl2sql"
SKILL_VERSION = "v1"  # 兜底记录版本；路由优先注入注册表实际版本（api/routes/nl2sql.py）
ROW_LIMIT = 1000        # 强制 LIMIT 1000（CONTRACTS §3.4）
DISPLAY_ROWS = 200      # 返回给端上的行数上限（超出标 truncated，端上提示收窄条件）
STATEMENT_TIMEOUT = "5s"
# C-R06 第四关 EXPLAIN dry-run 阈值（设计 v2.2 §6.4：估算行数/成本超阈值即拒执行转「请用报表」；
# 数值为本方案自定，登记 CONTRACTS 后才可门禁——执行前确定性预检，防全表聚合拖垮 5s 超时窗）
EXPLAIN_MAX_EST_ROWS = 1_000_000   # 估算返回行数上限
EXPLAIN_MAX_COST = 100_000.0       # PG 估算总成本上限（cost units，任意单位）

# 视图 → (说明, {列: 口径})
VIEWS: dict[str, tuple[str, dict[str, str]]] = {
    "v_nl_customer": ("客户档案（不含联系方式）", {
        "id": "客户ID", "customer_name": "客户名称", "owner_name": "负责人姓名",
        "region": "地区", "deal_status": "成交状态", "created_at": "建档时间", "last_time": "最近跟进时间"}),
    "v_nl_opportunity": ("项目/商机", {
        "id": "商机ID", "project_name": "项目名称", "customer_name": "业主客户名称",
        "stage_code": "阶段码：valid有效项目 / bidding投标中 / opened已开标 / won中标 / lost失标 / closed合同签订",
        "end_type": "终态：NULL进行中 / 1中标 / 2失标 / 3合同签订",
        "estimate_amount": "预估金额（元）", "win_rate": "赢率（%）", "estimate_bid_date": "预计投标时间",
        "tender_opening_time": "开标时间", "owner_name": "负责人姓名", "created_at": "立项时间"}),
    "v_nl_lead": ("项目线索", {
        "id": "线索ID", "project_name": "项目名称", "status": "状态：0待处理 / 1跟进中 / 2培育中 / 3已立项",
        "source_type": "来源类型（编号）", "intent_amount": "意向金额（元）", "region": "地区",
        "owner_name": "负责人姓名", "created_at": "创建时间"}),
    "v_nl_contract": ("合同", {
        "id": "合同ID", "name": "合同名称", "money": "合同金额（元）", "sign_date": "签约时间",
        "lifecycle_status": "生命周期：0草稿 / 1生效 / 2执行中 / 3已完成 / 4终止 / 5作废",
        "check_status": "审批状态：0未提交 / 1审批中 / 2通过 / 3拒绝 / 4撤回", "opp_id": "关联商机ID",
        "created_at": "创建时间"}),
    "v_nl_receivable": ("回款记录", {
        "id": "回款ID", "contract_id": "合同ID", "opp_id": "关联商机ID", "money": "回款金额（元）",
        "return_time": "回款时间", "check_status": "审批状态：2=已核销", "created_at": "创建时间"}),
    "v_nl_activity": ("跟进记录（不含正文）", {
        "id": "记录ID", "activity_type": "对象类型：1线索 / 2客户 / 3商机", "category": "记录类别",
        "created_at": "记录时间", "creator_name": "记录人姓名"}),
    "v_nl_task": ("任务", {
        "id": "任务ID", "title": "标题", "status": "状态：0待办 / 1完成 / 2逾期", "deadline": "截止时间",
        "owner_name": "负责人姓名", "created_at": "创建时间"}),
    "v_nl_member": ("本租户在职成员", {
        "membership_id": "成员关系ID", "user_id": "用户ID", "realname": "姓名",
        "dept_id": "部门ID", "dept_name": "部门名称"}),
    "v_crm_quote_visible": ("报价（仅已审定/已同步；未审定报价不可见）", {
        "id": "报价ID", "opp_id": "商机ID", "request_id": "投标申请ID", "amount": "报价金额（元）",
        "version": "报价版本", "status": "2已审定 / 3已同步", "reviewer_name": "审定人姓名",
        "reviewed_at": "审定时间", "created_at": "创建时间"}),
}


def schema_text() -> str:
    """给模型的 schema 文本：视图、说明、列与口径。"""
    lines = []
    for name, (desc, cols) in VIEWS.items():
        lines.append(f"{name}（{desc}）: " + ", ".join(f"{c}={d}" for c, d in cols.items()))
    return "\n".join(lines)


ALLOWED_VIEWS = frozenset(VIEWS)
