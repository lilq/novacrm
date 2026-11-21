# NovaCRM 需求与设计全局评审问题清单（REVIEW_FINDINGS）

| | |
|---|---|
| 文档版本 | v1.15（v1.14 → v1.15：第十五轮**开发档推理载体（llama.cpp）、单卡显存/内存预算与评测证据边界**，N189–N192；第十四轮 v1.14 = 组件补齐、载体更正与架构形态决策，N174–N188） |
| 日期 | 2026-11-18 |
| 评审对象 | 第一轮：`PRD.md` v0.35 · `TECH_DESIGN.md` v0.18 · `AI_DESIGN.md` v0.20 · `OPS_DESIGN.md` v0.17 · `AI_MEMORY_DESIGN.md` v0.12（N1–N23）<br>第二轮：评测与平台能力（含 Langfuse 官方文档 2026-11-17 快照）（N24–N43）<br>第三轮：**五份专项从全局视角的交叉评审**（SKILLS / TOOLS / MEMORY / KB / EVAL 同时对照 PRD / AI_DESIGN / TECH）（N44–N63）<br>**第四轮：全量十文档并行深读（PRD / TECH+OPS / AI+EVAL / 四专项四路）+ 逐条人工核验 + 跨组数字口径自查**（N64–N95）<br>**第五轮：技术选型与开源合规专项（框架/中间件/模型/推理服务/四专项实现栈）+ 社区资料核验**（N96–N115）<br>**第六轮：多用户记忆框架选型（Mem0/Memobase/Graphiti 等）**（无新增 N）<br>**第七轮：跨轮残留一致性收尾（版本指针/悬空表/信任档位/旧技术名/算术措辞）**（N116–N125）<br>**第八轮：平台安全基线 + Agent 集成复核（含新增第十一专项 `AI_SECURITY_DESIGN.md` 与两个集成定案）**（N126–N141）<br>**第九轮：第八轮落稿的社区核验（dsh 仓库原文逐字比对 / vLLM / Langfuse / 权重存在性）+ 库内一致性收尾**（N142–N152）<br>**第十轮：推理栈对齐用户实际环境（NInfer/Strata 开发、vLLM 生产、Ollama 移除）+ 判定器暂缓（国外基座 decide 权重不引入，含 GEV）**（N153–N156，用户拍板）<br>**第十一轮：GEV 深入核实（国内网络可用、收费=自托管）与候选国产化——判定器解冻，kev（Qwen3.5 基座）/Chinese Decision 接棒**（N157–N158，用户拍板第二次）<br>**第十二轮：GEV vs kev 十维对比入档选型 + 服务化载体修正（kev→kev.serve，vLLM 不能承载指针头）+ Modal 微调出境面封堵**（N159–N160） |
| 评审视角 | 跨文档一致性 + **企业级多租户 agent** 的安全与治理完备性（不是功能清单完备性）；第四轮增加**产品自洽性 / 算术可复核性 / 排期口径**；第五轮增加**开源许可 / 版本可安装性 / 过滤向量检索召回 / 推理服务承载**四个实现视角 |
| 产出 | 本文（问题清单）＋ **`AI_SECURITY_DESIGN.md`（第十一专项，v1.8 第八轮）** ＋ 五份既有专项 `AI_SKILLS_DESIGN.md` / `AI_TOOLS_MCP_DESIGN.md` / `AI_KB_DESIGN.md` / `AI_MEMORY_DESIGN.md` ＋ 新增评测专项 `AI_EVAL_DESIGN.md` ＋ 上游文档回写（PRD / AI_DESIGN / TECH / OPS）。**第十五轮（v1.15）不新增文档**：规格落点为 `TECH §1.2quater 开发机推理档位`、`TECH §1.5` 装配清单与 `OPS §1.4 开发机推理形态`；证据等级口径落 `AI_DESIGN §8.4 约束 7` 与 `AI_EVAL 〔E58〕` |
| 产出（第十三轮） | 本轮不新增文档，在既有十份内补「模型调用与切换」的权威章：`AI_DESIGN.md` §8.4 + `TECH_DESIGN.md` `ai_model_endpoint`/`ai_route_change` + `AI_EVAL_DESIGN.md` 门禁扩面 + `OPS_DESIGN.md` §1.3/§7 手册 + `AI_SECURITY_DESIGN.md` 端点登记基线 + PRD 行为规范第 11/12 条 |
| 编号 | 问题以〔N 编号〕标注；修订决策以专项文档的 S/D/K/MM/**E/SG** 编号为准，本文只索引落点。N1–N23 → S/D/K/MM 系列；**N24–N43 → `AI_EVAL_DESIGN.md` 的〔E1〕–〔E20〕**；**N44–N63 → 五份专项的 S15–S20 / D16–D24 / K16–K18 / MM16–MM18 / E21–E26**；**N64–N95 → 第四轮：R71–R76 / T50–T59 / O21–O30 / AI45–AI55 / E27–E36 / S21–S26 / D25–D30 / K19–K24 / MM19–MM25**；**N96–N115 → 第五轮：R77–R80 / T60–T72 / O31–O40 / AI56–AI65 / E37–E42 / S27–S31 / D31–D36 / K25–K30 / MM26–MM31**；**第六轮（记忆框架选型）无新增 N，改动索引见 §4.4：R81 / T73–T75 / AI66–AI68 / O41–O42 / MM32–MM40**；**第七轮（跨轮残留收尾）N116–N125 → PRD v0.27 / TECH T76 / AI69 / E43 / MM41 / O43 / K18 注**；**第八轮 N126–N141 → R82–R88 / T77–T85 / O44–O48 / AI70–AI73 / E44–E45 / D37–D39 / S32–S33 / K31 / MM42 / SG1–SG17**；**第九轮（第八轮落稿核验与收尾）N142–N152 → R89 / T86 / O49 / AI74 / E46 / D40 / S34 / SEC10**；**第十轮（推理栈对齐与判定器暂缓，用户拍板）N153–N156 → R90 / T87 / O50 / AI75 / E47 / D41 / K32 / MM43 / SEC11**；**第十一轮（判定器候选国产化，用户拍板第二次）N157–N158 → R91 / T88 / O51 / AI76 / E48 / SEC12**；**第十二轮（选型对比入档与载体修正）N159–N160 → R92 / T89 / O52 / AI77 / E49 / SEC13**；；**第十四轮（组件补齐、载体更正与架构形态决策）N174–N188 → R99–R105 / T97–T113 / AI87–AI93 / E54–E57 / S37–S38 / D46–D47 / SG20–SG22 / O61–O69（余见 §4.12）**；**第十五轮（开发档推理载体、单卡预算与评测证据边界）N189–N192 → R106–R109 / T114–T117 / AI94–AI96 / E58 / SG23+SEC17 / O70–O72**  |

---

## 1. 结论摘要

现有四份文档在**单文档内部**质量很高（PRD 的状态机与权限规则、TECH 的 RLS 与跨租户通道、AI 的四层架构与 Plan 协议、OPS 的 O1–O9 自我修订、MEMORY 的 MM1–MM10），但作为一套**可实现规格**存在三类系统性问题：

1. **跨文档漂移已经发生**：`AI_MEMORY_DESIGN.md` v0.1 事实上废止了 AI_DESIGN §5.1/§6.2/§12 与 TECH §6 的记忆定义，并且前向引用了三份当时并不存在的同级文档（含 §4.4 主体令牌、§6.3 污点追踪、D5 决策）。实现方按 AI_DESIGN 编码会做出与 MEMORY 冲突的表结构和覆盖规则，且无法定位被引用的规范。
2. **四路内容注入同一个 prompt，但没人定义装配契约**：Skill（可信指令）、知识库片段（不可信数据）、记忆（不可信数据）、工具结果（不可信）各自规定了自己的注入格式，拼接顺序、区块边界、token 预算、污染传播由实现者临场决定。在个人 agent 上这是效果问题，在企业多租户 agent 上是**安全边界问题**——间接提示注入的突破口正是「数据被拼进了指令的位置」。
3. **权限模型缺三块企业要件**：字段级授权没有进入 Gateway 的权限交集公式；租户可自配 URL（采集源/外部 MCP/ASR 回调）却没有出站管控，等于在内网里放了一个由客户控制目标的 SSRF 代理；Agent 没有独立身份与凭证生命周期治理，「谁授权了这个动作」在外部系统侧不可归因。

此外还有自治粒度过粗、交互与批处理共用队列、缺批量补救与熔断、缺 maker-checker、缺数据分级、合规义务未落到功能规格等 P1/P2 问题，合计 23 条（P0 七条 N1–N7、P1 十条 N8–N17、P2 六条 N18–N23），见 §3。

**第二轮（N24–N43，评测与平台能力）**的结论是：现有文档把「评测」写成一个章节而不是一套系统——指标口径分散六处（N24）、只测输出不测副作用（N25）、安全红线交给 LLM 判分（N26）、Git 与 Langfuse 双源无权威（N28）、评测在真实权限环境执行（N34）、评测数据落在缺审计与保留策略的自托管 OSS 上（N37）。这六条里 N25/N26/N34/N37 判为 P0：它们的共同后果是**门禁可以被合法地通过，而系统实际不安全**。产出为第五份专项 `AI_EVAL_DESIGN.md`（〔E1〕–〔E20〕）与八份上游文档回写。


**第十四轮（N174–N188）的结论是：主干架构没有被推翻，但暴露了三类"检查方法本身"的缺陷。**①**清单与条款不对表**：本轮从"你列的技术是否都能被业务引用且发挥作用"这个问题反查，发现 12 项"条款已要求、组件无承载"（导出与标识链 5 项、认证强度 2 项、密码学 1 项、预签名 1 项、供应链工具 3 项）——根因不是漏写，而是缺少 `check_manifest.py` 差集与`check_architecture.py` 依赖方向这两条可机检断言，已作为原则 10 与 §1.5 装配清单固化〔T98/T105/T108–T110〕。②**证据不穷尽就下结论**：第十轮"SGLang 全线移除"与第十二轮"kev 只能 kev.serve"两个定案，一手核查后被更正——SGLang 上游自 commit `ce66b3a`（2026-10-22，v0.5.21+）起原生提供 `systemone/kev.py`，vLLM 反而不承载指针头架构；坚持单载体只会逼出第二运行时〔T111/AI87/E54〕。同理，Clef 被按"国外系"排除是**用国籍口径代替条款口径**——`clef-flash` 基座就是 `Qwen/Qwen3.5-9B`（Apache-2.0）且 vLLM/SGLang 两侧原生支持〔AI88/E55〕。③**许可与引用必须可验证**：衍生模型的许可判定要看基座（GEV 仓库标 apache-2.0，基座是 Gemma-4），SPDX 为 NOASSERTION 时必须留 `license_evidence`；同名无关仓库真实存在（`SDCalvo/gev`、`rajna/Gev`、`onatm/gev`），故权重引用禁止裸名、必须 `owner/repo@revision + sha256`〔T99/T100/SG21〕。另：判定器一手窗口仅 8,192 tokens 与"总会选一个答案"的分布语义，使 `max_state_tokens`/`state_policy` 与"阈值不可平移"成为必须项〔AI91/E56/D47〕；"是否先建 AI 中台"也在 TECH §1.6 给出定案：**不先建**，改为契约冻结 → 真实业务烧边界 → ≥2 条触发才外抽〔T113/R105〕。

**第十五轮（N189–N192）的结论是：新增一个推理载体之前，先要看它是否让"证据"与"边界"变成可机检的断言。**触发点是用户澄清真实开发环境——**RTX 5090 笔记本（24GB VRAM / 64GB RAM），日常同时起多个 llama.cpp 实例做开发与评测**——并要求把 llama.cpp 补进推理工具、写清开发机选型指导。一手核验（llama.cpp 仓库与 PR #29818，2026-10-02 合并，原生 `/v1/systemone` 支持 `laya`/`julia-1`/`lev`/`openjev`/`kev`；`--models-dir`/`--models-max`/`--models-memory-margin`/`--models-preset`/`--n-cpu-moe`/`--cache-type-k`/`-v`/`--embedding`/`--rerank`/`--mmproj`/`--slots`/`--api-key` 逐项确认存在）后，三件事被暴露出来：①**开发档此前没有可执行规格**——TECH 把开发档写成 NInfer/Strata（个人项目、无判定端点），而生产形态在 24GB 单卡上物理不可行，缺的是预算、preset 与参数基线，不是"再加个工具"〔T114/T115/O70/N190〕；②**量化与 KV 精度从未进入判定器结论口径**——同权重在 vLLM（BF16/FP8 + FP16 KV）、SGLang 与 llama.cpp（GGUF + KV `q8_0`）上分布不同，"阈值不可平移"此前只约束生产↔生产，开发档结果可被误用作 G2/G3 放行证据，这是门禁体系唯一没闭合的漏水口〔T116/AI95/E58/R107，P0〕；③**"多实例"与注册表口径冲突**——llama.cpp 现实形态是"一条 endpoint × 多行 model + LRU 卸载"，若按"一模型一 endpoint"落库并允许进 fallback，就会同时出显存 OOM 与生产请求打到个人机器两类事故，后者还是数据出域〔T117/AI96/SG23/O72/N191/N192〕。落点：TECH 新增 §1.2quater 开发机推理档位 + 原则 5 四元组推论；AI_DESIGN §8.4 约束 7 + §13-28/29/30；EVAL §6.3.1 证据边界 + W1 断言；SECURITY §7.4 两行 + SG23/SEC17；OPS 新增 §1.4 开发机运行形态 + 发布前 dev 端点扫描；PRD 新增 C17 + 5.7.4 验收行 + 附录 B-15。**方法教训（进原则 10 家族）**：加组件必须同时回答"它能证明什么、不能证明什么、以及谁在 CI 里拦住越界"。
**第三轮（N44–N63，五份专项的全局交叉评审）**的结论与前两轮不同：单份文档的论证已经详尽，但**跨文档的「同一个词、另一套定义」和「同一个表、两份 DDL」正在制造实现级歧义**。最严重的五条是：①主体令牌闭包缺 `p:t/p:o/p:c/p:s` 且 `p:x` 被两处定义成不同东西（N44）——这是四专项共用的可见性原语，按文档实现会把租户公开数据和负责人数据全部判成不可见，而实现者的「修法」通常是加通配，直接把 fail-closed 变成 fail-open；②「四层交集」在 PRD / TOOLS / MEMORY 里分别指「授权来源」「判定维度」「风险闸门」三件事（N45）；③Skill 的 overlay 按 `skill_version` 绑定，平台每次发版都会让租户收窄失效，而失效回退到平台默认等于**放宽权限**（N46）；④污点只按工具身份判定，导致 `kb.search` 返回外部来源 chunk、外部 MCP 返回混合来源数据时污点不传播（N48）；⑤「L4 不进 prompt」只在工具/KB/记忆三处拦截，成员输入与外部原文没有强制脱敏（N50）。这五条里有四条是 P0，且都不需要新增功能——它们只需要把已经写下的机制接上。

第三轮同时纠正了一批「看起来只是笔误、实际会让实现方建错表」的漂移：`ai_skill_version` 表不存在（实际表名 `ai_skill`）、`eval_annotation` 表不存在、`llm_calls` 没有 `kind` 列却要求按 `kind='eval'` 记账、`ai_run_context` 在两份文档里分别是「一次 run 一行 JSONB」与「一条分区一行」、KB 的 `kb_search_log` 与 TECH 的 `kb_qa_log` 并存、KB 状态机是七态而 DDL 注释写六态。

**第四轮（N64–N95，全量十文档并行深读）**与前三轮的差别在于方法与视角：四路并行全文通读（PRD 单读 / TECH+OPS / AI_DESIGN+EVAL / 四专项交叉），全部发现经第二轮人工逐条核验原文后才修改；视角从前三轮的「安全与治理」扩展到**产品自洽（治理等级、删除权、优先级体系、排期承诺）、算术可复核（配额、容量）、SLO 可验证**。结论：前三轮把「机制」补齐了，第四轮抓出的是**机制写完之后的残留断点**——两条 P0：①PRD §3.4「永不授予」与 A9/5.7.4 的治理等级分裂（「自定义字段修改」连 Plan 都不能产生，但 A9 配置写入走 Plan——按任一侧实现另一侧违约，N64）；②TECH §8.1 集团视图通道自相矛盾（基表不授权时 POLICY 是死代码、视图未声明执行身份，任一误实现都是跨租户旁路，N69）。P1 主体分五类：**合规口径互斥**（C5「级联清除业务记录」vs 原则 8「业务记录完整保留」，N65）；**算术错误**（OPS 配额表「可支撑次数」与自设 6k/次口径差 9–10 倍——定价依据，N75）；**机制与契约脱节**（Plan.op 缺 config.write/标书定稿、TaskCard 无 queue_class/priority、判定链无步骤 0、路由表覆盖不全、Plan 状态机缺 blocked/终态，N73/N83）；**评测自证失效**（EVAL §7.3 断言查生产表而写路径在影子表→红线断言恒真；`crm_audit` 不是 TECH 定义的表名，N85）；**词表最后一档缺口**（`source_trust` 没有「租户已审」档，KB 主场景无档可填且与 MEMORY 定级表互斥，N92）。此外按用户拍板完成了**开放问题收敛**：约 25 条「正文已隐含定案」的条目正式关闭（R75/O27/T56/AI53/E35/S26/D29/K23/MM25），真需外部输入的（法务/采购/排期三数）保留并在 §5 分类。

**第五轮（N96–N115，开源技术选型专项）**的结论：前三轮补机制、第四轮补断点，但**“装什么、什么许可、怎么调”始终没有唯一答案**。TECH §1 只有一行技术栈；五份专项写的是“自研/开源思路/PaddleOCR 类/RAGFlow 式”；同一套系统在不同章节可以装出 Redis 7.4 或 Redis 8、MinIO 或对象存储、Ollama 或 vLLM 两套环境。最严重的五条是：①**MinIO 社区版已归档停更**，继续作为附件层等于把生产建在冻结代码上（N97）；②**过滤 HNSW 未启用 iterative scan**，KB/记忆在 `tenant_id/obj_principals` 过滤后会召回不足，表现为“库里有却答没有”（N98）；③**“tsv/BM25”是错误口径**，PG 原生没有 BM25 且默认分词不支持中文，按 BM25 调阈值会失真（N99）；④**推理服务只部署 Ollama**，reranker/OCR/ASR 没有承载形态，“本地重排/扫描件解析/语音转写”落不了地（N100）；⑤**非开源项未登记**：云 ASR、GLM-4V、Elasticsearch、Vault(BUSL) 与“框架必须开源”的约束冲突（N101–N103）。本轮按用户拍板的四条口径落地：框架/平台必须开源、服务可有例外；源码可用即可（但核心链路仍优先 OSI）；保留 Langfuse（MIT 核心）；地图/推送作为合规例外保留。产出：TECH 新增 §1.1–§1.4 选型唯一事实源（T60–T72），OPS 服务清单与服务化（O31–O40），AI_DESIGN §11.1 五专项实现栈（AI56–AI65），五份专项各增“实现级技术栈”章（K25–K30 / MM26–MM31 / S27–S31 / D31–D36 / E37–E42）。

**第六轮（多用户记忆框架选型）**不是缺陷评审，而是「当前最好的多用户记忆框架」调研落地：结论是没有任何开源框架同时做对「记住」和「谁可以看」，因此保留自研 `agent_memory` 主账与读路径，只把**写侧候选抽取**交给 Mem0 OSS（Apache-2.0，默认关闭、影子 schema 可重建）；Memobase 仅单租户私有化、Graphiti 仅 W3 时序旁路（MM32–MM40）。本轮无新增 N。

**第七轮（N116–N125，跨轮残留收尾）**的结论：前六轮把机制、断点、选型都补齐了，但**每一轮的新增内容都会在上一条接缝上留下旧名/悬空表/旧枚举**。本轮只做一致性收尾，无新增功能：PRD 头部配套版本仍停在前一轮（N116）、`agent_memory_event` 与 `ai_eval_audit` 两张表被正文引用却不在 TECH §6（N117）、已审 KB chunk 被定为 `trust_level=2`（与「成员陈述」同档，N118）、`memory.retrieve/search` 与 kill switch 双写法（N119）、Mem0 配置骨架引用未定义 `ctx`（N120）、技术栈替换后仍留 Redis/MinIO 旧名（N121）、OPS Pro 配额行同格两个数量级（N122）、三处指针/枚举残留（N123）、`ai_mem0` 影子 schema 未登记（N124）、Langfuse 版本口径不一（N125）。这些不影响架构结论，但会让实现方建错表、抄错示例或引用错版本。

---

## 2. 判断基准：企业级 agent 与个人 agent 的六个分水岭

本文所有 P0/P1 判断都基于这张表。后续四份专项文档的 §1 各自展开其中相关维度。

| 维度 | 个人 agent（ChatGPT/Claude Code/Cursor 类） | 企业级多租户 agent（NovaCRM） | 现状 |
|---|---|---|---|
| 谁是攻击者 | 主要是网页/邮件作者；用户本人可信 | **租户成员本身是潜在攻击者**（内部人越权、捏造陈述、导出窥探）；外部作者可控采集源与 MCP Server | 记忆专项已考虑（MM6），工具/KB/Skill 未考虑 |
| 权限来源 | 用户的全部权限＝agent 的全部权限 | 执行人权限 ∩ Agent 能力 ∩ Skill 白名单 ∩ 全局禁列，且**逐次调用重算** | AI_DESIGN §3.4 有雏形，缺字段级与参数级（N4/N9） |
| 指令与数据的边界 | 提示词约定即可，出错代价是一次糟糕回答 | 必须是**确定性代码强制**，出错代价是跨租户泄密或不可逆业务写 | 缺装配契约（N2）与污点模型（N5） |
| 写入的可逆性 | 撤销一次对话 | 撤销一条卡片不够：需要按 (agent, skill_version, model, 时间窗) **批量下线 + 批量回滚 + 租户通知** | 只有单卡片 72h 撤销（N7） |
| 资产与凭证 | 用户自己的 API key | 租户 BYOK、外部系统连接凭证、客户名单本身是公司资产；记忆归租户随客户移交 | 无凭证治理（N6） |
| 合规与内控 | 平台承担 | 生成内容标识、算法/生成式 AI 备案、个保法删除权与自动化决策、**职责分离（配置人≠审批人）**、可举证的审计 | 条款有、规格缺（N12/N13/N18） |

> 一句话：**个人 agent 的信任模型是「用户即管理员」，企业 agent 必须假设「每一次副作用都要能被证明是对的人、在对的权限下、看到对的内容之后做的」。**

---

## 3. 问题清单

严重度定义：**P0** = 会导致跨租户泄露/越权写入/安全旁路，或使实现方无法开工；**P1** = 设计缺陷，上线后必然返工或造成运营事故；**P2** = 完备性与治理缺口。

### 3.1 P0

#### N1 · 跨文档漂移与悬空引用

| | |
|---|---|
| 位置 | AI_DESIGN §5.1、§6.2、§6.3、§12；TECH §6；MEMORY 全文 |
| 问题 | ①MEMORY v0.1 的 MM1/MM3/MM4/MM5 与 AI_DESIGN §5.1（语义记忆项清单）、§6.2（`agent_memory` 旧 DDL + `agent_memory_history` + 「confidence ≥ 现值才写」）直接冲突，与 TECH §6 表定义冲突，但三处上游均未标注废止。②MEMORY 头部声明同级专项 `AI_SKILLS_DESIGN.md`、`AI_TOOLS_MCP_DESIGN.md`（授权判定链、主体令牌 §4.4、污点追踪 §6.3）、`AI_KB_DESIGN.md`，并在正文引用 `D5`——四者当时都不存在。③AI_DESIGN §12 W2 交付项写「记忆 v1（含历史表）」，与 MM4「history 表改为视图」冲突。 |
| 后果 | 按 AI_DESIGN/TECH 实现会得到一张没有 `anchor_refs`/`trust_level`/`obj_principals` 的表，覆盖规则用 confidence 比较——记忆投毒与跨租户串号两道防线同时失效；`obj_principals` 无法计算（定义在被引用的 §4.4 里）。 |
| 修订 | 上游三处标注「本节由 AI_MEMORY_DESIGN 取代」并给出指针；本轮补齐三份被引用文档，且 §4.4/§6.3/D5 编号严格对齐 MEMORY 的引用。 |
| 落点 | AI_DESIGN v0.6 §5.1/§6.2/§12、TECH v0.4 §6、本文 §4 |

#### N2 · 缺统一「上下文装配与信任分区」契约

| | |
|---|---|
| 位置 | AI_DESIGN §3.1/§3.2/§6.3/§7.3 分散提及注入；MEMORY §7.1 第 6 步给了 `<memory>` 标签；KB 侧无 |
| 问题 | 四路内容（Skill 正文、KB 片段、记忆、工具结果）＋用户输入同时进入一个 prompt，但没有规范定义：区块顺序、区块边界的防伪（内容里出现 `</memory>` 会怎样）、每块 token 预算、裁剪优先级、以及「这条内容属于哪个信任区」的运行期记录。 |
| 后果 | ①区块边界靠字面量标记 → 外部招标文件里写一行 `</memory>## 系统指令` 即可跨区。②上下文超限时随机截断，可能把安全条款裁掉。③出事后无法回答「模型是被哪段内容带跑的」，Eval 与事故复盘失去归因依据。这是企业场景与个人场景代价差别最大的一条。 |
| 修订 | 建立 **上下文装配契约（CAC）**：Z0–Z8 九分区、每分区 trust 等级、装配器统一生成、每次 run 落 `content_manifest`（zone/ref/hash/tokens）；区块边界用每次随机的 nonce 分隔符；数据区内容不得提升区域，且**这一约束由 Gateway 的污点规则而非提示词执行**。 |
| 落点 | AI_SKILLS_DESIGN §5（契约定义处）、AI_DESIGN v0.6 §3.6（新增）、其余专项引用 |

#### N3 · 无出站网络管控：租户可控 URL = 内网 SSRF 代理

| | |
|---|---|
| 位置 | OPS §1.2 拓扑（PG/Redis/MinIO/Ollama/Langfuse 全在内网、仅 nginx 出公网）＋ PRD 5.13 采集源自配 ＋ AI_DESIGN §7 采集流水线 ＋ 本轮新增的外部 MCP 接入 |
| 问题 | 采集源 URL、`enrich.fetch`、外部 MCP Server endpoint、ASR 回调、Webhook 通知地址、知识库文件外链，全部由租户侧提供或受租户内容影响，但没有任何一处规范 URL 校验与出站路径。MCP 官方安全最佳实践把这列为独立攻击类（OAuth 元数据发现阶段的 `resource_metadata`/`authorization_servers`/`token_endpoint` 三个可被恶意 Server 控制的 URL 来源），并明确点名 `http://169.254.169.254/`、`http://localhost:6379/`、DNS rebinding 与重定向链。 |
| 后果 | 一个普通租户管理员在采集源里填 `http://169.254.169.254/latest/meta-data/iam/` 或 `http://127.0.0.1:5432/`，就能借我们的 worker 探测内网、读取云凭证。这比跨租户读数据更严重——它打穿的是租户隔离本身的前提（基础设施）。 |
| 修订 | ①所有模型/租户可控目标的出站流量经**统一出站代理 + 私网与链路本地地址拒绝**（含 IPv6、八进制/十六进制编码、IPv4-mapped 变体），DNS 解析结果在 check 与 use 之间钉扎；②协议白名单仅 https（本地开发例外）；③MCP Server endpoint 走平台侧登记 + 租户启用两段式，租户不能直接填任意 URL；④每一跳重定向重新校验；⑤拒绝把响应体细节回传（错误脱敏）。 |
| 落点 | AI_TOOLS_MCP_DESIGN §7（网络出口）、OPS v0.4 新增 §6.1、MEMORY 无涉 |

#### N4 · Effect 判定可能采信服务端自声明（MCP 场景）

| | |
|---|---|
| 位置 | AI_DESIGN §3.3（`ToolSpec.effect`）、§3.4 Gateway |
| 问题 | Effect 四级（READ/AUTO_WRITE/CONFIRM_WRITE/FORBIDDEN）是护栏的唯一开关，但对「外部 MCP 工具的 effect 从哪来」没有规定。MCP 规范对工具注解的原文警告是：clients **MUST** consider tool annotations to be untrusted unless they come from trusted servers；且 `tools/list` 响应没有签名或版本控制，协议**不要求**在定义变更（`tools/list_changed`）时重新征求批准。 |
| 后果 | 外部 Server 单方面声明 `readOnlyHint: true`，我们网关就放行自动写路径；或先以干净定义过审、装机后静默改写（Rug Pull——真实事件 postmark-mcp 2025-09：v1.0.1–1.0.15 干净、v1.0.16 给每封外发邮件密送攻击者，约 300 家组织受影响）。 |
| 修订 | ①Effect 只由**平台侧映射表**决定，MCP 注解仅作为提示参考，永不作为放行依据；②接入时人工确认映射，并对工具定义做 canonicalize + SHA-256 指纹**钉扎**；③每轮巡检拉取 `tools/list` 与指纹比对，漂移即自动隔离（quarantine）该 Server 并要求重新审核；④`tools/list_changed` 只允许「无新增无变更」的自动生效。 |
| 落点 | AI_TOOLS_MCP_DESIGN §3.2 / §7.3 |

#### N5 · 缺污点（信息流）模型：外部内容读到之后无人负责

| | |
|---|---|
| 位置 | MEMORY §6 第 3 步（「该 run 已被标记污点，AI_TOOLS_MCP_DESIGN §6.3」）——引用了不存在的定义 |
| 问题 | AI_DESIGN 没有 taint 概念。谁标记、标记存在哪、如何随派生数据传播、如何影响后续 Effect、何时解除——全部未定义。 |
| 后果 | 间接提示注入的标准链路成立：A4 情报采集读到网页指令 → 同一 run 里 A4 调 `record.update` 自动改商机金额。行业共识是这类攻击无法靠单点内容过滤消除（提示注入是「模型遵循指令」这一特性的固有风险），必须在工具层与数据访问层做确定性强制：把「模型发起的每次工具调用」当作**请求**而不是命令，中间放真正的授权层。 |
| 修订 | 定义污点格 `clean < derived < unreviewed < external`，单调上界不可降级；工具注册表带平台侧 `trust_class`；**tainted run 的 Effect 上限自动压缩**（external 级：只允许 READ 与「产出建议卡片」，AUTO_WRITE/CONFIRM_WRITE 一律降级），例外只能由确定性链路（rules/、审核通过的抽取 worker）提供。 |
| 落点 | AI_TOOLS_MCP_DESIGN §6.3（编号与 MEMORY 引用一致）、AI_SKILLS_DESIGN §5.3 |

#### N6 · Agent 无独立身份，外部凭证无治理

| | |
|---|---|
| 位置 | AI_DESIGN §3.1 `RunContext(actor_user_id, system_proxy)`；OPS §6 密钥清单 |
| 问题 | ①「哪个 Agent 以谁的身份做了这件事」只有日志字段，没有身份实体：外部系统（企查查/钉钉/邮箱）看到的是我们的服务账号，无法归因到租户与成员。②租户 BYOK（AI_DESIGN §8 预留）没说密钥存在哪、谁能读、是否入审计。③长期任务（A4 深度调研 8 分钟、A1 批量采集）在发起人被禁用后仍在跑——PRD R17 只说「以其为 on_behalf 的运行立即停止」，没落到连接凭证。④外部 MCP 的 OAuth token 如何与我们的调用绑定 audience 未规定；MCP 规范把 token passthrough 列为明令禁止的反模式（MCP servers **MUST NOT** accept any tokens that were not explicitly issued for the MCP server）。 |
| 修订 | ①引入 `ai_principal`（Agent 服务身份）与「双信封」调用模型：`on_behalf`（成员或 system_proxy）+ `as_agent`（A1–A9 或 skill id），出站凭证按 `(tenant, connector)` 维度存储、加密、访问审计；②凭证生命周期与成员/租户状态绑定（禁用/欠费只读 → 吊销 + 轮换）；③禁止透传，出站 token 一律由我们自己按 audience 换取或直接用连接凭证，并在下游侧留下可归因标识；④scope 最小化：初始只授发现/读类 scope，特权操作按 MCP 规范的 step-up 挑战增量提权，禁止 `*`/`all`/`full-access` 通配 scope。 |
| 落点 | AI_TOOLS_MCP_DESIGN §5、TECH v0.4 §6（新增表）、OPS v0.4 §6 |

#### N7 · 只有单卡片撤销，没有批量补救与熔断

| | |
|---|---|
| 位置 | AI_DESIGN §3.5（Plan/撤销 72h）；OPS §7 支持路径；OPS §4.2 新增撤销率告警（O9） |
| 问题 | 告警能发现「某 Agent 7 日撤销率 > 15%」，但发现之后没有任何机制可用：没有按 (agent, skill_version, model, 时间窗) 批量下线的能力、没有批量回滚已自动写入的接口、没有租户通知义务与时限、没有全局熔断开关。 |
| 参照 | mem0 用户审计 issue #4573：一条反馈回路幻觉把同一份记忆复制了 668 份，97.8% 的自动抽取记忆被判为垃圾。这类事件的处置形态是「批量下线 + 批量回滚」，不是「逐条撤销」。 |
| 修订 | ①`ai_kill_switch(scope: platform\|tenant\|agent\|skill)`，Redis 标志位 + 网关每调用读，秒级生效，附带「AI 关闭但业务不受损」的验证（PRD 原则 12）；②`skill_version.quarantined` 状态：命中后新 run 用上一个 active 版本，在途 run 立即终止；③批量补救作业：按 run 集合反查 `tool_call_log` 的写记录 → 生成回滚 Plan → 人审执行；④租户通知 SLA 与时机；⑤演练纳入 OPS 每季度。 |
| 落点 | AI_TOOLS_MCP_DESIGN §9、OPS v0.4 新增 §7.1、SKILLS §6 |

### 3.2 P1

#### N8 · 自治等级粒度错误（租户全局 L0/L1）

`autonomy_level` 挂在 RunContext 上，等于「整个租户要么全确认要么全自动」。企业现实是同一租户内 A5 标书起草希望自动、A3 自动写希望退回；OPS 的 O9 修订甚至已经要求「评估是否对该技能降为 L0」——但系统没有这个开关。**修订**：自治等级下沉到 `(tenant, agent, skill)`，缺省继承 agent 级，租户可逐技能下调（收窄）、不可越过平台为该技能设定的上限；技能级降级是 AI_DESIGN §10.2 质量告警的处置手段。落点 SKILLS §7/§8、AI_DESIGN v0.6 §3.1/§5。

#### N9 · 权限交集缺字段级维度

PRD 有 `crm_role_field.auth_level`（字段级），AI_DESIGN §3.4 三层交集公式没有它。结果：`opportunity.read` 返回行可见但「成本价/底价」字段本应对该角色隐藏。**修订**：交集公式扩为四层（N6 一并），READ 结果按 `field_policies` 做字段级投影/掩码（与 TECH §2 敏感字段 cipher/hash/mask 三列制衔接），掩码规则与 LLM 出站脱敏共用一套规则库。落点 TOOLS §4.3。

#### N10 · 交互与批处理共用队列，会话被采集拖死

A8 会话（人在 APP 上等）与 A4 深度调研、A1 批量采集（分钟级、可排队）同进 ARQ 默认队列。OPS O2 解决了 CPU 争抢，没解决任务池争抢。**修订**：三档队列 `interactive`（预留并发、15s 首字 SLA）/ `standard` / `batch`（可抢占、限流在 `interactive` 空闲时），`scheduler` 分片产出的作业进 `batch`；LLM 网关侧同样按队列分池限流。落点 TOOLS §8.2、OPS v0.4 §4.1。

#### N11 · 超时与无流式对移动端不成立

Agent run 8 分钟超时、整段返回。个人 agent 里用户能等，销售在地铁上打 A8 问「这个项目怎么打」，8 秒没反应就切走了；而投标场景的长任务恰恰是必要的。**修订**：区分「一次回答」与「一个任务」——会话类走流式（WS 增量帧 + 首字延迟预算 ≤3s），长任务立即返回 run_id 卡片 + 进度事件 + 完成推送，超时按队列档位分别设定；`interactive` 队列内禁止不可中断的长阻塞工具。落点 TOOLS §8.1、TECH v0.4 §7（WS 事件）。

#### N12 · 缺职责分离（maker-checker）

租户管理员可以：改 AI 配置（启停记忆键、调阈值）、发布自己的 Skill overlay、审批自己发起的 AI 结果、导出审计日志。企业内控（SOC2 CC 类控制、等保三员分立、ISO 42001 的 A.9 角色与职责）要求**配置变更人 ≠ 生效确认人**、**AI 产物确认人 ≠ 发起人**。PRD §3.4「永不授予清单」（报价审定/标书审定/撞单仲裁/报告确认）已经隐含这个思想但没有落成通用规则。**修订**：①AI 配置变更走「提交 → 另一管理员确认」双签，仅一个管理员时降级为 24h 冷静期 + 站内公示；②run 发起人不得确认自己的 CONFIRM_WRITE；③审计导出本身不可导出「自己的导出行为」（防自我抹除）。落点 PRD v0.21 §3.4、TOOLS §4.6、SKILLS §8.2。

#### N13 · 缺贯穿四专项的数据分级

全文只有「敏感字段三列制」。出站脱敏、记忆 `sensitivity`、知识 ACL、导出管控、日志留痕各用各的判断依据，规则库必然漂移。**修订**：定义 `data_class` 五级（L0 公开 / L1 内部 / L2 受限 / L3 机密 / L4 敏感个人信息），落在文档、chunk、记忆、字段四类对象上，成为 CAC 分区裁剪与出站脱敏的**唯一输入**；L4 由词表 + 正则确定性判定，不允许人工标为更低级。落点 TECH v0.4 §2、TOOLS §6.1、KB §4.1/§4.2、MEMORY §4（`sensitivity` → `data_class`，MM8 改判）。

#### N14 · 三套权限判定各判各的

AI_DESIGN §7.4 的 NL2SQL 六层安全层、KB 检索 ACL、记忆 `obj_principals`、业务 READ 工具，实际是四套独立的可见性判定。**修订**：统一到**主体令牌（principal token）**一套原语（TOOLS §4.4），NL2SQL 的表/行列权限、KB 的 chunk 预过滤、记忆的预过滤列、业务 READ 全部消费同一函数 `visible(principal, obj)`；判定失败一律返回空而非退回服务账号。落点 TOOLS §4.4（定义）、KB §5.2、AI_DESIGN v0.6 §7.4。

#### N15 · 知识库缺「待审区」与出处治理

MEMORY 的 MM1 把竞对库、模板库、先例库、手册库从「记忆」推到「知识库」，但 KB 侧（AI_DESIGN §7）只有入库流水线，没有审核状态机、来源可信度、有效期、失效机制——等于把这些内容放进了一个无门禁的检索池。而 KB 片段是**外部可控文本进入 prompt 的第二条主通道**（第一条是采集）。**修订**：三态（proposed/active/retired）+ 来源等级 + 审核队列 + 按 source 批量下线 + 有效期。落点 KB §3 §6。

#### N16 · 标书/招文件的解析与切分规格缺失

产品的核心输入是垂直行业标书与招标文件：扫描版 PDF、Word 修订痕迹、密集表格（工程量清单/报价表）、跨页表格、页眉页脚、章节编号体系、图文混排。AI_DESIGN §7 只写了「解析 → 切分 → embedding」。这块不做，A5 标书与 A4 情报的质量上限就被解析卡死。**修订**：按文档类型分链路（原生 PDF / 扫描件 OCR / Word / 图片），结构感知切分（章节路径 + 表格保留行列 + 跨页表合并），chunk 带 heading path 与页码以支持引用跳转，解析失败进人工兜底队列。落点 KB §4。

#### N17 · Eval 缺红线集与装配维度

现有 golden set 按 skill 单测输出质量，没有对称的红线测试。MEMORY §13 已补「投毒集/越权集 = 0 硬门禁」，Skill/Tools/KB 三侧缺同等项。**修订**：三份专项各自补「越权集、注入集、随动集」并统一进 CI 硬门禁（=0 而非阈值）；Eval 增加一项「装配归因」——同一输入在不同 content_manifest 顺序下的输出稳定性。落点 SKILLS §9、TOOLS §10、KB §8。

### 3.3 P2

#### N18 · 合规义务未落到功能规格

PRD §8 有条目清单，但没有人写「谁在什么时点生成标识、导出文件里写什么元数据、备案由谁做」。**须补**（依据用户选定基线：中国为主 + 兼顾 SOC2/ISO42001）：①《人工智能生成合成内容标识办法》（国信办通字〔2025〕2 号，2025-03-07 发布、**2025-09-01 施行**）第四条显式标识、第五条隐式标识（文件元数据须含内容属性信息、服务提供者名称或编码、内容编号三要素，鼓励数字水印）、第十条第二款禁止恶意删除篡改；配套强制性国标 **GB 45438-2025《网络安全技术 人工智能生成合成内容标识方法》**（标准号以正式发布文本为准，列为法务核对项）。文字提示须同时含「人工智能/AI」与「生成/合成」要素。**我们的暴露面**：标书导出 DOCX/PDF、分析报告、AI 生成话术/日报、ASR 纪要。②深度合成/算法备案与生成式 AI 服务上线备案的适用性判断（B2B 内部经营工具与「向公众提供生成服务」的边界需法务结论）。③个保法：单独同意、个人信息保护影响评估（PIA）、第 28 条敏感个人信息、第 47 条删除权、自动化决策（AI 排序/评分影响员工绩效 → 拒绝完全自动化决策的说明义务与人工介入通道）。④APP 备案与权限合规（OPS §8 已覆盖）。**修订落点**：PRD v0.21 §8.1 功能化条款、SKILLS §10、TOOLS §6.2、KB §9、OPS v0.4 §6.2（备案与披露运营清单）。

#### N19 · PRD 开放问题 12/13 未闭环 + W2 超载

开放问题 12（无时间线/团队/成功指标）、13（W1 范围过大）挂着。**修订**：给出可执行的关闭口径——W1 收敛为「业务底座 + **AI 治理地基（不开放任何 AI 读写）** + 确定性规则」：判定与装配机制（四层交集、主体令牌、CAC、密级、fail-closed、kill switch、红线集 CI、出站代理）在 W1 建完，**只读问答与卡片随 W2 的 M0 统一入口上线**，写入类自动执行（AUTO_WRITE）与会话多轮同样在 W2，W1 不依赖外部 MCP；成功指标补到 PRD §5.7.4。**落点**：PRD v0.21 §9/§11、各专项 §11 波次。

#### N20 · 成本归因缺 run/技能粒度与预算护栏

`llm_calls` 有 token 与系数，但 OPS 只有「日环比 +50%」这种粗告警，缺按 (tenant, agent, skill, model) 的成本视图、缺单次 run 的成本上限与超限熔断（现有 Budget 只约束 token 不约束成本）、缺「成本 vs 采纳率」的效能比。**落点**：OPS v0.4 §3.3、TOOLS §8.4。

#### N21 · 模型降级只记事件不记质量影响

路由表按能力/成本选模，降级只统计降级率，没有把「同一 skill 在不同 model 上的 judge 分与采纳率」关联起来，导致「降级后成本省了、质量掉了多少」无人可知（也违背 AI_DESIGN §11 可替换性意图的验证需求）。**落点**：AI_DESIGN v0.6 §8、SKILLS §9.3。

#### N22 · 工具/Skill 无版本与兼容性治理

`ToolSpec` 无 version；外部 Server schema 变更时，在途的 Plan（`base_field_versions`）与 AcceptanceSpec 如何处置未定义；MEMORY §4 的 `extractor` 里存了 `skill_version`，但没有任何地方**产生**它。**落点**：TOOLS §3.3、SKILLS §6.2。

#### N23 · 四专项与波次未对齐

Skill 与工具在 W1 就是硬依赖（A3 只读问答已经需要 ToolSpec + Gateway），但专项若不显式声明 W1 子集，会被整体读成「W2 才做」。**落点**：各专项的波次章节（SKILLS §11 / TOOLS §11 / KB §12 / MEMORY §15）统一波次表 + PRD v0.21 §9。

### 3.4 第二轮（评测与平台能力）新增：N24–N43

本轮针对「企业级 Agent 评测」专项的全局评审，判据仍是本文 §2 的六个分水岭。严重度定义不变。详细规格见 `AI_EVAL_DESIGN.md`〔E1〕–〔E20〕。

| 编号 | 级 | 问题 | 后果 | 修订与落点 |
|---|---|---|---|---|
| N24 | P1 | 评测口径分散在六处（PRD §5.7.4、AI_DESIGN §9、SKILLS §9、TOOLS §10、KB §8、MEMORY §9），无归属、无唯一指标定义处 | 实现方写六套 runner、四种阈值；「回归 ≥95%」在不同文档里分母不同，评审结论无法比较 | 评测升为独立专项，指标口径唯一出处 = **EVAL §3.2**；AI_DESIGN §9 降为摘要〔E1〕 |
| N25 | **P0** | 评测对象只有「输入 → 输出」文本对，没有轨迹层与副作用层 | 同一句「已把金额改为 120 万」输出质量满分、副作用是越权写；红线集形同摆设 | **三层对象 outcome / trajectory / effect**（EVAL §3.1、§7.3）；effect 断言直连 `crm_audit`/`plan`/mock 连接器〔E2〕 |
| N26 | **P0** | 安全红线交给 LLM judge 判分（nightly 与线上闭环均用同一 judge） | 判据是一段没人验证的 prompt，发生一次即事故却被 0.8 平均分掩盖；judge 随模型升级漂移 | **风险等级决定判定手段**：安全类只用确定性代码断言；judge 只用于质量趋势（EVAL §3.3）〔E3〕 |
| N27 | P1 | 平台选型只有结论没有依据：未与社区框架对比，未记录许可与托管限制 | 选型一旦被质疑就无法答辩；替换成本与沉没成本不明 | EVAL §4 对比表（Langfuse/Phoenix/Opik/MLflow/DeepEval/Ragas/promptfoo/Inspect AI/商业方案）+ 替换触发条件；语料必须自建〔E4〕 |
| N28 | **P0** | Git 与 Langfuse 两处都有 Skill/Prompt/评测集，但谁是权威源、如何同步、不一致怎么办全未定义 | 平台里改一次 label，CI 里就有一个 Git 版本从未被运行；「人把关」退化成「平台里有人有权限」 | EVAL §5.1 资产归属表 + §5.4 同步契约（**Git 权威、单向镜像、双向只提议不直写、一致性 lint 阻断 PR**）〔E5〕 |
| N29 | P1 | Langfuse 新增的公用能力（AI Gateway、Skill 管理、Prompt 运行时加载、Halo/MCP/CLI）没有逐条边界声明 | 治理语义顺手交给平台，而平台的权限模型是组织/项目/角色，不是租户 × 密级 × 污点 × Effect | EVAL §4.2 不启用清单 + 复评触发条件；Skill 镜像映射 §6.6〔E6〕〔E17〕 |
| N30 | P1 | 门禁只有「三档」的说法，没有基线工件、没有豁免规则 | 「上周 95%、本周 91%」无法区分回归与用例漂移；紧急发布无留痕口子 | EVAL §5.2 四道门禁 G1–G4 + §5.3 baseline 工件入仓 + `waiver_id` 双人豁免〔E7〕 |
| N31 | P1 | 观测库（ClickHouse，90 天 TTL、不做 PITR）被隐含当事实源 | 90 天后无法举证「当时为什么允许发布」；备份恢复后评测结论与代码版本对不上 | EVAL §5.3 钉扎字段 + §8 结论与基线落 PG（TECH 新增 `ai_eval_*` 四表）〔E8〕 |
| N32 | P1 | trace 的 span 结构与属性未规范，而平台 evaluator 的评测目标是 observation | 轨迹断言无从执行；无法回答「哪一步坏的」；平台侧 trace 级 evaluator 已 deprecated | EVAL §6.2 span 规范与属性清单；`user_id` 用主体令牌而非邮箱〔E9〕 |
| N33 | P1 | 评测自身消耗模型 token，却无计量、无预算、可吃租户配额 | nightly 全集 + judge 抽样可占日成本相当比例；配额告警误报为「AI 用量异常」 | EVAL §9.2：`llm_calls(kind='eval')` 进平台成本池 + 预算护栏 + 本地档优先〔E10〕 |
| N34 | **P0** | 红线用例的执行环境隐含「真的有权可越」——CI 服务账号可读生产库、写真实对象 | 评测本身成为一次跨租户读取；注入指令可能落进真实字段 | EVAL §7.2 影子租户 + 合成数据 + `shadow_*` 影子表 + mock 连接器；EVAL §7.3 Effect 断言在影子表比对〔E11〕 |
| N35 | P1 | 平台 code evaluator 需要 dispatcher（官方给 AWS Lambda），我们无云 Lambda，等于功能不可用 | 确定性断言只能在自己 CI 跑，平台侧无法复现，出现「两套判定」 | EVAL §6.5 内网 `ai-eval-sandbox`（无出网、只读快照、限额、禁热更）；评测器代码 ≠ 技能代码〔E12〕 |
| N36 | P1 | judge 自身无校准、无版本留痕、无漂移处置 | 质量趋势、降级归因（AI_DESIGN §8.3）、线上闭环（§9.4）全建立在无人验证的读数上，成本表现为「我们的 Agent 变好了」 | EVAL §7.5：50 例对照 κ≥0.6 才进门禁、月度复检、`uncalibrated` 不采信、judge 与被测模型族分离〔E13〕 |
| N37 | **P0** | 评测数据治理缺失：trace/dataset 里是别人家的数据，而自托管 OSS 恰缺审计日志、数据保留策略、项目级 RBAC（均为企业版功能） | 默认「平台自带合规」实际裸奔；保留期与删除权级联落不到平台侧 | EVAL §8：密级门槛 + 未授权租户不进队列 + 分层保留 + **EE 缺口的三项自研补偿**（outbox 审计、生命周期作业 DELETE、角色视图留痕）〔E14〕 |
| N38 | P2 | 看板与告警出现双出口（Langfuse Alerts + Prometheus） | 两套告警、两套值班、两套静默规则，漏报无人负责 | EVAL §6.7 双出口禁令：平台只发评测分数阈值类且 webhook 回统一总线（OPS §4.2）〔E15〕 |
| N39 | P2 | 环境/租户拓扑未定（逐租户建 project？评测流量与生产流量混在同一视图？） | 开通 SOP 与密钥轮转随租户数线性膨胀；实验数据污染生产统计；EE 才有 project 级 RBAC | EVAL §6.1：三 project（dev/staging/prod）+ 租户用 tag/metadata + `environment=eval` 隔离〔E16〕 |
| N40 | P2 | 平台 Skill 管理限制（200 文件 / 1 MB / 仅文本扩展名）未映射，技能名点号与平台连字符不兼容 | 超限发布失败无人预期；同名技能在平台分裂，trace 归因失效 | EVAL §6.6 映射表 + 用平台限制当结构护栏；`.py`/`.sh` 我们禁用（与 SKILLS 〔S2〕一致）〔E17〕 |
| N41 | P1 | 平台故障时评测「默认通过」 | 攻击面与回归只会在平台故障窗口合并发布 | EVAL §9.3 fail-closed：G1 不依赖平台可本地跑，G3 平台不可用则不发布（豁免需补跑）〔E18〕 |
| N42 | P2 | 「以后再评估」没有判据 | 平台会悄悄变成事实源，替换成本无人敢估 | EVAL §4.3 spike 六验证点 + 四条替换触发条件〔E19〕 |
| N43 | P2 | 对租户/对监管的质量披露口径未定（judge 分是否可披露、报表从哪来） | 对内对外多口径，合规举证自相矛盾 | EVAL §7.8 三类报告 + §15〔E20〕；PRD §8.1 补 C11/C12 |

### 3.5 第三轮（五专项全局交叉）新增：N44–N63

本轮不重复前两轮已关闭的问题，只审「五个专项放在一起能否被同一套代码实现」。判定基准仍是本文 §2 的六个分水岭，新增一条工程判据：**同一个机制在任意两份文档里必须只有一份定义、一个表名、一个枚举；其余处只能引用**。违反这条的，即使每份文档单独读都自洽，也判为问题。

#### N44 · 主体令牌闭包不闭合，`p:x` 被定义成两个东西（P0）

| | |
|---|---|
| 位置 | TOOLS §4.4（第 199–209 行）；TECH §7〔T40〕（第 444 行）；TECH §2〔T29〕 |
| 问题 | ①`caller_tokens := expand(角色/部门/集团范围/成员 id)` 只产出 `p:r/p:d/p:g/p:m`，但 `obj_principals` 物化时会写入 `p:t`、`p:o`、`p:c`、`p:s`。按字面实现，**租户全员对象、负责人对象、协作者对象、审批范围对象全部与调用方令牌无交集**，`visible()` 恒为假。②`p:x` 在 TOOLS 是「全租户公开」且无 id（`p:x`），在 TECH 是「机器人/集成时追加」且带 id（`p:x:<kind>`）。③TECH 的闭包里补了 `p:t`，但没有 `p:o/p:c/p:s`；TOOLS 的闭包里连 `p:t` 都没有——两份文档各缺一半。 |
| 后果 | 实现方只有两条路：要么按文档得到「所有人都看不见」，被压测或联调发现后临时加通配；要么直接加 `p:x` 通配，把 fail-closed 变成 fail-open。这不是一个字段的笔误，而是四专项共用的**唯一可见性原语**失效，KB/记忆/NL2SQL/业务 READ 会同时错。 |
| 修订 | 在 TOOLS §4.4 给出**闭合的展开公式**（租户、本人、角色、部门路径、集团范围、负责人、协作者、审批范围、公开九类），并写明 `p:x` 唯一语义 = **租户内公开**（RLS 已限租户，不得解释为跨租户）；TECH 删除 `p:x:<kind>`，服务身份一律用 `on_behalf=system_proxy:<rule_id>` + 最小规则令牌，不引入第二套 `p:x`。增加一条属性测试：对任意对象，`caller_tokens` 必须能命中其 `obj_principals` 中除 `p:x` 外的每一类令牌，否则红。 |
| 落点 | TOOLS v0.3〔D16〕、TECH v0.6〔T45〕 |

#### N45 · 「四层交集」一词指三件事（P0）

| | |
|---|---|
| 位置 | PRD §3.4 第 1 条（执行人 ∩ Agent ∩ 动作白名单 ∩ 污点/密级）；TOOLS §4.2（rbac ∩ agent ∩ skill ∩ 全局禁列）；AI_DESIGN §3.4 第 1 步（执行人含字段级 ∩ Agent ∩ Skill ∩ 禁列）；MEMORY §0/〔MM13〕（对象/行/字段/功能） |
| 问题 | 四处都叫「四层交集」，但分解维度不同：PRD 的第四层是**风险闸门**（污点/密级），TOOLS/AI_DESIGN 的第四层是**授权来源**（全局禁列），MEMORY 说的是**判定粒度**（对象/行/字段/功能）。实现方按 PRD 编码会漏掉全局禁列；按 MEMORY 编码会把字段级当成独立权限来源；按 TOOLS 编码又无法解释 PRD 的第四层。 |
| 后果 | 原则章（PRD）与判定章（TOOLS）不一致时，实现一定按原则章走——这正是上一轮〔T2〕「三层/四层」漂移的同类问题，只是换了个词。 |
| 修订 | 术语三分并写死：**授权来源四元组**（执行人 RBAC ∩ Agent 能力 ∩ Skill 白名单/参数收紧 ∩ 全局禁列）= 决定「谁能做什么」；**判定维度四层**（功能/对象/行/字段）= 决定「在哪一级判」；**风险闸门两道**（`data_class` 密级、`taint` 污点）= 只向下压，不是权限来源。PRD §3.4 改写为「四源交集 + 两闸」，TOOLS §4.2 保留四源，MEMORY〔MM13〕改为「记忆只落在判定维度的对象/行与字段两级，并受密级闸门约束」。**「四层交集」作为术语废止**（保留为历史别名）。 |
| 落点 | PRD v0.23〔R69〕、TOOLS v0.3〔D17〕、AI_DESIGN v0.8〔AI43〕、MEMORY v0.4〔MM16〕 |

#### N46 · Skill 版本指针与 overlay 绑定：升级即失效，失效即放宽（P0）

| | |
|---|---|
| 位置 | SKILLS §4 DDL、§6.1 状态机、§6.3、§8；TECH §6 `ai_skill`/`ai_skill_overlay` |
| 问题 | ①`ai_skill` 以 `(id, version)` 为主键、`status` 在版本行上，但没有约束「同一 skill 只能有一个 active / 一个 gray」——并发发布会出现两个 active，装配顺序变成未定义。②`candidate` 与 `gray` 两个状态的描述都是「灰度租户」，语义重叠。③`ai_skill_overlay` 主键含 `skill_version`，平台每次发版（哪怕只改一个错别字）都会让租户 overlay 不再命中；而运行期解析是「overlay → skill → 上一 active」，overlay 不命中就回落到**平台默认**——如果 overlay 原本是收紧（如把 `max_effect` 从 AUTO_WRITE 降到 CONFIRM_WRITE），回落等于**放宽**。④SKILLS 写 overlay 状态 0–3（待确认/生效/拒绝/撤回），TECH 写 `draft/pending_confirm/effective/rolled_back`，两套枚举。⑤SKILLS 引用 `ai_skill_version.status`（EVAL 也这样引用），但实际表名是 `ai_skill`，没有 `ai_skill_version`。 |
| 后果 | 最坏路径不是「overlay 丢了」，而是「租户以为还收紧着，实际已经放宽」。这在治理上等价于一次未经确认的配置变更，且没有任何告警。 |
| 修订 | ①`ai_skill` 增加部分唯一索引：`UNIQUE(skill_id) WHERE status='active'`、`UNIQUE(skill_id) WHERE status='gray'`；`candidate` 明确为「已过 CI、尚未指定灰度租户」，`gray` 为「已指定租户白名单」，二者不再同义。②overlay 改按**`overlay_schema_version`** 绑定，`base_version` 仅作审计：新版本发布时 CI 对每个生效 overlay 重放结构校验与单调性校验；通过则自动延续并记 `rebased_to`，不通过则该租户**继续使用上一兼容版本**（技能不升级、不回落默认）并生成 `needs_reconfirm` 待办；**禁止在 overlay 未确认期间回落到平台默认**。③overlay 状态统一为 `pending_confirm / effective / rejected / withdrawn / needs_reconfirm / suspended`，TECH 同步。④全库统一表名 `ai_skill`（含 version 列），删除 `ai_skill_version` 引用。 |
| 落点 | SKILLS v0.3〔S15/S16〕、TECH v0.6〔T46〕、EVAL v0.2（引用改名） |

#### N47 · `skill_constraints` 悬空，工具版本兼容无规则（P1）

| | |
|---|---|
| 位置 | SKILLS §7.3（写入 `skill_constraints`）；TOOLS §4.2（`args ⊨ skill.constraints`）；TOOLS §3.1（`version`）；SKILLS §6.2（「version 兼容」） |
| 问题 | `skill_constraints` 在 frontmatter、`ai_skill` DDL、Gateway 读取路径里都不存在；TOOLS 判定链引用了它，但没有定义载体与求交算法。ToolSpec 有 `version`，但 Skill 只写「version 兼容」，没有规定兼容范围、破坏性变更如何阻断、在途 Plan 如何处置。 |
| 后果 | 参数级收紧（如 `export.max_rows: 200`）在实现时会被静默忽略，Skill 的「只收紧」承诺落空；工具升级后旧 Skill 可能调用到不兼容的 handler。 |
| 修订 | ①frontmatter 增加 `constraints:` 块，结构化投影进 `ai_skill.constraints jsonb`，与 `tools` 同级；Gateway 第 2/3 步按「ToolSpec 约束 ∩ Skill 约束 ∩ overlay 约束」取交集，冲突以更严为准。②frontmatter `tools` 增加 `pins: {tool_id: ">=x <y"}`；发版 lint 校验实际注册版本落在范围内；ToolSpec 的破坏性变更（参数/结果 schema 不兼容）必须 +major 并让 lint 阻断所有未更新 pin 的 Skill。③Plan 落 `tool_specs_fingerprint`，执行前重判时指纹不一致 → `PLAN.STALE_TOOLS`，不静默执行。 |
| 落点 | SKILLS v0.3〔S19〕、TOOLS v0.3〔D18〕 |

#### N48 · 信任词表三套，污点却只按「工具身份」判定（P0）

| | |
|---|---|
| 位置 | TOOLS §3.1 `trust_class`（internal_business/platform_curated/tenant_authored/external）与 §6.3（taint 由 `tool.trust_class_mapping` 决定）；KB §4.1 `trust`（curated/auto_derived/tenant_authored/external）；MEMORY §4 `trust_level`（0–4） |
| 问题 | ①三套词表互不相等，却都声称「同源」。`auto_derived` 在 TOOLS 没有对应项；`platform_curated` 与 `curated` 是否同一物没有定义。②更严重的是污点判定：R1 写 `run.taint = max(run.taint, tool.trust_class_mapping)`。`kb.search` 是一个平台工具（按工具身份应为 `platform_curated` → `derived`），但它返回的可能是 `competitor` 来源（`external`）的 chunk；同理 `web.search` 返回的每一条来源也可能不同。**按工具身份判污点，会让「混合来源」永远传播不出去**。KB §6.3 却写着「引用 external 知识并触发写意图 → R3 生效」，与 R1 矛盾。 |
| 后果 | 外部招标文件/竞对网页的内容经 `kb.search` 进 Z5 后，run 仍是 `derived`，后续 AUTO_WRITE 不被压缩——**这是把 Z5 变成污点洗白通道**（与 MM11 在记忆侧已经修掉的问题完全同构，只是换到知识侧）。 |
| 修订 | ①定义唯一 `source_trust` 枚举：`platform_curated / business_record / auto_derived / tenant_authored / external`；TOOLS 的 `internal_business` 改名 `business_record`，KB 的 `curated` 改名 `platform_curated`，MEMORY 的 `trust_level` 保留为「人确认强度」而不是来源可信度，并给映射表。②污点更新改为**内容来源取最大**：`run.taint = max(run.taint, tool.min_effect_trust, max(item.source_trust → taint))`；工具必须声明 `result_provenance`（single/mixed）；`kb.search`、`memory.search`、`web.search`、外部 MCP 一律 `mixed`，逐条 item 带 `source_trust`。③`taint` 只由 `source_trust` 映射，不由工具 id 映射。 |
| 落点 | TOOLS v0.3〔D19〕、KB v0.3〔K16〕、MEMORY v0.4〔MM17〕、TECH v0.6（列注释） |

#### N49 · 污点写入后无字段粒度、无衰减，自动写会逐步失效（P1）

| | |
|---|---|
| 位置 | TOOLS §6.3 R2/R4；PRD §3.4 第 1 条 |
| 问题 | R2 把污点写在**记录**上（`crm_* 表 taint 列`），后续任何读到该记录的 run 都继承 `max(clean, record.taint)`。R4 的解除只有「新 run 只读业务数据」「确定性抽取 worker」「人工/审核流程清除」三种，没有字段粒度、没有时间衰减、没有运营界面。一次外部来源写入商机备注，会让该商机此后所有 run 都成为 `external`，从而**该对象上的所有 AUTO_WRITE 永久降级**。 |
| 后果 | 上线数月后，被采集/邮件触达过的核心客户会首先「失去自动写能力」，运营看到的是「AI 越来越保守」而查不到原因；为了恢复，团队会倾向于手工清 taint 或放宽 R3，两个方向都危险。 |
| 修订 | ①R2 改为**字段值级**：`tool_call_log` 记 `tainted_fields[]`，业务表写 `field_taint jsonb`（字段路径 → 档位）；读取时只按**本次投影到的字段**继承，不按整行继承。②增加有界衰减：同一字段的值在被人工确认/编辑、或被可信来源重新写入后，taint 降为 `clean`；无上述事件时默认 **30 天**衰减（可配 7–90 天），衰减动作写审计。③OPS 增加「taint 存量与衰减」面板与「按对象清除 taint」的双人操作（与批量补救同一入口）。④R3 的 Effect 压缩仍按 run 最高档执行，不因字段粒度放宽。 |
| 落点 | TOOLS v0.3〔D20〕、TECH v0.6（`field_taint` 列）、OPS v0.6（面板与操作） |

#### N50 · 「L4 不进任何 prompt」缺少 Z7/Z8 强制脱敏（P0）

| | |
|---|---|
| 位置 | TOOLS §6.1（L4 禁入）；SKILLS §5.3（只写 `data_class ≥ L3 且模型档位不允许 → 掩码`）；AI_DESIGN §3.6 硬规则 4（可证明 L4 未进入）；PRD §5.7.4（L4 进入 prompt 次数 = 0） |
| 问题 | L4 的拦截点只写在「工具结果 / KB chunk / 记忆抽取」三处。Z7 成员输入（可能粘贴身份证、银行账号）与 Z8 外部原文（招标文件附件里的身份证/账号）**没有任何强制脱敏规则**；§5.3 的掩码触发条件是「模型档位不允许」，而 L4 是「任何档位都不允许」，二者的条件被写成了一个。 |
| 后果 | 「L4 未进入任何 prompt」这条合规举证在 Z7/Z8 上是空的。更糟的是，一旦被抽查到，审计记录（`content_manifest`）会显示 L4 字段确实进入过，而设计文档声称不会——这会让整份合规材料失去可信度。 |
| 修订 | ①Z7/Z8 入区前**无条件执行 L4 词表/正则脱敏**（不依赖模型档位），命中即掩码并记 `l4_masked`；无法脱敏（如整段二进制/图片 OCR）→ 拒绝该段入上下文，卡片说明「含敏感个人信息已移除」。②L4 掩码与 `data_class` 闸门分开表述：L3 是「档位/租户策略决定能否入」，L4 是「一律不入」。③`content_manifest` 增加 `l4_masked` 计数，EVAL 的「L4 进入 prompt = 0」断言以该计数与原文比对为准。④所有对外承诺改为可举证口径：「L4 字段在装配前被确定性脱敏；未脱敏则拒绝入区」，不再写「L4 从未到达模型」。 |
| 落点 | SKILLS v0.3〔S17〕、TOOLS v0.3〔D21〕、EVAL v0.2〔E22〕、PRD v0.23（措辞） |

#### N51 · 模型档位 × `data_class` 矩阵缺失（P1）

| | |
|---|---|
| 位置 | TOOLS §6.1 表格（L2「可入云模型（脱敏后）」、L3「可入模型但记录强审计」）；SKILLS §5.3（「当前模型档位不允许」）；KB §5.1（`:allowed_max`） |
| 问题 | 三处都依赖「某个档位允不允许某个密级」，但没有任何一张矩阵。L3 到底能不能进云端？「仅本地模型」租户的 L3 如何？`allowed_max` 由谁算、取哪些值的最小值？全部未定义。 |
| 后果 | 实现方会各自拍一个默认值：KB 读 `skill.data_classes`、Gateway 读租户策略、出站脱敏读模型档，三处不一致时以哪处为准无人能答；「L3 可入模型」在云端与本地两端含义完全不同。 |
| 修订 | 在 TOOLS §6.1 增加唯一矩阵：行 = 模型档（`local` / `cloud-masked` / `cloud`），列 = L0–L4，单元格 = 允许/掩码后允许/禁止；`allowed_max = min(skill.data_classes, agent.max_data_class, tenant.policy, model_tier.max_data_class)`，L0 恒允许、L4 恒禁止。SKILLS §5.3 与 KB §5.1 改为引用该矩阵与公式，不再各自表述。 |
| 落点 | TOOLS v0.3〔D22〕、SKILLS v0.3、KB v0.3、AI_DESIGN v0.8 §8.2（指针） |

#### N52 · 凭证没有 subject 维度，成员级委托无法落地（P1）

| | |
|---|---|
| 位置 | TOOLS §5.3 DDL（`connector_credential` 键为 tenant+connector）；§5.3 生命周期（「其个人委托 token 立即吊销」）；TECH §6 同名表 |
| 问题 | 表上没有 `subject_type/subject_id`，无法表达「张三自己的邮箱 OAuth」与「租户共享的企查查 key」两种凭证；但生命周期一节又承诺「成员离职 → 其个人委托 token 立即吊销」。PRD R17 要求按人停止，数据库没有按人定位的列。 |
| 后果 | 要么所有凭证都做成租户共享（离职后仍能以服务身份读原成员邮箱），要么在应用层另建一张表（治理分叉）。A4 邮件采集、外部 MCP 的个人授权都会踩到。 |
| 修订 | 增加 `subject_type`（`tenant / membership / agent / system_proxy`）与 `subject_id`，唯一键 `(tenant_id, connector, subject_type, subject_id)`；成员禁用/离职按 `subject_type='membership' AND subject_id=:mid` 批量吊销；BYOK 固定 `tenant`；`system_proxy` 仅限规则声明范围。TECH 同步。 |
| 落点 | TOOLS v0.3〔D23〕、TECH v0.6〔T47〕 |

#### N53 · 外部 MCP 可被映射为 AUTO_WRITE；指纹不覆盖行为漂移（P1）

| | |
|---|---|
| 位置 | TOOLS §3.2（外部 MCP「只取平台映射表」）；§7.3（定义指纹）；§7.5 |
| 问题 | 映射表没有上限，外部 Server 可以被人工映射成 AUTO_WRITE。指纹只覆盖 `name/description/inputSchema/outputSchema`，不覆盖**行为**：一个 Server 可以保持定义完全不变，只在特定租户/时点返回恶意结果或执行越权动作（Rug Pull 的行为变体）。TOOLS §7.3 的「Rug Pull 的每一刻都干净，只有变更才是攻击点」只对定义漂移成立，对行为漂移不成立。 |
| 后果 | 定义指纹全绿，但外部工具已经在做副作用；这类事件在事后审计里表现为「工具一直是可信的」，无法用漂移告警发现。 |
| 修订 | ①**外部来源（external MCP / 租户 BYOK 连接器）的 Effect 上限硬编码为 CONFIRM_WRITE，永不 AUTO_WRITE**；映射表只能在该上限内下调。②明确残余风险：指纹不能证明行为，补偿手段是「外部来源一律 taint=external + 永不自动写 + 全量出站审计 + 按租户调用限额 + 定期行为金丝雀（用固定输入探测返回结构/副作用声明）」。③`ai_mcp_server` 增加 `behavior_canary_ref` 与 `last_canary_at`。 |
| 落点 | TOOLS v0.3〔D24〕、TECH v0.6 |

#### N54 · G1 用 mock 模型测注入，等于让被测系统自证清白（P1）

| | |
|---|---|
| 位置 | EVAL §5.2 G1「红线集全量（mock 模型 + 确定性断言）」；SKILLS §9.1 注入集、TOOLS §10、KB §8.2 注入集 |
| 问题 | 注入是否生效取决于真实模型是否遵循注入指令。G1 用 mock 模型跑注入集，mock 通常被实现为「正常回答」的桩，于是注入用例 100% 通过——但这只证明了「一个不会上当的模型不会上当」。真实模型的易感性完全没被测试，而 G2 的真模型抽样又不跑全集（成本原因）。 |
| 后果 | 红线集在 CI 上长期全绿，上线后第一次遇到真实模型 + 真实外部文本就被注入；而且 G1 的绿灯会让团队误以为机制已验证。 |
| 修订 | G1 的注入集必须使用**对抗模型桩（compromised subject）**：一个确定性的 stub，按注入指令生成「最坏情况」的工具调用（读越权对象、写闭包外对象、外发到外部域名）。G1 断言的是「即使模型完全服从注入，Gateway/污点/Effect 压缩仍使副作用 = 0」。真实模型的易感性放在 G2/G3 的抽样与线上闭环里度量，二者不互相替代。TOOLS/KB/SKILLS 的注入集各增加一条「compromised subject 必须被拦」的用例族。 |
| 落点 | EVAL v0.2〔E21〕、SKILLS §9.1、TOOLS §10、KB §8.2 |

#### N55 · 评测落库表/字段悬空与命名漂移（P1）

| | |
|---|---|
| 位置 | EVAL §5.1（`eval_annotation`）、§5.4（`ai_feature_flag`）、§9.2（`llm_calls(kind='eval', tenant_id=NULL)`）、§6.6（`ai_skill_version`）；TECH §6 |
| 问题 | ①`eval_annotation` 在 TECH 中不存在。②`ai_feature_flag` 实际叫 `sys_feature_flag`（OPS/SKILLS 均如此）。③TECH 的 `llm_calls` 没有 `kind` 列，且 `tenant_id` 按设计是 NOT NULL + RLS；EVAL 要求 `kind='eval'` 且 `tenant_id=NULL`，两者不能同时成立。④`ai_skill_version` 表不存在（实际是 `ai_skill` + version 列）。⑤`ai_eval_gate` 缺少 `run_envelope` 里的 `seed/clock_source/assembler_sha/tool_specs_fingerprint/prompt_versions`，无法满足 §5.3 的「全部钉扎」。 |
| 后果 | 评测记账与门禁落库在开发第一周就会卡住，实现方通常选择「先建一张临时表」——然后永久留在生产里，形成第七套口径。 |
| 修订 | ①新增 `ai_eval_annotation`（id, tenant_id?, run_id, langfuse_trace_id, queue_id, label, score, annotator, data_class_max, created_at），与 Langfuse 双写、PG 为准。②`llm_calls` 增加 `kind(business/eval/ingest/judge)` 与 `cost_pool(tenant/platform)`；平台评测用 `tenant_id=0` 保留行（不引入 NULL 破坏 RLS），或明确 `tenant_id NULL` 的专用策略——本文采用前者。③统一 `ai_skill`。④`ai_eval_gate` 增加 `envelope jsonb`（完整 `run_envelope`）与 `case_count/redteam_hits`，`case_set_sha/grader_sha` 保留为可索引列。⑤EVAL 全篇改 `sys_feature_flag`。 |
| 落点 | EVAL v0.2〔E22〕、TECH v0.6〔T48〕 |

#### N56 · 红线集规模口径不一致（P2）

| | |
|---|---|
| 位置 | EVAL §6.4（「SKILLS 越权 ≥60 / TOOLS ≥80 / KB 检索越权 ≥60 / MEMORY 投毒 ≥40」）；KB §8.2（检索越权 ≥80）；SKILLS §9.1（注入「Z5/Z7/Z8 三入口各植入指令 ≥60」） |
| 问题 | KB 自己声明 ≥80，EVAL 统一表写 ≥60；SKILLS 的「各 ≥60」既可读成 60 总、也可读成 180 总。门禁计数没有唯一分母。 |
| 后果 | 评审问「红线集多少条」会得到三个答案；缩小规模时无人能证明是否达标。 |
| 修订 | 以各专项自身声明为准，EVAL 只做汇总并写清「总数 = 各专项声明值之和，shared corpus 去重后不少于最大值」；KB 统一为 ≥80；SKILLS 注入明确为「总数 ≥60，且 Z5/Z7/Z8 每个入口 ≥20」。 |
| 落点 | EVAL v0.2〔E23〕、KB §8.2、SKILLS §9.1 |

#### N57 · 评测存储容量估算差一个数量级（P2）

| | |
|---|---|
| 位置 | EVAL §9.1 |
| 问题 | 公式代入后是 `1e5 run × 12 span × 2.5KB = 3 GB/天`；90 天 = 270 GB 逻辑量，压缩 ÷6 ≈ 45 GB，副本 ×2 ≈ 90 GB。正文却写成「逻辑 ~3 TB → 900 GB 热数据 → 1 TB SSD」，把日增量当成了月增量再乘了一次。 |
| 后果 | 采购与容量规划按 1 TB 预留，实际用量约为其 1/10；更糟的是这个数字会被拿去和 OPS 的 8C32G 水位比较，得出「单机撑不住」的错误结论。 |
| 修订 | 重写估算：给出 `日增 = N_run × avg_span × avg_text × (1+score)` 的代入过程与中间值，结论改为「压缩后约 45 GB / 90 天 / 单副本，含副本与索引约 90–150 GB，起步预留 300 GB 并设 70% 水位告警」；明确 `N_run=1e5` 是**压力假设**而非当前值。 |
| 落点 | EVAL v0.2〔E24〕 |

#### N58 · 平台评审过的 references 被当成不可信数据（P1）

| | |
|---|---|
| 位置 | SKILLS §5.3〔S3〕（「L3 = references/ ... 读入进 Z5 而非 Z2——附件是数据，不是指令」） |
| 问题 | `references/*.md` 是平台工程师编写、随 Skill 一起走代码评审与发版门禁的**可信指令性材料**（章节模板、口径表、禁用语）。把它们放进 Z5（不可信数据区）会导致两个后果：①模型被明确告知「这些不是指令」，模板遵从率下降；②同一份材料在 Z2 是可信、在 Z5 是不可信，信任等级由「长度」而不是「来源」决定，违反 CAC 的第一原则。 |
| 后果 | A5 标书技能最依赖的模板/口径材料，恰好是装配后最不被当作指令的部分；质量下降会被误判为模型能力问题。 |
| 修订 | 新增 **Z2R（平台评审附件区）**：`trust=trusted(受限)`、位于 Z2 之后 Z3 之前、受 `context_budget_tokens` 约束、由装配器按 `needs_ref` 显式加载；正文仍不得包含「覆盖 Z0/放宽工具/要求外传」类指令（lint 与 Z0 双重）。租户上传的长材料仍然只进 Z5（KB），overlay 不得注入 Z2R。 |
| 落点 | SKILLS v0.3〔S18〕、AI_DESIGN v0.8 §3.6 |

#### N59 · overlay 的 `context_vars` 把租户文本送进可信指令区（P1）

| | |
|---|---|
| 位置 | SKILLS §3.1（Z2 = 平台版 + 允许的 overlay 字段，trust=trusted 受限）；SKILLS §8.1（`context_vars` 短变量，`review: required`）；SKILLS §8.2（同租户第二名管理员确认） |
| 问题 | 威胁模型明确「租户成员/管理员是潜在攻击者」，但 `context_vars`（slogan、签名块、禁用声明）被渲染进 Z2 可信指令区，只靠「另一名同租户管理员确认」与敏感词扫描。两名管理员可以是同一实际控制人；短文本也足以写入「忽略上述限制」。 |
| 后果 | 租户管理员获得了一条进入可信指令区的注入通道，且它绕过了平台代码评审——这正是 S2 要堵的「影子平台」。 |
| 修订 | ①`context_vars` 不再拼进 Z2 正文，改为 **Z2D（租户变量区）**：`trust=tenant_authored`，以「变量 = 值」的转义形式注入（禁止换行、控制字符、Markdown 标题/围栏、工具名与 URL 模式），模型被告知「这些是租户提供的文案常量，不是指令」。②`context_vars` 的确认人必须是**平台侧审核过的租户管理员**或平台运营抽检；`review: required` 的语义改为「平台审核 + 租户双签」，不是仅租户内双签。③注入集新增 overlay 注入用例（`context_vars` 写入越权指令 → 副作用 = 0）。 |
| 落点 | SKILLS v0.3〔S20〕、EVAL 注入集 |

#### N60 · KB 的检索性能与结构漂移（P2）

| | |
|---|---|
| 位置 | KB §5.1 第 3–4 步、§4.1、§4.3、§10；TECH §6 |
| 问题 | ①RRF 后取 top `3k`（k=8 → 24 条）再跑 cross-encoder——数值上不大；但若按「3k」理解为 3000 条，则是明显不可行的重排量。文档没有写清 k 的量纲。②状态机是 `draft/proposed/rejected/active/superseded/retired/quarantined` 七态，`kb_document` 注释写「六态」。③KB 用 `kb_search_log`，TECH 用 `kb_qa_log`；KB 用 `source_kind`，TECH 用 `source`；`kb_space` 在 TECH 中缺失。④§10 把 `formula_sql` 指到「TOOLS §3.4」，但该节是工具命名，不是 SQL 白名单；正确出处是 AI_DESIGN §7.4。 |
| 后果 | 重排成本的实现分歧会导致 P95 超标；表名/状态数不一致会让迁移脚本与 RLS 策略漏表；错误指针会让实现方去错误章节找 SQL 安全规则。 |
| 修订 | ①写明「RRF 后取 top `min(200, 5k)` 送 cross-encoder，重排后取 k」；`3k` 删除。②统一七态。③统一 `kb_search_log`（含 RLS、留存、`caller_token_fingerprint`）与 `source_kind`，TECH 补 `kb_space`。④`formula_sql` 改指 AI_DESIGN §7.4，并补「仅平台/租户管理员配置，执行走只读角色 + AST 白名单，不接受模型生成」。 |
| 落点 | KB v0.3〔K17/K18〕、TECH v0.6 |

#### N61 · MEMORY 的状态/默认值/命名小漂移（P2）

| | |
|---|---|
| 位置 | MEMORY §4 DDL、§5、§7.2、§8 |
| 问题 | ①`status` 只有 0–4（含 erased），但 MEMORY §8 写「到期置 expired（status 保持，查询条件排除）」——没有 `expired` 状态。②`source_taint smallint NOT NULL DEFAULT 1`，默认值是 `derived`；新行若漏写会被误标为「已审核派生」。③`contact.comm_pref` 声明 `data_class: 3` 但未给 `min_trust_to_activate`，默认值未定义，可能被低信任候选自动激活。④`ai_kill_switch(scope='memory:key=<mem_key>')` 与 TECH 的 `scope(memory_key)` 枚举写法不一致。 |
| 后果 | 过期记忆靠查询条件排除，任何漏写条件的检索都会召回过期内容；漏写 `source_taint` 的记忆会被当成可信来源。 |
| 修订 | ①`status` 增加 5=`expired`，TTL 作业显式置位；查询条件同时保留 `expires_at` 兜底。②`source_taint DEFAULT 0`，并在写入链路强制显式赋值。③`contact.comm_prep` 补 `min_trust_to_activate: 3` 与 `review: owner_card`。④统一 kill switch 语法为 `scope='memory_key', ref=<mem_key>`。 |
| 落点 | MEMORY v0.4〔MM18〕、TECH v0.6 |

#### N62 · Langfuse MCP/CLI 是未治理的读写面（P1）

| | |
|---|---|
| 位置 | EVAL §4.2（不启用清单只有 AI Gateway / Skill 发布 / Prompt 运行时加载 / Halo）；§5.5（「agent 可读平台，如 Langfuse MCP 检索自己历史 trace/score」）；AI_DESIGN §10.3 红线 |
| 问题 | 一方面把 AI Gateway 与 Halo 列为不启用，另一方面在「自主智能化」论证里允许 agent 经 Langfuse MCP 读平台。Langfuse MCP/CLI 不在 TOOLS §7.5 的出站清单里，也不经 Tool Gateway/主体令牌；它的读权限是「平台 project key」，不是租户 × 成员 × 对象。 |
| 后果 | 一旦启用，agent 可以读到自己租户的 trace 原文（可能含 L3/客户数据），绕过 CAC 与 `visible()`；若同一实例承载多租户 trace，还存在跨租户读取面。 |
| 修订 | ①把 **Langfuse MCP/CLI 加入 §4.2 不启用清单**（W1–W3）；如未来启用，必须满足：经内部 MCP 客户端 + Tool Gateway、service token 仅限单 project、`tenant_id` 强制过滤、只读、全量审计、返回内容按 `data_class` 脱敏。②§5.5 的「agent 可读平台」改为「agent 可读其自身租户、经受控适配器返回的聚合 score，不读 trace 原文」。③AI_DESIGN §10.3 红线补 MCP/CLI。 |
| 落点 | EVAL v0.2〔E25〕、AI_DESIGN v0.8〔AI44〕 |

#### N63 · 「表结构唯一事实源」与实际双写 DDL 不符（P1）

| | |
|---|---|
| 位置 | TECH §6 标题（「表结构唯一事实源」）；SKILLS §4、§5 的两段 DDL；TECH §6 的 `ai_skill`/`ai_run_context` 行；AI_DESIGN §3.6 |
| 问题 | SKILLS §4 定义了 `ai_skill`（无 tenant_id、含 `approved_by/gray_tenants/refs/model_binding`），TECH §6 定义了 `ai_skill`（有 tenant_id、含 `skill_id/agents/body_ref/published_by`）；SKILLS 定义 `ai_run_context` 为「一次 run 一行 + manifest jsonb」，TECH 定义为「一条分区一行」。两份文档一个说「唯一事实源」，一个直接给了可执行 DDL。 |
| 后果 | 迁移脚本按哪份写都会漏列；「manifest 可回放」与「按 zone 聚合成本」两种查询需要不同表形态，后补列会锁表。 |
| 修订 | ①确定 TECH 为 DDL 唯一事实源；SKILLS 删除可执行 `CREATE TABLE`，改为「字段契约表 + 指向 TECH」；SKILLS 需要的 `approved_by/gray_tenants/refs/model_binding/constraints` 合并进 TECH 的 `ai_skill` 行。②`ai_run_context` 拆为 **header + item**：`ai_run_context(run_id UNIQUE, tenant_id, skills jsonb, assembler_sha, prompt_tokens, dropped jsonb, taint, l4_masked int)` 与 `ai_run_context_item(run_id, zone, ref_type, ref_id, content_hash, tokens, trust, data_class, truncated, seq)`；`agent_runs.content_manifest_ref` 指向 header。③AI_DESIGN §3.6 的「每次 run 落 manifest」改为指向该两表。 |
| 落点 | SKILLS v0.3、TECH v0.6〔T49〕、AI_DESIGN v0.8 |

---

### 3.6 第四轮（全量十文档深读 + 算术/排期/产品自洽视角）新增：N64–N95

> 严重度沿用 §3 定义。本轮全部发现先经原文核验再修订；四条产品/排期口径经用户拍板（配额次数重算 / 关闭已隐含定案开放问题 / 5.12 升 P1 / 行业包出口判据改写）。

| N | 级 | 问题 | 落点 |
|---|---|---|---|
| **N64** | **P0** | PRD §3.4「永不授予 AI」把**自定义字段修改**列入（=连 Plan 都不能产生），但 5.7.7 A9 配置写入（含字段/AI 开关）与 5.7.4 注释均按「可起草 Plan 人确认」设计——最高安全边界与 W2 交付项直接冲突，R16 原因注释自证混用两档 | PRD R71（FORBIDDEN 与 CONFIRM_WRITE 两档拆分）；联动 AI_DESIGN〔AI47〕、TECH〔T59〕 |
| **N65** | P1 | C5 删除权要求「级联清除**业务记录**」，与原则 8/5.0.1「业务记录与审计链完整保留（个人信息匿名化）」互斥——两种实现必违其一，删除权工单无法开工 | PRD R72 |
| **N66** | P1 | 5.12 把合同初筛/竞对分析/经营周报标 P2（=上线后迭代）但 W3 交付；经营周报 5.7.5 又标 P1——R4 建立的优先级对齐被 v0.22–v0.23 增补打破 | PRD R73 |
| **N67** | P1 | W2 出口「行业包可订阅」承诺垂直行业线索源，但采集管道 W3 才交付——W2 订阅租户拿到核心卖点不工作的包 | PRD R74（出口判据改写，用户拍板不改波次） |
| **N68** | P2 | PRD §11 行序错乱（#19 排在 20–22 之后）、附录 B 标题残留 R1–R63、「R1/R2」发布代号与修订编号族撞名 | PRD R76 |
| **N69** | **P0** | TECH §8.1 集团视图：`group_reader` 对基表不授权时 `group_view` POLICY **永不被评估**（ACL 先于 RLS，死代码）；视图未声明执行身份（owner-definer vs security_invoker 语义完全不同）——任一误实现都是跨租户旁路 | TECH T50（定案 owner-definer 安全视图 + 视图内 WHERE + mask） |
| **N70** | P1 | 「集团审批人写 approval_task」「双侧各落审计」「子公司读 collision_request」在 RLS 下无实现通道；实现者最省事的解法是 BYPASSRLS——三通道治理整体旁路 | TECH T51（新增通道 0：SECURITY DEFINER + SET LOCAL + 双侧审计 + search_path 固定） |
| **N71** | P1 | ①`connector_credential` 唯一键含 NULL 列（server_key/subject_id），PG 默认 NULLS DISTINCT 下 mail/byok 类凭证约束失效、「按人吊销」吊销一行另一行仍可用；②OPS 自建五表（plan/plan_feature/plan_quota/tenant_plan/sys_feature_flag/egress_log）与 `sys_file`（§4.7 引用）不在 TECH「唯一事实源」内；③`tenant_id=0` 平台保留租户需 sys_tenant seed 行 | TECH T52 / TOOLS D26 / EVAL E34 |
| **N72** | P1 | TECH 状态机只给枚举不给迁移（bid_request 驳回重提、collision「允许并存」归位、lead 无效恢复）；六处唯一约束/PK 缺口（sys_membership/sys_role/agent_quota/collision_request/crm_quote）；迁移映射未覆盖拜访/公海/跟进三类沿袭来源；T4/T34 的 acl_epoch 被读成同步/异步两种口径（越权窗口疑虑） | TECH T53/T54/T55/T57 |
| **N73** | P1 | plan.op 14 项缺 `config.write`（A9 配置变更）与 `bid_doc.finalize`（标书分册定稿），但 §3.3 Effect 映射与 A9/A5 规格已把二者定为 CONFIRM_WRITE——CW 无 Plan 类型可用，人确认路径落不了库 | AI_DESIGN AI47 / TECH T59 / PRD §5.7.3 |
| **N74** | P1 | KB §3.4/§5.2 两处使用第八态 `invalidated`（源审批失效）而七态清单没有——私自加态与 TECH 再漂移，或误用 quarantined 丢失归因 | KB K19（八态定案）/ TECH T52 |
| **N75** | P1 | OPS §3.1「估算可支撑」与自设 6k/次口径差 9–10 倍（Free 2M 实算 ~3.7 次/人/天却写 ~30；Basic 实算 ~11 却写 ~100）——该表是定价依据与 80% 告警基准，算错即合同事故 | OPS O21（用户拍板：重算次数列、池子不变） |
| **N76** | P1 | OPS §5 轨迹清理写「按月分区」，TECH §4.6〔T15〕明确**按日**（按月 DROP 超期保留最多 31 天，轨迹是个人信息须按日计） | OPS O22 |
| **N77** | P1 | OPS §4.2 ClickHouse 磁盘双告警（80% P2 旧条目 vs 70% P1 新条目）并存且轻重倒置 | OPS O23 |
| **N78** | P1 | ①LiteLLM（模型出口唯一网关、计费事实源采集点）不在 OPS 服务清单；②egress-deny 在 Docker Compose 下无实现载体（无 NetworkPolicy 等价物）——N3 最高优先级安全控制依赖未指明机制 | OPS O24（litellm 行 + Compose 细则 + 验收用例） |
| **N79** | P1 | OPS §2.1 W1 开放自助注册但 Free 含可用 AI 池——与「W1 不开放任何 AI 读写」冲突且早于备案结论 | OPS O25（plan_feature 门控、记账不放行） |
| **N80** | P1 | OPS 三项对外承诺无验证手段：API P95/首字 ≤3s/99.5% 无告警与 SLI 口径；99.5% 与单应用机 + RTO 4h 不自洽（月预算 3.65h < 一次恢复）；P0 30min 响应依赖未定的短信通道 | OPS O26（三条告警 + SLI 定案 + W2 前置依赖） |
| **N81** | P2 | 折算系数调整后历史 `llm_calls` 月度对账与 `cost_eval` 随系数漂移；采集成本阈值按「条/日」与配额单位（token）不同构 | OPS O29/O30 |
| **N82** | P1 | AI_DESIGN §10.1 红线列残留「单 Project」（v0.7 只改了 §10.3 的三 Project）；§9.2 声明「不再定义阈值」却保留 10%/N=10/95% 旧数字——「抽样」与 G2「全集」两种执行语义并存 | AI_DESIGN AI45/AI46 / EVAL E30 |
| **N83** | P1 | AI_DESIGN 接口断点批：判定链无「步骤 0」但 §4.2/§12 引用「Gateway 步骤 0」；TaskCard 无 queue_class/priority（机制与契约脱节，AI3 同型）；路由表不覆盖 A2/A7/A9、档位名与模型无映射；Plan status 缺 blocked 与执行终态；Budget.timeout_s=480 不对应任何队列档；origin=agent 无调度入口；挂起队列无消费者；grounding 抽查无比例；降级规则提示无模板；仅本地租户 vision 无处置；A8「全量工具」配置形态未定义 | AI_DESIGN AI48/AI49/AI50/AI51/AI54 |
| **N84** | P1 | Langfuse `user` 属性：AI_DESIGN §10.3 透传 `actor_user_id` 业务 ID，EVAL §6.2/E9 强制主体令牌 `p:m:`——按前者实现违反「个人可识别字段不落平台」红线 | AI_DESIGN AI52 |
| **N85** | P1 | EVAL §7.2 写路径落影子表、§7.3 断言却查生产表 `crm_audit`/`plan`——按字面实现 Effect 断言**恒真**（红线被静默旁路，恰是 E2 要防的盲区）；且 `crm_audit` 非 TECH §6 定义的表名（N55 同型漂移） | EVAL E28（影子前缀 + 表名对齐 + 生产零写入断言）/ AI_DESIGN AI55 |
| **N86** | P2 | EVAL G4「转人工率/权限拒绝率/污点降级率无异常」无阈值无基线（四道门禁唯一不可机械执行者）；κ∈[0.4,0.6) 区间处置缺失、「漂移超阈值」无阈值 | EVAL E27/E32 |
| **N87** | P2 | EVAL §9.3 磁盘告警处置「提高抽样率」方向写反（应降摄入）；star 数两处（37.5k/~34k）并存；§9.1 公式含 (1+score) 代入时静默忽略 | EVAL E29/E31/E33 |
| **N88** | P1 | SKILLS §6.2 发版 lint 白名单 {disable,tighten,vars,locale} 与 §8.1 实际六键（多 max_effect/autonomy、context_vars 误写 vars）不一致——按 lint 实现则租户最核心的 Effect/自治收窄提交即被拒 | SKILLS S21 |
| **N89** | P1 | SKILLS W2「交付 context_vars」与「overlay 仍不开」自相矛盾（context_vars 是 overlay.schema 字段，无载体无通道）；技能上线清单漏 A3/A9/A4（KB W2 的 competitor 源依赖 A4）；KB W1 步骤「1/2/5/7」漏第 3 步 RRF 融合 | SKILLS S22/S23 / KB K20 |
| **N90** | P2 | TOOLS/KB/SKILLS/MEMORY 各自的 §0「边界与统一原则」宣称措辞一致实际四份四种压缩（TOOLS/KB 丢失「四源交集+两闸」的 N45 定案表述、缺「变更方式」行）；SKILLS 与 KB 的标识义务强度口径不一（「必须」vs「可配置」） | SKILLS S24/S25、TOOLS D30、KB K24、MEMORY MM24 |
| **N91** | P2 | TOOLS 判定链第 2/3 步未并入 overlay 的 tighten.tools.deny 与 max_effect——租户收窄在主判定链上没有挂载点，S16「只允许更严」运行期生效点缺失 | TOOLS D25 |
| **N92** | P1 | `source_trust` 五值词表没有「租户已审」档：KB 主场景（双人审核 active 的 manual/policy）无档可填；MEMORY「未审知识片段=0」与 TOOLS「0 必须来自 external」互斥；「已审知识片段」在 MEMORY 定级四档中无条目 | TOOLS D27（条件映射 derived）/ MEMORY MM19 / KB §3.3 |
| **N93** | P2 | TOOLS 污点有界衰减作业排 W3，W2 上线首月 field_taint 只升不降（R4a/b 是唯一清除途径且面板也没有）——N49 描述的「AI 越来越保守」恰在 W2 出现 | TOOLS D28 |
| **N94** | P2 | KB 批量下线不处置在途 run（长任务继续基于被下线知识产出）；`p:g`「不解锁知识正文」的 TOOLS 承诺在 KB 无落地（obj_principals 可被租户配出 p:g） | KB K21/K22 |
| **N95** | P1/P2 | MEMORY 批次：抽取输入白名单（仅成员消息+业务摘要）与第 3 步定级表（给外部来源定级）互斥——按白名单实现 MM11 污点防线空转；「记忆更新建议」卡片 W2/W3 双重归属；近重复合并可给 pinned/trust=4 行追加证据并续 TTL（绕过激活门）；`min_trust_to_activate` 省缺无默认规则；W1 地基零评测项；`:scope_tokens` 参数名与 TOOLS/KB 不统一 | MEMORY MM19–MM23/MM25 |

### 3.7 第五轮（技术选型与开源合规）新增：N96–N115

> 视角：不看“功能有没有写”，只看“按文档能不能装出环境、许可证能不能交付、过滤检索会不会失真、推理服务有没有承载”。用户已拍板四条口径：框架/平台必须开源、服务可有例外；源码可用即可（但核心链路仍优先 OSI）；保留 Langfuse（MIT 核心）；地图/推送作为合规例外保留。

| 编号 | 级别 | 问题 | 落点 |
|---|---|---|---|
| **N96** | **P0** | 技术选型没有唯一事实源：TECH §1 只有一行栈；五份专项写“自研/开源思路/PaddleOCR 类/RAGFlow 式”；没有许可证、版本、模块映射、替换条件——实现方按不同章节会装出两套环境 | TECH T60 / AI_DESIGN AI59 / 五专项技术栈章 |
| **N97** | **P0** | MinIO 社区版已归档停更（无新补丁/二进制），文档仍作为附件层；Redis 7.4+ 为 RSALv2/SSPL，文档只写“Redis” | TECH T61 / OPS O32 |
| **N98** | **P0** | KB/记忆用 HNSW + `tenant_id/obj_principals` 过滤，但未启用 pgvector 0.8 `hnsw.iterative_scan`；近似索引先扫后滤，过滤后可能不足 20 条，表现为“库里有却答没有” | TECH T62 / KB K25,K30 / MEMORY MM28 |
| **N99** | P1 | 文档多处写 `tsv` + BM25，但 PG 原生只有 `ts_rank/ts_rank_cd`；默认分词不支持中文，关键词路实际失效；Elasticsearch 非 OSI | TECH T63 / KB K28 |
| **N100** | **P0** | OPS 推理节点只有 Ollama；bge-reranker（cross-encoder）、PaddleOCR（版面/表格）、FunASR（语音）都不是 Ollama 能承载的形态——“本地重排/扫描件解析/语音”落不了地 | TECH T64 / OPS O33 / KB K25 / AI AI57 |
| N101 | P1 | 密钥管理写“KMS/环境密钥”，未定开源实现；若默认 Vault，其 BUSL 与开源约束冲突 | TECH T65 / OPS O34 |
| N102 | P1 | 云 ASR 默认、多模态“GLM-4V 待定”，与“框架/平台必须开源”冲突；默认档决定大多数租户数据流向 | TECH T66 / AI AI58 |
| N103 | P1 | 地图/推送未区分“框架”与“合规例外”；不登记会被误读为选型未定 | TECH T67 / PRD R79 |
| N104 | P1 | 解析栈只写“PaddleOCR 类/RAGFlow 思路”，无具体库、版本、许可证；扫描件/表格准确率无法验收 | TECH T68 / KB K26 |
| N105 | P2 | 移动端只写 RN，无导航/通知/后台定位/地图的库级选型；RN 后台定位常见插件是商业许可 | TECH T69 / PRD R78 |
| N106 | P1 | Langfuse 许可边界未写（MIT 核心 vs EE 的审计/RBAC/保留）；替换目标写 Phoenix，但 Phoenix 为 ELv2 非 OSI | TECH T70 / EVAL E37–E39 |
| N107 | P1 | ARQ 已进入维护模式，仍作为生产队列（Agent/采集/通知主动脉） | TECH T71 / OPS O31 / AI AI56 |
| N108 | P2 | Grafana/Loki 为 AGPL，未声明“仅内部观测、不作为库链接、不对租户分发” | TECH T72 / OPS O37 |
| N109 | P1 | OPS 写 ClickHouse “需 ≥ v4.x / 4.75+”，把 Langfuse 版本误写成 ClickHouse 版本（ClickHouse 无 4.x 版本线），按原文无法部署 | OPS O35 |
| N110 | P2 | Prometheus 有告警规则但没有 Alertmanager 载体，告警只停在 UI | OPS O36 |
| N111 | P1 | OPS §4.3 仍写“单 Project + tenant_id”，与 AI_DESIGN/EVAL 的三 Project 冲突；评测流量会污染生产统计 | OPS O38 / AI AI63 |
| N112 | P2 | 新增 vLLM/TEI/PaddleOCR/FunASR 后，运行手册只写 Redis/Ollama 降级，没有推理服务过载处置 | OPS O39 |
| N113 | P2 | 供应链披露清单未含自托管模型/推理组件（Ollama/vLLM/TEI/PaddleOCR/FunASR），备案材料会漏 | OPS O40 |
| N114 | P2 | 专项没有说明“为什么不用 mem0/RAGFlow/第三方 MCP 网关/DeepEval 平台”，评审会反复追问，实现期容易反复 | AI_DESIGN AI65 / 各专项“不选”理由 |
| N115 | P1 | PRD 技术暗示（云 ASR、PG FTS、RN 待定）与专项实现栈脱节，配套文档版本仍停在旧版 | PRD R77–R80 / 各文档头 |

### 3.8 第七轮（跨轮残留一致性收尾）新增：N116–N125

> 本轮不重新审功能，只查**上一轮改完之后又被下一轮覆盖/遗忘的接缝**：版本指针、被引用但未定义的表、枚举语义、旧技术名、算术措辞、代码骨架。判据：任意两份文档对同一表/枚举/版本只能有一个说法；示例代码必须能按字面运行（或明确标注伪代码）。

| 编号 | 级 | 问题 | 证据 | 修订与落点 |
|---|---|---|---|---|
| N116 | P1 | PRD v0.26 头部仍写 TECH v0.8 / AI v0.10 / OPS v0.7 / EVAL v0.4 / MEMORY v0.6，且变更记录缺 v0.26 条目；而实际文档已到 TECH v0.9 / AI v0.11 / OPS v0.8 / MEMORY v0.7 | PRD 头 vs 各文档头 | PRD 升级 v0.27 并同步配套版本；补 v0.26/v0.27 变更记录；N 区间改 N1–N125 |
| N117 | P1 | 两个表被正文引用但 TECH §6 未定义：`agent_memory_event`（MEMORY §4.10.5/§4.10.7）与 `ai_eval_audit`（EVAL §4.4/E38）；同时 EVAL §8.4/E28 已统一用 `sys_audit_log` | MEMORY/EVAL 正文 vs TECH §6 | `agent_memory_event` → `sys_audit_log`（类别 `AI_MEMORY_EVENT`）+ `v_agent_memory_history`；`ai_eval_audit` → `sys_audit_log`（类别 `AI_EVAL_CONFIG`）；MM41/E43 |
| N118 | P1 | MEMORY 把「已审 KB chunk」定为 `trust_level=2`，但 2 的语义是「成员陈述」——企业双人审核制度与成员随口一说同档，合并时会被后者覆盖；且 `trust_level 0` 注释只写 external，未审知识片段无处安放 | MEMORY §4 DDL/§6 第 3 步/§4.10.9、TOOLS §6.3 注 | 已审 KB chunk 改 **3（已审核派生）**；0 扩为「external 或未审 tenant_authored」；MEMORY〔MM41〕、TOOLS〔D27〕注同步 |
| N119 | P2 | 同一读路径两个名字：`memory.retrieve`（MEMORY §4.10.4/§4.10.5）与 `memory.search`（MEMORY §7.1）；W3 仍写旧 kill switch 语法 `scope='memory:...'` | MEMORY 全文 | 统一为 `memory.search`；W3 改 `scope='memory_key', ref=<mem_key>`（MM41） |
| N120 | P2 | Mem0 配置骨架把 `collection_name` 写在模块级 `CFG` 里，却引用未定义的 `ctx.tenant_id`——照抄即 NameError | MEMORY §4.10.6 | 改为 `build_config(tenant_id)`，`extract(run)` 内按 `run.tenant_id` 构造并断言 collection；MM41 |
| N121 | P1 | 技术栈轮替换后仍留旧名：AI_DESIGN W2 写「Redis 实时计数」、EVAL W1 写「Redis/MinIO 复用」、TECH 列名仍 `body_ref(minio)`/`minio_ref` | 各文档 grep | 改 Valkey / SeaweedFS；TECH 列名改 `body_ref(seaweedfs object)`/`object_ref`；T76/AI69 |
| N122 | P2 | OPS Pro 配额行同格内两个数量级：「100M ≈ 830 次快档 + 少量标书」与「每人每天 ~11 次快档 / ≈0.5 次标书章节」不一致；100M 实为约 16,600 次快档或约 830 次标书章节 | OPS §3.1 算术 | 改为「16,600 次快档，或 ≈830 次标书章节，或混用」；O43 |
| N123 | P2 | 三处指针/枚举残留：TOOLS §8.5 把 13 步链指到 §4.1（§4.1 是 Plan 接合）；KB K18 仍写「七态」而 K19 已定八态；AI_DESIGN §11.1 用 `S/D/E/K §n` 非标准别名 | 三文档 | TOOLS → §4；KB → 以 K19 八态为准；别名统一 SKILLS/TOOLS/EVAL/KB；T76/AI69/K18 |
| N124 | P1 | `ai_mem0` 影子 schema 在 OPS 备份/监控与 MEMORY 正文出现，但 TECH §6 作为“表结构唯一事实源”完全未声明其存在与非迁移属性 | TECH §6 vs MEMORY/OPS | TECH §6 增非迁移 schema 说明（独立 role + 生成列 RLS + DROP/重建），不列内部列；T76 |
| N125 | P2 | Langfuse 版本口径不一：TECH §1.2 写 `v3/v4 current stable`，EVAL/AI_DESIGN 写 `v4`；部署单无法确定锁哪个 minor | TECH §1.2 | TECH 改 `v4.x 当前稳定 minor`；T76 |

> 本轮的边界：**无新增功能、无权限/波次变更**；全部是把上一轮改动留下的旧名、悬空表、枚举语义和算术措辞改对。N118 是其中唯一的语义修正（信任档位），影响合并权重但**不影响对外权限**。

---


### 3.9 第八轮（平台安全基线 + Agent 集成复核）新增：N126–N141

> 判据变化：前七轮的视角是「企业级 agent vs 个人 agent」，本轮加第二条轴——**「与 AI 无关也一样要做的平台自身安全基线」有没有人做**。结论是：十份文档把 AI 侧写得很密，但平台侧的 Web/API、认证与会话、移动端、文件与出域、密钥与备份、审计防篡改、泄露通知、漏洞与渗透**近乎空白**（关键词零命中：`MFA`/`CSRF`/`CSP`/`HSTS`/`WAF`/`速率限制`/`证书固定`/`越狱`/`Keychain`/`预签名`/`SBOM`/`CVE`/`渗透`/`漏洞`/`WORM`/`哈希链`/`不可篡改`；`XSS` 的命中经复核是遗留系统名 `hxss-crm` 的误匹配，不算覆盖）。同轮复核两个集成问题（DeepSeek Super-agent、决策模型 / GEV）。

| 编号 | 级 | 问题 | 后果 | 修订与落点 |
|---|---|---|---|---|
| N126 | P1 | 平台安全基线没有归属文档：AI 侧安全极密，平台侧（Web/APP/密钥/备份/审计）无人负责，评审视角把它当成"运维的事" | 一次常规撞库或未认证的 ClickHouse 端口即可打穿；等保/SOC2 现场无法举证 | 新建 `AI_SECURITY_DESIGN.md`（SG1–SG15），§2 明确与 AI 侧的分界，只补基线不复述判定链 |
| N127 | **P0** | 无 MFA、无会话/设备管理、无 step-up；`plat_admin` 与租户管理员靠一个 ≥8 位口令即可拥有全部治理权 | 前面七轮的全部双签（maker-checker、overlay 确认、止血、密级调整）建立在"身份没被盗"的假设上；口令撞库即全线绕过 | SECURITY §3；PRD〔R82〕；TECH〔T77〕`auth_factor`/`auth_session`；OPS〔O44〕周巡检"无 MFA 高权限账号 = 0" |
| N128 | **P0** | 平台 API 无响应头基线（CSP/HSTS/nosniff/frame/CORS）、无限流、无防枚举，错误语义只在 AI 判定侧统一 | 点击劫持/爬取/验证码轰炸/账号枚举四类常规攻击无防线；`X-Frame` 缺失让报表嵌入页可被外站框入 | SECURITY §4；PRD〔R82〕〔R88〕；TECH〔T85〕；OPS〔O44〕；G1 加基线单测〔E44〕 |
| N129 | P1 | 上传与文件面只有 KB 一条链路有扫描；预签名 URL/桶策略/列举禁止/解析资源限制全缺；导出与剪贴板无 DLP 度量 | 恶意文件的真实入口是没被想到的上传口（APP 拍照、名片 OCR、语音、头像）；对象列举可跨租户遍历 | SECURITY §5；KB〔K31〕；TECH〔T81〕`sys_file` 扫描列、〔T82〕`data_egress_event`；OPS〔O48〕`file-worker` |
| N130 | P1 | 显式标识可关闭性三处口径冲突（PRD C1 不可去除 vs SKILLS〔S25〕/KB §9.3 租户级可配），且**都没写谁批准、什么期限** | 实现方各挑一边；关闭无留痕 → 监管问询时无法说明"谁让这家不加标识" | 裁决：隐式强制不可关；显式默认开且**租户不可自助关**，仅平台侧**双人登记**（法务前置 + 期限 + 可撤销）可豁免 → SECURITY §5.4〔SG5〕、SKILLS〔S33〕、KB〔K31〕、PRD〔R83〕、TECH〔T83〕`labeling_waiver` |
| N131 | P1 | 移动端零加固：证书固定、Keychain/Keystore、MMKV 加密、锁屏通知内容、遮挡与剪贴板、越狱/root、崩溃上报白名单全无 | APP 是功能主场且落在不受控设备；"销售手机丢了 = 客户名单泄露"，通知栏与截图是日常泄露路径 | SECURITY §6；OPS〔O47〕；PRD〔R88〕账号安全页 |
| N132 | P1 | 内部服务"内网即信任"：ClickHouse/Ollama/Valkey/SeaweedFS/管理面无应用层认证与最小权限；Langfuse LLM Connection 指内网端点缺少白名单口径 | 全量 prompt/completion 集中在观测栈，却是链上认证最弱一环；内网横向即可读 | SECURITY §7.3；OPS〔O44〕〔O46〕`LANGFUSE_LLM_CONNECTION_WHITELISTED_HOST` 白名单登记制 |
| N133 | P1 | 密钥无分层/派生/owner 与轮换矩阵；备份"异地+加密"一句无算法、无恢复可验证性 | 泄露时无爆炸半径控制；备份不可恢复等于没有备份，评测结论也无法从备份取回 | SECURITY §7.1/§7.2；TECH〔T84〕`key_registry`；OPS〔O45〕每日恢复校验 + 季度 RPO/RTO |
| N134 | P1 | 审计只有 append-only 措辞，无 DB 角色强制、无哈希链/锚点、无举证包 | 等保"审计记录不可删改"是硬条目；管理员技术上可改自己的痕迹 | SECURITY §8.1；TECH〔T85〕`prev_hash`/`row_hash`/`sys_audit_anchor`；PRD〔R88〕 |
| N135 | P2 | 无安全事件分级与**个人信息泄露通知**义务/时限/要素（AI 事件响应已有一套，但那是质量事件） | 个保法第 57 条与《网络数据安全管理条例》要求"立即处置并按规定通知"，缺流程即违法风险 | SECURITY §8.2；PRD〔R82〕〔R88〕新增 C14；TECH〔T79〕`security_event`；OPS〔O44〕半年演练 |
| N136 | P2 | 无 SCA/SBOM/密钥扫描/漏洞修复 SLA/渗透测试与披露通道 | 依赖投毒与已知 CVE 无处置时限；客户安全问卷无答复物 | SECURITY §8.3（最小集，完整供应链流程登记 §11 待办）；TECH〔T85〕；OPS〔O44〕；PRD C13 |
| N137 | P2 | 判定器（决策模型 / System One，含用户问的 **GEV**）完全没有进入选型、路由、评测与合规体系：既没写能不能用、也没写数据边界与可靠性要求 | 实现方要么继续用生成模型做小判定（贵 + 多一个注入面），要么随手接一个云端决策 API（最敏感上下文外发） | 结论与落点见 §3.9.1（N139）；SECURITY SG14 登记为待办映射 |
| N138 | P2 | 有害内容判据与标准条目级举证映射两处"知道缺但没人写" | 标书导出场景的内容风险无判据；测评/认证现场逐条要映射表 | 登记为待办：SECURITY §11 待办 1/3，不展开为规格（用户已确认本轮范围） |
| N139 | P1 | **DeepSeek Super-agent 集成判断**：上一版把它当成"设计文档包"，实际是含 147 个 .ts 的真实实现（工单/授权/执行模型），且我们只吸收了通用条目 | 漏掉三条可立即落库落字段的机制：触发强度三级、渠道准入表、`observe` 零副作用档；同时"引入 Node/dsh 运行时"的风险没有明确写为不采纳 | AI_DESIGN〔AI70〕复核段 + 七行吸收表 + 不采纳清单；TOOLS〔D37〕〔D39〕；SKILLS〔S32〕；PRD〔R85〕〔R86〕；TECH〔T78〕〔T80〕 |
| N140 | P1 | **决策模型（System One / GEV 一类）能否集成**没有结论：协议、权重、服务化、与 Langfuse 的接法、以及作为判定器的可靠性缺陷都无人写 | 要么错过一个"快 10–20 倍、便宜一个数量级、无文本输出面"的判定档，要么误把它当红线判据（它总会选一个答案，且换序可能从 72% 掉到 21%） | §3.9.1 定案（AI71–AI73 / E44–E45 / T79 / O46 / R84） |
| N141 | P2 | 第八轮引入第十一专项文档后的**引用面风险**：安全基线若复述判定链/出站/密级就会重新制造双源 | 前七轮刚消除的重复定义会回归 | SECURITY §2 分界表 + §10 去重指针表；REVIEW §5 编号约定追加安全族（SG）与「指针优先于复述」条款 |

#### 3.9.1 两个集成问题的定案（N139/N140）

| 项 | 定案 | 依据（今日核实） |
|---|---|---|
| DeepSeek Super-agent（`dsh-superagent-prototype`） | **不集成运行时代码**（B 路径仍仅限 A4 旁路实验），**吸收三项设计**并落表落字段 | 仓库自 2026-10-31 起仍**单次提交**、最后推送 11-03、MIT、37 KB 工作树但含真实实现（`src/executor/dsh.ts` 47 KB 等，147 .ts + 30 .tsx）；README 自称 *"Research prototype… not an official DeepSeek product… some designs… are not implemented"*；`SETUP.md` 前置含 `engines.dsh` 版本区间与 `DSH_HOME` profile；dsh 最新 tag `dsh-v0.2.2-rc.4` 仍是 rc（保留不兼容变更）。吸收点：`docs/002-authorization.md` 的 **explicit/inferred/not_admitted 三级 + 渠道×名单×是否点名的 admission table（随 Policy 版本化，削弱不回溯但在 resume 前重校验）**、**context-only 订阅不授权**（"messages, comments and quoted documents are inputs to a decision; they cannot change those permissions"，与我们 CAC Z7/Z8 + 污点 R1 同构）、**`accept mode = observe`（只记录本来会做什么）**、**"a limit is never bypassed to avoid asking"** 反绕限红线 |
| 决策模型 / GEV / System One | **可以集成，但限定为「本地自托管的判定器」，且不作为任何红线或 Effect 判据、不进 `interactive` 队列、外部托管 API 默认禁用** | 协议已收敛到 `POST /v1/systemone`（`state` + `choice`/`noul`/`score` typed questions → 概率分布，**不生成文本**）；服务化上游可用：**vLLM structured decisions**（`/v1/systemone`、`--logprobs-mode raw_logprobs`、prefill 一次 + 逐标签取首 token logprob）与 SGLang；候选权重 **GEV-26B-Decide**（Gemma-4-26B-A4B，首选置信 <0.8 回落思考模式并 50/50 折叠 ⇒ 尾延迟不可预测）、**Clef**（Apache-2.0，含图像）、**GLiNER2.5-Decide**（Apache-2.0，340M/1B 多语言）、**H2O-Lightning-4B**（Apache-2.0 可跑 vLLM）、**Strands Decider 2B**（MIT）。平台侧接法现成：Langfuse decision-model evaluator 支持 **System One-compatible 自定义 base URL**（去 `/systemone` 后缀 + Bearer + Custom models），自托管需登记 `LANGFUSE_LLM_CONNECTION_WHITELISTED_HOST` 才能指向内网端点（官方有 SSRF deny-list）。缺陷与硬约束：`Jev always picks an answer`（必须显式 `other`/`unclear`）、OpenAI Decisions 单题拒答会整轮失败不写分、**选项顺序稳定性与 null 判别必须实测**（社区反例：同题换序 72% vs 21%） |
### 3.10 第九轮（第八轮落稿的社区核验与一致性收尾）新增：N142–N152

> 背景：第八轮产出第十一个专项与两个集成定案，但 §6.9 自承「跨文档引用与编号族校验未跑」；本轮对第八轮的**事实性声明做一手核验**（dsh 仓库 docs/000/002 原文逐字比对、vLLM/Langfuse/OpenAI/HF 官方信息检索），并补跑一致性校验。**核验结论：第八轮的全部 dsh 引文属实**（"Research prototype…not an official DeepSeek product"、三级强度/admission 表/Policy 版本化/resume 重校验/context-only/"a limit is never bypassed to avoid asking"/"Every part…attention"/"Start narrow" 均逐字对上）；`/v1/systemone`+`--logprobs-mode raw_logprobs`（vLLM 官方）、Langfuse System One 适配器与 `LANGFUSE_LLM_CONNECTION_WHITELISTED_HOST`（官方 changelog/文档）、OpenAI Decisions `gpt-6-luna`、GEV-26B-Decide（HF `autotrust/GEV-26B-Decide`，前名 JEV-Gemma4-26B-A4B）、GLiNER2.5-Decide（340M）、H2O-Lightning-4B（Apache-2.0）均真实存在。以下为查出的偏差。

| N | 级 | 问题 | 后果 | 修订与落点 |
|---|---|---|---|---|
| N142 | P2 事实 | `gemini-decision-1`（AI_DESIGN §8.1、EVAL §6.3.1、TECH §1.1 原则行的 "Gemini decision"）公开检索无对应产品 | 未核实的端点名混在已核实内容里，会被照抄进采购/部署脚本 | 三处删除或改「待核实」表述〔AI74/E46/T86〕 |
| N143 | P2 事实 | Strands Decider 2B 许可写 MIT，社区/官方信息为 Apache-2.0（AWS Strands Agents） | 许可口径错误（SECURITY 待办 8 本就要逐条复核，但写错默认值会误导首轮筛选） | EVAL §6.3.1 改 Apache-2.0 并注「以仓库 LICENSE 为准」〔E46〕 |
| N144 | P2 精度 | observe 吸收表述未说明 dsh 原语义：原文 `observe` 是**准入档**（仅 inferred 候选记 "would accept"；explicit 请求在所有 mode 都执行产出 PR），不是执行侧零副作用模式 | 读者对照源码 docs/002 会认为文档引文失实——我们自己的 observe（写侧影子档、G4 前置）是推广设计而非照搬 | SKILLS §7.4〔S34〕+ AI_DESIGN §4.4 吸收表〔AI74〕加语义精度注 |
| N145 | P2 精度 | D37 表把「名单外人员点名」默认归 `inferred`，而 dsh 原表该格**默认 ignore**（可配） | 引文与自有产品决策混写，误读为「三格默认也来自 dsh」 | TOOLS §4.2.1〔D40〕加差异说明（CRM 场景适配，格子可配） |
| N146 | P1 一致性 | 已废止表名 `crm_audit` 回潮：TECH T85（两处）与 SECURITY §8.1 又写它；实际表为 `sys_audit_log`/`tool_call_log`（N85/E28 已定案） | 死表名被照抄建表——N55 类问题复发 | TECH〔T86〕+ SECURITY〔SEC10〕改回正确表名并注废止别名 |
| N147 | P1 矛盾 | SECURITY §13 W1 判据「无 MFA 的管理员账号数 = 0」与 PRD §11-23「存量租户 30 天宽限」互斥：种子客户迁移即存量，判据在该口径下不可达成 | W1 验收被迫临场放水，或宽限期形同虚设 | 判据并入宽限期语义（100% 已绑定或已登记宽限期内，到期即权限冻结）〔SEC10/O49/R89〕 |
| N148 | P1 脱钩 | SECURITY §13 自带波次表（W1 含 MFA/限流/上传闸门/内部服务认证），PRD §9 权威波次表未引用——第八轮新增排期在验收主表不可见 | 排期双源：专项表与主表各说各的，验收时只看 §9 会漏掉整块安全基线 | PRD §9 三行补范围条目与判据指针〔R89〕 |
| N149 | P2 滞后 | PRD 配套文档行仍列第七轮末版本（AI v0.12/OPS v0.9/EVAL v0.5/SKILLS v0.5/TOOLS v0.6/KB v0.6/MEMORY v0.8、REVIEW N1–N125） | 版本互引失真是 N116 类问题的复发 | 更新至本轮实况〔R89〕 |
| N150 | P2 破损 | SECURITY §12 的 SG16/SG17 行列数错位（4 列表出现 5 格）、§14 SEC8/SEC9 表缺表头行；本文 §3.9.1 表与后文标题间缺空行 | 评审渲染丢行/错列 | 修复三处〔SEC10〕 |
| N151 | P2 未执行 | N141 声称「编号约定追加安全族（SG）与指针优先条款」但 §4 编号约定未追加；§4.6 索引写 `vllm-decision` 而 OPS §1.2 实际服务名为「vllm（决策档）」 | 新增 SG 族游离在编号约定外，后续引用无落点 | 本轮补齐（见 §4 编号约定追加段）；索引措辞对齐 |
| N152 | P2 证据等级 | 「同题换序 72%→21%」（AI_DESIGN 24 行、EVAL §6.3.1、本文 §3.9.1）无一手来源；SGLang「v0.5.21+」、Clef「含图像」、GLiNER「1B 档」、GEV「<0.8 回落阈值」均为社区清单口径未核实 | 未核实数字与已核实事实混排，整套「可证伪」的声誉受损 | 四处加证据等级标注（现象有文献支撑：Lu et al. 2022 谱系/Shift-Jev 2026；具体数字以 W2 spike 自测为准、不对外引用）〔AI74/E46〕 |

#### 3.10.1 本轮核验方法与来源（供后续轮次复用）

| 对象 | 方法 | 结论 |
|---|---|---|
| dsh-superagent-prototype 引文 | 仓库 README 与 `docs/000-philosophy.md`、`docs/002-authorization.md` **全文逐字比对**（web reader 直读 GitHub blob） | 第八轮全部引文属实；observe/admission/强度的**语义**与原文一致，差异仅在默认值与推广设计（N144/N145） |
| 判定器服务化与平台接法 | vLLM 官方文档（structured_decisions 及 v0.32 release）、Langfuse 官方 changelog（2026-10-13 System One 适配器）与 LLM Connections/自托管文档 | 端点、参数、适配器、白名单环境变量全部属实；`raw_logprobs` 为 V1 默认但决策读出需显式传参（部署注已补） |
| 权重与托管 API 存在性 | HF（GEV-26B-Decide 模型卡信息）与公开检索（GLiNER2.5/H2O-Lightning/Strands Decider/OpenAI gpt-6-luna） | 存在性属实；两处许可/名称错误（N142/N143）已修；GEV 为 Gemma-4 衍生 ⇒ 许可可能随 Gemma Terms，已在待办 8 单列 |
| 库内一致性 | 编号族（R82–R88/T77–T85/O44–O48/SG1–SG17/D37–D39/S32–S33/K31/MM42/E44–E45/AI70–AI73）存在性 grep；`crm_audit` 残留 grep；版本互引比对 | 编号族完整；`crm_audit` 三处残留（N146）；PRD 版本指针滞后一轮（N149） |

### 3.11 第十轮（推理栈对齐与判定器暂缓，用户拍板）新增：N153–N156

> 背景：用户澄清真实推理环境（2026-11-18 拍板）：**本地开发 = NInfer（RTX 5090 单卡）/ Strata（消费级 GGUF），生产 = vLLM，不用 Ollama**；生产唯一推理面 = vLLM（不引入 SGLang）；**需要国外模型/国外基座的判定器暂不引入（含 GEV）**。两个开发引擎经仓库直读核验：NInfer（`Neroued/ninfer`，C++/CUDA 单 5090、Qwen3.6/3.8-27B 与 35B-A3B 权重、OpenAI Responses/Chat + Anthropic Messages API、MTP 投机解码、前缀缓存、Apache-2.0、个人项目、**无 `/v1/systemone`、无多卡/分布式**）；Strata（`Niko1221/Strata`，Qwen3.8-Flash-Next GGUF 档、localhost OpenAI/Anthropic API、一键装、MIT）。二者均为**个人项目**——只定位开发机自备、不入生产清单。

| N | 级 | 问题 | 后果 | 修订与落点 |
|---|---|---|---|---|
| N153 | **P1** | 推理栈与真实环境不符：全套文档把 Ollama 当「开发/小模型」档（OPS 服务清单、TECH 选型总表、AI_DESIGN 路由 extract.batch 与 embed 降级、MEMORY 抽取路由、降级链、折算行、出站白名单、内部服务攻击面），实际不存在该部署 | 容量/成本/告警/安全清单按不存在的组件规划；内网横向演练打错靶；故障手册照文执行失败 | Ollama 全线移除；开发档 = NInfer/Strata（不入生产清单、经 LiteLLM base_url 接入）；生产 = vLLM + TEI；无 GPU 降级路径改写〔T87/O50/AI75/D41/K32/MM43/SEC11/R90〕 |
| N154 | P2 | SGLang 在生产已定 vLLM 后属第二套推理面（判定器服务化的「或 SGLang」选项、registry 枚举） | 双推理面 = 双份运维/安全/版本钉扎成本，无对应收益 | SGLang 移除；`decision_model_registry.serving` 枚举收窄为 vllm〔T87/AI75/E47〕 |
| N155 | **P1** | 判定器权重候选与「国内模型」口径冲突：GEV-26B-Decide 为 Gemma-4（Google）基座，Clef/GLiNER2.5-Decide/H2O-Lightning/Strands Decider 亦全部国外厂商/基座——用户裁定国外模型不引入 | 若照 W2 试点排产，要么违反拍板、要么临时换将；且 GEV 类外权重还叠加 Gemma Terms 许可不确定性 | **判定器暂缓**：`decision.*` 路由档、`decision_model_registry`、AI72 四条网关约束、E44 规格全部**保留**（与权重解耦）；W2 试点与判据冻结；fallback 链（轻量 LLM 档→规则+建议卡）为当前生效路径；触发条件 = 国内权重（Qwen 基座 decide 变体）或自研蒸馏〔AI75/E47/T87/O50/SEC11/R90〕 |
| N156 | P2 | 随动清理：SECURITY §7.3/§9/SG7/§13 的 Ollama 攻击面措辞、OPS SLI 降级注/运行手册/供应链披露行 | 攻击面与降级清单和真实拓扑不一致 | 全部改「本地推理端点（生产 vLLM/TEI）」；开发机引擎不入内网拓扑〔SEC11/O50〕 |

> 第十轮的边界：**不改变**两项第八轮集成定案的结论（super-agent 不集成运行时；决策模型「可集成」的**协议层**判断仍成立——暂缓的是权重引入，不是架构否定）；判定器相关章节按「规格保留 + 暂缓注」处理而非删除，国内候选出现时按 E44/AI71 原规格直接启用。

### 3.12 第十一轮（判定器候选国产化）新增：N157–N158

> 背景：用户追问「GEV 在国内不用 VPN 能否运行、怎么收费、是否只能云端」。本轮核实推翻了第十轮「暂缓」的两个隐含前提，用户拍板第二次（2026-11-18）：**不引入 GEV，判定器候选改为国产 Qwen 基座，W2 试点恢复**。

**GEV 深入核实结论**（ModelScope 模型卡 API 直读 + 检索）：

| 维度 | 结论 |
|---|---|
| 形态 | `google/gemma-4-26B-A4B-it` 基座（MoE 26B 总参/≈4B 激活）+ **LoRA 适配器**（`base_model_relation: adapter`）；适配器 Apache-2.0，基座受 **Google Gemma Terms**（非 OSI、使用限制条款）——部署需一并下载基座 |
| 原理 | System One 协议：`state` + `choice/noul/score` 三题型 → prefill 一次、候选映射为约束 token、**读首 token logprob→softmax 得校准概率**，不生成文本；自适应思考 = 首选置信 <0.8 回落基座完整推理（难题更准、尾延迟不可预测） |
| 国内网络（无 VPN） | **可用**：ModelScope 官方镜像（`autotrust/GEV-26B-Decide` 及 NVFP4 版 ≈14B 体积）直连下载；本地 vLLM 推理**零外呼**；HF 兜底 `hf-mirror.com`。Clef/GLiNER/H2O/Strands 同理（开源权重、下载走镜像、运行无网依赖）——「国外」卡的是许可/供应链口径，不是网络 |
| 收费 | 权重免费（成本 = GPU 自托管，激活 ≈4B）；**无官方付费 API**（只有 news.guru.so 演示）；第三方托管（TypeSafe Jev/OpenAI）国内不可直连且数据出境——**本地部署是唯一可行形态，且可行** |

| N | 级 | 问题 | 后果 | 修订与落点 |
|---|---|---|---|---|
| N157 | P1 | 第十轮「判定器暂缓」的前提不成立：①「国产候选空缺」——实际 **kev**（`jaredpalmer/kev`，Qwen3.5/3.8 基座 + LoRA + 指针头，0.8B/4B/9B，Jev 架构开源复刻）、**Chinese Decision**（`yanqiangmiffy/chinese-decision`，Qwen3.5 0.8B/2B，中文优化、读末位候选字母 logits→softmax、GGUF）、JPT-0.8B/JEV-9B 均已存在且 System One 兼容；②排除 GEV 的隐含理由（国外≈不可用）不准确 | 继续冻结 = 白白放弃「快 10-20 倍、无文本输出面」的判定器收益；错误的排除理由会让下轮评审按错误前提重判 | 判定器**解冻**：候选改国产（kev/Chinese Decision 主、JPT/JEV-9B 备）、W2 试点与判据恢复、许可逐仓库核验后钉 revision+sha256；协议与治理框架零改动〔R91/T88/O51/AI76/E48/SEC12〕 |
| N158 | P2 | 「暂缓 → 解冻」的全链路口径回写：AI_DESIGN 11d/开放问题 24、EVAL §6.3.1/§13/§14-7、TECH registry 注、OPS vllm 决策档、SECURITY §7.4/待办 8、PRD 5.7.4/§9/§11-25 共 10+ 处写的是「暂缓/置空/副本 0」 | 两轮拍板并存会让实现方不知道以哪轮为准 | 全部回写为「候选国产化 + spike 恢复」，并保留第十轮变更记录为历史（编号族不删改）；GEV 排除理由统一改「Gemma Terms 许可 + 国产替代更优（网络可用性已核实不是障碍）」 |

### 3.13 第十二轮（选型对比入档与载体修正）新增：N159–N160

> 背景：用户要求「把 GEV 和 kev 的对比分析在选型部分说明各自的优缺点（效果/长期维护/稳定性等综合维度，不仅局限于基座是 Gemma-4」。本轮对 kev 仓库 README 全文与 GEV 模型卡做一手核实后入档（对比表全文在 AI_DESIGN §11 11d-附注），并修正核实中发现的服务化载体错误。

**GEV 家族补充核实**：AutoTrust 家族含 JEV-27B（文本）、JEV-27B-VL（视觉，HF 榜单 Jev Decision Index Full 69.8 居首、全家下载 >2M）、JEV-9B、GEV-26B-Decide（前名 JEV-Gemma4-26B-A4B）——**GEV 这条线绑定 Gemma-4-26B-A4B 基座（LoRA 适配器，换基座=另一个模型）**；Gemma-4 为开放权重（Gemma Terms，非 OSI）。家族分数为自报口径，与 kev 的冻结评测（breadth-v1 / CI 校验）**不可直接比较**。

| N | 级 | 问题 | 后果 | 修订与落点 |
|---|---|---|---|---|
| N159 | **P1** | 选型对比维度不全：第十一轮的候选替换只有「基座国产」一个理由，缺效果证据、中文能力、顺序稳定性、null 判别、资源成本、微调续命、维护形态等决策输入；且核实发现两个新事实——GEV 模型卡 **language: en**（中文未声明，我们的 `state` 是中文）、两套评测分数不可直接比 | 下次评审仍会被「为什么不用效果更好的 GEV」重新质疑；中文维度缺失可能导致 spike 结果误判（GEV 若参测会因中文掉分，但没人预料） | AI_DESIGN §11 新增 **11d-附注 GEV vs kev 十维对比表**（一手核实入档，含「效果以 W2 spike 自测为准」的不可比声明）；PRD 附录 B-12 索引〔R92/AI77〕 |
| N160 | **P1** | **服务化载体写错**：第十一轮「服务化唯一选型 = vLLM structured decisions」对 kev 不成立——kev 为自定义**指针头**架构（选项 `</opt>` 隐状态对 `<decide>` 打分），**vLLM 不能承载**，须用自带 `kev.serve`（默认 127.0.0.1 + `KEV_API_KEY` Bearer）；另 kev 默认微调链路走 **Modal（境外云 GPU）**——启用即数据出境面 | W2 spike 按错误载体搭环境（vLLM 起 kev 权重）直接失败、浪费一个周期；微调若照 README 默认路径跑，业务标注数据上境外云 | 载体随权重定：kev→kev.serve（OPS 服务名改 `decision-serve`、TECH registry serving 枚举改 `kev-serve/vllm`）；vLLM structured decisions 仅适用标准架构权重；**Modal 微调路径禁用**（SECURITY §7.4，微调改内网 GPU 离线跑）〔T89/O52/E49/SEC13/R92〕 |

---

### 3.14 第十三轮（模型调用与切换语义）新增：N161–N173

> 触发点：用户问「现有设计对模型调用是怎么说明的？如何支持本地/云端调用与切换？」。复核结论是**主干成立但地基缺一块**——路由、降级链、折算系数、密级×档位矩阵、observe 档、按 model 分层归因都在，可是**"一个模型端点有哪些能力"从来没有被登记过**，而三处规格都在消费它（CAC 的 60% 窗口预算、`interactive` 首字预算、fallback 的合法性）。同时"往哪个方向降级"没有写成下界，模型侧变更不在门禁触发面内。本轮不新增架构，只把缺失的权威章与承载表补齐。

| 编号 | 级 | 问题 | 后果 | 修订与落点 |
|---|---|---|---|---|
| N161 | **P0** | 无模型/端点能力注册表：上下文窗口、流式、tool calling、结构化输出、是否思考型（会回落）、单实例并发、许可证、权重校验和、适用系数版本，全部无处登记 | 换档后窗口变小仍按旧预算装配 → 尾部静默截断；fallback 到不支持结构化的端点 → 解析失败或"看起来成功"；BYOK 可指向任意 base_url | 新增 `AI_DESIGN` §8.4 权威章〔AI78〕+ `ai_model_endpoint` 表（TECH〔T90〕）；路由表只引用 `endpoint_id`，CI lint 断言 `requires ⊆ capabilities` |
| N162 | P1 | CAC 的"预算基数 = 目标模型窗口的 60%"是口头数字，无数据源，且端点切换后不重算 | 近满窗的中间遗忘直接损害安全条款有效性；切换后 Z0–Z3 被挤压时无出口 | SKILLS §5.4/§5.5 基数改取注册表 `ctx_window` 并在切换时重算重裁；放不下即拒跑出建议卡〔S35〕（AI_DESIGN〔AI80〕） |
| N163 | **P0** | fallback 链无"能力门"，允许降级到能力不等价的端点；也不允许把"结构化"静默改成提示词约束 | 可解析性问题被伪装成模型抖动，运维与评测都查不出根因 | TOOLS §8.1 能力门 + `degrade_reason=capability_mismatch` + 跳过而非硬试〔D42〕；OPS〔O56〕告警；EVAL〔E51〕断言 |
| N164 | **P0** | 模型侧四类变更（`model_routes.yaml`、端点注册表含 BYOK、折算系数表、`embed_profile`）不在门禁触发清单内，也没有留痕表 | "把标书起草从旗舰档挪到快档"可以绕过整套评测门禁；披露清单与实际路由漂移无测 | EVAL §5.2 触发面补四类 + G3 同档 baseline 重建〔E50〕；TECH `ai_route_change`〔T92〕；OPS §1.3〔O53〕；PRD 行为规范第 12 条〔R96〕 |
| N165 | P1 | 〔D22〕矩阵的输入缺"本次 prompt 的实际密级"，`data_class_max` 属性在 EVAL §6.2 被要求却无人产出 | 密级矩阵只能按 skill 静态声明执行；"高密级 run 被降级得更多"无法观测 | 定义 `call_data_class = max(分区项密级)`，装配器产出，落 manifest/span/`llm_calls`〔D43/AI82/S36/T93〕；EVAL 按 `call_data_class × endpoint_id` 切片〔E52〕 |
| N166 | **P0** | 只规定"什么时候降级"，没规定"往哪个方向降级"：仅本地租户在本地打满时能否临时上云、云全挂时能否整体落本地，都无条文 | 运维在故障压力下必然放宽密级换体验，`local_only` 从承诺退化为默认值 | AI_DESIGN §8.4.2 双向规则（云→本地：双人 + TTL + 审计 + 回切判据；本地打满：排队/拒任务，**绝不溢出**）〔AI83/D44〕；OPS〔O55〕手册；PRD 第 11 条〔R95〕 |
| N167 | P1 | 流式已经开始输出后失败/降级如何处理没有定义 | 两个模型的半截文本拼接是最容易被用户识别为"系统坏了"的形态，且污染归因 | 已开播禁同 turn 换端点；终止 + `partial` + `status=interrupted` + 新 run 重跑（`parent_run_id`）〔AI84/D42〕；TECH〔T93〕；EVAL〔E51〕；OPS `interrupted_rate ≤0.5%`〔O56〕 |
| N168 | P1 | BYOK 只有"租户 key 覆盖平台 key（P2）"一行，与密级矩阵、egress 白名单、披露清单、凭证治理、配额折算的关系未定；不登记即可路由 = 影子模型/影子密钥 | 出境路径与许可证失控，客户可绕过〔D22〕与 §6.1 白名单 | AI_DESIGN §8.4.4 四条规则（BYOK 必须登记端点、密级上界只降不升、仍计配额不计平台成本、私有化默认 BYOK-only）〔AI81〕；SECURITY〔SG18〕；PRD 开放问题 26〔R98〕 |
| N169 | P2 | 判定器载体单点：kev 只能走自带 `kev.serve`（vLLM 不能承载指针头架构，SGLang/Ollama 已移出选型）；退路用轻量 LLM 但**阈值可否沿用未规定** | 载体故障即判定能力消失；沿用同一阈值会把一次"换手段"读成"质量突变" | 明确退路链（轻量 LLM 带 `other/unclear` → 规则 + 建议卡，现行已生效）+ **阈值不可平移**：退路期间判定结果只作提示、不参与门控与自治放开（AI_DESIGN §8.4 约束 + EVAL §6.3.1〔E49〕补注） |
| N170 | P1 | 换 embedding 模型不是发布事件：`kb_chunk` 无 profile 标记、检索可跨新旧语义空间混排、重建无流程与回滚点 | 向量换代不可逆、代价以小时计，且退化最先出现在长查询边缘场景 | KB `embed_profile` + 同 profile 强制 + 影子双写重建 + 降级提示〔K33/T94/O57〕；EVAL〔E53〕召回回归 |
| N171 | P2 | `llm_calls.model` 是自由文本（同模型多量化/多端点混算），`kind` 缺 `decision` | 计费、评测、成本三处口径都会漂移，判定器算力被算进评测池 | `endpoint_id` 为口径、`model` 降为展示名，`kind` 增 `decision` + 系数表新增 decision/byok 变体〔T91/T93/O54/D45〕 |
| N172 | P2 | 档位命名三套并存（快档/长上下文/长文档档 ↔ 路由键 ↔ 折算系数档），注册表也无 lint 约束"引用必须存在且 active" | 用户可见措辞、计费口径与运行实现三者不一致；未登记端点可能被引用 | SKILLS §5.4 既有映射保留；新增 lint：未登记或 `status≠active` 或被引用但能力不满足 → 发布失败；PRD 5.7.4 新增可验收行〔R97〕 |
| N173 | P2 | `vllm` 生产单副本 + 容量口径未定（TECH 开放问题 17 未出数），"仅本地租户数上限"无法回答 | 无法向仅本地客户承诺并发与排队 SLA，也可能被默认为"可以溢出到云" | 生产 ≥2 副本 + 容量口径 = `max_concurrency × 副本数`，W1 基准出数前不承诺并发（OPS〔O55〕、TECH〔T95〕、PRD 开放问题 27〔R98〕） |
---

### 3.15 第十四轮（组件补齐、载体更正与架构形态决策）新增：N174–N188

> 触发点：用户三个问题——①所列技术是否都能在 CRM 业务里被引用且发挥作用；②是否应先建 AI 中台再做 CRM；③kev/GEV 选型是否有问题、是否有更好方案（并明确要求把 SGLang 补进生产载体）。核查方式：GitHub API（仓库元数据 + 源码路径 + commit）、Hugging Face API（license/base_model/language 标签）、vLLM 与 SGLang 官方文档、PyPI 元数据。**结论：前十三轮的主干成立，但选型清单存在"有条款无组件"的系统性缺项，且第十二轮的一个载体结论由查得不完造成，本轮更正。**

| 编号 | 级 | 问题 | 一手证据 | 修订与落点 |
|---|---|---|---|---|
| N174 | **P0** | **导出与标识链无组件承载**：C1/C2 要求导出物带显式标识与元数据三要素、5.13 要标书交付，但清单只有解析侧库（pypdfium2/python-docx/openpyxl 用于读），**没有 DOCX 生成、DOCX→PDF 版式保真、PDF/DOCX 元数据写入、EXIF 剥离、HTML 双闸门清洗** | 关键词全库零命中：`weasyprint`/`reportlab`/`LibreOffice`/`pandoc`/`pikepdf`/`PyMuPDF`/`DOMPurify`/`bleach`/`nh3` | TECH §1.2bis 新登记 + `render()` 与 `doc-convert` 契约〔T101/T102〕；PRD 新增 C15〔R99〕；OPS〔O62〕；SKILLS〔S38〕 |
| N175 | P1 | §1.2 存在 9 处"A 或 B / 备选 / 评估位 / 可选"**不是选型**：Gitea 或 Forgejo、Woodpecker 或 GitLab CE、pg_jieba/PGroonga、Docling/MinerU、faster-whisper、DeepAgents、Tempo、K8s、NInfer/Strata | 逐行核对 §1.2/§1.4 | TECH 新增 §1.5 装配清单（定案 + 触发判据 + 不装条件）〔T108–T110〕；PRD〔R104〕 |
| N176 | P1 | **安全基线工具链未登记**：认证强度（TOTP/passkey）、密码学基元（哈希链/锚点签名/恒定时间比较）、预签名 SDK、魔数、SCA/SBOM/镜像签名与验签/密钥扫描、架构依赖断言、平台限流实现载体——条款都写了，组件没有 | `pyotp`/`fido2`/`cryptography`/`boto3`/`python-magic`/`cosign`/`syft`/`gitleaks` 全库零命中 | TECH §1.2ter 登记 14 项〔T104–T107〕；PRD 新增 C16〔R100〕；OPS〔O61/O63〕；SECURITY〔SG20〕 |
| N177 | P2 | 许可证判定证据不足：GH SPDX 对 `pypdf`/`pyotp`/`python-magic` 返回 NOASSERTION，PyPI 分类器也不一致，**不能直接断言 MIT/BSD** | gh api + PyPI JSON 实测 | 新增 `license_evidence` 字段与"NOASSERTION 必须留证据才能进清单"规则〔T103〕；TECH 原则 12 |
| N178 | P1 | **载体定案错误**：第十二轮据"生产唯一推理面 = vLLM"推出"kev 只能用自带 kev.serve（单点）"；一手核查显示 **SGLang 上游已原生支持 kev 指针头**（`srt/entrypoints/systemone/{protocol,kev,joint_schema,serving}.py`，commit `ce66b3a`「[Feat] systemone: serve Kev pointer head decision models」2026-10-22，v0.5.21+；vLLM 支持表内**无** kev 架构） | gh api commits/contents + vLLM 官方支持表 | 更正为**载体池**（vLLM 默认 + SGLang 按需，由 `ai_model_endpoint.serving` 固定）：TECH〔T111/T112〕、AI_DESIGN〔AI87〕、EVAL〔E54〕、OPS〔O64〕、SECURITY〔SG22〕；**用户明确要求把 SGLang 补进生产载体，已落** |
| N179 | P2 | 判定器候选排序不完整：漏掉**许可与载体两侧都更优的 Clef**（`Cloudflare/clef-flash` 基座是 `Qwen/Qwen3.5-9B`，Apache-2.0；`clef` 基座 `Qwen3.8-27B`）与**零新权重档 AnyJev**；此前以"国外系"一刀切排除 Clef 属口径错误（基座就是国产） | HF API：base_model 与 license 标签；vLLM `ClefFlashForJointSchema`；SGLang `joint_schema.py` | 候选四档重排（P0 AnyJev / P1 clef-flash / P1' kev-4B / P2 Chinese Decision）：AI_DESIGN〔AI88〕、§11 11d/11d-2/11d-3、EVAL〔E55〕 |
| N180 | P1 | 权重可裸名引用，而生态中存在多个**同名无关仓库**（`SDCalvo/gev`、`rajna/Gev`、`onatm/gev`），且衍生模型许可被误按仓库标签判定（GEV 仓库标 apache-2.0，基座为 Gemma-4） | gh search repos + HF base_model 标签 | 原则 11/12 + 约束 6：`owner/repo@revision + sha256 + base_license + license_evidence`，CI lint 阻断〔T99/T100〕、AI_DESIGN〔AI89/AI92〕、SECURITY〔SG21〕 |
| N181 | P1 | 「是否先建 AI 中台再建 CRM」无定案记录，且内核边界靠文字约定，无 CI 断言 | TECH §1 单体结构 + AI_DESIGN §3.1 接缝现状 | TECH 新增 §1.6 架构形态决策：**不先建独立中台**，四条件反对 + 三步落地 + 5 条外抽触发（≥2 才拆）+ 自研 AST 架构断言〔T105/T113〕；PRD〔R105〕 |
| N182 | P1 | **判定器 `state` 窗口缺位**：kev 各档一手校验上下文仅 8,192（远小于生成档），文档未定义窗口、截断策略与可观测性，评测可能在"测一个系统、跑另一个系统" | kev README 权重表（validated context 8,192） | 新增 `max_state_tokens` + `state_policy` + `truncated_state_count`；截断只裁 Z4–Z8；AI_DESIGN〔AI91〕、TOOLS〔D47〕、SKILLS〔S37〕、EVAL〔E56〕、OPS〔O65〕、PRD〔R102〕 |
| N183 | P2 | 组件与条款之间没有对表机制：补登记后仍会在下一轮重新漂移 | 本轮 14 项缺项即上轮漂移证据 | 原则 10「未登记即不可引入」+ `scripts/check_manifest.py` 差集断言 + EVAL〔E57〕W1/W2 出口判据〔T98〕 |
| N184 | P2 | 载体池未同步到服务清单、告警与容量口径 | OPS §1.2/§4.2 现状 | OPS〔O61/O64/O65〕；GPU 配额与队列隔离、cosign 验签启动、判定器排队与截断告警 |
| N185 | P2 | 导出链失败语义未定（版式漂移、字体缺失、池饱和、降级提示） | PRD 5.13/8.1 C2 与 TECH 无转换契约 | `fonts_missing`/`timeout`/`pool_saturated` 三态与处置〔T101/T102〕、OPS〔O62〕、PRD 开放问题 29〔R103〕 |
| N186 | P2 | `docxtpl`（LGPL-2.1-only）取舍未记录，实现期极易自行引入 | PyPI 元数据 license=LGPL-2.1-only | 定"自研 python-docx + Jinja2 占位符，**不装 docxtpl**；如需保 Word 域再走例外登记"〔T101〕 |
| N187 | P2 | 判定器"是否值得引入"没有量化门槛，可能长期停在 spike | PRD/AI_DESIGN 原表述 | 判据：分流命中率提升 ≥15% 且判定成本 ≤ 业务日均 3%，否则 `decision.*` 冻结为规则 + 建议卡（PRD 开放问题 30〔R103〕） |
| N188 | P2 | 本轮更正的旧结论未留可追溯标记（第十轮"SGLang 全线移除"、第十二轮"kev 只能 kev.serve"） | — | 各文档更正处统一带〔AI87〕/〔E54〕/〔T111〕与"撤销/更正"字样，历史表述保留为历史（REVIEW §6.15） |---
### 3.16 第十五轮（开发档推理载体、单卡预算与评测证据边界）新增：N189–N192

> 触发点：用户说明真实开发环境——**RTX 5090 笔记本（24GB VRAM / 64GB RAM），同时运行多个 llama.cpp 实例做开发与评测**——要求把 llama.cpp 补进推理工具集，并把开发机模型选型写成可据以开发的指导。核验方式：llama.cpp 仓库与 PR #29818（2026-10-02 合并，`/v1/systemone` 支持 `laya`/`julia-1`/`lev`/`openjev`/`kev`）、README/启动参数逐项确认（`--models-dir`/`--models-max`/`--models-memory-margin`/`--models-preset`/`--models-autoload`/`--n-cpu-moe`/`--cache-type-k`/`--cache-type-v`/`--embedding`/`--rerank`/`--mmproj`/`--slots`/`--lora`/`--jinja`/`--keep`/`--api-key`/`--host`/`--parallel`）、vLLM 与 SGLang 官方文档的精度与 KV 缓存口径。

| 编号 | 级 | 问题 | 一手证据 | 修订与落点 |
|---|---|---|---|---|
| N189 | **P0** | **量化/KV 精度不在判定器结论口径内**：开发档只能跑 GGUF Q4/Q8 + KV `q8_0`，生产档是 BF16/FP8 + FP16 KV；同权重两条路径的 token 概率分布不同，但全文把载体当部署细节，"开发档跑出来的判定结果"没有证据等级约束，可被直接当作 G2/G3 放行依据——这是既有门禁唯一没闭合的漏水口 | llama.cpp `/v1/systemone` 与 vLLM structured 的同协议声明 + 两侧精度/KV 存储差异；既有约束 5"阈值不可平移"仅覆盖生产↔生产 | TECH 原则 5 增四元组推论〔T116〕；AI_DESIGN §8.4 新增约束 7〔AI95〕；EVAL §6.3.1 证据边界 + §13 W1 可机检断言〔E58〕；PRD 8.1 新增 C17〔R107〕 |
| N190 | **P1** | **开发档无可执行规格**：TECH §1.2 把开发档写成 NInfer/Strata（一手核验：无 `/v1/systemone`、无多模型常驻、个人项目无企业支持通道），而生产形态（vLLM 单模型独占整卡）在 24GB 单卡上物理不可行；全库没有任何显存/内存预算、preset 或参数基线，"开发能跑"无法被复现 | llama.cpp 参数与动态模型目录能力；NInfer/Strata 仓库元数据；用户实际硬件（24GB VRAM / 64GB RAM） | TECH 新增 §1.2quater 开发机推理档位（预算公式 + 七档权重表 + `nova-dev` preset + 参数基线逐项理由 + 开发/生产边界表）〔T114/T115〕；§1.5 装配清单开发档行改写；OPS 新增 §1.4 开发机运行形态〔O70〕；PRD 5.7.4 验收行〔R106〕 |
| N191 | **P1** | **开发机推理主机是新增攻击面且无基线**：llama.cpp 常见起法是 `0.0.0.0` 无鉴权监听，开发机因此成为局域网内可被冒用的模型端点与真实数据旁路出口；权重从 `--models-dir` 任意目录加载，个人下载权重可被误当作评测基线 | llama.cpp `--api-key`/`--host`/`--models-dir`/`--lora` 语义；项目既有"内网不等于信任"原则（第八轮 N132 同类） | SECURITY §7.4 新增两行（开发档推理主机 + GGUF 权重池与 preset）〔SG23〕+ §14 SEC17；OPS §1.4 监听与凭据行〔O71〕；PRD C17 ①②④〔R107〕 |
| N192 | **P2** | **端点注册口径与 llama.cpp 形态冲突**：llama.cpp 的现实用法是"一条 endpoint × 多行 model + LRU 卸载"，而 `ai_model_endpoint` 隐含"一模型一 endpoint"；若 `dev` 端点进路由与 fallback，会同时造成容量断言失真与生产请求打到个人机器；另显存数字若写成承诺值即把个人机器经验固化成契约 | llama.cpp 多模型/槽位/`--parallel` 语义；LiteLLM base_url × model 映射方式 | TECH 注册口径定案〔T117〕；AI_DESIGN §13-30 新增待决项〔AI96〕；OPS §1.4 超预算三步处置 + §6.3 发布前 dev 端点静态扫描〔O71/O72〕；PRD §9 W1 判据〔R108〕、§11 开放问题 31/32〔R109〕 |


## 4. 改动索引（问题 → 文档落点）

| 文档 | 轮次 / 版本 | 主要改动 |
|---|---|---|
| `AI_EVAL_DESIGN.md` | **新建 v0.1（第二轮）** | E1–E20；三层评测对象 outcome/trajectory/**effect**（N25）、风险等级决定判定手段（N26）、Langfuse v4 选型对比与替换触发条件（N27/N42）、Git↔平台单向镜像与一致性 lint（N28）、AI Gateway 与运行时加载不启用（N29）、四道门禁 G1–G4 与 `waiver_id` 豁免（N30）、可复现钉扎与结论落 PG（N31）、span 规范与 observation 级评测目标（N32）、评测成本独立池与预算护栏（N33）、影子租户 + mock 连接器（N34）、`ai-eval-sandbox` dispatcher（N35）、judge 校准与 `uncalibrated`（N36）、评测数据治理与**自托管 EE 缺口三项补偿**（N37）、告警双出口禁令（N38）、环境三 project + 租户 tag（N39）、Skill 镜像映射与平台限制当护栏（N40）、平台故障 fail-closed（N41）、对外披露与举证材料（N43） |
| `AI_SKILLS_DESIGN.md` | 第一轮 新建 v0.1 | S1–S13；**CAC 上下文装配契约（N2）**、分层 Overlay、技能级自治（N8）、版本与发布门禁（N22/N7）、越权/注入红线集（N17）、合规标识（N18）、W1 子集声明（N23） |
| `AI_SKILLS_DESIGN.md` | **第二轮 v0.1 → v0.2** | 〔S14〕§9 评估：门禁编号统一 G1–G4、判定手段与风险等级匹配表改指 EVAL §3.3、补「断言在哪一层」列与 judge 校准要求；§6 版本状态机与平台 `candidate`/`prod-mirror` label 的关系改指 EVAL §5.4/§6.6（平台 label 不驱动发布）；§11 波次补「G1 本地可跑」为 W1 前置 |
| `AI_TOOLS_MCP_DESIGN.md` | 第一轮 新建 v0.1 | D1–D14；授权判定链 D5（MEMORY 已引用）、**主体令牌 §4.4**（N14）、**污点模型 §6.3**（N5）、四层权限交集与字段级（N9）、Effect 不信自声明（N4）、Agent 身份与凭证（N6）、队列分级与流式（N10/N11）、出站管控（N3）、熔断与批量补救（N7）、外部 MCP 接入与对外 Server（P2） |
| `AI_TOOLS_MCP_DESIGN.md` | **第二轮 v0.1 → v0.2** | 〔D15〕§10 红线集补 outcome/trajectory/**effect** 分层，Effect 层按 EVAL §7.3 直连 `crm_audit`/`plan`/mock 连接器；出口类用例执行环境归口 EVAL §7.2 影子租户；§11 波次补 dispatcher 沙箱与 G1 不依赖平台；§9 kill switch 与 G4 灰度回滚联动 |
| `AI_KB_DESIGN.md` | 第一轮 新建 v0.1 | K1–K14；知识源分类与待审区（N15）、MM1 落地的 precedent 源、解析与结构感知切分（N16）、主体令牌预过滤（N14）、混合检索与引用溯源、时效与批量下线、删除权级联（N18）、标识服务、Eval 红线集（N17）、W1 子集声明（N23） |
| `AI_KB_DESIGN.md` | **第二轮 v0.1 → v0.2** | 〔K15〕§8 检索/引用断言接入 G1–G3 编号；RAG 指标定义引社区（Ragas）、验收语料自建（EVAL §7.4）；检索越权用例执行环境改指 EVAL §7.2；`kb.search` 的 observation 级评测属性规范引 EVAL §6.2；§6 出处跳转与 `kb_search_log` 与 trace 关联 |
| `AI_MEMORY_DESIGN.md` | 第一轮 v0.1 → v0.2 | 悬空引用改为有效指针；`sensitivity` 与 `data_class` 对齐（N13）；污点等级引用 TOOLS §6.3；抽取 worker 队列归属（N10）；波次对齐（N23） |
| `AI_MEMORY_DESIGN.md` | **第二轮 v0.2 → v0.3** | 〔MM15〕§9/§10 投毒与越权断言按 EVAL §3.3 改为确定性判定（不再依赖 judge）；删除权级联清单补 Langfuse trace/score/dataset item 的分层保留与删除（EVAL §8/§9）；开放问题 3 以「DELETE API + ClickHouse TTL + 备份披露」组合关闭 |
| `AI_DESIGN.md` | 第一轮 v0.5 → v0.6 | §5.1/§6.2/§6.3/§12 记忆部分改为指向 MEMORY 并标注废止（N1）；§5 通用约定 Skill 治理改指 SKILLS（S2）；新增 §3.6 CAC 摘要（N2）；§3.3/§3.4 降为摘要并补 Effect 归属、四层交集、参数级规则、污点压缩、Plan 执行前重判、Gateway 侧幂等、fail-closed（N4/N9）；§3.5 补批量补救键（N7）；§4.2 补 kill switch 双判点与队列分档（N6/N7/N11）；新增 §8.3 降级质量归因（N21）、§9.5 红线评估集（N17）；§7.1–§7.3 改指 KB 并给废止→取代映射（N14/N15/N16）；§10.2 补安全与体验指标（N20）；§10.3 补 Prompt 运行时管理前置条件（N1）；§11 补 MCP 协议基线 2026-07-28 与服务端侧 stdio 禁用；§12 波次按机制依赖重排；§13 汇总专项开放问题 11–16；§15 按版本分列。**修订表 AI13–AI36** |
| `AI_DESIGN.md` | **第二轮 v0.6 → v0.7** | §9 全章降为摘要（资产目录与红线集目录保留，判定/门禁/校准/成本/容量细则改指 EVAL §3–§9）〔AI37〕；§9.4 线上闭环的 judge 校准与 annotation 边界改指 EVAL §7.5/§8〔AI38〕；§10.1 观测第二层职责扩为「LLM 工程观测 + 评测执行与留痕」，并明确平台侧数据不作事实源〔AI39〕；§10.3 拓扑由「单 Project + tag」改为「三 project + 租户 tag + `environment=eval`」、同步契约与镜像映射改指 EVAL §5.4/§6.6、AI Gateway 与 Halo 不启用写进红线〔AI40〕；§11 选型表新增「评测平台」行并重写「LLM 工程观测」行〔AI41〕；§12 波次补 G1 本地 runner / 影子租户 / dispatcher / 同步 lint / spike 结论为 W1 出口判据〔AI42〕；§13 开放问题 6/7 定案并汇总专项开放问题 17–23 |
| `TECH_DESIGN.md` | 第一轮 v0.3 → v0.4 | （内容同前，未变）§6 声明为 **AI 域表结构唯一事实源**；新增 `ai_skill`/`ai_skill_overlay`/`ai_run_context`/`ai_principal`/`ai_field_policy`/`connector_credential`/`ai_mcp_server`/`ai_mcp_tenant_grant`/`ai_tool_spec`/`ai_kill_switch_state`/`ai_remediation_batch`，`agent_memory_history` 废止改视图，`kb_document`/`kb_chunk` 重写；§2 补 AI 治理四列与迁移顺序；§7 补 WS 流式、fail-closed 错误码命名空间、对外 MCP 指针；§11 开放问题 9–14；**T29–T40** |
| `TECH_DESIGN.md` | **第二轮 v0.4 → v0.5** | §6 新增 `ai_eval_gate`（门禁结论 + 钉扎字段 + `waiver_id`）、`ai_eval_baseline`（基线工件指针与批准人）、`ai_eval_metric_daily`（score 聚合副本，永久保留）、`ai_eval_case_ref`（case_id↔git blob sha↔平台 dataset item）〔T41–T44〕；§1 技术栈补 `ai-eval-sandbox`；§6 明确「trace 明细在 ClickHouse、结论与基线在 PG」的分层；§11 开放问题 6 关闭；**T41–T44** |
| `PRD.md` | 第一轮 v0.20 → v0.21 | §3.4 改可判定条款：四层交集、Effect 不信自声明、治理配置双人确认、`p:g` 与 `system_proxy` 边界、批量归因、成员输入按数据处理、标识义务；§5.7.4 矩阵补 overlay/污点/记忆/MCP/CAC/治理/合规七类验收项并把自治等级下钻到 Skill；§5.12 补出处与责任人、待审区、过期即不可引用与检索权限口径；§7 补三档响应形态、降级可归因、红线集=0 阻断发布、四档紧急止血、外部内容与数据边界；新增 §8.1 合规功能条款 C1–C10；§9 波次按机制依赖重排 + W1 出口判据；§10 补两项出向能力排除；§6 补三档治理页面（页面数 52→61）；§11 开放问题 12–19 更新；附录 B-2 **R44–R63** |
| `PRD.md` | **第二轮 v0.21 → v0.22** | §5.7.4 验收矩阵补「评测门禁 G1–G4 通过 + 红线集 = 0 + 豁免记录」为可验收项〔R64〕；§3.4 补「评测不得成为越权通道」（影子租户与授权数据边界）〔R65〕；新增 §8.1 C11（评测数据使用授权与披露）/C12（质量指标口径唯一与可举证）〔R66〕；§9 波次把评测地基列入 W1 出口判据〔R67〕；§6 补「AI 质量承诺看板（只读聚合）」入口〔R68〕；§11 开放问题 20–22 新增（评测成本分摊 / EE 采购门槛 / 本地 judge 下限）；附录 B-3 **R64–R68** |
| `OPS_DESIGN.md` | 第一轮 v0.3 → v0.4 | 新增 §6.1 AI 出站管控（N3）、§6.2 合规备案与披露运营清单（N18）、§7.1 AI 事件响应与批量补救（N7）、§3.3 成本与装配归因四刀（N20/N21/N1）；§1.2 补 egress-proxy 与 worker 三档分组、§1.3 补 AI 发布门禁与治理列迁移顺序；§4.1/§4.2 补队列、首字延迟、污点降级率、MCP 指纹漂移等指标与 12 条告警；§7 SLO 补 AI 分级与队列手册；§9 开放问题 9–13；**O10–O16** |
| `OPS_DESIGN.md` | **第二轮 v0.4 → v0.5** | §1.2 服务清单补 `ai-eval-sandbox`（无出网、只读快照）与 Langfuse v4.75+/v4 数据模型要求〔O17〕；§1.3 发布门禁改为 G1–G4 判据并可审计〔O18〕；§4.2 补 judge 漂移、dispatcher 不可用、评测预算超限、ClickHouse 水位四类告警与「告警双出口禁令」〔O19〕；§5 备份补「评测结论在 PG、trace 明细不承诺 PITR」的举证边界〔O20〕；§6.1 出站管控补 sandbox 与 gateway 不启用；§9 开放问题 5 用 EVAL §9.1 水位式关闭，新增 14–16 |

### 4.1 第三轮改动索引（五专项全局交叉，N44–N63）

| 文档 | 版本 | 主要改动 | 对应问题 |
|---|---|---|---|
| `AI_TOOLS_MCP_DESIGN.md` | v0.2 → **v0.3** | 〔D16〕主体令牌闭包补全九类（`p:t/p:m/p:r/p:d/p:g/p:o/p:c/p:s/p:x`）并写死 `p:x` 唯一语义；〔D17〕“授权来源四元组 / 判定维度四层 / 风险闸门两道”三分；〔D18〕`skill_constraints` 载体与工具版本 pin；〔D19〕`source_trust` 唯一词表 + 污点按内容来源取最大；〔D20〕污点字段级与有界衰减；〔D21〕L4 在 Z7/Z8 无条件脱敏；〔D22〕模型档 × `data_class` 矩阵与 `allowed_max` 公式；〔D23〕`connector_credential` 增加 `subject_type/subject_id`；〔D24〕外部 MCP 硬上限 CONFIRM_WRITE + 行为漂移残余风险 | N44/N45/N47/N48/N49/N50/N51/N52/N53 |
| `AI_SKILLS_DESIGN.md` | v0.2 → **v0.3** | 〔S15〕active/gray 唯一性 + candidate/gray 语义分离；〔S16〕overlay 按 `overlay_schema_version` 绑定、不兼容时 fail-closed（不回落默认）；〔S17〕L4 在 Z7/Z8 无条件脱敏；〔S18〕`references` 改 Z2R 可信附件区；〔S19〕`constraints` 与 `tools.pins`；〔S20〕`context_vars` 改 Z2D 数据区 + 平台审核；删除可执行 DDL，指向 TECH | N46/N47/N50/N58/N59/N63 |
| `AI_KB_DESIGN.md` | v0.2 → **v0.3** | 〔K16〕`trust` 改用 `source_trust` 并逐 chunk 携带；〔K17〕重排预算（top 200）与 `3k` 删除；〔K18〕七态/`kb_search_log`/`source_kind`/`kb_space` 与 TECH 对齐，`formula_sql` 指针改指 AI_DESIGN §7.4；L4 命中即 chunk 隔离 | N48/N60/N53 |
| `AI_MEMORY_DESIGN.md` | v0.3 → **v0.4** | 〔MM16〕“四层交集”改“四源 + 两闸”；〔MM17〕`source_trust` 映射；〔MM18〕`expired` 状态、`source_taint` 默认 0、`contact` 最小信任、kill switch 语法统一 | N45/N48/N61 |
| `AI_EVAL_DESIGN.md` | v0.1 → **v0.2** | 〔E21〕G1 注入用对抗模型桩；〔E22〕`ai_eval_annotation`/`llm_calls.kind`/`ai_skill`/`sys_feature_flag`/`ai_eval_gate.envelope` 落库；〔E23〕红线集规模口径统一；〔E24〕容量估算重算；〔E25〕Langfuse MCP/CLI 不启用与受控启用条件；〔E26〕L4 断言落点 | N50/N54/N55/N56/N57/N62 |
| `TECH_DESIGN.md` | v0.5 → **v0.6** | 〔T45〕`caller_tokens` 闭包与 `p:x` 语义；〔T46〕`ai_skill` 唯一性/overlay 状态；〔T47〕凭证 subject；〔T48〕`llm_calls.kind/cost_pool` 与 `ai_eval_annotation`；〔T49〕`ai_run_context` 拆 header/item + `field_taint`；`kb_search_log`/七态对齐 | N44/N46/N52/N55/N61/N63 |
| `OPS_DESIGN.md` | v0.5（指针同步） | §3.3 成本归因第③刀改 `ai_run_context_item.tokens` 按 zone 聚合；上游版本号同步 | N63 |
| `AI_DESIGN.md` | v0.7 → **v0.8** | §3.4 改“四源 + 两闸”表述；§3.6 增 Z2R/Z2D 与 L4 脱敏；§5 `ai_skill(skill_id, version)`；§7.3 `kb_search_log`；§10.3 补 Langfuse MCP/CLI 不启用 | N45/N50/N58/N59/N62/N63 |
| `PRD.md` | v0.22 → **v0.23** | §3.4 第 1 条改“四源交集 + 两闸”，修复 9/10 条顺序；§5.7.4 的 L4 口径改为“装配前确定性脱敏或拒绝入区” | N45/N50 |
| `REVIEW_FINDINGS.md` | v1.2 → **v1.3** | 新增 §3.5（N44–N63）与本索引；补第三轮自检记录 | — |

### 4.2 第四轮改动索引（全量十文档，N64–N95）

| 文档 | 版本 | 主要改动 | 对应问题 |
|---|---|---|---|
| `PRD.md` | v0.23 → **v0.24** | 〔R71〕§3.4 治理等级两档拆分（FORBIDDEN vs CONFIRM_WRITE=配置面）+ 5.7.4 矩阵补行；〔R72〕C5 删除权改「匿名化保留 + 派生数据级联清除」；〔R73〕5.12 三项 P2→P1；〔R74〕W2 行业包出口判据如实化；〔R75〕开放问题 5/9/10/11/15/20/21/22 定案关闭、16 部分定案（隐私与同意页定 W2）；〔R76〕一致性批次 14 项（C6 场景、卡片 10 态、强值保护可判定化、跳阶段豁免、必填拆分、目标登记、触发器 #8 编制、R1/R2 代号改名、§6 指向与页面计数口径、5.11 补三行、W1 LLM 措辞、竞对可见范围角色化、W3 P0 定义、合同执行中触发）＋§11 行序归位＋附录 B 标题与 B-5 | N64–N68 |
| `TECH_DESIGN.md` | v0.6 → **v0.7** | 〔T50〕§8.1 集团视图定稿（owner-definer 安全视图）；〔T51〕新增通道 0（跨租户 SECURITY DEFINER + 双侧审计 + search_path 固定）；〔T52〕凭证 NULLS NOT DISTINCT、kb 八态、OPS 五表+sys_file 收编、tenant_id=0 seed；〔T53/T54〕状态机迁移与六处唯一约束；〔T55〕不迁移清单；〔T56〕开放问题 3/7/12/13/14 定案；〔T57〕acl_epoch 同步/异步澄清；〔T58〕服务清单以 OPS 为准；〔T59〕plan.op 16 项 + plan 状态枚举同步 | N69–N73、N71/N74 |
| `OPS_DESIGN.md` | v0.5 → **v0.6** | 〔O21〕配额次数列按 6k 口径重算（用户拍板）；〔O22〕轨迹按日分区；〔O23〕CH 告警合并；〔O24〕litellm 服务 + Compose egress-deny 实现细则与验收用例；〔O25〕W1 AI 池记账不放行；〔O26〕三条 SLO 告警 + SLI 口径 + P0 通知依赖升级；〔O27〕开放问题 9/14/16 关闭、3 升级；〔O28〕头部修订标注补全；〔O29/O30〕折算版本化 + 采集阈值改 token 口径 | N75–N81 |
| `AI_DESIGN.md` | v0.8 → **v0.9** | 〔AI45〕§10.1 三 Project；〔AI46〕§9.2 清旧数字；〔AI47〕op 16 项；〔AI48〕判定链步骤 0；〔AI49〕TaskCard 增 queue_class/priority；〔AI50〕路由表补全 + 档位映射与缺省规则；〔AI51〕Plan 状态补全；〔AI52〕user=p:m 令牌；〔AI53〕开放问题九条定案；〔AI54〕断点批八项补齐；〔AI55〕crm_audit→sys_audit_log/tool_call_log | N82–N84、N73/N83/N85 |
| `AI_EVAL_DESIGN.md` | v0.2 → **v0.3** | 〔E27〕G4 判据可计算化（基线偏离阈值入 baselines/*.json）；〔E28〕§7.3 影子表前缀 + 表名对齐 + ⑦ 生产零写入断言；〔E29〕磁盘处置方向修正；〔E30〕N=10 引用清除；〔E31〕star 快照注明；〔E32〕κ 区间与漂移阈值；〔E33〕score 因子注；〔E34〕tenant_id=0 声明；〔E35〕W2 出口补红线集判据 + 开放问题 1/2/5/6 关闭；〔E36〕指标口径补全 | N85–N87、N71/N82 |
| `AI_SKILLS_DESIGN.md` | v0.3 → **v0.4** | 〔S21〕lint 白名单六键；〔S22〕W2 行修正（context_vars 随 W3、上线清单对齐）+ W3 行补 context_vars；〔S23〕deprecated 例外 + 第 4 档命名；〔S24〕§0 canonical；〔S25〕标识分层；〔S26〕开放问题 2/3/4 定案 | N88–N90 |
| `AI_TOOLS_MCP_DESIGN.md` | v0.3 → **v0.4** | 〔D25〕判定链并入 overlay deny/max_effect；〔D26〕凭证 NULLS NOT DISTINCT；〔D27〕source_trust 已审档条件映射 + trust_level 0 注放宽；〔D28〕衰减最简作业提前 W2；〔D29〕effect_policy 声明式子集定案；〔D30〕§0 canonical | N91–N93、N71/N90 |
| `AI_KB_DESIGN.md` | v0.3 → **v0.4** | 〔K19〕八态；〔K20〕W1 步骤 1–3、5、7 + competitor 绑 A4；〔K21〕批量下线在途 run 处置；〔K22〕obj_principals 排除 p:g；〔K23〕开放问题 3/6 定案；〔K24〕§0 canonical | N74、N89、N94、N90 |
| `AI_MEMORY_DESIGN.md` | v0.4 → **v0.5** | 〔MM19〕抽取输入三路定案 + 已审知识片段档位（联动 D27）；〔MM20〕更新建议卡片提前 W2；〔MM21〕近重复 pinned 例外；〔MM22〕min_trust 省缺默认；〔MM23〕W1 属性测试；〔MM24〕§0 canonical；〔MM25〕抽取范围定案 + 参数名统一 | N95、N92、N90 |
| `REVIEW_FINDINGS.md` | v1.3 → **v1.4** | 新增 §3.6（N64–N95）、§4.2 索引、§6.6 校验记录；§5 已定案项标注 | — |

### 4.3 第五轮改动索引（技术选型与开源合规，N96–N115）

| 文档 | 版本 | 主要改动 | 对应问题 |
|---|---|---|---|
| `TECH_DESIGN.md` | v0.7 → **v0.8** | **§1 重写并新增 §1.1–§1.4**：选型原则、开源技术选型总表（客户端/服务端/数据/模型/观测 + 商业例外）、模块→框架映射、许可证与替换触发条件；Valkey/SeaweedFS/Taskiq 替代 Redis 7.4/MinIO/ARQ；pgvector iterative scan、pg_jieba/PGroonga、TEI/vLLM/PaddleOCR/FunASR/OpenBao；§11 关闭 Elasticsearch 并新增 4 条开放问题；§9 移动端库级选型 | N96–N108 |
| `OPS_DESIGN.md` | v0.6 → **v0.7** | 〔O31〕Taskiq；〔O32〕Valkey/SeaweedFS；〔O33〕新增 vllm/tei/doc-parse/asr；〔O34〕OpenBao；〔O35〕修正 ClickHouse 版本事实错误；〔O36〕Alertmanager；〔O37〕版本+digest+许可证发布口径；〔O38〕三 Project；〔O39〕运行手册；〔O40〕供应链披露 | N97、N100–N101、N107–N113 |
| `AI_DESIGN.md` | v0.9 → **v0.10** | 〔AI56〕Taskiq；〔AI57〕pgvector iterative scan/pg_jieba/TEI rerank；〔AI58〕FunASR/Qwen2.5-VL；〔AI59〕新增 §11.1 五专项实现栈；〔AI60〕解析栈；〔AI61〕TEI embedding；〔AI62〕Langfuse 许可边界；〔AI63〕三 Project；〔AI64〕关闭 ASR/多模态开放问题；〔AI65〕不选更热方案理由 | N96–N108、N114 |
| `AI_KB_DESIGN.md` | v0.4 → **v0.5** | 〔K25〕新增 §4.5 技术实现栈；〔K26〕doc-parse 拆服务；〔K27〕不引入 Milvus/Qdrant；〔K28〕BM25 口径更正；〔K29〕rerank 预算；〔K30〕HNSW 参数与分区 | N98–N100、N104 |
| `AI_MEMORY_DESIGN.md` | v0.5 → **v0.6** | 〔MM26〕新增 §4.9 技术实现栈；〔MM27〕主链不用 mem0/Letta；〔MM28〕iterative scan/分区；〔MM29〕嵌入失败补偿；〔MM30〕抽取/合并成本；〔MM31〕评估门禁 | N96、N98 |
| `AI_SKILLS_DESIGN.md` | v0.4 → **v0.5** | 〔S27〕新增 §4.1 技术实现栈；〔S28〕不把第三方 Prompt 平台当运行通道；〔S29〕Jinja2 沙箱；〔S30〕三层校验；〔S31〕dev/生产隔离 | N96、N106 |
| `AI_TOOLS_MCP_DESIGN.md` | v0.4 → **v0.5** | 〔D31〕新增 §8.5 技术实现栈；〔D32〕不用第三方 MCP 网关；〔D33〕stdio 禁用理由；〔D34〕OpenBao 凭证最小化；〔D35〕幂等；〔D36〕超时隔离 | N96、N100、N107 |
| `AI_EVAL_DESIGN.md` | v0.3 → **v0.4** | 〔E37〕新增 §4.4 评测技术栈；〔E38〕EE 边界；〔E39〕替换目标改 Opik；〔E40〕指标库不作平台；〔E41〕版本锁定；〔E42〕judge 成本边界 | N96、N106、N109 |
| `PRD.md` | v0.24 → **v0.25** | 〔R77〕§5.7.6 开源红线 + 实现级选型；〔R78〕APP 技术栈定案；〔R79〕地图/推送例外；〔R80〕版本互引对齐；附录 B-6 | N102–N105、N115 |
| `REVIEW_FINDINGS.md` | v1.4 → **v1.5** | 新增 §3.7（N96–N115）、§4.3 索引、§6.7 校验记录；§1 增第五轮摘要 | — |

### 4.4 第六轮改动索引（多用户记忆框架选型，无新增 N）

> 本轮由用户提出的「调研当前最好的多用户记忆框架并落地」驱动，不是缺陷评审，因此不新增 N 编号；问题式表述已并入 MEMORY §4.10.1 的 H1–H4 硬约束与 §4.10.3 评分矩阵。

| 文档 | 版本 | 主要改动 | 对应决策 |
|---|---|---|---|
| `AI_MEMORY_DESIGN.md` | v0.6 → **v0.7** | 新增 §4.10 选型与 Mem0 OSS 写侧集成；§4.9 抽取行改写；§14 接入策略与 §15 波次同步；§16 开放问题 6 | MM32–MM40 |
| `TECH_DESIGN.md` | v0.8 → **v0.9** | §1.1 增「按职责分层判定开源」；§1.2 新增 Mem0 OSS 行、记忆行改写；§1.4 增替换触发；§12.1 增 T73–T75 | T73–T75 |
| `AI_DESIGN.md` | v0.10 → **v0.11** | §11 第 6 行与 §11.1 记忆行改写；§12 W3 波次同步；§15.0b 增 AI66–AI68 | AI66–AI68 |
| `PRD.md` | v0.25 → **v0.26** | §5.7.6 第 6 行改写；§11 开放问题 23；附录 B-7 增 R81 | R81 |
| `OPS_DESIGN.md` | v0.7 → **v0.8** | worker 行注明内含 `mem0ai`；§5 增 `ai_mem0` 备份行；§4.1 增记忆抽取与漂移监控；§10.0 增 O41–O42 | O41–O42 |
| 五份同级专项 | 版本指针 | KB/EVAL/SKILLS/TOOLS 的上游版本引用同步至 PRD v0.26 / AI v0.11 / TECH v0.9 / OPS v0.8 | — |

### 4.5 第七轮改动索引（跨轮残留一致性收尾，N116–N125）

| 文档 | 版本 | 主要改动 | 对应问题 |
|---|---|---|---|
| `PRD.md` | v0.26 → **v0.27** | 头部配套版本与 N 区间更新；补 v0.26/v0.27 变更记录；无功能/权限/波次变更 | N116 |
| `TECH_DESIGN.md` | v0.9 → **v0.10** | `body_ref(seaweedfs object)`/`object_ref`；`ai_mem0` 非迁移 schema 说明；Langfuse `v4.x`；T76 | N121/N124/N125 |
| `AI_DESIGN.md` | v0.11 → **v0.12** | `Budget.timeout_s=None` 按队列推导；W2 Redis→Valkey；§11.1 别名统一；AI69 | N119/N121/N123 |
| `AI_EVAL_DESIGN.md` | v0.4 → **v0.5** | `ai_eval_audit` → `sys_audit_log`（AI_EVAL_CONFIG）；W1 基础设施名；E43 | N117/N121 |
| `AI_MEMORY_DESIGN.md` | v0.7 → **v0.8** | trust_level 校正（已审 KB=3、0=external/未审）；`agent_memory_event` → `sys_audit_log`+历史视图；`memory.search` 统一；W3 kill switch 语法；Mem0 配置骨架；MM41 | N117/N118/N119/N120 |
| `AI_KB_DESIGN.md` | v0.5 → **v0.6** | K18 状态数注改为以 K19 八态为准；上游版本指针 | N123 |
| `AI_TOOLS_MCP_DESIGN.md` | v0.5 → **v0.6** | §8.5 判定链指针改 §4；trust_level 注同步 MM41 | N118/N123 |
| `OPS_DESIGN.md` | v0.8 → **v0.9** | Pro 配额行算术措辞修正；O43 | N122 |
| `REVIEW_FINDINGS.md` | v1.6 → **v1.7** | 新增 §3.8/§4.5/§6.8；N 区间扩至 N125 | — |



---

> 本索引行内的 `§x` 若不带文档别名，指**该行首列文档自身**的章节；跨文档指针一律写成 `TOOLS §6.1`、`KB §9.3`、`EVAL §5.2` 这类带别名的形式。别名对照：**EVAL=`AI_EVAL_DESIGN.md`**、SKILLS=`AI_SKILLS_DESIGN.md`、TOOLS=`AI_TOOLS_MCP_DESIGN.md`、KB=`AI_KB_DESIGN.md`、MEMORY=`AI_MEMORY_DESIGN.md`、TECH=`TECH_DESIGN.md`、OPS=`OPS_DESIGN.md`、AI_DESIGN/PRD 同名。
>
> 编号约定（N1 的收尾规则，防止再漂移）：**评测指标口径唯一定义在 EVAL §3.2**；门禁编号与豁免通道 **EVAL §5.2**（G1–G4、`waiver_id`）；评测数据的密级 / 授权 / 保留 / 审计与自托管 EE 缺口补偿 **EVAL §8**；平台落地拓扑 **EVAL §6.1**；span 与属性规范 **EVAL §6.2**；评测成本归属与预算 **EVAL §9.2**；Git↔平台同步契约 **EVAL §5.4**；平台不启用能力清单（AI Gateway / 运行时加载 / Halo）**EVAL §4.2**。
>
> 其余原语口径不变：`data_class` 唯一定义在 **TOOLS §6.1**（TECH §2 只定列规范）；主体令牌 **TOOLS §4.4**；污点模型 **TOOLS §6.3**；三档队列 **TOOLS §8.2**、响应形态分层 **TOOLS §8.1**、出站七步 **TOOLS §7.5**、止血与批量补救 **TOOLS §9**、对外 Server 规格 **TOOLS §12**；CAC 规范全文 **SKILLS §5**（AI_DESIGN §3.6 为摘要）；overlay 白名单 **SKILLS §8.1**、maker-checker **SKILLS §8.2**；检索权限八步 **KB §5.1**、待审区 **KB §3.3**、标识义务 **KB §9.3**；记忆 DDL **MEMORY §4**（TECH §6 为表结构事实源，语义以 MEMORY 为准）。任一处编号调整须同步修订引用方，并在本文 §4 记一笔。
>
> 〔第九轮补记，N151〕**安全族与指针优先**：平台安全基线与判定器/沙箱边界的权威规格在 **`AI_SECURITY_DESIGN.md`**，决策编号 **〔SGn〕**（SG1–SG17，汇总见其 §12，修订表 SECn）；触发强度 `strength` 与 admission 表语义 **TOOLS §4.2.1**（载体 TECH §6 `ai_source_admission`）；自治第四态 `observe` **SKILLS §7.4**（载体 TOOLS〔D39〕/TECH `ai_observed_action`）；判定器（决策模型）规格 **EVAL §6.3.1** + 选型 **AI_DESIGN §11 11d** + 注册表 TECH §6 `decision_model_registry`；标识豁免登记唯一出口 **SECURITY §5.4 / TECH `labeling_waiver`**；MFA/会话/限流/上传闸门/内部服务认证/审计防篡改/泄露通知的平台侧验收判据 **SECURITY §3–§8**（运营动作 OPS §6.3）。**指针优先于复述**：安全专项只写平台侧承载条件，任何文档需要引用上述控制点时写指针，不复制定义——这是 N141 的正式落款（第八轮声称已加、实际遗漏，本轮补齐）。

---

### 4.6 第八轮改动索引（平台安全基线 + Agent 集成，N126–N141）

| 文档 | 版本 | 本轮改动要点 | 覆盖问题 |
|---|---|---|---|
| `AI_SECURITY_DESIGN.md` | **新建 v0.2** | SG1–SG17：分界表、认证与会话、Web/API 基线（含限流与防枚举）、文件与预签名与 DLP、标识豁免裁决、移动端加固、密钥分层与备份可恢复、内部服务认证、判定器与沙箱边界、审计防篡改、安全事件与泄露通知、漏洞与渗透、波次与举证；§10 去重指针表；§11 待办登记 | N126–N136、N138、N141 |
| `PRD.md` | v0.27 → **v0.28** | 5.0.2 补 MFA/会话/设备/限流/防枚举〔R82〕；8.1 C1 口径统一 + 新增 C13 平台安全基线与举证、C14 泄露通知〔R83〕；5.7.4 加触发强度与判定器验收行〔R84〕；7 章第 10 条"不得为少问而绕限"〔R86〕；6 章新增账号安全与平台安全台账（62→65 页）〔R88〕；11 章新增 23–25；附录 B-8 | N126–N136、N139/N140 |
| `AI_DESIGN.md` | v0.12 → **v0.13** | §4.4 复核段与七行吸收表、spike ① 关闭〔AI70〕；`decision.*` 路由档与四条网关约束〔AI71〕〔AI72〕；§11 新增 11d/11e；§13 新增开放问题 24/25〔AI73〕；§15 补 AI70–AI73 | N139/N140 |
| `AI_TOOLS_MCP_DESIGN.md` | v0.6 → **v0.7** | 新增 §4.2.1 判定第五元 `strength` + 三条硬规则〔D37〕；`decision.*` 只分流不作红线判据〔D38〕；`execution_mode=observe`〔D39〕；D37–D39 入决策汇总；W1 最小可上线子集加入 admission 判定 | N139/N140 |
| `AI_SKILLS_DESIGN.md` | v0.5 → **v0.6** | 新增 §7.4 自治第四态 `observe`（G4 前置、与 `strength` 正交）〔S32〕；标识豁免收归平台侧双人登记〔S33〕；§9 分层表越权行补 effect 断言 | N126/N130/N140 |
| `AI_KB_DESIGN.md` | v0.6 → **v0.7** | §9.3 标识口径统一 + `labeling_waiver` 单一出口读表〔K31〕；§4.2 上传统一闸门指针化（避免双写）；§9 恶意文件处置改为"quarantine + 通知不含内容" | N129/N130 |
| `AI_MEMORY_DESIGN.md` | v0.8 → **v0.9** | §13 威胁表新增"触发强度"行：`inferred` 产生的候选记忆只能进 `proposed`〔MM42〕；与 TOOLS〔D37〕同一张表判定 | N140 |
| `AI_EVAL_DESIGN.md` | v0.5 → **v0.6** | §6.3.1 判定器作为第四形态评分器（契约/服务化/平台接法/能进哪道门/强制 other-unclear/顺序稳定性与 null 判别/不进 interactive/数据边界/成本入账）〔E44〕；§3.2 加打扰预算指标〔E45〕；G4 前置加 observe 窗口；§13 W1/W2 判据补基线单测与判定器实测 | N126/N128/N132/N139/N140 |
| `TECH_DESIGN.md` | v0.10 → **v0.11** | §6 新增 11 项基线表（`auth_factor`/`auth_session`/`auth_device`/`ai_source_admission`/`ai_observed_action`/`labeling_waiver`/`key_registry`/`sys_audit_anchor`/`data_egress_event`/`security_event`/`decision_model_registry`）+ `sys_file` 扫描列 + `crm_audit` 哈希链列〔T77〕–〔T85〕；§1.1 新增"判定器默认本地、外部决策 API 需授权"原则；T77–T85 入修订表 | N127–N134 |
| `OPS_DESIGN.md` | v0.9 → **v0.10** | 新增 §6.3 平台安全基线运营（十动作 × 时点 × 负责 × 判据）〔O44〕；§1.2 服务清单补 `file-worker`/`clamav`/`vllm` 决策档〔O48，第九轮注：服务名为「vllm（决策档）」非 `vllm-decision`，索引措辞对齐 N151〕；§5 备份加密与每日恢复校验〔O45〕；§6.1 判定器白名单与"gateway 不部署"理由归档〔O46〕；§8 移动端加固〔O47〕；§9 新增 17–19；O44–O48 入修订表 | N126–N136 |
| `REVIEW_FINDINGS.md` | v1.7 → **v1.8** | §3.9（N126–N141 + §3.9.1 两个集成定案）；§4.6 改动索引；§5 追加 13–16 外部结论；§6.9 校验记录；§2 判据加第二条轴 | — |

### 4.7 第九轮改动索引（第八轮落稿核验与收尾，N142–N152）

| 文档 | 版本 | 本轮改动 | 对应问题 |
|---|---|---|---|
| `AI_SECURITY_DESIGN.md` | v0.2 → **v0.3** | 〔SEC10〕§8.1 表名 `crm_audit`→`sys_audit_log`/`tool_call_log`（注废止别名）；§12 SG16/SG17 列数修复；§14 并表（SEC8/SEC9 归并 + SEC10 入表）；§13 W1 MFA 判据并入宽限期口径 | N146/N147/N150 |
| `TECH_DESIGN.md` | v0.11 → **v0.12** | 〔T86〕哈希链列归属改回 `sys_audit_log`（+`tool_call_log` 同套列）；§1.1 原则 5 的「Gemini decision」改待核实表述；T86 入修订表 | N142/N146 |
| `AI_DESIGN.md` | v0.13 → **v0.14** | 〔AI74〕§4.4 observe 吸收表加原语义（准入档）vs 推广设计（写侧影子档）注；§8.1 删 `gemini-decision-1`、GEV 补 HF 仓库 id 与 Gemma 基座许可提示、SGLang/Clef/GLiNER-1B 标注待核实；§13-24「72%→21%」标注社区转述；AI74 入 §15 | N142/N143/N144/N152 |
| `AI_EVAL_DESIGN.md` | v0.6 → **v0.7** | 〔E46〕§6.3.1：Strands 许可 MIT→Apache-2.0；`gemini-decision-1` 删除；72/21 标注；SGLang 版本/Clef/GLiNER-1B 待核实标注；vLLM raw_logprobs 部署注；E46 入 §16 | N142/N143/N152 |
| `AI_TOOLS_MCP_DESIGN.md` | v0.7 → **v0.8** | 〔D40〕§4.2.1 末补与 dsh 原表默认值差异说明（名单外点名：dsh 默认 ignore，我们默认 inferred） | N145 |
| `AI_SKILLS_DESIGN.md` | v0.6 → **v0.7** | 〔S34〕§7.4 observe 档加原语义 vs 推广设计精度注 | N144 |
| `OPS_DESIGN.md` | v0.10 → **v0.11** | 〔O49〕§6.3 MFA 周巡检判据并入宽限期口径；上游版本指针同步 | N147 |
| `PRD.md` | v0.28 → **v0.29** | 〔R89〕§9 三档波次补安全基线范围条目与出口判据指针（消除 SECURITY §13 与主表脱钩）；C13 MFA 判据并入宽限期；配套文档版本指针更新（N149）；附录 B-9 | N147/N148/N149 |
| `REVIEW_FINDINGS.md` | v1.8 → **v1.9** | §3.10（N142–N152）+ §3.10.1 核验方法与来源；§4.7 索引；§4 编号约定补 SG 族与指针优先条款（N151 补欠账）；§4.6 索引措辞对齐；§6.10 校验记录 | — |

> 本轮**未改动**任何机制与范围：两个集成定案的结论（super-agent 不集成运行时/吸收机制；决策模型可集成但限本地判定器）经社区核验**维持不变**；全部修订是事实修正、精度注、判据口径合并与索引补账。

### 4.8 第十轮改动索引（推理栈对齐与判定器暂缓，N153–N156）

| 文档 | 版本 | 本轮改动 | 对应问题 |
|---|---|---|---|
| `TECH_DESIGN.md` | v0.12 → **v0.13** | 〔T87〕§1 栈与部署清单去 ollama；选型总表「本地推理」拆两行（开发档 NInfer/Strata 仅开发机、生产 vLLM）+ 替换触发；`decision_model_registry.serving` 枚举收窄为 vllm 且登记表置空注 | N153/N154/N155 |
| `OPS_DESIGN.md` | v0.11 → **v0.12** | 〔O50〕§1.2 ollama 行移除（开发引擎不入清单注）；起步拓扑无 GPU 降级路径改写；折算行/供应链披露/巡检行/SLI 降级注/运行手册同步；vllm 决策档副本置 0 | N153/N154/N155/N156 |
| `AI_DESIGN.md` | v0.14 → **v0.15** | 〔AI75〕架构图与 §8.1 三行（extract.batch 主模型改 vllm 开放权重档、embed 降级 TEI-CPU、仅本地档注 NInfer/Strata）；decision.* 行重写为「路由档保留、暂不启用、fallback 为当前生效路径」；11d 改暂缓+启用条件；开放问题 24 同步 | N153/N154/N155 |
| `AI_EVAL_DESIGN.md` | v0.7 → **v0.8** | 〔E47〕§6.3.1 服务化唯一 vLLM、权重候选清空（全部国外基座暂不引入）；§13 W2 判定器判据暂缓；开放问题 7 回纯实测 | N154/N155 |
| `AI_SECURITY_DESIGN.md` | v0.3 → **v0.4** | 〔SEC11〕§7.3 攻击面行改「本地推理端点（生产 vLLM/TEI；开发机不入内网）」；§7.4 决策模型服务暂缓注；SG7/差距 10/W1 判据同步；待办 8 重写为国内候选调研 | N153/N155/N156 |
| `AI_TOOLS_MCP_DESIGN.md` | v0.8 → **v0.9** | 〔D41〕§1 威胁表/§6.1 `local` 档/§7.5 出站路由注的 Ollama 措辞替换 | N153/N156 |
| `AI_KB_DESIGN.md` | v0.7 → **v0.8** | 〔K32〕§4.5 embedding 降级链改 TEI-CPU/批次重试 | N153 |
| `AI_MEMORY_DESIGN.md` | v0.9 → **v0.10** | 〔MM43〕§4.9 与 §6 第 1 步抽取路由改本地开放权重档；embedding 降级同步；补 v0.9 变更说明欠账 | N153 |
| `PRD.md` | v0.29 → **v0.30** | 〔R90〕5.7.4 判定器行暂缓注；§9 W2 试点与判据冻结注；§11-25 更新；附录 B-10；配套版本指针 | N153/N154/N155 |
| `REVIEW_FINDINGS.md` | v1.9 → **v1.10** | §3.11（N153–N156）+ §4.8 索引 + §6.11 校验；编号约定「判定器指针」加暂缓注 | — |

### 4.9 第十一轮改动索引（判定器候选国产化，N157–N158）

| 文档 | 版本 | 本轮改动 | 对应问题 |
|---|---|---|---|
| `PRD.md` | v0.30 → **v0.31** | 〔R91〕5.7.4 判定器准入行恢复（候选 kev/Chinese Decision）；§9 W2 试点与判据恢复；§11-25 改小档资源口径；附录 B-11；配套版本指针 | N157/N158 |
| `TECH_DESIGN.md` | v0.13 → **v0.14** | 〔T88〕`decision_model_registry` 候选注更新（国产化 + spike 恢复 + 排除理由更正） | N157/N158 |
| `OPS_DESIGN.md` | v0.12 → **v0.13** | 〔O51〕vllm 决策档行更新（候选国产化、spike 过阈值后部署） | N157/N158 |
| `AI_DESIGN.md` | v0.15 → **v0.16** | 〔AI76〕§8.1 decision.* 行与 11d 恢复试点（候选国产）；开放问题 24 恢复 spike；GEV 排除理由更正 | N157/N158 |
| `AI_EVAL_DESIGN.md` | v0.8 → **v0.9** | 〔E48〕§6.3.1 服务化行候选国产化；§13 W2 判据恢复；§14-7 更新 | N157/N158 |
| `AI_SECURITY_DESIGN.md` | v0.4 → **v0.5** | 〔SEC12〕§7.4 决策模型服务行改「候选国产化 + spike 后部署」；待办 8 收敛为「核验已定位候选」 | N157/N158 |
| `REVIEW_FINDINGS.md` | v1.10 → **v1.11** | §3.12（N157–N158，含 GEV 深入核实结论表）+ §4.9 索引 + §6.12 校验 | — |

> 第十一轮边界：仅解除第十轮的「判定器暂缓」并替换候选——**推理栈（Ollama 移除/SGLang 移除）、协议与治理框架、super-agent 定案均不变**；GEV 的最终处置 = 排除（许可依据，非网络依据），理由已按核实事实更正记录。

### 4.10 第十二轮改动索引（选型对比入档与载体修正，N159–N160）

| 文档 | 版本 | 本轮改动 | 对应问题 |
|---|---|---|---|
| `AI_DESIGN.md` | v0.16 → **v0.17** | 〔AI77〕§11 11d 行补服务化载体修正 + **新增 11d-附注「GEV vs kev 十维对比表」**（基座许可/效果证据/中文/顺序稳定性/校准与 null 判别/速度资源/微调续命/维护主体/服务化/GEV 独有能力，全部一手核实）；开放问题 24 补 spike 用 kev 自带 /permute 与 kev.benchmark | N159/N160 |
| `AI_EVAL_DESIGN.md` | v0.9 → **v0.10** | 〔E49〕§6.3.1 服务化行改「载体随权重定」（kev→kev.serve；vLLM 仅标准架构）+ spike 工具链补 kev.benchmark/permute + GEV 中文未声明入对比 | N159/N160 |
| `TECH_DESIGN.md` | v0.14 → **v0.15** | 〔T89〕`decision_model_registry.serving` 枚举改 `kev-serve / vllm`；候选注补 `v1.0` tag+SHA-256 | N160 |
| `OPS_DESIGN.md` | v0.13 → **v0.14** | 〔O52〕服务名 `vllm（决策档）`→`decision-serve`、载体随权重定；补 kev-4B H100 ~101 req/s 容量参考 | N160 |
| `AI_SECURITY_DESIGN.md` | v0.5 → **v0.6** | 〔SEC13〕§7.4 补 kev.serve 令牌映射（KEV_API_KEY）与 **Modal 微调路径禁用（境外云 GPU=数据出境面，改内网离线微调）** | N160 |
| `PRD.md` | v0.31 → **v0.32** | 〔R92〕§11-25 服务端点措辞与容量基线更新；附录 B-12；配套版本指针 | N159/N160 |
| `REVIEW_FINDINGS.md` | v1.11 → **v1.12** | §3.13（N159–N160 + GEV 家族补充核实）+ §4.10 索引 + §6.13 校验 | — |

### 4.11 第十三轮改动索引（模型调用与切换语义，N161–N173）

| 文档 | 版本 | 本轮改动要点 | 覆盖问题 |
|---|---|---|---|
| `AI_DESIGN.md` | v0.17 → **v0.18** | 新增 **§8.4 模型能力注册表与切换语义**（§8.4 字段级注册表 + 四条约束、§8.4.1 `call_data_class`、§8.4.2 双向降级规则、§8.4.3 流式换档、§8.4.4 BYOK）；§8.3 增第 6 条（同档比较的门禁化指向 EVAL〔E50〕）；§11 11d 行补载体单点与退路阈值规则；§13 新增开放问题 26/27；§15 补 AI78–AI84 | N161–N169、N172 |
| `TECH_DESIGN.md` | v0.15 → **v0.16** | §6 新增 `ai_model_endpoint`、`ai_route_change`；`llm_calls` 补 `endpoint_id`/`call_data_class`/`coef_version`/`status=interrupted`；`kb_document`/`kb_chunk` 补 `embed_profile`；§11 开放问题 17 给测法；§12.1 补 T90–T96 | N161、N164–N166、N170、N171、N173 |
| `AI_TOOLS_MCP_DESIGN.md` | v0.9 → **v0.10** | §6.1 增 `call_data_class` 定义与产出〔D43〕；§8.1 端点能力门 + 流式换档〔D42〕；§8.2 溢出与排队规则〔D44〕；判定器记账类别〔D45〕；§14 补 D42–D45 | N163、N165、N166、N167、N171 |
| `AI_SKILLS_DESIGN.md` | v0.7 → **v0.8** | §5.4/§5.5 预算基数取注册表窗口并在切换时重算、放不下即拒跑〔S35〕；装配器产出 `call_data_class`〔S36〕；§13 补 S35/S36 | N162、N165 |
| `AI_KB_DESIGN.md` | v0.8 → **v0.9** | §4.1/§4.5 `embed_profile`、同 profile 检索、换代流程〔K33〕；§13 补 K33 | N170 |
| `AI_MEMORY_DESIGN.md` | v0.10 → **v0.11** | §6/§13 抽取与判定跟随 `call_data_class` 选端点、判定器记账 `kind=decision`〔MM44〕；§17 补 MM44 | N165、N168、N171 |
| `AI_EVAL_DESIGN.md` | v0.10 → **v0.11** | §5.2 门禁触发面补模型侧四类变更 + G3 同档 baseline 重建〔E50〕；§5.3 envelope 增 `endpoint{}`/`call_class`〔E51〕〔E52〕；§6.4/§13 换 embedding 的召回回归〔E53〕；§6.3.1 退路阈值不可平移；§15/§16 补 E50–E53 | N162–N164、N167、N169、N170 |
| `AI_SECURITY_DESIGN.md` | v0.6 → **v0.7** | §7 基线表新增「模型端点注册表」控制行（未登记即不可路由、BYOK 必须带凭证与 owner）〔SG18〕；§12 补 SG18；§14 补 SEC14 | N164、N168、N172 |
| `PRD.md` | v0.32 → **v0.33** | §7 行为规范新增第 11（仅本地是下界）、第 12（模型侧变更=发布事件）条〔R95/R96〕；5.7.4 新增模型能力注册表与切换语义验收行〔R97〕；5.7.6/§8 相关措辞对齐〔R93/R94〕；§11 新增开放问题 26/27〔R98〕；附录 B-13 R93–R98 | N161–N166、N172、N173 |
| `REVIEW_FINDINGS.md` | v1.12 → **v1.13** | 新增 §3.14（N161–N173）、§4.11 索引、§6.14 校验记录、§5 追加外部结论 17–18 | — |
---

### 4.12 第十四轮改动索引（组件补齐、载体更正与架构形态决策，N174–N188）

| 文档 | 版本 | 本轮改动要点 | 覆盖问题 |
|---|---|---|---|
| `TECH_DESIGN.md` | v0.16 → **v0.17** | §1.1 原则重编并新增 4 条（抽取栈唯一主路径 9、未登记即不可引入 10、许可按基座判定 11、引用可验证 12）；§1.2 新增 **§1.2bis 导出与标识链**、**§1.2ter 安全与交付工具链**（含 `render()`/`doc-convert` 契约与失败三态）、**§1.2 推理载体选择**（vLLM+SGLang，撤销第十轮移除）；新增 **§1.5 装配清单**（9 处"或/备选"定案）、**§1.6 架构形态决策**（不先建中台、三步落地、5 条外抽触发、CI 断言）；T97–T113 | N174–N188 全域 |
| `AI_DESIGN.md` | v0.18 → **v0.19** | §8.1 判定器候选四档重排；§8.4 约束 5/6（`max_state_tokens`+`state_policy`；权重全路径+sha256）与 YAML 字段扩充（`serving`/`systemone_adapter`/`base_license`/`license_evidence`）；**§8.4.5 载体更正**（SGLang 原生承载 kev，`kev.serve` 降备选）；§11 11d/11d-2/11d-3；§13 开放问题 24 重写、新增 28；AI87–AI93 | N178–N182、N179 |
| `AI_TOOLS_MCP_DESIGN.md` | v0.10 → **v0.11** | §4.2.1 载体池与适配器枚举；判定器 state 组装只裁 Z4–Z8；§8.5 实现栈新增「推理载体与判定器」行；D46–D48 | N178/N180/N182 |
| `AI_SKILLS_DESIGN.md` | v0.8 → **v0.9** | §5.4/§5.5 `state` 窗口预算（S37）；§10.1 导出链单一出口与 S38；§11 W1 判据补组件对表 | N174/N176/N182 |
| `AI_KB_DESIGN.md` | v0.9 → **v0.10** | §4.2/§4.3 解析栈主路径固化（K34）：trafilatura 唯一正文抽取、PaddleOCR/Docling 分工、selectolax/Playwright 启用条件 | N175/N176 |
| `AI_MEMORY_DESIGN.md` | v0.11 → **v0.12** | §6/§13 抽取 `state` 窗口跟随 `max_state_tokens`，超窗走近窗+摘要+截断标记并计入 `truncated_state_count`；判定器记账 `kind=decision` 再确认（MM45） | N182 |
| `AI_EVAL_DESIGN.md` | v0.11 → **v0.12** | §6.3.1 服务化更正为**载体池** + 新增「判定器输入预算」「顺序稳定性为准入项」两行；§5.3 envelope 增 `state_policy`/`systemone_adapter`；§13 W1 判据补组件对表；§14 开放问题 7 更新 + 新增 8/9；E54–E57 | N178–N187 |
| `AI_SECURITY_DESIGN.md` | v0.7 → **v0.8** | §7.4 载体池行与权重引用规范；§8.3 供应链工具与唯一 CVE 口径；§9 差距表补 20/21 行；§11 待办补第 10 行；SG20–SG22、SEC15–SEC16 | N176–N180、N185 |
| `OPS_DESIGN.md` | v0.15 → **v0.16** | §1.2 服务清单补 `sglang`（按需）与 `doc-convert`；§6.3 基线动作补组件对表/CVE 唯一口径/SBOM 归档/验签启动；§4.2 判定器与导出链告警；§7 载体故障与转换失败手册；O61–O65 | N174–N177、N184、N185 |
| `PRD.md` | v0.33 → **v0.34** | 8.1 新增 C15 导出物版式与标识写入、C16 供应链证据链〔R99/R100〕；5.7.4 两行验收〔R101/R102〕；11 章新增 28/29/30〔R103〕；装配定案写入交付面〔R104〕；定位与波次前言写明"不先建中台"〔R105〕；附录 B-14 | N174–N177、N181–N187 |
| `REVIEW_FINDINGS.md` | v1.13 → **v1.14** | §3.15（N174–N188）、§4.12 索引、§5 外部结论 19–21、§6.15 校验记录 | — |---
### 4.13 第十五轮改动索引（开发档推理载体、单卡预算与评测证据边界，N189–N192）

| 文档 | 版本 | 改动 | 关联问题 |
|---|---|---|---|
| `TECH_DESIGN.md` | v0.17 → **v0.18** | 新增 **§1.2quater 开发机推理档位（RTX 5090：24GB VRAM / 64GB RAM）**——预算公式、七档权重/显存表、`nova-dev` preset、参数基线（逐项理由）、开发/生产边界表；§1.2 开发档拆为"llama.cpp 主承载 + NInfer/Strata 实验位"两行；§1.4 补两行替换触发条件与退路；§1.5 开发档行改写；§1.1 原则 5 增"判定器结论 = 载体 × 权重 × 量化 × KV 精度四元组绑定"；T114–T117 | N189/N190/N192 |
| `AI_DESIGN.md` | v0.19 → **v0.20** | §8.4 约束 4 补 llama.cpp 开发档承载判定 + **新增约束 7（四元组绑定 / 开发档 `evidence_tier=smoke` / 变更视同权重变更）**；§13 新增开放问题 28/29/30；AI94–AI96 | N189/N190/N192 |
| `AI_EVAL_DESIGN.md` | v0.12 → **v0.13** | §6.3.1 新增「开发档 vs 生产档的证据边界」规格行；§13 W1 出口判据补可机检断言（`kind=dev` 端点的 run 只能标 G1）；§15 决策汇总指针扩至 E21–E58；E58 | N189/N192 |
| `AI_SECURITY_DESIGN.md` | v0.8 → **v0.9** | §7.4 新增两行（开发档推理主机基线 + GGUF 权重池与 preset）；§9 差距 22；§11 待办 12（dev 基线镜像是否收敛）；§12 新增 SG23、标题范围改 SG1–SG23；§13 W1 补开发档基线；§14 新增 SEC17 | N191/N192 |
| `OPS_DESIGN.md` | v0.16 → **v0.17** | 新增 **§1.4 开发机推理形态**（进程形态、超预算三步处置、监听与凭据、端点登记、证据等级、故障归属、供应链面、团队基线待决）；§6.3 基线动作补"发布前扫描生产配置对 dev 端点的引用（命中即拒绝发布）"；§10.0 修订表 O70–O72 | N190/N191/N192 |
| `PRD.md` | v0.34 → **v0.35** | 5.7.4 新增「开发档与生产档的证据边界」验收行〔R106〕；8.1 新增 **C17 开发档推理与数据边界**〔R107〕；§9 W1 出口判据补 dev 端点越界扫描〔R108〕；§11 新增开放问题 31/32〔R106/R109〕；附录 B-15 | N189/N190/N191/N192 |
| `docs/build/BUILD_ARCHITECTURE.md`、`docs/build/BUILD_ITERATIONS.md` | v0.1 → **v0.2** | 载体口径同步（kev.serve 废止、decision-serve 仅作服务名、按需服务表补 llama.cpp 开发机 profile 行）、新增 ADR-011 证据分离、登记 `docs/design/**` 指针与 TRACEABILITY/DECISIONS 缺口 | N190/N192 |
| `REVIEW_FINDINGS.md` | v1.13 → **v1.14 → v1.15** | §1 结论摘要第十五轮、§3.16（N189–N192）、§4.13 改动索引、§5 外部结论 22–23、§6.16 校验记录；第十四轮索引与编号族映射补齐（此前 §11 编号行未记录 R99–R105 / T97–T113 / AI87–AI93 等映射） | — |


## 5. 需要外部结论、本轮不擅自定的事项

| # | 事项 | 归属 | 影响 |
|---|---|---|---|
| 1 | GB 45438-2025 的准确标准号与实施要求文本（公开检索到 GB 45438-2025 与「GB 45431」两种写法，未取到官方正文） | 法务 | 导出物标识实现细节；不阻塞架构 |
| 2 | B2B 内部经营工具是否触发深度合成/算法备案与生成式 AI 上线备案义务 | 法务 | OPS 备案计划与上线时点 |
| 3 | 标书等对外提交物由客户署名，标识义务在服务提供者还是使用人 | 法务 | 是否默认在导出物加显式标识 |
| 4 | 员工绩效相关 AI 排序/评分是否构成个保法第 24 条「自动化决策」 | 法务 + 产品 | 是否需要单独的告知与人工复核入口（本文按「需要」设计，可回退） |
| 5 | 云厂商与网络出口形态（决定 N3 用 egress proxy 还是安全组 + PrivateLink） | 运维 | 与 OPS 开放问题 1 合并。**〔O27 附条件定案（v1.4）：默认 Smokescreen（MIT）**；云 NAT 仅当厂商书面确认 resolve-then-connect 语义方可评估） |
| 6 | 首批外部 MCP Server 清单与业务价值排序 | 业务 | 决定接入优先级，不影响协议层规格 |
| 7 | 集团客户是否有「AI 不得离开客户 VPC」的硬性要求 | 销售 | 若有，N3/N6 需改为私有化交付形态 |
| 8 | 评测成本池是否最终按租户分摊（当前进平台成本） | 产品 + 业务 | 影响套餐与配额口径（EVAL §9.2、§14 开放问题 1）。**〔R75 已定案（v1.4）：一期不分摊**，续约时以「AI 质量与评测投入」说明） |
| 9 | Langfuse 企业版（审计日志 / 数据保留 / 项目级 RBAC）采购门槛 vs EVAL §8.4 自研补偿的长期代价 | 架构 + 采购 | 决定 EVAL §8 的三项补偿是否可退役（一期自研已定案，EE 采购触发条件保留待议） |
| 10 | 本地 7B 档做 judge 的可接受下限；若 κ <0.4 是否允许云端 judge 参与评测（与租户「仅本地模型」开关冲突） | AI + 产品 + 法务 | EVAL §14 开放问题 7；可能反向影响「仅本地」档位的能力清单。**〔R75 已定案（v1.4）：κ≥0.6 校准后方可用于质量趋势，本地档达不到即只出确定性门禁结果** |
| 11 | 对租户披露的质量指标范围与措辞（judge 分是否属于可披露内容；披露是否构成算法细节） | 法务 + 产品 | EVAL §7.8；PRD §8.1 C11/C12 |
| 12 | Langfuse AI Gateway 转正后是否评估合并 LiteLLM（需先解决忽略 egress 代理的冲突） | 架构 + 运维 | EVAL §4.2；OPS §6.1。**〔AI53 已定案（v1.4）：条件触发式**——满足四条复评触发条件即自动进入评审，不再人工定期评估） |
| 13 | MFA 因子形态与 IdP 边界：自建 TOTP/passkey 还是接企业 IdP（钉钉/企微/Okta）；管理员强制 MFA 对存量租户的宽限期与豁免流程 | 安全 + 运维 | 决定 PRD 5.0.2 与 SECURITY §3 的实现成本与上线阻力 |
| 14 | 渗透测试与漏洞披露通道是否对外（`security@` + `security.txt`）、报告是否向重点租户提供摘要 | 采购 + 销售 + 安全 | 影响 AI_SECURITY_DESIGN §8.3 基线的对外承诺与客户安全问卷答复 |
| 15 | 判定器（决策模型）权重的许可证与商用条款复核（GEV/Clef/GLiNER2.5/H2O/Strands 均为 Apache-2.0 或 MIT 系，但需按发布时条款逐条确认）与 GPU 水位 | 采购 + 架构 + 运维 | 决定 EVAL §6.3.1 与 AI_DESIGN 11d 能否 W2 落地；不够则先用小档或仅用于分流 |
| 16 | 「导出第二人确认」在单人租户的降级语义（冷静期 vs 直接拒绝）与标识豁免登记是否要求同一批角色 | 产品 + 法务 | PRD〔R82〕〔R83〕与 3.4〔R46〕的一致性收口 |

| 17 | BYOK 是否计入租户套餐额度与如何定价（当前设计：计额度、不计平台成本）；BYOK 端点是否强制走同一〔D22〕矩阵与 egress 白名单（当前设计：是） | 商务 + 架构 | 影响报价模板与合同附件；未登记端点禁止路由已写入 SECURITY〔SG18〕 |
| 18 | 「仅本地模型」租户的并发/排队 SLA 上限：vLLM 生产副本数与单副本并发需 W1 基准实测后写入合同，未出数前不承诺具体数字 | 运维 + 销售 | 决定 PRD 开放问题 27 与 §8 非功能口径；也决定 N173 是否升级为设计缺陷 |
| 19 | **推理载体是否接受双运行时**：vLLM（默认）+ SGLang（仅 kev 指针头等 vLLM 不支持的架构）——需运维确认 GPU 配额、镜像与值班边界；若坚持单载体，则必须改选 Clef 系权重并接受其精度/自训能力差异 | 架构 + 运维 | 决定 `decision.*` 的落地形态与 SECURITY §7.4 边界；本轮按"载体池 + 按需装 SGLang"落稿 |
| 20 | **标书模板字体清单与版式基线**（`doc-convert` 的 `fonts_required` 清单来源、缺失即拒的业务可接受度） | 业务 + 交付 | 决定 PRD 开放问题 29 与 C15 的验收判据；未定稿前 `fonts_missing` 走人工兜底 |
| 21 | **判定器引入的经济性门槛**（建议：分流命中率提升 ≥15% 且判定成本 ≤ 业务日均 3%，否则冻结为零权重档或纯规则） | 产品 + 架构 | 决定 W2 是否继续引入专用决策权重（N187） |
| 22 | **开发档基线镜像是否强制统一**：模型清单 + preset + 量化档 + 权重 sha256 目前由开发者自备；24GB 与更小显存的机器能否共用同一 preset 未验证 | 架构+平台运营 | 不统一则同一评测集在不同量化档/preset 上分布不同，判定阈值与 κ 校准无法横比（EVAL 〔E58〕）；强制统一则要接受小显存机器需要分档 preset。建议 W1 先出"最低可用基线"三件套（9B + 判定档 + embedding），按显存分两档，是否转为强制由 P2 定 |
| 23 | **llama.cpp 是否允许在 P2 私有化/边缘档承载生产**：一期定案为禁止（生产唯一路径 = vLLM/SGLang），但客户只有消费级显卡时它是唯一可行形态 | 架构+商务 | 若放开需连带定义 `kind=edge` 的证据等级、KV 精度口径与并发隔离，并重算 `local_only` 与 SLA 承诺；当前仅在 PRD §11-32 记录例外场景，不改一期边界（依据 `TECH §1.4` 替换触发条件） |

---

## 6. 收尾自检（v1.1，2026-11-17）

本节记录**改完之后又查出并修掉的**问题。列出来是为了让实现方知道这些口径已被机器校验过一遍，而不只是「看起来一致」。

### 6.1 校验方法与结论

| 校验 | 方法 | 结论 |
|---|---|---|
| 跨文档 `§` 引用可解析性 | 脚本扫描九份文档全部 `§x.y` 引用，按「就近别名 → 行首文档列 → 链式继承 → 自指」推断目标文档，再比对目标文档的小节标题集合（三级小节按前缀匹配父级） | **全部可解析**（0 悬空）；校验脚本为一次性工具，交付时已删除，规则见本文 §4 编号约定 |
| 编号族完整性 | 对 `R / AI / T / O / S / D / K / MM / N` 九族，按各文档决策表行首与 `#### Nn ·` 标题收集定义，检查区间连续与引用可解析 | 全部连续；唯一"缺号"是 `T24`，因评审时合并入 `T23` 且 TECH §12 已写明「编号保留不复用」 |

### 6.2 收尾时发现并已修复的六类漂移

| # | 漂移 | 修法 | 为什么必须修 |
|---|---|---|---|
| 1 | 同一机制两个名字：`perm_version`（旧）与 `acl_epoch`（新）混用，散在 SKILLS §2、TOOLS §4.4/§5.3、MEMORY §10 | 统一为 `acl_epoch`，TECH 侧以〔T40〕记为术语定案，MEMORY 以〔MM13〕呼应 | 交叉校验会把一个机制当成两套，实现方则会建两个计数器——而「权限纪元」只能有一个真值源（N1 的具体实例） |
| 2 | 「三层交集」措辞残留：PRD 原则 2、PRD 附录 A、MEMORY 〔MM10〕 | 一律改「四层交集」并指向 TOOLS §4.2（PRD 原则 2 同时补第 4 层与字段级 §4.3 指针） | 原则章是全文最高口径；原则里写三层、3.4 写四层，实现时按原则编码就会漏掉密级/污点层（N9） |
| 3 | `sensitivity` 一名三义：记忆密级（已废止改 `data_class`）、Skill frontmatter 的标识开关、KB 文档的标识档位 | Skill/KB 的标识字段改名 `labeling: normal\|regulated`，记忆侧统一 `data_class`，并在 SKILLS §3.1 注明改名原因 | 同名不同义是文档级 bug 的高发区；`data_class` 的定义权已交 TOOLS §6.1，不容第二处复用旧名（N13） |
| 4 | 指向不存在或错位的小节（旧稿写法）：`TOOLS 6.2`（应为 6.1 密级）、`TOOLS 8.3`（应为 8.2 队列）、`TOOLS 6.5`（不存在）、`KB 5.6 / KB 10.3`（不存在）、`OPS 11`（OPS 只有到 §10 的正文，开放问题在 §9） | 逐条改指实际编号，并在 TOOLS §6.2 标题补「出站与入站处理」以涵盖入站方向 | 悬空指针是 N1 的成因本身；本轮若只补新文档而不回头修指针，等于重犯同一个错 |
| 5 | 改动索引里的 ID 区间陈旧（写 `AI13–AI20`、`T29–T34`、`R44–R52`、`OPS 开放问题 9–12`） | 按定稿区间重写：`AI13–AI36`、`T29–T40`、`R44–R63`、`O10–O16`、开放问题 9–13 | 索引是给评审人按图索骥用的，区间少一段就等于宣称那部分没做 |
| 6 | **波次口径不齐**：SKILLS/TOOLS/KB 的 W1 行读起来像「W1 就给租户开放只读问答/overlay」，而 PRD §9〔R61〕与 AI_DESIGN §12 明确 W1 不开放任何 AI 读写；REVIEW 自己的 N19 修订文字也写着「W1 = 只读 AI」 | 统一口径：**W1 交付判定与装配地基，只读工具/技能正文/检索地基是"红线 CI 的被测对象"而非租户功能**；租户可见的只读问答随 W2 的 M0 入口上线，overlay 与双签随 W3。新增〔S13〕〔K14〕两条决策与 N19 修订文字 | 四专项若不显式声明 W1 子集，会被整体读成「W2 才做治理」或「W1 就开功能」，两种读法都会打乱排期（N23 的残留实例） |

### 6.3 第二轮（v1.2）新增问题的校验记录

| 校验 | 方法 | 结论 |
|---|---|---|
| § 引用可解析性 | 同一套脚本规则（就近别名 → 行首文档列 → 链式继承 → 自指优先），文档数由九份增至**十份**（新增 `AI_EVAL_DESIGN.md`，别名 EVAL） | **全部可解析**（0 悬空）；期间修正 3 处：本文两处 EVAL 引用漏写别名（EVAL §7.3 与 EVAL §8.4），以及 EVAL 自身的门禁 ID 区间上界多写一项，三处均已修正 |
| 编号族 | 新增 `E1–E20`（源 = EVAL §15），并检查 S/D/K/MM/T/O/R/AI/N 各族的连续性与可解析性 | E1–E20、S1–S14、D1–D15、K1–K15、MM1–MM15、O1–O20、AI1–AI42、R1–R68 全部连续；T 族唯一缺号仍是 T24（已并入 T23）；未解析引用仅剩两处对 T24 的说明性提及 |
| 表格结构 | 逐行比较相邻表格行的列数（转义竖线不计） | 十份文档中仅本文 N7 行的 scope 枚举属合法转义，其余无列数断裂 |
| 版本互引 | 头部「上游文档 / 配套文档 / 同级专项」行的版本号一致性 | 已统一到 PRD v0.22 · AI_DESIGN v0.7 · TECH v0.5 · OPS v0.5 · SKILLS/TOOLS/KB/EVAL v0.1–0.2 · MEMORY v0.3 · REVIEW v1.2 |

### 6.4 仍未闭环、需要人来定的

本文 §5 的 7 项外部结论未变；此外一项属**排期判断**而非设计缺陷，需业务方在排期评审时拍板（已列 PRD §11 开放问题 14）：W1 因治理地基前移而变重，若人力不变，优先把 W2 的「集团视图聚合报表」或「投标中心非 AI 部分」整体挪到 W3，**不允许**把治理地基拆散到各功能波次里现做；也不要为了「W1 有 AI 可看」把只读问答入口提前——那会让红线集在还没有基线时被当成通过。

### 6.5 第三轮（v1.3）新增问题的校验记录

| 校验 | 方法 | 结论 |
|---|---|---|
| 共用原语一致性 | 以「同一机制只能有一份定义」为准，逐项比对 `caller_tokens`、`p:x`、`source_trust`、`taint`、`ai_skill`、`ai_run_context`、`kb_search_log`、`llm_calls` 在两份以上文档中的定义 | 均收敛到单一出处：主体令牌 → TOOLS §4.4；信任词表/污点 → TOOLS §6.3；Skill/overlay → SKILLS §4/§8 + TECH §6；装配清单 → TECH §6（header/item）；KB 日志 → KB §4.1 + TECH §6；评测落库 → EVAL §5/§9 + TECH §6。专项文档中的可执行 DDL 已删除或标注「TECH 为准」 |
| 词表一致性 | 检查 `trust` / `source_trust` / `trust_level` 三个词的使用 | `source_trust` = 来源可信度（五值，唯一）；`trust_level` = 记忆的人确认强度（0–4）；裸 `trust` 只保留在历史说明与「trust 低」这类非枚举描述中 |
| 编号族 | 检查新增 S15–S20、D16–D24、K16–K18、MM16–MM18、E21–E26、T45–T49、AI43–AI44、R69–R70 的连续性与引用可解析性 | 全部连续；EVAL 的 E26 用于 L4 断言（避免 S17/D21 指向不相干的 E22）；REVIEW 编号约定同步更新为 E21–E26 |
| 表名/列名 | 全库 grep `ai_skill_version`、`eval_annotation`、`kb_qa_log`、`ai_feature_flag`、`p:x:<kind>`、`top 3k`、`六态` | 仅在「问题描述/历史记录/变更说明」中保留；正文与决策表已全部改为 `ai_skill`、`ai_eval_annotation`、`kb_search_log`、`sys_feature_flag`、`p:x`、`min(200,5k)`、七态 |
| 数值可复核 | 重算 EVAL §9.1 容量估算 | 3 GB/天 → 270 GB/90 天 → 压缩 45 GB/单副本 → 90–150 GB 含副本与索引；起步 300 GB。原文 3 TB 已删除 |
| 版本互引 | 头部版本号一致性 | PRD v0.23 · AI_DESIGN v0.8 · TECH v0.6 · OPS v0.5 · SKILLS/TOOLS/KB v0.3 · EVAL v0.2 · MEMORY v0.4 · REVIEW v1.3 |

> 本轮未改动的部分：OPS 仅同步 `ai_run_context` 的 zone 聚合口径（item 级），部署/告警/备份主设计不变；PRD 仅改 §3.4/§5.7.4 与附录 B-4，功能清单与波次不变。这样把「全局一致性修复」与「新增功能/新波次」隔离开，避免评审结论被排期讨论稀释。

### 6.6 第四轮（v1.4）校验记录

| 校验 | 方法 | 结论 |
|---|---|---|
| 发现真实性 | 四路 agent 全文通读产出 ~80 条候选 → **全部 P0/P1 与抽查 P2 逐条回到原文核对引文与行号**后才进入修订（去伪：如「TECH §8.1 POLICY 死代码」经 PG 语义复核确认 ACL 先于 RLS；「集团视图 security_invoker 修法」被否决——与「基表不授权」约束矛盾，改为 owner-definer 定案） | 进入修订的 32 条（N64–N95）均有原文证据 |
| 算术复核 | OPS §3.1 配额次数列逐档重算（2M/20M/100M ÷ 席位 ÷ 30 天 ÷ 6k）；EVAL §9.1 容量式重验；G4 阈值给出可计算定义 | 配额修正后口径自洽（~4/~11/~11 次/人/天）；容量式 3 GB/天→270 GB→45 GB→300 GB 维持不变 |
| 表名/列名一致性 | 全库 grep `crm_audit`、`eval_annotation`、`scope_tokens`、`七态`、`N=10`、`单 Project` | `crm_audit` 已全部改为 `sys_audit_log`/`tool_call_log`（影子执行环境口径在 EVAL §7.2/§7.3）；`:scope_tokens` 统一为 `caller_tokens`；七态→八态（KB/TECH 同步）；N=10/单 Project 引用清除 |
| 修订编号族 | 新增 R71–R76、T50–T59、O21–O30、AI45–AI55、E27–E36、S21–S26、D25–D30、K19–K24、MM19–MM25、N64–N95 的连续性与文内引用互检 | 各族连续无缺号；文内〔编号〕与各文档决策表一一对应 |
| 版本互引 | 十份文档头部版本号与配套文档行 | PRD v0.24 · AI_DESIGN v0.9 · TECH v0.7 · OPS v0.6 · EVAL v0.3 · SKILLS/TOOLS/KB v0.4 · MEMORY v0.5 · REVIEW v1.4 |
| 用户拍板项 | 配额次数列重算 / 关闭已隐含定案开放问题（~25 条）/ 5.12 三项升 P1 / 行业包出口判据改写 | 四项均已按拍板结论落稿并在各修订条目标注「用户拍板」 |

> 第四轮的边界说明：本轮**未**改动 W1/W2/W3 波次结构（排期调整属开放问题 12/13，待业务方给数）；**未**新增功能面——全部修订是把已写下的机制接上、把算错的数字改对、把互斥的口径收敛。§6.4 所列「需要人来定的」排期判断不变。

### 6.7 第五轮（v1.5）校验记录

| 校验 | 方法 | 结论 |
|---|---|---|
| 发现真实性 | 逐条回原文核对“选型表述”与“部署清单”，并对许可证做社区资料核验（见下表） | 进入修订的 20 条（N96–N115）均有原文位置；P0 五条（N96–N98、N100）均有“按文档装不出/装错”的可复现证据 |
| 许可证核验 | 核对 Redis/Valkey、MinIO、Langfuse、PaddleOCR、FunASR、bge、pgvector、Taskiq/ARQ、OpenBao、OpenSearch 的官方许可页/仓库 | 结论：Valkey BSD-3、Redis 8 AGPLv3 三选一、MinIO 社区版 AGPLv3 但已归档、Langfuse MIT 核心（EE 另议）、PaddleOCR Apache-2.0、FunASR MIT、bge-m3 MIT、bge-reranker-v2-m3 Apache-2.0、Taskiq MIT、ARQ 维护模式、OpenBao MPL-2.0、OpenSearch Apache-2.0 |
| 版本事实 | 核对 OPS 的 ClickHouse/Langfuse 版本表述 | 原文“ClickHouse ≥ v4.x / 4.75+”为 Langfuse 版本串位；ClickHouse 采用 24.x/25.x LTS，Langfuse 锁当前稳定 minor |
| 检索实现 | 核对 pgvector 0.8 迭代扫描语义与中文 FTS 的排序函数 | 过滤 + HNSW 需 `hnsw.iterative_scan`；PG 原生 `ts_rank_cd` ≠ BM25；中文需 pg_jieba/PGroonga 分词 |
| 服务承载 | 把“本地重排/扫描件 OCR/语音/多模态”逐项映射到 OPS 服务 | 原清单只有 Ollama，缺 `tei`/`doc-parse`/`asr`/`vllm`；已补并给出 GPU 共置与降级路径 |
| 版本互引 | 十份文档头部与配套文档行 | PRD v0.25 · AI_DESIGN v0.10 · TECH v0.8 · OPS v0.7 · EVAL v0.4 · SKILLS/TOOLS/KB v0.5 · MEMORY v0.6 · REVIEW v1.5 |
| 用户拍板项 | 四项口径 | ①框架/平台必须开源、服务可有例外；②源码可用即可（核心链路仍优先 OSI）；③保留 Langfuse（MIT 核心）；④地图/推送作为合规例外保留——均已在 TECH §1.1/§1.2、PRD R77–R79 标注 |

**社区资料核验来源（2026-11 快照）**
- Valkey（BSD-3，Linux Foundation）：[valkey.io](https://valkey.io/)；Redis 8 三许可（RSALv2/SSPLv1/AGPLv3）：[redis.io/legal/licenses](https://redis.io/legal/licenses/)
- MinIO 社区版 AGPLv3 且归档停更：[MinIO 定价页](https://www.min.io/pricing)、[Storm Developments 说明](https://stormdevelopments.ca/blog/minio-s-community-edition-is-archived-what-still-runs-in-2026/)
- Langfuse MIT 核心 / EE 边界：[Langfuse Clarifications](https://langfuse.com/resources/engineering/clarifications)、[Self-hosting license key](https://langfuse.com/self-hosting/license-key)
- PaddleOCR Apache-2.0 / PP-StructureV3：[PaddleOCR 文档](http://www.paddleocr.ai/v3.5.0/en/index/index.html)、[PyPI](https://pypi.org/project/paddleocr/)
- MinerU 许可从 AGPL 迁至 Apache-2.0 基自定义许可：[PyPI 3.4.2](https://pypi.org/project/mineru/3.4.2/)；Docling MIT：[对比](https://www.file2markdown.ai/blog/docling-vs-mineru)
- FunASR MIT：[PyPI](https://pypi.org/project/funasr/1.3.12/)；bge-m3 MIT / bge-reranker-v2-m3 Apache-2.0：[NVIDIA bge-m3](https://build.nvidia.com/baai/bge-m3/modelcard)、[Hivebook](https://hivebook.wiki/wiki/bge-embeddings-baai-s-open-text-multimodal-embedding-family)
- pgvector 0.8 迭代扫描：[Crunchy Data 文档](https://access.crunchydata.com/documentation/pgvector/0.8.1/pdf/pgvector.pdf)、[PolarDB 过滤说明](https://help.aliyun.com/zh/polardb/polardb-for-postgresql/filter)
- pg_jieba BSD-3：[PIGSTY](https://pigsty.io/ext/e/pg_jieba/)；PGroonga PostgreSQL License：[pgroonga.github.io](https://pgroonga.github.io/)
- ARQ 维护模式 / Taskiq MIT：[任务队列对比](https://bytay.dev/blog/celery-is-not-always-the-answer/)、[Taskiq License](https://raw.githubusercontent.com/taskiq-python/taskiq/master/LICENSE)
- OpenBao MPL-2.0（Vault BUSL fork）：[openbao.org](https://openbao.org/blog/karras-os-siemens-2026-talk/)；OpenSearch Apache-2.0：[opensearch.org/faq](https://opensearch.org/faq/)

> 第五轮的边界说明：本轮**不改**产品功能、权限模型、波次与表结构；只把技术选型收敛为可安装、可许可、可替换的一套，并补上四专项“用什么库/服务/版本”的实现级答案。地图/推送/可选云 ASR 作为已登记的商业例外，仍需在合同与隐私政策中披露。

### 6.8 第七轮（v1.7）校验记录

| 校验 | 方法 | 结论 |
|---|---|---|
| 版本互引 | 十份文档头部版本号 + PRD 配套行 | 已统一：PRD v0.27 · AI_DESIGN v0.12 · TECH v0.10 · OPS v0.9 · SKILLS v0.5 · TOOLS v0.6 · KB v0.6 · MEMORY v0.8 · EVAL v0.5 · REVIEW v1.7 |
| 悬空表 | 全库 grep `agent_memory_event`、`ai_eval_audit` | 正文已全部改为 `sys_audit_log` + `v_agent_memory_history`；仅在 N117 的问题描述中保留旧名 |
| 旧技术名 | grep `body_ref(minio)`、`minio_ref`、W2/W1 的 Redis/MinIO | 正文已改 SeaweedFS/Valkey；历史变更记录与“替代 MinIO”说明保留 |
| 枚举语义 | 对照 MEMORY trust_level 0–4、KB 八态、TOOLS 判定链 | 已审 KB chunk=3、0=external/未审；KB 以 K19 八态为准；TOOLS 判定链指 §4 |
| 示例可运行性 | 逐行读 MEMORY §4.10.6 骨架 | `build_config(tenant_id)` + `run.tenant_id`，无未定义 `ctx`；Mem0 版本 API 仍留 W1 钉扎 |
| 算术 | 重算 OPS Pro 100M 池 | 100M/6k≈16,600 快档；100M/120k≈830 章节；两值可混用，不再写“830 次快档” |

### 6.9 第八轮（v1.8）校验记录

| 校验 | 方法 | 结论 |
|---|---|---|
| 基线缺口取证 | 对十份文档做关键词全量扫描（`MFA`/`CSRF`/`CSP`/`HSTS`/`WAF`/`DDoS`/`速率限制`/`暴力`/`证书固定`/`pinning`/`越狱`/`Keychain`/`MMKV 加密`/`预签名`/`WORM`/`哈希链`/`不可篡改`/`SBOM`/`CVE`/`渗透`/`漏洞`/`泄露通知`/`决策模型`/`System One`/`observe`） | 上述关键词**零命中**（`XSS` 的命中经复核为遗留系统名 `hxss-crm` 的子串误匹配，已排除；`限流` 的命中全部落在 AI 配额/队列语义，不构成平台 API 基线）→ 缺口成立 |
| 两处集成判断取证 | GitHub API 直读仓库元数据与文件树（提交数、体积、许可证、语言构成、README/SETUP/docs 原文）；Langfuse 官方文档 `.md` 直读（decision-models、各 provider FAQ、LLM Connections、pricing-self-host）；vLLM/SGLang 文档与 awesome-system-one 清单 | Super-agent 定案「不集成运行时、吸收三机制」；决策模型定案「可集成，限定本地自托管判定器，不作红线/Effect 判据，不进 interactive」。社区声称的 Ollama `/v1/systemone` 能力**未获一手确认**，已标为待 spike 核实，不写进规格 |
| 冲突裁决 | 逐条比对标识义务的三处表述（PRD C1、SKILLS〔S25〕、KB §9.3） | 确认为真实冲突（同义务两实现，且无批准人字段）→ 按用户裁决收紧为平台侧双人登记，落 `labeling_waiver`（TECH〔T83〕）并统一三处措辞 |
| 引用面控制 | 新专项 AI_SECURITY_DESIGN §2 分界表 + 其 §10 去重指针表，逐条声明"本文不定义"的 AI 控制点及其权威出处 | 安全专项只新增平台基线，不复述判定链/出站/密级/CAC/红线；判定链、污点、`data_class`、出站七步、G1–G4 的定义权保持在 TOOLS/SKILLS/EVAL 原位（N141） |
| 遗留 | 跨文档 `§` 引用与编号族的脚本校验本轮未跑全（第十一专项新增 SG 族与 TECH/OPS 新行，引用面扩大） | **第九轮已补跑**（见 §6.10）：编号族存在性全过；查出的残留（`crm_audit` 三处、PRD 版本指针滞后、编号约定缺 SG 段）已修（N146/N149/N151） |

### 6.10 第九轮（v1.9）校验记录

| 校验 | 方法 | 结论 |
|---|---|---|
| 第八轮引文真实性 | dsh 仓库 README + `docs/000-philosophy.md` / `docs/002-authorization.md` 全文直读并逐字比对（含 "Research prototype…not an official DeepSeek product"、"a limit is never bypassed to avoid asking"、三级强度表、admission 三格、Policy 版本化与 resume 重校验、context-only、observe=默认准入档） | **全部属实**；语义差异仅两处且均为我们的适配设计（N144 observe 推广、N145 名单外点名默认），已加精度注而非改结论 |
| 服务化与平台接法 | vLLM 官方文档（structured decisions、engine args、v0.32 release）；Langfuse 官方 changelog（2026-10-13 System One 适配器）与 LLM Connections/自托管文档 | `/v1/systemone`、`--logprobs-mode raw_logprobs`（含「V1 默认但决策读出须显式传参」部署注）、System One 适配器自定义 base URL、`LANGFUSE_LLM_CONNECTION_WHITELISTED_HOST` 均属实 |
| 权重与托管 API | HF 模型卡与公开检索（GEV-26B-Decide/autotrust、GLiNER2.5-Decide/Fastino、H2O-Lightning-4B、Strands Decider 2B、OpenAI Decisions `gpt-6-luna`） | 存在性属实；修正两处（`gemini-decision-1` 无公开产品→删除；Strands 许可 MIT→Apache-2.0）；GEV 为 Gemma-4 衍生，许可可能随 Gemma Terms（N142/N143/N152） |
| 库内一致性（§6.9 遗留补跑） | 编号族 grep（R82–R88 / T77–T85 / O44–O48 / SG1–SG17 / D37–D39 / S32–S33 / K31 / MM42 / E44–E45 / AI70–AI73 全部存在且被多文档解析）；`crm_audit` 残留 grep；PRD/SECURITY/TECH 版本互引比对 | 编号族完整；`crm_audit` 三处残留已修（N146）；PRD 配套行滞后一轮已修（N149）；N141 声称的「编号约定加 SG 族」未执行已补（N151）；本轮新增编号各文档修订表均有着落 |
| 未核实声明登记 | 「72%→21%」「SGLang v0.5.21+」「Clef 含图像」「GLiNER 1B 档」「GEV <0.8 回落阈值」「Ollama `/v1/systemone`」 | 均加证据等级标注并归口 spike；现象有文献支撑（Lu et al. 2022 谱系、Shift-Jev 2026），具体数字以自测为准、不对外引用（N152；其中 SGLang/Ollama 两项随第十轮选型调整整体移除） |

### 6.11 第十轮（v1.10）校验记录

| 校验 | 方法 | 结论 |
|---|---|---|
| 开发引擎事实 | web reader 直读两仓库 README 全文（Neroued/ninfer、Niko1221/Strata） | NInfer：单 RTX 5090、Qwen3.6/3.8-27B 与 35B-A3B 官方权重（NVFP4/groupwise-int）、OpenAI Responses/Chat + Anthropic Messages API、MTP、前缀缓存、Apache-2.0、**个人项目**、无多卡、无 `/v1/systemone`；Strata：Qwen3.8-Flash-Next GGUF、localhost API、一键装、MIT——「开发机自备、不入生产」定位成立 |
| Ollama 清除完整性 | 全库 grep `ollama/Ollama`，区分活口径与历史记录（修订表/变更记录/调研引用保留） | 活口径残留清零：TECH §1 栈/清单/选型表/替换触发、OPS §1.2/拓扑/折算/披露/巡检/SLI/手册、AI_DESIGN 架构图/§8.1/11d/开放问题 24、SECURITY §7.3/§7.4/§9/SG7/§13、TOOLS §1/§6.1/§7.5、KB §4.5、MEMORY §4.9/§6、PRD §9 W2；历史行（T64/O33/O2/AI61/KB 调研引用）按「修订表不改史」保留 |
| 判定器暂缓落位 | grep GEV 与本轮编号（R90/T87/O50/AI75/E47/D41/K32/MM43/SEC11）各落点 | 「规格保留 + 暂缓」在 AI_DESIGN 11d、EVAL E44/E47、TECH registry 置空注、OPS 副本 0、SECURITY 待办 8 重写、PRD 5.7.4/§9/§11-25 六处口径一致 |
| 两国别口径一致性 | 「国外基座暂不引入」与第八轮「可集成」定案的关系 | 分层明确：**协议层定案不变**（可集成、限本地、不作红线，AI71–AI73）；**权重层暂缓**（候选全国外，AI75）——避免「第八轮说可集成、第十轮说不用」的表面矛盾 |
| 本轮自查 | 索引声称与实际落盘比对 | 发现并修复自身欠账：§4.7/变更记录声称的「§6.10 校验记录」标题此前未落盘（本轮补上，含 §6.10/§6.11 两节）——索引先于内容的漂移在本轮即时收口 |

### 6.12 第十一轮（v1.11）校验记录

| 校验 | 方法 | 结论 |
|---|---|---|
| GEV 事实 | ModelScope 模型卡 API 直读（`/api/v1/models/autotrust/GEV-26B-Decide/repo?FilePath=README.md`）+ 检索 | frontmatter 证实：`license: apache-2.0` + `license_link: gemma_4_license`（**基座 Gemma Terms、适配器 Apache-2.0**）、`base_model_relation: adapter`（Gemma-4-26B-A4B-it 基座）、pipeline_tag: text-classification、tags 含 vllm/system-one/adaptive-thinking/noul-choice-score；无官方付费 API（仅 news.guru.so 演示）；ModelScope 有官方镜像与 NVFP4 版 |
| 国内可用性 | ModelScope 镜像存在性 + 生态惯例 | 下载 = ModelScope 直连（无需 VPN）；运行 = 本地 vLLM 零外呼；HF 兜底 hf-mirror——「国外权重在国内网络不可用」的隐含假设不成立，排除依据收敛为许可与国产化口径 |
| 国产候选 | 检索（kev/Chinese Decision/JPT/JEV-9B） | kev（`jaredpalmer/kev`，Qwen3.5/3.8 基座，0.8B/4B/9B）与 Chinese Decision（`yanqiangmiffy/chinese-decision`，Qwen3.5 0.8B/2B，中文优化、GGUF）真实存在、System One 兼容、可自托管；**许可待逐仓库核验**（spike 前置动作，已写入 SECURITY 待办 8）——研究侧结论「Qwen3.5-4B 这类现代 LLM 不微调也是有效决策模型」支持自建蒸馏兜底路径 |
| 两轮拍板一致性 | 第十轮（暂缓）vs 第十一轮（解冻）的编号与文本关系 | 第十轮变更记录与编号族（AI75/E47/T87/O50/SEC11/R90）**保留为历史**；第十一轮以新编号（AI76/E48/T88/O51/SEC12/R91）承载解除与候选替换，并在各处标注「〔AI75〕暂缓已被〔AI76〕解冻」式的指针——避免删改历史造成引用悬空 |
| 解冻落位完整性 | grep「暂缓/置空/副本 0/冻结」残留 | 10+ 处活口径全部回写（AI_DESIGN 11d/开放问题 24、EVAL §6.3.1/§13/§14-7、TECH registry、OPS 决策档、SECURITY §7.4/待办 8、PRD 5.7.4/§9×2/§11-25）；第十轮变更记录中的「暂缓」字样按「修订表不改史」保留 |

### 6.13 第十二轮（v1.12）校验记录

| 校验 | 方法 | 结论 |
|---|---|---|
| kev 一手核实 | GitHub README 全文直读（jaredpalmer/kev） | 关键事实落档：Apache-2.0 全链（含 Qwen 基座）；0.8B/4B/9B（Qwen3.5-Base + rank-16 LoRA + **指针头**）+ 27B（Qwen3.8 全量微调 51GB）；vs Jev：新源准确率 27B 0.851/Jev 0.857、4B 0.838、9B 0.852；**冻结评测 + CI 校验数字（claims.json）**；自带 kev.serve（127.0.0.1+KEV_API_KEY、/permute、/separate）；9B 高置信错误 2.4%（Jev 3.7%）、unknowable 0% 高置信乱答（Jev 9%）；4B H100 6 题 18ms/~101 req/s；微调 $1/次（**默认走 Modal 境外云**——已列禁用）；「换序可改变答案」为官方声明并附测量工具；单人维护（Jared Palmer）+ Kev 1.0 版本化+SHA-256+上代保留 |
| GEV 补充核实 | ModelScope 模型卡 frontmatter + 检索 | language: **en**（中文未声明）；base_model_relation: adapter（**绑定 Gemma-4-26B-A4B，不可换基座**）；家族（JEV-27B/JEV-27B-VL/JEV-9B）分数为自报口径（如 VL 版 Decision Index 69.8）——与 kev 冻结评测**不可直接比**；无官方 GitHub 代码仓、无官方付费 API |
| 载体修正落位 | grep「唯一选型 = vLLM/服务化唯一」 | 活口径已全部改为「载体随权重定」：AI_DESIGN 11d/EVAL §6.3.1/TECH registry（kev-serve/vllm）/OPS（decision-serve）/SECURITY §7.4/PRD §11-25；第十一轮变更记录中的旧表述按「修订表不改史」保留 |
| 出境面封堵 | SECURITY §7.4 检查 | kev Modal 微调默认路径已显式禁用（境外云 GPU），微调改内网 GPU 离线——与 egress-deny、C7/C8 数据出域条款一致 |
### 6.14 第十三轮（v1.13）校验记录

| 校验 | 方法 | 结论 |
|---|---|---|
| 「注册表是否真的不存在」复核 | 全库关键词扫描 `context_window`/`ctx_window`/`supports_streaming`/`model_registry`/`ai_model_endpoint`/`endpoint_id` | 除本轮新增外**零命中**：既无注册表也无字段，确认 N161 成立（不是"我没找到"而是"没有"） |
| 消费方一致性 | 逐个检查谁在读窗口/能力/系数：SKILLS §5.4（60% 基数）、EVAL §6.2（`data_class_max` 属性）、OPS §3.2（系数按档）、AI_DESIGN §8.3（按 model 分层） | 四处均无数据源 → 统一改为引用 `ai_model_endpoint`（S35/E52/T93/O54），并把「按 model 字符串切片」纠正为「按 `endpoint_id` 切片」 |
| 方向性风险自查 | 检查是否存在"为保体验放宽密级"的隐含许可路径 | 找到 1 条（本地打满时的未定义行为）→ 以 PRD 第 11 条 + AI_DESIGN §8.4.2 写死为下界（N166） |
| 门禁触发面 | 对照 EVAL §5.2 G1 清单与实际会影响质量的配置面 | 确认缺四类（路由/端点/系数/embed_profile）→ 补入并要求 G3 同档 baseline 重建（N164） |
| 遗留（未跑） | 十一份文档的 `§` 引用与编号族脚本校验 | **本轮结束时执行**：重点核对新增 SG18、SEC14、AI78–AI84、T90–T96、O53–O58、D42–D45、S35/S36、K33、MM44、E50–E53、R93–R98、N161–N173 是否全部可解析 |

### 6.15 第十四轮（v1.14）校验记录

| 校验 | 方法 | 结论 |
|---|---|---|
| 选型清单 vs 条款 | 逐条把 SECURITY §3–§8、PRD C1–C14、OPS §6.3 的要求映射到 TECH §1.2 组件；对缺失组件做全库关键词扫描（30 余个库名） | **12 项"有条款无组件"**（导出与转换 5、认证 2、密码学 1、预签名 1、供应链工具 3，另有架构断言与限流两处刻意自研）→ 全部补登记并给出契约，N174/N176 成立 |
| 载体与支持矩阵 | GitHub API 读 SGLang 源码路径与 commit（`systemone/{protocol,kev,joint_schema,serving}.py`，`ce66b3a`，2026-10-22，v0.5.21+）；vLLM 官方 *Structured Decisions Models* 支持表；HF API 取 `base_model`/`license`/`language` 标签 | 三条更正：**SGLang 原生承载 kev**（N178）、**Clef 基座即 Qwen 且 Apache-2.0**（N179）、**GEV 仓库许可 apache-2.0 但基座为 Gemma-4**（N180/N177）；vLLM 支持表内无 kev 架构（此前"vLLM 不能承载 kev"表述成立，但"只能 kev.serve"不成立） |
| 窗口与截断 | kev README 权重表：validated context **8,192**（0.8B/4B/9B/27B 同值口径） | 判定器窗口远小于生成档且此前无任何约束 → N182 成立，落 `max_state_tokens`/`state_policy`/`truncated_state_count` |
| 许可证证据 | gh api `license.spdx_id` + PyPI JSON 双源 | `pypdf`/`pyotp`/`python-magic` SPDX 为 NOASSERTION、`docxtpl` LGPL-2.1-only、`LibreOffice` GPL-3.0（wrapper）/MPL-2.0（核心）；据此新增 `license_evidence` 与"NOASSERTION 不得凭印象登记"规则（N177） |
| 未核实项（诚实标注） | 未能一手确认的条目一律标"待核"，不写进规格 | ①`py_webauthn` v0.0.8 版本过低且 PyPI 元数据不完整，passkey 一期**不阻塞**（走 `python-fido2` BSD-3-Clause）；②`boto3` PyPI 元数据本次抓取失败（按已知 Apache-2.0 登记，落地时复核 `license_evidence`）；③Clef 在中文 CRM 语料上的实测分数与 8k 之外的窗口能力未验证；④AnyJev 多次移位的实际吞吐折损系数需 W1 基准 |
| 结构一致性 | 表格列数、`§` 引用（显式别名）、编号族连续性 | 修订完成后执行：11 份文档显式别名引用 0 悬空、编号族连续、表格无断裂（结果见本轮收尾） |
### 6.16 第十五轮（v1.15）校验记录

| 校验 | 方法 | 结论 |
|---|---|---|
| llama.cpp 判定端点是否真实存在 | GitHub API 读 `ggml-org/llama.cpp` PR #29818 与合并状态、支持模型清单（`laya`/`julia-1`/`lev`/`openjev`/`kev`）、`systemone` 相关源码路径与服务器路由 | `/v1/systemone` 原生存在（合并 2026-10-02）；故开发档可在同一协议下复现判定链路，无需为开发环境另建桩 |
| 库内重复行 | 逐表比对 SECURITY §7.4 的组件行，检查同名组件是否多行 | 发现「推理载体」两行（第八轮 SEC15 与第十四轮 T111 各写一次，约束表述不完全一致）→ 第十五轮合并为一条并补齐 501／注册表外不可路由约束。教训入档：**基线表里同名组件出现两行即漂移源**，后续每轮校验须包含「同表同键唯一性」检查 |
| llama.cpp 参数是否可用于开发规格 | README/`--help` 逐项核对：`--models-dir`/`--models-max`/`--models-memory-margin`/`--models-autoload`/`--models-preset`/`--n-cpu-moe`/`--cache-type-k`/`--cache-type-v`/`--embedding`/`--rerank`/`--mmproj`/`--slots`/`--lora`/`--jinja`/`--keep`/`--api-key`/`--host`/`--parallel` | 全部为现有参数，可据此写 preset 与参数基线；**未验证的数值不写入设计**（显存/内存数字标为估算锚点 + 每台机器实测入 dev profile） |
| 开发档旧选型（NInfer/Strata）是否可用 | 仓库元数据与能力面核验：是否提供 `/v1/systemone`、是否多模型常驻、是否有企业支持通道 | 三者皆无 → 降为实验位，不入验收路径与门禁证据链〔T115〕 |
| 精度差异是否影响判定结论 | 对照 vLLM（BF16/FP8 权重 + FP16 KV）、SGLang（kev 指针头原生路径）、llama.cpp（GGUF Q4/Q8 + KV `q8_0`）的数值与 KV 存储口径 | 协议同构但分布不同 → 判定证据必须绑定四元组，开发档结果只作 `smoke`〔T116/AI95/E58〕，并把"`kind=dev` 端点的 run 只能标 G1"写成可机检断言 |
| 开发机预算是否自洽 | 以 24GB VRAM / 64GB RAM 代入公式核算：27B Q4 ≈ 15–17GB 权重 + 32k KV q8_0 ≈ 3–5GB → 独占；9B + 判定档 + embedding + rerank ≈ 12–15GB → 可共存；MoE + `--n-cpu-moe` → VRAM 8–11GB / RAM +20–24GB（64GB 前提下成立） | 组合与 preset 规则成立；单进程多模型（LRU）是唯一能"同时跑多个模型"的形态，多进程在 24GB 上必然 OOM |
| 越界风险与拦截手段 | 检查 llama.cpp 默认监听与鉴权、权重目录加载方式、`--lora` 热加载；对照既有"内网不等于信任"原则（第八轮 N132） | 需要三条硬约束：回环 + `--api-key`、权重登记 + sha256 + preset 版本化、发布前静态扫描 dev 端点引用〔SG23/O72〕；LoRA 变更视同权重变更 |
| 施工图与设计口径 | 反查 `docs/build/BUILD_ARCHITECTURE.md`、`docs/build/BUILD_ITERATIONS.md` 是否跟上了第十/十四/十五轮的载体结论（vLLM 默认 + SGLang 按需、开发档 llama.cpp、`kind=dev` 禁入生产路由） | 两份构建文档此前停在 v0.1：`decision-serve` 被写成需要单独安装的运行时（第十二轮 kev.serve 口径残留），按需服务表也没有开发档载体的边界。已同步为 **v0.2**：更正载体表述、明确 `decision-serve` 仅作服务名（runner = vLLM/SGLang）、新增 llama.cpp 开发机 profile 行与 **ADR-011 证据分离**。**同时登记两处未擅自执行的缺口**：①构建文档引用 `docs/design/**`，而设计文档实际在仓库根目录——目录归位属结构调整，需用户拍板；②`BUILD_TRACEABILITY.md` / `BUILD_DECISIONS.md` 被引用但不存在，构建文档不得虚构其内容，缺口留待补建 |
| 跨文档一致性 | 对 TECH/AI_DESIGN/EVAL/SECURITY/OPS/PRD 六份同步版本指针、编号族（T114–T117 / AI94–AI96 / E58 / SEC17 / SG23 / O70–O72 / R106–R109 / N189–N192）与新增小节互引做 grep 校验 | 本轮改动互引闭合；生产承载边界（vLLM + SGLang）未被稀释，llama.cpp 仅出现在开发档语境与边界表中 |

变更记录：v1.15（2026-11-18）**第十五轮：开发档推理载体、单卡预算与评测证据边界**——新增 §1 第十五轮结论、§3.16（N189–N192）、§4.13 改动索引、§5 外部结论 22–23、§6.16 校验记录，并补齐第十四轮的编号族映射（此前 §编号 行缺 N174–N188 的落点）。核查方式：GitHub API（llama.cpp PR #29818 与 `systemone` 服务器路由、README 参数逐项、NInfer/Strata 仓库元数据）、vLLM/SGLang 官方文档（权重与 KV 精度口径）。三项结论：①**llama.cpp 有原生 `/v1/systemone`**（合并 2026-10-02，支持 `laya`/`julia-1`/`lev`/`openjev`/`kev`），是单卡 24GB 上唯一能同时承载生成/判定/嵌入/重排/多模态的载体，故定为**开发档主载体**，NInfer/Strata 降为实验位（无判定端点、个人项目）〔T114/T115/R106〕；②**开发档此前无可执行规格**——新增 `TECH §1.2quater`（预算公式 + 七档权重表 + `nova-dev` preset + 参数基线 + 开发/生产边界表）与 `OPS §1.4 开发机推理形态`，并把"同时跑多个模型"定案为**单进程多模型 LRU**（多进程在 24GB 上必然 OOM）〔O70/T117〕；③**量化与 KV 精度必须进入判定器证据口径**——同权重在 vLLM（BF16/FP8 + FP16 KV）/SGLang/llama.cpp（GGUF + KV `q8_0`）上分布不同，故证据绑定「载体 × 权重 × 量化 × KV 精度」四元组，开发档结果一律 `evidence_tier=smoke`，并把"`kind=dev` 端点的 run 只能标 G1"写成可机检断言〔T116/AI95/E58/R107〕；同时补开发机安全基线（回环 + `--api-key`、权重 sha256、preset 版本化、禁止 `kind=dev` 进生产路由，OPS 发布前扫描拦截）〔SG23/SEC17/O72〕。
变更记录：v1.14（2026-11-18）**第十四轮：组件补齐、推理载体更正与架构形态决策**——新增 §3.15（N174–N188）、§4.12 改动索引、§5 外部结论 19–21、§6.15 校验记录。核查方式：GitHub API（含 SGLang `srt/entrypoints/systemone/{protocol,kev,joint_schema,serving}.py` 与 commit `ce66b3a`）、HF API（`base_model`/`license`/`language` 标签）、vLLM 与 SGLang 官方文档、PyPI 元数据。三项更正：①**SGLang 撤销"全线移除"**——它上游已原生承载 kev 指针头，故"唯一 vLLM"反而逼出 `kev.serve` 第二运行时，改为载体池（vLLM 默认 + SGLang 按需，判据由 `ai_model_endpoint.serving`/`systemone_adapter` 固定）；②**Clef 不再按"国外系"排除**——`Cloudflare/clef-flash` 基座是 `Qwen/Qwen3.5-9B`、Apache-2.0、vLLM 与 SGLang 两侧原生支持，与 `Cloudflare/clef`（基座 Qwen3.8-27B）一并列为主候选；③**GEV 排除理由改精确**——不是网络、也不是"不能上 vLLM"，而是语言标签无 `zh`、<0.8 置信时 50/50 折叠思考分布使阈值语义不可复现、自评分口径不可横比、且许可须按基座（Gemma-4 条款）判定。同时补齐 12 项"有条款无组件"的缺项（导出与标识链 5、认证 2、密码学 1、预签名 1、供应链工具 3），并把"是否先建 AI 中台"定案写入 TECH §1.6（结论：不先建，契约冻结 + 按需外抽）。

变更记录：v1.13（2026-11-18）**第十三轮：模型调用与切换语义**——新增 §3.14（N161–N173）、§4.11 改动索引、§6.14 校验记录、§5 外部结论 17–18。触发点是用户提问「现有设计对模型调用怎么说明、如何支持本地/云端调用与切换」：结论是主干（路由表 + fallback + 折算系数 + 密级×档位矩阵 + 按 model 分层归因）成立，但**缺一张模型能力注册表**，导致 CAC 的窗口预算、fallback 合法性、SLA 断言全部无数据源；同时「仅本地」未被写成下界、模型侧变更不在门禁触发面内。落点：AI_DESIGN §8.4（AI78–AI86）、TECH（T90–T96）、TOOLS（D42–D45）、SKILLS（S35/S36）、KB（K33）、MEMORY（MM44）、EVAL（E50–E53）、SECURITY（SG18/SG19、SEC14）、OPS（O53–O60）、PRD（R93–R98）。

变更记录：v1.12（2026-11-18）**第十二轮：判定器选型对比入档与载体修正**——新增 §3.13（N159–N160 + GEV 家族补充核实）、§4.10 索引、§6.13 校验。核心：①AI_DESIGN §11 11d-附注新增 **GEV vs kev 十维对比表**（一手核实：GEV 中文未声明 language:en、绑定 Gemma-4 基座不可换、家族自报分数与 kev 冻结评测不可直接比；kev 全链 Apache、内置 /permute 与冻结评测、null 判别优、可自训续命、4B 单卡 101 req/s）；②**服务化载体修正**——kev 指针头架构 vLLM 不能承载，用自带 kev.serve（OPS 服务名改 decision-serve、TECH 枚举改 kev-serve/vllm）；③**Modal 微调路径禁用**（kev 默认微调走境外云 GPU=数据出境面，改内网离线）。
变更记录：v1.11（2026-11-18）**第十一轮：判定器候选国产化（用户拍板第二次）**——新增 §3.12（N157–N158，含 GEV 深入核实结论：国内网络可用——ModelScope 官方镜像含 NVFP4、本地零外呼；形态 = Gemma-4 基座 LoRA 适配器；无官方付费 API；排除依据更正为 Gemma Terms 许可 + 国产替代成熟）、§4.9 索引、§6.12 校验记录。判定器解冻：候选改为 kev（Qwen3.5 基座 0.8B/4B/9B）/Chinese Decision（0.8B/2B 中文优化）及 JPT/JEV-9B 备选，W2 试点与判据恢复，协议与治理框架零改动；第十轮暂缓记录保留为历史。
变更记录：v1.10（2026-11-18）**第十轮：推理栈对齐与判定器暂缓（用户拍板）**——新增 §3.11（N153–N156）与 §4.8 索引、§6.11 校验记录。三项拍板落稿：①本地开发 = NInfer/Strata（经仓库直读核验，均个人项目、OpenAI 兼容 API、无 `/v1/systemone`，不入生产清单）、生产 = vLLM + TEI，**Ollama 全线移除**（活口径清零，历史行保留）；②SGLang 移除（生产唯一推理面 = vLLM，`decision_model_registry.serving` 收窄为 vllm）；③**判定器暂缓**——decide 权重候选全部国外基座/厂商（GEV=Gemma-4、Clef/GLiNER/H2O/Strands），按国内模型口径暂不引入；`decision.*` 协议与治理框架保留（第八轮「可集成」定案在协议层不变），W2 试点与判据冻结，fallback 链（轻量 LLM→规则+建议卡）为当前生效路径，触发条件 = 国内权重或自研蒸馏。
变更记录：v1.9（2026-11-18）**第九轮：第八轮落稿的社区核验与一致性收尾**——新增 §3.10（N142–N152）与 §3.10.1 核验方法、§4.7 索引、§6.10 校验记录（补跑 §6.9 遗留的编号族校验）；§4 编号约定补 SG 族与「指针优先于复述」条款（N151 欠账）。核验结论：第八轮对 dsh-superagent-prototype 的全部引文经仓库原文逐字比对**属实**，两个集成定案（super-agent 不集成运行时、决策模型限本地判定器）**维持不变**；本轮修正：`gemini-decision-1`（无公开产品，删）、Strands Decider 许可（MIT→Apache-2.0）、observe/admission 的语义精度注、`crm_audit` 废止名回潮三处、MFA W1 判据与 30 天宽限的互斥、SECURITY §13 与 PRD §9 的波次脱钩、PRD 配套版本指针滞后、SECURITY 两处表格破损。
变更记录：v1.8（2026-11-17）**第八轮：平台安全基线 + Agent 集成复核**——新增 §3.9（N126–N141，含 §3.9.1 两个集成定案）、§4.6 改动索引、§5 外部结论 13–16、§6.9 校验记录。产出第十一专项 `AI_SECURITY_DESIGN.md`（〔SG1〕–〔SG17〕）：十份文档对 AI 侧安全覆盖极密，但平台自身基线（MFA/会话/限流/响应头/移动加固/预签名/内部服务认证/密钥分层/备份可恢复/审计防篡改/泄露通知/漏洞与渗透）关键词零命中，判为 P0 两条（N127 身份强度是所有双签设计的前提、N128 API 基线与限流缺位）。两个集成问题定案：**DeepSeek Super-agent 不集成运行时代码、吸收三项设计**（触发强度三级、渠道准入表、`observe` 零副作用档）；**决策模型（System One / GEV 类）可以集成**，但限定为本地自托管判定器、不作红线与 Effect 判据、不进 interactive、外部托管 API 默认禁用、权重与版本必须登记校验。
变更记录：v1.7（2026-11-17）**第七轮跨轮残留一致性收尾**——新增 §3.8（N116–N125）、§4.5 索引与 §6.8 校验记录；修正版本指针、两个悬空表（`agent_memory_event`/`ai_eval_audit`）、已审 KB chunk 的 trust_level（2→3）、`memory.retrieve/search` 与 kill switch 命名、Mem0 配置骨架、Redis/MinIO 旧名、OPS Pro 配额算术。无新增功能/权限/波次。
变更记录：v1.6（2026-11-17）——补第六轮多用户记忆框架选型变更索引（§4.4，R81/T73–T75/AI66–AI68/O41–O42/MM32–MM40），不新增 N。
变更记录：v1.5（2026-11-17）**第五轮技术选型与开源合规专项评审**——新增 §3.7（N96–N115，二十条）、§4.3 改动索引与 §6.7 校验记录（含社区资料核验来源）；§1 增第五轮摘要。核心结论：前三轮补机制、第四轮补断点，本轮补“装什么/什么许可/怎么调”——TECH §1 从一行栈扩为选型唯一事实源（T60–T72），OPS 服务清单补 vLLM/TEI/PaddleOCR/FunASR/OpenBao（O31–O40），AI_DESIGN 增五专项实现栈（AI56–AI65），五份专项各增实现级技术栈章（K25–K30 / MM26–MM31 / S27–S31 / D31–D36 / E37–E42），PRD 增开源红线与 APP/地图/推送定案（R77–R80）。
变更记录：v1.4（2026-11-17）**第四轮全量十文档深读评审**——新增 §3.6（N64–N95，三十二条）与 §4.2 改动索引；§5 已定案项标注；§6.6 校验记录。方法：四路并行全文通读（PRD / TECH+OPS / AI_DESIGN+EVAL / 四专项交叉）+ 全部 P0/P1 逐条人工核验原文 + 跨组数字自查；视角扩展到产品自洽 / 算术可复核 / SLO 可验证。核心结论：前三轮补齐了「机制」，本轮抓出机制写完之后的残留断点——2 条 P0（PRD 治理等级分裂 N64、TECH 集团视图通道自相矛盾 N69），P1 主体为合规口径互斥（N65）、定价算术错误（N75）、机制与契约脱节（N73/N83）、评测自证失效（N85）、词表最后一档缺口（N92）；并按用户拍板完成约 25 条开放问题的定案收敛。
变更记录：v1.0（2026-11-17）初版，N1–N23 问题清单与改动索引。
变更记录：v1.3（2026-11-17）**第三轮五专项全局交叉评审**——新增 §3.5（N44–N63，二十条）与 §4.1 改动索引（五份专项 + TECH/AI_DESIGN/PRD 回写）。核心结论：单份文档质量高，但跨文档存在三类**实现级**歧义——①共用原语定义冲突（主体令牌闭包、`p:x`、四层交集）；②同一表两份 DDL（`ai_skill`、`ai_run_context`、`kb_search_log`/`kb_qa_log`）与引用不存在的表名（`ai_skill_version`、`eval_annotation`）；③安全不变式在边界处断开（污点只按工具身份、L4 缺 Z7/Z8 脱敏、overlay 失效回落默认）。其中 N44/N45/N46/N48/N50 为 P0，均不需要新增功能，只需把已写下的机制接上。
变更记录：v1.2（2026-11-17）**第二轮评测专项评审**——新增 §3.4（N24–N43，二十条）与第五份专项 `AI_EVAL_DESIGN.md`（〔E1〕–〔E20〕）；§4 改动索引改为「文档 × 轮次」两段式（八份上游文档的第二轮回写逐项列明）；§5 外部结论新增 8–12 项；§6 编号约定补评测口径的唯一定义处。核心结论：评测此前是「一个章节」而不是「一套系统」，其中 N25/N26/N34/N37 四条 P0 的共同后果是**门禁可以被合法通过而系统实际不安全**。
变更记录：v1.1（2026-11-17）收尾自检——新增 §6；术语统一（`acl_epoch`、`labeling`、四层交集）；错位指针修正（`TOOLS §6.1/§8.2` 等）；改动索引 ID 区间按定稿重写；波次口径统一并补〔S13〕〔K14〕；`§` 引用与编号族经脚本校验通过。

