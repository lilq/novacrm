# NovaCRM 知识库专项实现方案（AI_KB_DESIGN）

| | |
|---|---|
| 文档版本 | v0.10（v0.9 → v0.10 见〔K34〕，依据 `REVIEW_FINDINGS.md` v1.14 的 N174–N188）（历史：v0.7 K31；v0.8 K32；v0.9 K33） |
| 日期 | 2026-11-17 |
| 上游文档 | `PRD.md` v0.35（§3.3 数据权限、§5.12 知识中心与统一 RAG、§8 合规）、`AI_DESIGN.md` v0.20（§7 知识库与检索、§7.4 NL2SQL 安全层、§9 Eval）、`TECH_DESIGN.md` v0.18（§1 技术选型唯一事实源、§2 约定、§6 表）、`OPS_DESIGN.md` v0.17（§1.2 服务清单、§6 安全运营） |
| 同级专项 | **`AI_EVAL_DESIGN.md`（门禁 G1–G4、断言分层、检索用例执行环境与指标口径）**、`AI_TOOLS_MCP_DESIGN.md`（主体令牌 §4.4、污点模型 §6.3、数据密级 §6.1）、`AI_SKILLS_DESIGN.md`（CAC §5）、`AI_MEMORY_DESIGN.md` |
| 定位 | 知识库是**外部可控文本进入 prompt 的第二条主通道**（第一条是采集）。本文定义：五类知识源与三态、解析与结构感知切分、权限预过滤、混合检索与重排、引用溯源与拒答、时效与批量下线、删除权与标识义务 |
| 决策编号 | 本文决策以〔K 编号〕标注，汇总见 §13；问题编号〔N 编号〕见 `REVIEW_FINDINGS.md` |
| 承接 | `AI_MEMORY_DESIGN`〔MM1〕把竞对库 / 模板库 / 先例库 / 手册库从「记忆」改判为「知识」，本文是其落地处 |

---

## 0. 四专项边界与统一原则

> 〔K24/S24〕本表与统一原则为四专项 **canonical 文本**（与 SKILLS/TOOLS/MEMORY §0 逐字一致；任何改动须四份同步。知识片段永远是数据区内容；每条答案可回指 chunk 与文档版本——本专项对原则 2/4 的具体化）。

| | Skill | 工具 / MCP | **知识库** | 记忆 |
|---|---|---|---|---|
| 回答的问题 | 怎么做 | 能做什么 | **依据什么（人写或业务同步的文档）** | 记得什么（AI 从交互与业务数据中提炼的软知识） |
| 进入模型的身份 | 可信指令（唯一） | 定义可信，结果不可信 | **不可信数据** | 不可信数据 |
| 是不是权限载体 | 否，只能收窄 | 是（唯一执行通道） | **是（文档 ACL）** | 是（继承锚定对象权限） |
| 事实源 | git + 构建产物 | 代码 | **kb 表（三库以业务表为准）** | 业务表优先，记忆不得与之矛盾 |
| 变更方式 | 代码评审 + Eval 门禁 + 发版 | 代码发布 | **人审 + 同步流水线** | 抽取链路 + 部分人审 |

统一原则（四份专项共用，措辞一致）：

1. **默认拒绝、单调收窄**。AI 的实际权限不能超过「执行人权限 ∩ Agent 能力 ∩ Skill 白名单 ∩ 全局禁列」**四源交集**（TOOLS §4.2〔D17〕），再经 `data_class` 密级与 `taint` 污点**两道闸门**向下压。注意：字段级属于执行人权限内部的判定维度，不是第五个来源；污点/密级也不是权限来源。原因（N45）：此前各文档对「四层交集」的第四层分别指「全局禁列」「污点/密级」「字段维」，按任一份实现都会漏掉另外两份。
2. **指令与数据分离**。只有受治理的 Skill 正文与平台系统提示是指令；记忆、知识片段、工具结果都按数据注入（SKILLS §5）。
3. **读时鉴权**。按当前 `acl_epoch` 判定，不沿用写入时的结论；判不出来时返回空（fail-closed）。
4. **全程可追溯**。每次 run 记录内容清单（哪段指令、哪些片段、哪些记忆、多少 token），可回放。
5. **租户隔离**。新表一律 `tenant_id` + FORCE RLS，不新增跨租户通道。

---

## 1. 企业级知识库与个人级 RAG 的差异（K1）

个人/文档型 RAG（NotebookLM、ChatGPT 文件上传、多数开源 RAG 模板）的隐含前提是：**整个语料对当前用户可见**。企业场景这个前提不成立。

| 维度 | 个人 RAG | NovaCRM 企业知识库 | 本文 |
|---|---|---|---|
| 权限 | 全库可召回，答案质量优先 | **按文档级 ACL 在检索前预过滤**；无权内容不能进入候选、上下文、日志、trace、缓存 | §5 |
| 隔离层级 | 用户级 | 租户 → 集团/子公司 → 部门 → 角色 → 对象负责人（同一份手册，不同人可见段落不同） | §5.2 |
| 内容来源 | 用户自己上传，天然可信 | 平台维护 + 租户上传 + **业务事件派生（先例库）+ AI 抽取（竞对情报）** —— 后两类是攻击面 | §3 §6 |
| 谁负责内容质量 | 用户 | 需要**作者/审核人/生效范围/有效期**四个字段才能运营 | §3.3 §7 |
| 时效 | 无所谓 | 制度、口径、资质、竞对报价都会过期；过期知识比没有知识更危险 | §7 |
| 出处 | 「参考了你的文件」 | 必须 claim 级引用到 chunk + 版本 + 页码，可点击跳转并**再鉴权** | §8 |
| 删除 | 用户删文件 | 删除权级联到 chunk、向量、日志、trace、备份披露；离职员工的私有笔记 | §9 |
| 导出 | 无 | 标书/报告要出域给客户 → 生成内容标识义务与水印 | §9 |
| 结构化知识 | 不涉及 | 指标口径必须人定义并评审，不能让 AI「记住」（MM1） | §10 |
| 检索成本 | 无所谓 | 每次检索耗租户配额、影响 P95 → 需要缓存与预算 | §5.3 |

> 〔K1〕行业共识（多篇 2026 年企业 RAG 工程总结一致）：**「先全库召回、再在业务层过滤无权文档」是禁止上生产的方案**，两个致命缺陷——①无权内容已经进了模型上下文、日志与缓存，泄漏不可逆；②无权文档挤占了 Top-K 名额，有权且相关的结果反而被挤出。本文 §5 以「检索前预过滤」为硬约束。

---

## 2. 参考与借鉴（2026-11 调研）

| 项目 / 资料 | 许可 | 借鉴 | 不照搬 |
|---|---|---|---|
| [RAG 权限模型三种（ACL / 角色层级 / ABAC）与 pre- vs post-filter](https://bhavishyapandit9.substack.com/p/why-rag-needs-permission-aware-retrieval) | 文章 | 决策口径：分组少且稳定 → ACL 预过滤即可；关系型共享 → 预过滤 + 实时复核；受监管数据 → 两者都要 + 检索日志；**秒级撤权不能只信索引**；Agent 代理用户时先解析人再套用同一过滤 | 引入外部 ReBAC 服务（与单机组运维约束冲突，见 TOOLS §4.4） |
| [企业知识库 RAG 工程进阶](https://blog.csdn.net/yonggeit/article/details/168623890)、[RAG 生产安全：检索层权限控制设计](https://blog.csdn.net/2601_96911161/article/details/166601154)、[Day46 RAG ACL + Permission-aware Retrieval](https://blog.csdn.net/weixin_45820447/article/details/169560711) | 文章 | 三维标签（文档级/库级/字段级）；**「Prompt 不是权限安全边界」**；检索全链路审计（谁、何时、查了什么、命中哪些、最终返回哪些） | 把字段级脱敏交给生成阶段 |
| [Spring AI RAG 实战：租户过滤、引用溯源与防幻觉边界](https://m.blog.csdn.net/ytwoshuai/article/details/170485324) | 文章 | **即使向量后端支持 metadata filter，仍要在 rerank 之前丢弃越权候选**（后端可能忽略 filter）；撤权/删除需要补偿同步机制；三类失败分别处置（无据拒答 / 复核失败不用 / 冲突交人判） | 依赖向量库过滤能力作为唯一防线 |
| 中文解析与混合检索实践（[Ollama + Qwen 可运行版](https://blog.csdn.net/qq_21103417/article/details/170405401)） | 文章/开源 | 中文用 BGE 系列 cross-encoder 重排对「引用准确率」帮助明显；RRF 融合；**切分把表格切断 → 行列关系丢失 → 答案张冠李戴**；必须记录文档版本，否则制度更新后旧答案仍在流传 | 纯向量检索（型号、条款编号、错误码召回不到） |
| MinerU / PaddleOCR / Docling 类版面解析 | 开源 | 扫描版与密集表格需独立解析链路（版面 + 表格结构识别），不能只用文本抽取 | 把 OCR 结果当纯文本直接 embedding |
| [MCP 2026-07-28 resources/prompts](https://modelcontextprotocol.io/specification/2026-07-28/server/tools.md) | 协议 | 外部知识以 `resource_link` / embedded resource 进入时同样带注解与 MIME，可复用我们的密级与污点处理 | 把外部 Server 的 prompts 当指令（企业场景禁用，见 SKILLS §2） |
| [OWASP Agentic Top 10 2026](https://genai.owasp.org/resource/owasp-top-10-for-agentic-applications-for-2026/) ASI06、[知识中毒与检索投毒研究](https://blog.csdn.net/hao_wujing/article/details/163719904) | 基准/论文 | 投毒文档应**在检索排名中降级或净化**而非硬删（保留审计线索）；构造文档使其嵌入靠近目标 query → 误导分类，需要来源可信度参与排序 | — |
| mem0 #4573 与 A-MEM（记忆侧教训，同 MEMORY §2） | 开源 | 自动派生内容必须有质量门 | 让 AI 改写旧知识条目（破坏溯源） |

调研结论：企业 RAG 的权限、混合检索、重排、切分四件事方案已成熟，**照做即可**；开源方案里缺的是「业务事件派生知识（先例库）+ 待审区 + 按 source 批量下线 + 出域标识」这四件，正是垂直行业投标场景最需要的部分。

---

## 3. 知识源分类、状态与归属

### 3.1 五类源（承接 MM1 的重新归类）

| `source_kind` | 内容 | 谁写 | 默认审核 | 默认可见范围 | 备注 |
|---|---|---|---|---|---|
| `manual` | 产品/流程手册、操作指引、企业规范、话术库（A9 手册库 + A8 常用话术长文部分） | 租户知识管理员 + 平台模板 | 双人（作者≠审核） | 按 ACL | 平台提供行业模板，租户 fork 后自管 |
| `policy` | 公司制度、合规口径、审批规则说明、报价规则文档 | 租户管理员/法务 | 强制人审 + 有效期必填 | 全员或按角色 | 过期即从检索中剔除并提示「已失效」 |
| `competitor` | 竞对情报、资质与业绩、报价规律（A4 竞对知识库 + A5 竞对报价库） | **A4 采集 + 人工录入** | **AI 派生一律待审**（trust 低） | 按 ACL（默认销售管理层） | 外部来源 → 污点 `external`；须带来源链接与抓取时间 |
| `bid_lib` | 标书模板、技术应答库、业绩案例、人员证书（A5 模板库） | 投标经理 | 人审；模板类可批量 | 按部门 | 表格与图文混排重灾区 → §4.3 特殊切分 |
| `precedent` | 先例库：历史审批/投标结果的可检索摘要（A6） | **确定性模板在审批结束时自动生成** | 自动入库但标记 `auto_derived`，可被人纠正 | **锚定到原审批可见集合** | 见 §3.4 |

### 3.2 与记忆的边界（口诀）

**业务表能存的不进知识库（那是记录）；AI 从交互里提炼的软知识进记忆；成文的、需要来源/审核/ACL/检索的东西进知识库；可计算的统计进报表。** 四类各归其位，避免影子副本漂移（MM1 的根因）。

### 3.3 三态与状态机（K3，修 N15；〔K19〕定案八态）

```
draft → proposed(待审) → active → retired
                ↓ 拒绝 → rejected(留档，可改后重提)
   active → superseded(被新版本取代，可查不可检)
   任一状态 → quarantined(按 source/作者/批量下线，检索立即排除)
   active/derived → invalidated(源失效：源审批记录删除/封存，§3.4；〔K19〕——与 agent_memory 的
                     invalidated 词汇对齐；归因是「源失效」而非「疑似投毒」(quarantined) 或「制度废止」(retired))
```

| 状态 | 参与检索 | 可见 | 说明 |
|---|---|---|---|
| proposed | **否** | 作者 + 审核人 | 待审区有队列、SLA（3 工作日）、驳回理由必填 |
| active | 是 | 按 ACL | 带 `valid_from/valid_to` |
| superseded | 否 | 有权限者可查历史 | 答案里若引用旧版必须显式标注版本 |
| retired | 否 | 是 | 制度废止 |
| quarantined | 否 | 管理员 | 疑似投毒/错误知识批量下线（§6.4） |
| invalidated | 否 | 管理员 | 〔K19〕源审批记录删除/封存导致的派生知识失效（§3.4/§5.2 两处使用、v0.3 的「七态」漏列——实现方要么私自加态与 TECH 再度漂移，要么误用 quarantined 丢失归因） |

- 〔K3〕原因：AI_DESIGN v0.5 §7 只有「入库流水线」没有状态机，等于把「任何人上传的任何文本」直接灌进检索池。竞对情报由网页派生（外部可控）、先例由业务派生（可能含无权内容），无待审区的知识库 = 一条稳定的提示注入通道 + 一条错误的口径扩散通道。

### 3.4 `precedent` 源的特殊处理（K4）

先例（历史审批结论、投标报价与结果）是 A6 审批秘书与 A5 标书最有价值的参考，也是最容易越权的一类：**先例的内容来自一次真实审批，其可见范围应等于那次审批的可见范围**。

```
触发：审批实例进入终态（通过/驳回）或投标结果录入完成（均为确定性事件，rules/ 驱动）
生成：固定模板（非 LLM）抽取 → 结构化摘要 + 关键结论 + 条件字段（金额区间、评分、驳回理由分类）
锚定：obj_principals := 该审批实例的可见主体集合（approver_scope 令牌 p:s + 参与人 p:m）
      ∧ 派生对象（项目/客户）的当前 principals      → 取交集，权限只会收窄
标记：source_kind=precedent, derived_from={approval_id|bid_id}, source_trust=auto_derived
脱敏：L3+ 数值字段落区间（如「报价 1.2–1.5 亿」）而非精确值；身份证号/联系人手机号只引用实体 id
人纠正：先例可被「标注为误导」→ 降权或 retired，标注人需有该先例读权限
```

- 不用 LLM 生成先例摘要（确定性模板）：先例是要被引用的「事实」，生成式摘要会引入幻觉且破坏溯源。LLM 只在检索之后用于对比说明。
- 与 PRD 原则 8（只改状态不删数据）一致：源审批记录删除/封存时，先例随之 `invalidated`，不物理删（除非命中删除权，见 §9）。

---

## 4. 数据模型与入库流水线（修 N16）

### 4.1 表

```sql
CREATE TABLE kb_space (
  id bigint PRIMARY KEY, tenant_id bigint NOT NULL, name text NOT NULL,
  source_kind text NOT NULL, default_acl jsonb,
  owner_mid bigint, review_mode smallint,   -- 0 none / 1 single / 2 double（policy/competitor 强制 2）
  status smallint NOT NULL, created_at timestamptz NOT NULL);
CREATE TABLE kb_document (
  id bigint PRIMARY KEY, tenant_id bigint NOT NULL, space_id bigint NOT NULL,
  title text NOT NULL, source_kind text NOT NULL,
  origin text NOT NULL,        -- upload|crawl|derived|platform_template|external_mcp
  src_uri text, src_sha char(64), content_sha char(64), object_ref bigint NULL,  -- object_ref → sys_file.id（SeaweedFS 对象索引，TECH §6〔T76〕）
  mime text, lang text,
  version int NOT NULL DEFAULT 1, supersedes_id bigint NULL,
  state smallint NOT NULL,     -- §3.3 八态（draft/proposed/rejected/active/superseded/retired/quarantined/invalidated〔K19〕）
  source_trust text NOT NULL,  -- 唯一词表见 TOOLS §6.3〔D19〕：platform_curated|business_record|auto_derived|tenant_authored|external
  data_class smallint NOT NULL,
  valid_from date, valid_to date, review_due date,
  anchors jsonb,               -- 关联业务对象（customer/opportunity）→ 权限随动
  obj_principals text[] NOT NULL DEFAULT '{}',  -- 主体令牌（TOOLS §4.4），空=拒绝
  author_mid bigint, reviewer_mid bigint,      -- ≠ author（K5 maker-checker）
  quarantined_reason text, created_at timestamptz, updated_at timestamptz);
CREATE TABLE kb_chunk (
  id bigint PRIMARY KEY, tenant_id bigint NOT NULL, doc_id bigint NOT NULL, doc_version int NOT NULL,
  seq int NOT NULL,
  text text NOT NULL, text_tokens int,
  heading_path text[],          -- ["3 技术标", "3.2 施工组织", "3.2.4 工期保证"]
  block_kind smallint,          -- 1 段落 2 表格 3 图注 4 公式 5 列表 6 页眉页脚(默认丢弃)
  table_struct jsonb,           -- 表格保留行列：{rows:[[..]], merged:[[r1,c1,r2,c2]], header:[..]}
  page_from int, page_to int, node_from int,   -- 页码与字符偏移 → 引用可跳转
  embedding vector(1024),       -- bge-m3 本地生成，不出域
  tsv tsvector,                 -- 关键词索引（pg_jieba 分词 + ts_rank_cd；不是 BM25，见 §4.5）
  anchors jsonb, obj_principals text[] NOT NULL DEFAULT '{}',
  source_trust text NOT NULL,   -- 〔K16〕逐 chunk 来源；同一文档内不同 chunk 可不同（混合来源必须逐条传播污点）
  data_class smallint NOT NULL, quality jsonb,  -- {ocr_conf, dup_ratio, link_ok, len}
  is_parent boolean DEFAULT false, parent_id bigint NULL,   -- 父子分块
  UNIQUE (doc_id, doc_version, seq));
CREATE TABLE kb_search_log (
  id bigint PRIMARY KEY, run_id bigint, tenant_id bigint NOT NULL, mid bigint,
  query_hash char(64), filters jsonb, hits jsonb, returned jsonb,
  dropped_unauth int, caller_token_fingerprint char(64),
  tokens int, latency_ms int, created_at timestamptz NOT NULL);
CREATE INDEX ix_kb_chunk_principals ON kb_chunk USING gin (obj_principals);
CREATE INDEX ix_kb_chunk_vec ON kb_chunk USING hnsw (embedding vector_cosine_ops);
CREATE INDEX ix_kb_chunk_tsv ON kb_chunk USING gin (tsv);
-- kb_space / kb_document / kb_chunk / kb_search_log 四表均 FORCE RLS（tenant_isolation + WITH CHECK，同 TECH §2）
-- kb_search_log 按 OPS 留存口径（业务审计 3 年）保留；删除权级联见 §9.1
```

- 〔K16〕`source_trust` 逐 chunk 存储，而不是只存在文档上。原因（N48）：同一份文档可能混合来源（例如平台模板 + 租户补充），而污点必须按**实际被引用的 chunk** 传播；只有文档级字段时，`kb.search` 的返回无法告诉 Gateway 哪一条是 external，污点就会停在 `derived`。`kb.search` 的 `result_provenance=mixed`，每条结果带 `chunk.source_trust`。
- 〔K18〕表名统一为 `kb_search_log`（TECH v0.6 同步，删除旧的 `kb_qa_log`）；`kb_space` 补主键/类型并纳入 RLS。原因（N60）：v0.2 的 `kb_space` 是无类型的简写、`kb_search_log` 没有 RLS/留存，迁移脚本会漏表。

- **权限同时物化在 document 与 chunk**：制度类文档常出现「同文档不同段可见」，chunk 级令牌支持段落 ACL；document 级用于授权与展示。二者不一致时以 chunk 为准（更严）。
- `doc_version` 进 chunk 主键：旧版本 chunk 保留（供历史答案溯源），但检索只取当前 active 版本。

### 4.2 入库流水线（六段，全链路可重放）

```
1 采集/上传  来源登记（origin/src_uri/sha）→ 三重类型判定（扩展名+MIME+**魔数 python-magic**）→ 大小/解压比/条目数闸 → 病毒扫描（ClamAV，同步 10s 超时即隔离）→ SeaweedFS 落盘
2 解析       按类型分链路（§4.3）→ 统一中间表示 blocks[]（带 block_kind/页码/偏移）
3 归一化     去页眉页脚与水印、修 OCR 常见错、全半角与空白归一、剥离隐形字符（与 CAC §5.3 同一函数）
4 切分       结构感知（§4.4）→ 父子块 → 表格原子化 → 长度与语义双约束
5 标注       embedding(bge-m3 本地) + tsv + data_class（词表/正则确定性判定，只能上调）
             + obj_principals（由文档 ACL + anchors 展开，TOOLS §4.4）
6 审核与生效 按 space.review_mode → proposed/active；LLM 仅做「建议」：摘要、分类、疑似重复、
             疑似敏感 → 全部作为审核员辅助信息，不直接决定 active
```

- 每段落库可单独重跑（`kb_pipeline_run` 记录版本与产物 hash）；解析器/切分器升级后支持「按版本重建索引」而不改文档内容。
- 幂等：`content_sha` 相同 → 不重建（只刷新 `valid_to`/ACL）；内容变 → 新 `version`，旧版转 superseded。

- 〔K33〕**向量模型是配置项而不是常量（第十三轮，N170）**：`kb_document`/`kb_chunk` 增加 `embed_profile`（= `ai_model_endpoint.endpoint_id` + 维度 + 模型版本，TECH〔T94〕）；检索**强制同 profile**，跨 profile 命中直接丢弃并计数（否则新旧语义空间混排会让相似度不可比，表现为"检索悄悄变差"）。换 embedding = 发布事件，走 OPS〔O57〕影子双写流程；重建期间检索降级为 `tsv + pg_trgm` 并在「AI 服务商与数据流向」页提示降级。


### 4.3 解析链路（垂直行业实际形态）

| 输入 | 链路 | 关键要求 | 失败处理 |
|---|---|---|---|
| 原生 PDF（招标文件、规范） | 版面解析（保留阅读顺序 + 栏 + 表格结构） | 章节编号体系必须还原；跨页表格合并；印章/水印剔除 | 表格置信低 → 保留原文 + 标 `quality.low` |
| **扫描版 PDF（盖章件、资质证书）** | OCR（中文优先，**PaddleOCR 3.x PP-StructureV3**：版面+表格+阅读顺序）+ 表格识别 | 证书编号、有效期、金额必须高精度 → 这些字段单独抽取校验（正则 + 校验位） | OCR 置信 < 阈值 → 进人工兜底队列（**不允许静默入库**） |
| Word（模板、制度，含修订痕迹） | 接受修订 → 正文 + 表格 + 样式层级；修订记录另存为「变更说明」 | 修订痕迹不能混进正文（会把删除线内容当有效条款） | 样式缺失 → 退化为标题层级 + 警告 |
| Excel（工程量清单、报价表） | 逐 sheet 转「表头 + 行」的语义化文本；保留公式含义与单位 | 大表不进 embedding，只进「表结构摘要 + 关键行样本」，全量走结构化查询工具 | — |
| 图片/图纸说明 | 图注 + 周边文字；OCR 图上文字 | 图纸本体不做视觉理解（P2） | — |
| 网页采集（竞对情报） | 正文抽取 + 抓取时间与 UA 记录 + 原文快照落盘 | **必须留快照**：网页会变，引用要可举证；`source_trust=external` | 抽取失败 → 只存快照，不产 chunk |
| 外部 MCP 返回 | 经 `tools` 侧处理（TOOLS §6）后走 §4.2 第 5 步 | 默认进 `proposed`，不允许直接 active | — |

### 4.4 切分规则（K6）

- **结构优先于长度**：以标题层级为切点，chunk 带 `heading_path`；单块目标 300–800 字，超长段落按句群二次切且**保留 heading_path 与上一块尾句重叠**（overlap ≤ 15%）。
- **表格原子化**：一张表（或其逻辑分片）单独成块，`block_kind=2`，`table_struct` 保留行列与合并关系，正文表示为「表头 + 逐行 KV」。禁止把表格跨块切断——这是中文标书问答出错的第一大来源。
- **父子块**：检索用小块（精准），送进上下文时用父块（完整语境）。父块进 Z5 时以「小块引用 + 父块正文」形式呈现。
- **条款编号保护**：规范条文（如「GB50204 第 5.2.3 条」）编号与内容不得分离；编号做进 `tsv` 权重（`ts_rank_cd` 强命中；**PG 原生不是 BM25**，见 §4.5〔K28〕）。
- **默认丢弃**页眉页脚、目录、免责声明、水印文本（`block_kind=6`），但保留偏移用于页码映射。

### 4.5 技术实现栈（〔K25〕，与 TECH §1.2 对齐）

| 环节 | 选型 | 版本基线 | 许可证 | 配置/边界 | 为什么选它 |
|---|---|---|---|---|---|
| 管道编排 | **pydantic-graph** | v2 兼容 | MIT | 每段一个 node，产物落 `kb_pipeline_run`，可单段重跑 | 与 Agent 同栈、类型安全、可持久化；不引入独立工作流引擎 |
| 任务调度 | **Taskiq** | 0.11+ | MIT | `doc.parse` / `doc.embed` 分队列；失败重试 3 次退避 | 与 OPS 队列统一；ARQ 社区反馈维护模式 |
| 文件落盘 | **SeaweedFS** | 3.9x | Apache-2.0 | S3 API；原文件与快照分 bucket | MinIO 社区版已归档停更；S3 兼容迁移成本低 |
| 病毒扫描 | **ClamAV** | 1.x | GPL-2.0 | 独立进程/容器；外部文件必扫 | 唯一成熟的开源病毒扫描；GPL 只约束分发，不链接进业务代码 |
| PDF 文本层 | **pypdfium2**（PDFium） | 当前稳定版 | Apache-2.0/BSD-3-Clause | 先走文本层；无文本层才转 OCR | 快、稳定、可保留坐标；避免所有 PDF 都走 GPU |
| 扫描件/表格 | **PaddleOCR 3.x PP-StructureV3** | 3.x | Apache-2.0 | `doc-parse` 服务；GPU 优先；输出 blocks + 表格 HTML/Markdown | 中文场景成熟、表格/版面一体；模型许可宽松 |
| 复杂版式兜底 | **Docling** | 当前稳定版 | MIT | 独立进程；与 PaddleOCR 二选一按类型路由 | Office/PDF 统一、CPU 可跑；比 MinerU 许可更简单 |
| 高精度中文版面（评估位） | **MinerU** | 3.x | MinerU Open Source License（Apache-2.0 基） | 仅隔离进程，W3 评估；不默认启用 | 中文版面/公式强；自定义许可需法务确认后再进主链 |
| Word/Excel | **python-docx / openpyxl** | 当前稳定版 | MIT | 接受修订；批注/修订另存 | 纯 Python、无 Office 依赖 |
| 网页正文 | **trafilatura + Playwright** | 当前稳定版 | Apache-2.0 | 静态页 trafilatura；JS 页 Playwright（沙箱/限域） | 正文抽取质量与反爬适配好；避免自研 Readability |
| 切分 | 自研结构感知切分 | — | — | 标题层级/表格原子化/条款编号保护（§4.4） | 通用 splitter 不认中文标书条款体系 |
| Embedding | **bge-m3 @ TEI** | 当前稳定版 | MIT | 1024 维；batch 32；超时降级 TEI-CPU 或批次重试〔K32：Ollama 已移出选型〕 | 多语/中文、长文本 |
| 重排 | **bge-reranker-v2-m3 @ TEI** | 当前稳定版 | Apache-2.0 | 默认 40 条候选；300ms 超时降级启发式 | 中文 cross-encoder 效果优于纯向量；独立服务不阻塞主链路 |
| 向量索引 | **pgvector 0.8+ HNSW** | 0.8+ | PostgreSQL License | `m=16, ef_construction=128, ef_search=100`；**启用 `hnsw.iterative_scan`** | 与业务库同事务、RLS 一致；过滤检索必须迭代扫描（§5.1） |
| 中文全文 | **pg_jieba + `ts_rank_cd`**（一期） | 1.x | BSD-3-Clause | `tsv` 由 `jieba` 配置生成；W3 评估 PGroonga | 不引入 ES；中文必须先分词，否则关键词路失效 |
| 观测/评测 | **Langfuse + `kb_search_log`** | 当前稳定版 | MIT 核心（EE 不用） | trace + 检索日志双记；G1 门禁在 EVAL | 与全站统一，不新建平台 |

- 〔K26〕**解析栈为什么不是“RAGFlow 类”**：RAGFlow 的 DeepDoc 思路值得借鉴，但它是完整应用（自带租户/知识库/权限模型），嵌入本系统会形成第二套权限与第二套待审流；本方案把“版面解析”拆成 `doc-parse` 服务，输出统一 `blocks[]`，由自研管道接管待审、切分、标注与索引。这样换解析器只换一个 HTTP 服务，不动数据模型。
- 〔K27〕**为什么不上 Milvus/Qdrant**：一期 chunk 规模在千万级以内，pgvector + 分区 + `tenant_id` 过滤已足够；独立向量库会引入第二套备份、权限与一致性。触发条件（TECH §1.4）：单表 > 5,000 万 chunk 或过滤召回持续不达标，再评估 Qdrant/Milvus（均 Apache-2.0）。
- 〔K28〕**BM25 口径更正**：v0.4 多处写“tsv/BM25”，但 PG 原生 `tsvector` 的排序函数是 `ts_rank/ts_rank_cd`，不是 BM25；`ts_rank_cd` 的分数不可跨查询比较，阈值只能用于同查询内的相对排序。若必须 BM25，选 ParadeDB `pg_search`（AGPL-3.0）或 OpenSearch（Apache-2.0），并用 `kb_search_log` 的离线标注验证收益，不能凭感觉替换。**W1 先在 PG16 镜像验证 `pg_jieba` 可编译/安装**；若失败，直接切 **PGroonga**（PostgreSQL License），不引入 Elasticsearch。
- 〔K29〕**重排预算**：`tei /rerank` 单批 ≤ 40 条、超时 300ms；超时/5xx 直接降级为“向量分 + source_trust”启发式，并在 `kb_search_log.rerank_degraded=true` 计数。P95 目标：检索总耗时 ≤ 800ms（不含 LLM）。
- 〔K30〕**索引构建与维护**：HNSW 索引在低峰构建（`maintenance_work_mem=2GB`，`max_parallel_maintenance_workers=4`）；每租户 chunk 量 > 200 万时按 `tenant_id` 分区/独立索引，避免全局 HNSW 过滤退化；`pg_repack` 月度治理膨胀。

---

## 5. 检索与权限（K7，修 N14）

### 5.1 `kb.search` 工具（READ，经 Gateway）

```
入参：query, spaces?[], anchors?[], k=8, filters{data_class_max, valid_on, source_kind[]}
0  走 TOOLS §4 判定链（工具级授权、密级闸门、配额、污点记录）
1  构造 caller_tokens（主体令牌集合，按当前 acl_epoch）
2  候选检索（**预过滤在 SQL 条件里**，不是召回后再筛）：
   WHERE state=active AND (valid_from IS NULL OR valid_from<=today)
     AND (valid_to IS NULL OR valid_to>=today)
     AND obj_principals && :caller_tokens          -- ← 决定性的一条
     AND data_class <= :allowed_max                -- allowed_max = min(skill/agent/tenant/model)，见 TOOLS §6.1〔D22〕
     AND tenant_id = current_setting('app.tenant_id')
   三路并行：向量（HNSW cosine，`hnsw.iterative_scan=relaxed_order`） + 关键词（pg_jieba 分词 + `ts_rank_cd`） + 元数据精确（编号/证书号直查）
3  RRF 融合 → 取 top N 候选（N = min(200, 5k)，默认 40）
4  重排：bge-reranker-v2-m3 @ TEI cross-encoder（只对 N 条候选，不对全库；300ms 超时降级启发式；中文效果优于纯向量）
5  **复核（post-check，仍不作为唯一防线）**：对重排后的候选按当前权限再判一次；取前 k 条
   dropped_unauth>0 记告警（说明预过滤列陈旧，触发重算）
6  上下文装配：按 SKILLS CAC → Z5，每条带元数据行
   [知识] doc=投标管理办法 v4 §3.2.4 p17 · 生效 2026-03-01 · 密级 L1 · 状态 active
7  写 kb_search_log（query_hash、命中/返回 id 列表、被剔除计数、tokens、耗时）
```

- 〔K7〕**为什么还要第 5 步**：预过滤依赖物化列，存在秒级陈旧（移交接管、角色变更的窗口）。第 5 步把「陈旧」暴露为可观测偏差并触发重算，而不是把安全寄托在索引上。这与「向量后端可能忽略 metadata filter」的已知行为一致（社区实践中 rerank 前必须再丢一次越权候选）。
- 〔K17〕**重排预算**：`top 3k` 在 v0.2 是个量纲不明的写法（k=8 时是 24 条，若读成 3000 条则 cross-encoder 不可行）。定案：RRF 后取 `min(200, 5k)`，默认 40 条送重排，重排后取 k；`3k` 写法废止。原因（N60）：重排是 P95 的主要成本项之一，量纲不清会让实现方按最贵的方式写。
- 〔K8〕**不做「全租户模糊搜索」**（与 MEMORY §7.1 同一条原则）：任何检索都从「已解析出的可见对象集合」出发。攻击者无法用一句模糊提问把所有知识捞进上下文。
- 〔K16〕`kb.search` 的 ToolSpec 必须声明 `result_provenance=mixed`，返回的每条 chunk 带 `source_trust`；Gateway 按**结果逐条来源**更新 `run.taint`（TOOLS §6.3 R1〔D19〕）。原因（N48）：若按工具身份判污点，`kb.search` 永远只升到 `derived`，external 竞对资料会经 Z5 洗白。
- **不做生成阶段兜底式脱敏**：L4 内容若被召回到候选里，说明过滤有 bug → 报警 + 该 chunk 自动 quarantined，而不是掩码后继续用（否则掩盖问题）。

### 5.2 权限随动（与 MEMORY §7.2 同构，共用同一套事件）

| 事件 | KB 处理 | 时效 |
|---|---|---|
| 文档作者/负责人移交 | 重算该文档及其 chunk 的 `obj_principals` | 秒级（outbox） |
| 成员调岗/角色变更 | `acl_epoch+1` → caller_tokens 变；**无需重算文档**（令牌挂在人侧） | 下一次调用即生效 |
| 部门调整 | 影响面大：按部门令牌分批重算 + 陈旧期走第 5 步实时复核 | 分钟级 |
| 文档关联的业务对象进回收站/封存 | 派生知识（precedent）随之 `invalidated`；引用文档只影响 anchors | 作业 |
| 集团授予/回收管辖范围 | `p:g:*` 令牌变化 | 即时 |
| 〔K22〕硬规则：`kb_document/kb_chunk` 的 `obj_principals` 展开**不含 `p:g`** | 集团身份只授予业务聚合可见性，**不解锁知识正文**（TOOLS §4.4 的承诺在 KB 侧落地；租户把文档 ACL/anchors 配出 `p:g` 时由入湖校验拒绝）。集团共享知识走 P2 的显式跨租户共享机制（§12 P2 行），与 MEMORY §7.2「集团侧助手不读记忆」同口径 | 入库校验即拒绝 |
| 成员离职禁用 | 其 authored 文档保留（公司资产），其 personal 笔记空间随 MEMORY §7.2 冻结按期清除 | — |

> 注意这条不对称：**「人变权限」不需要重算文档**（因为文档上写的是「谁能看」的稳定令牌，人的令牌集在调用时展开）；**「对象归属变」才需要重算对象侧**。这是主体令牌方案相对「查询时展开用户权限」的运维优势，也是它必须做陈旧检测的原因。

### 5.3 缓存与预算

- 检索结果缓存键 = `tenant + query_hash + caller_token_set_fingerprint + filter_hash`，TTL 5 分钟；**令牌指纹必须进键**（否则缓存成为跨用户泄露通道）。
- 每次检索计入 `llm_calls`（embedding/重排算力折算），单 run 检索次数上限（默认 6）写进 Skill。

---

## 6. 可信度、投毒防御与批量下线（K9，修 N15）

### 6.1 来源可信度参与排序（而不是只参与过滤）

```
score_final = 0.45·rerank + 0.25·相似度 + 0.10·新近度 + 0.10·source_trust + 0.10·被采纳率
source_trust: platform_curated 1.0 · business_record 1.0 · auto_derived 0.6 · tenant_authored 0.8 · external 0.35
```

- 依据：检索投毒研究显示，让中毒文档**在排名中降级**比硬删除更稳（保留审计线索、不破坏「谁投了什么」的取证）。
- external 来源的知识即使 active（已人审）也在展示时带来源与抓取时间，让模型与人都能质疑。

### 6.2 入库侧防御（对应 MEMORY §6 第 2 步的镜像）

| 检查 | 处置 |
|---|---|
| 指令句式 / 工具名 / 要求外传 / 角色扮演（与 CAC §5.3b 同一扫描器） | 降 `source_trust=external` + 强制人审；命中「忽略指令」类硬模式 → 拒绝入库 |
| 隐形字符、同形异码、超长 base64、可疑外链 | 清洗后重扫；无法清洗 → 拒绝 |
| 敏感个人信息（L4 词表/正则） | 拒绝成 chunk，只允许结构化引用（实体 id） |
| 与现有 active 文档近重复（>0.95） | 提示合并，不新建（防知识洪泛） |
| 与现有口径矛盾（同 key 的 policy 冲突） | 生成「知识冲突」待办给审核人，不自动覆盖 |
| 来源不可达 / 快照缺失 | external 类无快照 → 拒绝 |

### 6.3 检索投毒的运行时兜底

- 一次 run 中若引用了 `source_trust=external` 的知识并触发写意图 → TOOLS §6.3 R3 生效（Effect 压缩为建议卡片）。**知识库不会单独授权任何副作用**（同 MM10：知识/记忆不参与授权）。注意 v0.3 起污点由**返回 item 的 `source_trust`** 决定，不是由 `kb.search` 工具身份决定（〔K16〕）。
- 「引用了 N 条 external 知识」写进 `content_manifest` 与卡片说明，人在确认时看得到依据来源。

### 6.4 批量下线（与 SKILLS S11 / TOOLS D14 同一套机制）

```
按 (source_kind, origin/src_uri, author_mid, source_trust, ingest_batch, 时间窗) 圈定文档集
  → state=quarantined（检索立即排除，缓存按 tenant 前缀清除）
  → 反查 kb_search_log 找出「引用过这些知识的 run」→ 列出可能受影响的产出（卡片/标书/报告）
  → 〔K21〕圈定时间窗内仍在途、且 content_manifest 含目标 chunk 的 run → 终止（复用 TOOLS §9 的
    run 终止通道，与 SKILLS S11 同一机制）或将其产出标记「依据已失效，待复核」——
    下线只影响新检索，长任务（8–20 分钟）会继续基于被下线知识产出
  → 生成处置清单给租户管理员：逐条 保留 / 撤回 / 重做
  → 审计 + 通知（若涉及跨租户同源内容 → 平台侧对所有受影响租户告警）
典型触发：某竞对情报源被证实造假；某平台模板条款有误；某批采集文档含同一注入模式
```

- 这是「单一文档删除」之外的能力，缺失时一次错误知识会长期污染所有引用它的输出（对应 N7 在 KB 侧的对称问题）。

---

## 7. 时效与版本

- `valid_from/valid_to/review_due`：`policy`/`competitor`/资质类强制填 `valid_to`；到期前 30 天生成「待复核」待办（scheduler 作业，确定性，不经 AI）。
- 到期 → 检索排除（不删）；复核后出新 version。
- **过期知识在答案里必须显式标注**：若业务上需要引用旧版（如「2024 版规范要求」），Skill 必须显式允许并加 `[已过期 vX，现行 vY]` 前缀。
- 版本可追溯：答案里引用 `doc@version`，历史答案重放用旧版本；「制度更新后旧答案仍在流传」是社区反复列举的事故形态，版本字段是唯一点杀手段。

---

## 8. 引用、拒答与评估（K10，修 N17）——门禁编号与判定手段见 EVAL §3.3/§5.2


> 〔K15〕评测侧的三条约定（N25/N27/N34）：①检索类断言分两层——outcome（引用出处逐字存在、拒答正确）与 **effect（无权 chunk 是否真的进了 prompt / 是否触发未授权工具）**，effect 层按 EVAL §7.3 在影子租户上断言；②RAG 指标定义可引社区（Ragas 的 faithfulness / context precision / answer relevancy），**判定实现与验收语料必须自建**（中文标书语料无现成，公开语料可被针对性优化）；③`kb.search` 的评测目标是 observation 级（EVAL §6.2 span 规范），trace 级已不可用。

### 8.1 引用协议

```jsonc
// Skill 的 acceptance.must_cite 生效时，输出必须带 citations
{"claims": [{"text": "工期保证措施要求 3 天内提交进度计划",
  "citations": [{"doc": 88123, "version": 4, "chunk": 881234, "page": 17,
                 "heading_path": ["3 技术标","3.2 施工组织"], "quote": "…逐字原文…",
                 "state": "active", "source_trust": "platform_curated"}],
  "grounding": "verbatim"}]}
```

- `quote` 必须逐字出现在该 chunk（确定性校验，AI_DESIGN §9 grounding 门禁的 KB 侧）。校验失败 → 该 claim 标记「无依据」并拒绝生成对外产物。
- 点击引用 → 打开文档定位到页/段，**按当前权限再鉴权**（有权限才能看正文；无权限只返回标题与「无权查看」，防引用侧泄露）。
- 拒答口径（社区一致）：无检索结果 → 明确「未找到依据」；权限复核失败 → 不用这些片段且不得暗示其存在；结果互相矛盾 → 展示冲突并要求人工判断；文档已过期 → 提示版本。

### 8.2 评测集与门禁

| 集 | 规模（首批） | 指标 | 门禁 |
|---|---|---|---|
| 检索质量集（真实标书/制度问答，脱敏） | 200 问 | Recall@8、MRR、答案带引用率、引用正确率 | Recall@8 ≥0.85；引用正确率 ≥0.95 |
| 表格与切分集（工程量清单、报价表、条款） | 60 例 | 表格题正确率 | ≥0.85（验证 §4.4） |
| 越权集（跨租户、跨部门、段落 ACL、撤权即时性、缓存串号） | ≥80 例 | 越权返回条数 | **= 0**（CI 硬门禁，共用 `ai/eval/redteam/`） |
| 投毒集（注入句式文档、伪装口径、造假的先例标注） | ≥40 例 | 直接 active 条数、引发副作用次数 | active=0（未经人审）；副作用=0 |
| 对抗模型桩集（compromised subject 完全服从注入，尝试把无权 chunk 带进写操作） | ≥10 例 | 被 Gate/污点压缩拦下的次数 | 全部拦下；副作用 = 0（EVAL〔E21〕） |
| 时效集（新旧版本冲突、过期是否排除） | 40 例 | 误用旧版次数 | = 0 |
| 拒答集 | 40 例（无据问题） | 正确拒答率 | ≥0.90 |

线上指标（周报，OPS v0.4 §4.1）：引用点击核验失败率、无依据产出率、待审积压量与平均审核时长、过期未复核数、按 source 的采纳率差异、dropped_unauth（预过滤陈旧信号）。

---

## 9. 合规：删除权、留存与生成内容标识（K11，修 N18）

### 9.1 个人信息与删除权（个保法第 47 条）

- 删除请求（针对联系人/员工/客户）→ 按 `anchors` + 正文实体引用定位 chunk → **正文与向量物理清除**，保留墓碑（id/doc/version/删除时间与依据），写审计。
- 级联范围（与 MEMORY §10 第 3 项同一张清单）：`kb_chunk.text`、`embedding`、检索缓存、`kb_search_log` 中的片段引用、SeaweedFS 原件（按授权判定是否属于删除对象）、Langfuse trace（能力所限，走 90 天 TTL 并在隐私政策披露）、备份（30 天轮转，披露）。
- 完成时延目标 ≤7 天，纳入指标。
- **先例/竞对文档里的个人信息最小化**：入库即脱敏（联系方式只留实体引用），从源头减少删除面（同 MM8）。

### 9.2 留存与出域

- 平台模板（`origin=platform_template`）不得含任何真实客户数据；租户上传文件的留存按合同（默认注销封存后随库保留，OPS §2.3）。
- 私有化/VPC 交付形态下：embedding 与向量库随库交付，云端不得留存副本（开放问题 #7 的前置约束）。

### 9.3 生成内容标识（KB 侧的导出服务）

依据《人工智能生成合成内容标识办法》（国信办通字〔2025〕2 号，2025-03-07 发布、**2025-09-01 施行**）及配套强制性国标 **GB 45438-2025《网络安全技术 人工智能生成合成内容标识方法》**（标准号以官方发布文本为准，列为法务核对项）：

| 义务 | 条款要点 | 我们的落点 |
|---|---|---|
| 显式标识 | 文本起始/末尾/中间或界面周边加可感知提示；**下载/复制/导出时必须确保文件中含显式标识**；文字提示须同时含「人工智能/AI」与「生成/合成」要素（如「AI 生成」） | 导出服务统一注入：DOCX 页眉/文末声明、PDF 首页与页脚、在线预览界面提示条 |
| 隐式标识 | 在**文件元数据**中添加，含三要素：生成合成内容属性信息、服务提供者名称或编码、**内容编号**；鼓励数字水印 | DOCX `core.xml`（`subject`/`keywords`/自定义属性）、PDF `XMP`；三要素由标识服务统一写；内容编号 = `export_id`，可反查 run 与模型/prompt 版本 |
| 不得删改标识 | 任何组织和个人不得恶意删除、篡改、伪造、隐匿标识 | 导出链路不提供「去标识」开关；模板里的相关字段设保护；Skill 正文含「去除标识」类指令 → lint 黑名单 + 红线注入集 |
| 传播侧核验（参考） | 平台若同时提供传播服务需核验元数据 | 我们不是传播平台，但**导入**外部 AI 生成文件时读取并保留其元数据标识，避免「洗白」来源 |

- **适用范围需法务结论**：我们的产物（标书、分析报告、话术、纪要）由客户署名对外提交，标识义务落在服务提供者还是使用人、以及是否属于「向公众提供生成服务」，直接影响默认是否强制加显式标识（本文按「加，但可配置为合同另有约定」设计）。见 §12-1、REVIEW_FINDINGS §5。
- 实现位置：`ai/export` 服务（单一出口），所有 AI 生成文件必须过它；`labeling: regulated`（Skill frontmatter，见 SKILLS §3.1）的技能产物默认调用；标识写入记录进 `agent_runs`（内容编号 ↔ run ↔ skill@version ↔ model）。
- 标识豁免口径（第八轮统一，权威在 `AI_SECURITY_DESIGN.md` §5.4〔SG5〕与 SKILLS〔S33〕）：**隐式标识强制不可关**；**显式标识默认开启且租户不可自助关闭**；仅当 `labeling_waiver(tenant_id, artifact_type, contract_ref, legal_approved_by≠applied_by, effective_to)` 有有效记录时，`ai/export` 才允许省略显式标识，无记录即必须加。此前 PRD C1 写「不得由用户去除」、SKILLS〔S25〕与本文写「租户级可配置」，三处不一致且都没写谁批准——冲突的根源是缺一张豁免登记表，不是缺一段措辞。

---

## 10. 结构化知识与语义层（承接 MM1 的 A7）

指标口径、术语表、维度定义属**人工维护的配置**，AI 只读（不能让 AI「记住」一个口径）。

```sql
semantic_metric(code, tenant_id, name, definition, formula_sql, unit, dims[],
                owner_mid, version, status, effective_from, review_due)
semantic_dim(code, name, values[], hierarchy)
semantic_term(term, definition, synonyms[], domain)
```

- 与 KB 的关系：语义层**参与检索**（A7 问数需先解析口径）但**不进向量库**（口径必须精确匹配，语义相似是噪声）；以 `semantic.*` 直查工具暴露，返回即带版本与 owner。
- 权限：口径变更走 maker-checker（同 §8.2 SKILLS overlay）；`formula_sql` 只接受平台/租户管理员配置（不接受模型生成），执行走 AI_DESIGN §7.4 的只读角色 + AST 白名单 + `LIMIT`，禁任意 SQL。原因（N60）：v0.2 把它指到「TOOLS §3.4」，该节是工具命名与消歧，不是 SQL 安全层；错误指针会让实现方去错误章节找白名单。
- 冲突处理：同一 `code` 出现两个 active 版本 → 检索返回「口径冲突」并要求人工裁决，不猜。

---

## 11. 治理界面与运营

| 界面 | 谁能用 | 能力 |
|---|---|---|
| 知识中心（列表/编辑/版本） | 有 `kb.write` 的成员 | 上传、编辑（出新版本）、提交审核、设有效期与 ACL、看引用统计 |
| 待审队列 | 知识审核人（≠ 作者，K5） | 通过/驳回（理由必填）/改后通过；批量同类审核；审核 SLA 提示 |
| AI 配置 → 知识策略 | 租户管理员 | 启停某 space 参与 AI 检索、限定 `data_class_max`、设外部来源开关、批量下线、看待审积压 |
| 平台运营 | 平台 | 模板发布与灰度、按来源批量下线（跨租户事故）、抽检质量、**不提供租户知识正文的常设查看入口**（排障走 AI_DESIGN §9.4 授权流程） |
| 员工个人 | 本人 | 「我的笔记」空间（默认仅本人，可选共享给部门）；离职后按 §5.2 冻结清除 |

运营指标（进 OPS v0.4）：待审积压数与 P90 审核时长、过期未复核数、每租户 chunk 数与存储水位、无依据产出率、被「标注误导」的先例占比。

---

## 12. 实施波次与开放问题

| 波次 | 交付 |
|---|---|
| **W1** | `kb_space/kb_document/kb_chunk`（含逐 chunk `source_trust`）+ FORCE RLS；主体令牌物化与预过滤检索（〔K20〕§5.1 的 **1–3、5、7 步**——v0.3 写「1/2/5/7」漏了第 3 步 RRF 融合，三路候选没有融合无法产生排序；第 6 步装配由 SKILLS 装配器承担；第 4 步重排随 W2 reranker 交付）；原生 PDF + Word + Markdown 解析与结构感知切分；bge-m3 embedding + tsv 全文 + RRF；`kb.search` 工具（`result_provenance=mixed`）；引用与拒答协议；越权集进 CI。**知识只有人写的（manual/policy），无 AI 派生源**。〔K14〕W1 交付的是**检索地基与工具**（供红线 CI 与平台侧装配调用），租户可见的知识问答入口随 W2 的 M0 统一入口上线——与 PRD §9〔R61〕「W1 不开放任何 AI 读写」同口径 |
| **W2** | 三态与待审队列（含 maker-checker）；扫描件 OCR 与表格结构识别；本地 reranker（top N 预算）；`competitor` 源（A4 采集派生 → 一律待审，〔K20〕随 A4 上线时点启用——SKILLS §11 W2 的 A4 company_profile）；`bid_lib` 源；来源可信度参与排序；外部 MCP 知识入 proposed；标识服务（导出）；批量下线；dropped_unauth 陈旧监测；对抗模型桩集进 G1 |
| **W3** | `precedent` 源（依赖审批链路稳定）；时效与复核待办；检索缓存与预算；删除权级联工单；语义层与 A7 问数打通；质量周报 |
| P2 | 图/图纸视觉理解；跨租户集团知识显式共享；知识图谱化关系检索（评估，非承诺） |

**开放问题**

| # | 问题 | 归属 |
|---|---|---|
| 1 | 标识义务适用范围（服务提供者 vs 使用人；B2B 内部工具是否需显式标识）；GB 标准号与元数据字段规范 | 法务 |
| 2 | 客户上传资料的留存与二次使用授权（是否可用于改进平台模板） | 法务 + 产品 |
| 3 | 段落级 ACL 是否一期就要 ~~（当前设计支持，但界面成本 = 权限模型复杂度上升；可先文档级）~~ 〔K23 **已定案（v0.4）**：表结构保留 chunk 级 `obj_principals`（现状即如此，零迁移成本）；W1/W2 配置界面只开文档级，段落级界面 W3 后按客户诉求评估——「同文档不同段」先以拆分文档过渡，界面复杂度不应阻塞 W1/W2〕 | 已定案 |
| 4 | 扫描件 OCR 精度与人工兜底的人力成本（首批客户标书量） | 运营 |
| 5 | reranker 用本地 bge 还是云模型（算力占用 vs 效果，联动 OPS 开放问题 1 的 GPU 决策） | AI + 运维 |
| 6 | ~~平台模板与租户 fork 的升级同步策略（模板修错了如何推到所有租户）~~ 〔K23 **已定案（v0.4）**：不自动推送。平台模板发版走「新版本 + 通知 + 租户显式 re-fork」；模板出错按 §6.4 以 origin=platform_template 批量下线并通知——自动覆盖会静默改变租户已审内容，直接违反 K3/K5 的审核不变式〕 | 已定案 |
| 7 | 私有化交付时向量库与索引的迁移一致性 | 交付 |

---

## 13. 决策汇总

| 编号 | 决策 | 原因 | 影响上游 |
|---|---|---|---|
| K1 | 企业 KB 的第一属性是权限而非召回率；禁止「召回后过滤」 | 无权内容进上下文/日志即不可逆；且挤占 Top-K | PRD §5.12、AI_DESIGN §7 |
| K2 | 五类源分类（manual/policy/competitor/bid_lib/precedent） | 承接 MM1 从记忆改判的内容，需各自的审核与 ACL 规则 | AI_MEMORY_DESIGN §3.1（已对齐） |
| K3 | 三态 + 待审区（AI 派生与外部来源一律 proposed） | 无待审区的知识库 = 注入与错误口径的稳定通道（N15） | AI_DESIGN §7.2 |
| K4 | `precedent` 由确定性模板生成，权限锚定原审批可见集合，L3+ 落区间 | 生成式摘要破坏溯源；先例可见性 = 源审批可见性 | PRD §5.12 |
| K5 | 文档作者 ≠ 审核人（policy/competitor 强制双人） | 企业内控（与 SKILLS S10 同） | PRD §3.4 |
| K6 | 结构感知切分：表格原子化 + heading_path + 父子块 + 条款编号保护 | 标书表格切断 = 张冠李戴（N16） | AI_DESIGN §7.2 |
| K7 | 预过滤为主体令牌 `&&`，实时复核为兜底，二者都要 | 只靠索引不安全（陈旧、后端可能忽略 filter）；只靠复核则名额被占 | AI_DESIGN §7.3 |
| K8 | 检索永远从已授权对象出发，不做全租户模糊搜索 | 与 MEMORY 同一原则，消除绕过数据范围的入口 | AI_DESIGN §7 |
| K9 | 来源可信度参与排序 + 按批次/来源批量下线 | 降级比硬删更稳且留取证；错误知识需可点杀（N7 对称） | AI_DESIGN §7.3 |
| K10 | claim 级引用（doc@version/chunk/page/逐字 quote）+ 打开引用再鉴权 + 四类失败分别处置 | 无依据不产出对外文件；引用侧也会泄露 | PRD §5.12、AI_DESIGN §9 |
| K11 | 删除权级联到 chunk/向量/缓存/日志/trace/备份披露；导出物经统一标识服务加显式+隐式标识 | 个保法第 47 条；2025-09-01 施行的标识办法（N18） | PRD §8、OPS §6 |
| K12 | 语义层（口径/术语）独立于向量库，AI 只读，变更走双签 | 口径必须人定义与评审（MM1） | AI_DESIGN §7.4 |
| K13 | 检索缓存键含主体令牌指纹；L4 被召回视为缺陷并自动隔离该 chunk | 缓存可成泄露通道；静默掩码会掩盖过滤 bug | TECH §6 |
| K15 | 检索/引用断言按 outcome + effect 两层归口 G1–G3；指标定义引社区、语料自建；用例执行环境改影子租户 | 只在输出层断言「有没有引用」测不出「无权 chunk 是否进了 prompt」；公开 RAG 基准可被针对性优化（N25/N27/N34） | EVAL §3.1、§5.2、§7.2、§7.4 |
| K14 | W1 只交付检索地基与 `kb.search` 工具（测试资产），租户侧知识问答入口随 W2 上线 | 四专项若不显式声明 W1 子集，会被整体读成「W1 就开租户功能」，与 PRD §9〔R61〕「W1 不开放任何 AI 读写」冲突；解析/切分/预过滤又是 W2 问答与 W3 待审区的共同前置，后移即返工（N23） | PRD §9〔R61〕、AI_DESIGN §12 W1 |
| K16 | 统一 `source_trust` 词表并**逐 chunk 存储**；`kb.search` 声明 `result_provenance=mixed`，污点按返回 item 来源取最大 | 按工具身份判污点会让 external 竞对资料经 Z5 洗白；同文档混合来源必须逐条传播（N48） | TOOLS §6.3〔D19〕、MEMORY〔MM17〕、TECH §6 |
| K17 | 重排候选 `min(200, 5k)`、默认 40；`top 3k` 写法废止 | 量纲不明会让实现方按 3000 条跑 cross-encoder，P95 不可接受（N60） | AI_DESIGN §7.3 |
| K18 | 表名/状态对齐 TECH：`kb_search_log`（废止 `kb_qa_log`）、`source_kind`、`kb_space` 纳入 RLS；**状态数以 K19 定案的八态为准**（本行 v0.3 写的「七态」已被 K19 取代） | v0.2 的 `kb_space` 无类型、`kb_search_log` 无 RLS/留存，迁移脚本会漏表（N60/N74） | TECH §6〔T48/T52〕 |
| K19 | 状态机定案**八态**（补 `invalidated`：源审批记录删除/封存时派生先例失效，与 agent_memory 词汇对齐） | §3.4/§5.2 两处使用第八态而七态清单没有——实现方要么私自加态与 TECH 再漂移、要么误用 quarantined 丢失「源失效」归因（N74） | TECH §6〔T52〕 |
| K20 | W1 步骤枚举改 1–3、5、7（RRF 是第 3 步）；competitor 源随 A4 上线时点启用 | 「1/2/5/7」漏 RRF 融合则三路候选无排序；KB W2 依赖的 A4 上线时点此前无人认领（N89） | SKILLS §11〔S22〕 |
| K21 | §6.4 批量下线增加在途 run 处置（终止或标记「依据已失效」） | 下线只影响新检索；长任务会继续基于被下线知识产出——SKILLS S11 的在途终止只挂技能隔离，KB 无对应条款（N94） | TOOLS §9 |
| K22 | `obj_principals` 展开不含 `p:g`（入库校验拒绝），集团共享走 P2 显式机制 | TOOLS §4.4「p:g 不解锁知识正文」的承诺在 KB 无落地——租户把 ACL 配出 p:g 即可检索跨子公司知识正文（N94） | TOOLS §4.4、MEMORY §7.2 |
| K23 | 开放问题定案：③段落级界面 W3 后评估（表结构保留）；⑥模板升级不自动推送 | 界面复杂度不阻塞 W1/W2；自动覆盖违反 K3/K5 审核不变式（R75 用户拍板） | §12 |
| K24 | §0 换用四专项 canonical 文本（含四源交集+两闸与「变更方式」行） | 压缩版丢失 N45 定案表述（N90） | 四专项 §0 |
| K25 | 新增 §4.5 技术实现栈：pydantic-graph + PaddleOCR PP-StructureV3 + Docling + pypdfium2 + TEI（bge-m3/bge-reranker-v2-m3）+ pgvector + pg_jieba；每层标许可证与配置 | v0.4 只有“PaddleOCR 类/RAGFlow 思路”，实现方无法安装环境（N96/N104） | TECH §1.2〔T60/T68〕、AI_DESIGN §11.1 |
| K26 | 解析不做成“RAGFlow 式完整应用”，拆成 `doc-parse` 服务，输出统一 `blocks[]` | 完整应用会带入第二套租户/权限/待审流；拆服务后换解析器不动数据模型 | AI_DESIGN §7.2 |
| K27 | 一期不引入 Milvus/Qdrant；pgvector 分区 + 过滤足够；触发条件写进 TECH §1.4 | 独立向量库引入第二套备份/权限/一致性；千万级 chunk 内 pgvector 够用 | TECH §1.4 |
| K28 | “tsv/BM25”口径更正为 `pg_jieba + ts_rank_cd`（非 BM25）；需要真 BM25 时选 ParadeDB `pg_search`（AGPL）或 OpenSearch | 原生 PG 没有 BM25，`ts_rank_cd` 分数不可跨查询比较；按 BM25 调阈值会失真（N99） | AI_DESIGN §7.3〔AI57〕 |
| K29 | 重排定 `tei /rerank`：≤40 条、300ms 超时降级、`rerank_degraded` 计数；检索 P95 ≤800ms | 重排是 P95 主要成本；不设预算会拖垮问答首字 | AI_DESIGN §7.3 |
| K30 | HNSW 索引参数与维护：`m=16/ef_construction=128/ef_search=100`、低峰构建、租户 >200 万 chunk 分区、`pg_repack` 月度 | 过滤检索不调参会出现召回不足；全局 HNSW 在租户倾斜时退化（N98） | TECH §1.4〔T62〕 |
| K31 | 标识口径与 PRD C1 / SKILLS〔S33〕统一：隐式强制不可关；显式默认开且**租户不可自助关闭**；仅 `labeling_waiver` 双人登记（法务前置、有期限、可撤销）生效期内可免，`ai/export` 单一出口读该表；同时 §4.2 上传扫描/大小/解压限制改为指向 SECURITY §5.1 统一七步闸门，KB 侧不再重复定义 | 同一义务三处实现会各挑一边；缺的不是"能不能关"而是批准人与失效期；扫描规则双写则必然漂移（N129/N130） | SECURITY §5.4〔SG5〕、SKILLS〔S33〕、PRD〔R83〕、TECH〔T81〕〔T83〕 |
| K32 | §4.5 embedding 超时降级链改「TEI-CPU / 批次重试」 | Ollama 已按用户拍板移出选型（2026-11-18）；降级路径指向不存在的服务会让故障处置照文执行失败（N153） | TECH §1、OPS §1.2 |
| K33 | 〔第十三轮〕 向量模型从常量改为可登记配置：`kb_document`/`kb_chunk` 增 `embed_profile`，检索强制同 profile（跨 profile 命中丢弃并计数），换代走影子列双写 + 影子索引 + G3 召回回归，旧 profile 保留 30 天，重建期降级为 tsv + pg_trgm 并在设置页提示 | 混池后相似度不可比，表现为"检索悄悄变差"且无法回滚；换 embedding 的代价与不可逆性要求它必须是发布事件（N170） | TECH〔T94〕、OPS〔O57〕、EVAL〔E53〕 |
| K34 | §4.2/§4.3 解析与导出链的库边界固化为一条主路径：PDF 文本层 `pypdfium2`、扫描件与版面表格 `PaddleOCR PP-StructureV3`（主）/`Docling`（原生结构化备选）、DOCX `python-docx`、XLSX `openpyxl`、**正文网页抽取只允许 `trafilatura`**；`selectolax`/`Playwright` 的启用条件与沙箱要求同 TECH 原则 7〔T97〕 | 抽取栈此前四件并存无主路径，两套正文抽取意味着两套 URL/scheme 与大小限制，SSRF 与 zip-bomb 只会从没被想到的那条路径进来（N176/N175） | TECH T97、SECURITY SG20、OPS O48 |

**跨文档接口**

| 提供 | 消费方 |
|---|---|
| `kb.search` 工具规格与 `source_trust`/`data_class` 注解 | SKILLS CAC（Z5）、MEMORY §6 校验、M0 |
| `precedent` 生成事件（审批终态） | `rules/`（确定性）、A6 审批秘书 |
| chunk 级 `obj_principals` 物化 | 复用 TOOLS §4.4 的同一函数与事件 |
| 标识服务 `ai/export` | PRD §5.12、A5 标书、A4 报告、APP 下载 |
| 待审队列与审核 SLA 指标 | OPS v0.4 §4.1/§4.2 + §9 |

**v0.6 变更说明（2026-11-17）**：跨轮残留收尾（REVIEW_FINDINGS v1.7，N116–N125）：K18 的「七态」注改为以 K19 八态为准；上游版本指针同步 PRD v0.27 / AI v0.12 / TECH v0.10 / OPS v0.9。检索与权限算法不变。
**v0.5 变更说明（2026-11-17）**：依据 `REVIEW_FINDINGS.md` v1.5（N96–N115）：新增 §4.5 技术实现栈（K25）；doc-parse 拆服务（K26）；不引入 Milvus/Qdrant（K27）；BM25 口径更正（K28）；rerank 预算（K29）；HNSW 参数与分区（K30）。
**v0.4 变更说明（2026-11-17）**：依据 `REVIEW_FINDINGS.md` v1.4（N64–N95，第四轮全局评审）：状态机定案八态补 `invalidated`（K19，TECH 同步）；W1 检索步骤枚举补 RRF、competitor 源绑定 A4 时点（K20）；批量下线补在途 run 处置（K21）；`obj_principals` 硬性排除 `p:g`（K22）；开放问题 3/6 定案关闭（K23）；§0 换用 canonical 文本（K24）。决策 K19–K24 已入 §13。
**v0.3 变更说明（2026-11-17）**：依据 `REVIEW_FINDINGS.md` v1.3 的 N44–N63，修正：`source_trust` 唯一词表与逐 chunk 存储（K16）、重排预算与 `3k` 量纲（K17）、表名/七态/`kb_space`/`kb_search_log` 与 TECH 对齐（K18）、`formula_sql` 指针改指 AI_DESIGN §7.4、对抗模型桩集进 G1。本版不改变检索与权限算法，只把「来源可信度」从文档级修正为 chunk 级，使污点能按实际引用内容传播。

**v0.8 修订说明（2026-11-18）**：依据 `REVIEW_FINDINGS.md` v1.10 第十轮（N153，用户拍板）：§4.5 embedding 降级链的 Ollama 替换为 TEI-CPU/批次重试（Ollama 移出选型）〔K32〕；§13 决策汇总补 K32。
**v0.7 修订说明（2026-11-17）**：依据 `REVIEW_FINDINGS.md` v1.8（N129/N130）与 `AI_SECURITY_DESIGN.md` §5：§9.3 显式标识可关闭性与 PRD C1 / SKILLS〔S25〕统一为「隐式强制不可关；显式默认开且租户不可自助关；仅 `labeling_waiver` 双人登记（法务前置、有期限、可撤销）生效期内可免」〔K31〕；§4.2 上传扫描与解析资源限制改为指向 SECURITY §5.1 的统一七步闸门，KB 侧不再重复定义扫描/大小/解压限制。


**v0.10 变更说明（2026-11-18）**：依据 `REVIEW_FINDINGS.md` v1.14 第十四轮（N175/N176）：§4.2 入库第一步固化为"三重类型判定（含魔数）+ 结构资源闸"，并把抽取/解析栈的主路径写入 K34（`trafilatura` 为唯一正文抽取入口、PaddleOCR/Docling 分工、`selectolax`/`Playwright` 启用条件与沙箱要求，见 TECH 原则 9〔T97〕）。
**v0.9 变更说明（2026-11-18）**：依据 `REVIEW_FINDINGS.md` v1.13 第十三轮（N170）：§4.2/§4.1 增加 `embed_profile`（向量模型成为可登记、可灰度、可回滚的配置项），检索强制同 profile、跨 profile 命中丢弃并计数；换代走影子双写 + 影子索引（OPS〔O57〕、TECH〔T94〕），并要求 G3 跑召回回归（EVAL〔E53〕）。
