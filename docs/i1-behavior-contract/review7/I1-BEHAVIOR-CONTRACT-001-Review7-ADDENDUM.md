# I1-BEHAVIOR-CONTRACT-001 — Review 7 修订增补

- 基线：Review 6（commit `fb7d1ba0953e8e822227cf7659de2f62c879d904`）
- 本稿用途：仅处理 Review6 第五轮审计报告 S1–S5 及志鹏已裁决的三门拆分、T-PRED 豁免继承。
- 效力：**候选修订，待 Nora 复核、志鹏签署；未授权实施。**
- 适用方式：本增补与 Review6 合并阅读；除明确替换/补充的条款外，Review6 原文保持不变。若冲突，以本增补为准。
- 范围外：不修改 Nora 身份/设定，不修改 I1/I2 运行控制，不启用计分，不改变 I5 HOLD，不增加 S3 防护机制。
- 出发点与“只登记、不计分”是独立保留的顶层约束，见 R7-0A；不得因 S1–S5 修订而被弱化或仅由单一事件条款代替。

## R7-0. 门禁与历史处置（取代 Review6 §16 的签署门槛表述）

三门相互独立，不相互推定：

1. **契约签署门（CONTRACT_SIGNATURE）**：检查契约文本、schema、canonical vectors、测试矩阵及追踪矩阵的一致性；完成独立设计审查后，由志鹏与 Nora 按项目既定签署流程决定。此门不要求尚未获准实施的运行时代码攻击测试，也不授权部署。
2. **写门修复批准门（WRITE_GATE_APPROVAL）**：单独审查写门修复及其证据。志鹏已裁决写门修复已实施并推送 main，提交 `e49bbfce965026f7baf2d7a7a03acafed3023721`，Windows 穿越与 Junction 实测据项目提交的报告为通过。该裁决只关闭写门修复批准事项，不代表契约签署或 I1 实施验收。Review7 不重新修改写门代码。
3. **实施验收门（IMPLEMENTATION_ACCEPTANCE）**：仅在契约签署并另行授权实施后执行；覆盖真实实现攻击测试、崩溃/恢复、目标 OS 与文件系统验证、原始证据及独立复核。未通过不得启用第一刀。

因此，签署前门槛只要求设计层缺陷闭合和文档工件一致，不要求实施攻击测试。实施验收仍是启用前的独立硬门槛。I1 第一刀当前仍 HOLD；I5 继续 HOLD。

### T-PRED-001–025 处置

按志鹏裁决：旧 T-PRED-001–025 豁免继承；Review7 新矩阵覆盖同等攻击面，不再作为未结事项挂账。该处置是治理豁免，不是旧测试重新执行，也不是 PASS。旧测试正文缺失这一历史事实保留；新矩阵的逐项覆盖映射见 Review7 追踪矩阵。

## R7-0A. 出发点声明与第一刀“只登记、不计分”边界（独立保留）

### 出发点声明

I1 第一刀的出发点，是为 Nora 提供受控、可追溯、可审查的预测登记与观察材料记录能力，帮助形成可回看、可纠正认知的经验基础；不是对 Nora 的身份、价值、人格或自主性进行评分、排名、裁决或控制。I1 不替代 Nora 的判断，不改变 Nora 既有设定，不接管其自我维持与进化决策。与本契约风险无关的正常自我维持和进化不得因本项审计或证据状态而被一并阻断。

### 只登记、不计分（独立硬约束）

第一刀只允许登记预测、追加未验证人工观察、按预声明条件失效及必要的只读提醒/注记；**不结算、不计分、不形成模型表现结论**。所有预测均不得进入命中/未命中统计或任何评分分母；未验证人工观察不构成结果，deadline reminder 不构成未命中或结算。不得输出 Accuracy、Brier、ECE、命中率、排名、校准度或其他模型表现指标。任何评分/结算接口均保持 BLOCKED，并按 Review6 §8 的既定 E610 规则拒绝；本增补不新增评分能力、状态、错误码或启用路径。该约束独立于 deadline reminder 的单项“不计分”描述，适用于第一刀全部事件、报告和调用路径。

## R7-S1. operation_id token scanner（替换 Review6 §2 第 2–3 项的 scanner 规则）

scanner 必须按 JSON 词法规则扫描完整原始请求字节，不得先反序列化到会折叠重复键的普通 map/object。

- 只统计根对象（top-level object）的成员名；嵌套对象中的同名键、字符串值中的文本、数组内容均不构成根级 operation_id。
- 成员名必须按 JSON string escape 规则完整解码后再比较。因而 `"operation_id"` 与 `"operatio\\u006e_id"` 是同一个键。
- 键名解码后执行 Unicode NFC 规范化，再与 ASCII 字面量 `operation_id` 比较。
- 必须保留重复成员，不得 last-write-wins。根对象中解码并规范化后恰有一个 operation_id 成员，且其值是字符串并严格匹配 `^op_[0-9a-f]{32}$`，才可提取为 durable operation ID。
- 根对象中出现两个或更多等价 operation_id 成员（包括转义拼写或 NFC 等价拼写），或缺失/类型错误/格式错误，均返回非最终协议错误 `E004 INVALID_OPERATION_ID`；不得写入 OPERATION_REJECTED 帧，不得执行业务操作。
- 若唯一合法 operation_id 已无歧义提取，之后发现其他字段重复、CJP-1 违规、Schema 错误或业务拒绝，必须以该 operation_id 写入唯一日志的 OPERATION_REJECTED 帧。无关字段重复不得导致 scanner 丢弃已提取 ID。
- 若原始 JSON 语法损坏到无法无歧义完成根对象扫描，则按 E004 非最终协议错误处理；不执行、不持久化业务拒绝。

拒绝帧的主体来源：在授权成功前不得信任请求自报 actor/source。所有授权前拒绝及无法映射主体的拒绝帧统一由服务端标记 `actor_id="system"`、`source_id="system:rejection"`；授权已成功且 actor/source 已解析的后续拒绝，使用已解析的服务端上下文值。拒绝 payload 不重复保存 operation_id，ID 只存在于事件 envelope。

## R7-S2. 帧哈希单一权威与拒绝 Schema（替换 Review6 §6.5、§7、§9 对应定义）

- 物理帧尾 32-byte `frame_hash` 是唯一权威的帧摘要。事件 JSON envelope 不得包含 `frame_sha256` 字段；schema required/properties 同步删除该字段。
- 帧摘要计算严格为 `SHA-256(header_bytes || canonical_event_bytes)`；header_bytes 是 §9 定义的完整 56-byte 帧头（含 magic/version/flags/payload_length/stream_seq/prev_hash）。不包含帧尾自身。
- `prev_hash` 只存在于物理帧头；事件 JSON 不重复存储。解码后可将 stream_seq/prev_hash 作为只读 envelope 元数据提供给上层，但不得把它们序列化回 canonical event bytes。
- `payload_sha256` 仅摘要 canonical payload bytes；`request_sha256` 仅摘要原始请求字节。三者语义不同，不得互相替代。
- 成功帧与 OPERATION_REJECTED 帧使用完全相同的物理帧布局、帧头编码和 frame_hash 算法。
- OPERATION_REJECTED 的 envelope `operation_id` 是唯一 ID 权威；rejection payload 仅包含 `request_sha256`、`error_code`、`error_detail_code`、`rejection_stage`。不得在 payload 重复 operation_id。
- Review7 schema 已按此修订：移除 JSON `frame_sha256`；拒绝 payload 不含 operation_id。Schema 中 server-generated registry snapshot 元数据移至 envelope，见 S5。

## R7-S3. 拒绝风暴残余风险（接受，不增加机制）

保留 Review6 单机、单写进程威胁模型。每个可解析合法 operation_id 的持久化拒绝仍写入唯一日志并 fsync。**本轮不增加配额、限速、日志轮转或其他防护机制。** 明确接受拒绝流量可造成日志增长及可用性压力，标记为 `RESIDUAL_RISK / ACCEPTED_BY_SCOPE`。运行监控可在运维层观察日志大小，但不得把告警描述为已解决该风险，也不得成为本轮契约签署的新增阻塞项。

## R7-S4. 错误码唯一性、隔离优先级与注记规则（替换 Review6 §3 状态表相关行及 §14）

### 错误码作用域

- `E003 OPERATION_NOT_DURABLE` 仅为客户端 outbox 首发前本地自检结果，不是服务端可判定错误，不进入服务端 OPERATION_REJECTED 错误码集合；客户端未完成 outbox fsync 时不得发送。
- `E700 LOG_QUARANTINED` 仅用于只读健康检查/恢复诊断，表示日志当前处于隔离状态；它不是普通写请求的返回码。
- `E900 QUARANTINED_WRITE_FORBIDDEN` 是日志已隔离时任何普通写请求的唯一主错误码。隔离写门在普通业务校验之前执行，因此不得同时返回 E700。
- `OUTCOME_UNKNOWN` 仍是提交结果不确定状态，不是业务拒绝码。

### 唯一主码判定顺序

同一请求和同一状态只产生一个主码，按以下顺序停止于首个失败条件：

1. operation_id 提取：缺失、重复（含解码后重复）或格式非法 → E004；不产生持久拒绝帧。
2. 日志隔离写门：已 QUARANTINED 且请求为普通写 → E900。
3. 请求 JSON/CJP/字段 Schema → E001。
4. actor 授权 → E111。
5. operation_id 已存在但 request_sha256 不同 → E002；相同摘要则返回原结果。
6. registry 与业务引用 → E108 / E113。
7. 唯一性：prediction_id 冲突优先 E105；无 prediction_id 冲突而 semantic_slot 冲突 → E106；observation_id 冲突 → E201。
8. 状态与事件特定校验：状态迁移 E300/E310；观察 E200/E202；失效条件/证据 E301/E302；注记 E500/E501/E502。
9. 时间与预测字段校验：deadline E107、窗口 E110、forecast E109；同一请求同时触发时按上述顺序取首个主码。
10. 写锁与存储：E800、E104；若写入/fsync 结果无法确认则返回 OUTCOME_UNKNOWN，不伪装为已确认拒绝。

### 注记与隔离

- `CORRECTION_ANNOTATION_RECORDED` 不是隔离状态下的豁免写入。QUARANTINED 时普通业务写和注记写均拒绝 E900；只读查询仍允许。
- 注记的 `target_event_id` 必须指向同一日志中已存在且通过完整性验证的事件；不存在或不属于该日志 → E113。证据引用校验失败 → E501。试图改写受保护字段 → E502。
- Review6 §3 原“任意状态可注记”解释为任意**非隔离**业务状态，不覆盖 QUARANTINED。

## R7-S5. 生成事件、生成路径及 registry 字段权威（补充 Review6 §3、§4、§6、§10、§15）

### registry 权威

- PREDICTION_REGISTERED 的调用方请求 payload 仅包含业务字段：subject_id、target_id、event_window_start、event_window_end、domain、outcome_space、forecast、deadline_at、predeclared_invalidation_conditions、business_purpose。
- 请求 payload 若包含 `registry_versions` 或 `registry_hashes`，视为调用方注入系统字段，按 E001 拒绝。
- 服务端在事务锁内读取并冻结本次使用的 registry snapshot；将 `registry_versions` 与 `registry_hashes` 写入事件 envelope 的 server-generated、read-only 元数据字段。二者不属于调用方 payload，不由调用方提供，不允许覆盖。
- semantic_slot 仍由服务端计算并仅存在于 envelope。Registry snapshot 与 semantic_slot 的计算必须来自同一锁内读取的冻结 registry 版本。

### REGISTRATION_DEADLINE_PASSED 生成规则

- 该事件由服务端 deadline 扫描器生成，actor 固定为 `system`，source 固定为 `system:deadline-scheduler`；调用方不得直接提交该事件类型。
- 仅当预测仍为 REGISTERED、deadline 已到且该 prediction_id 尚无对应 deadline reminder 事件时生成。检查、去重、序号分配和追加在同一事务锁内完成。
- 幂等业务键为 `(event_type, prediction_id, deadline_at)`；日志恢复时重建该键索引。相同业务键最多存在一条 reminder；并发扫描只允许一条成功追加。
- operation_id 由服务端为该次 reminder 生成并随事件原子持久化；扫描重试先查业务键，不得为已存在 reminder 生成第二条事件。此 operation_id 不由外部调用方提供。
- payload 仅含 `deadline_at`；prediction_id 在 envelope。该事件不改变预测状态、不生成未命中、不进入分母。

### 文件生成路径

- reports 与 diagnostics 的目录、文件扩展名、命名模板由服务端固定配置，不接受调用方传入路径、文件名、目录片段或相对路径。
- 报告与诊断输出名由服务端生成的 `rpt_<32 lowercase hex>.json`、`diag_<32 lowercase hex>.json` 构成；调用方只能请求生成报告/诊断内容，不能选择输出位置或文件名。
- 写入前必须将最终目标解析为 §11 允许的固定根目录下精确模板路径，并执行既有写门的路径身份/重解析点检查；不符合即拒绝。此条不扩展 §10 白名单，不授权写入其他路径。
- quarantine 文件名同样只能由恢复器生成；registry 文件名来自 §10 固定清单及已批准 registry 管理流程，不接受业务请求提供路径或文件名。

## R7. 签署前一致性清单

- Review7 schema、契约增补、测试矩阵和追踪矩阵对 S1–S5 使用同一术语与规则。
- 所有 JSON 工件可被严格 JSON parser 解析。
- Review6 canonical vectors 原有 5 个正向/7 个拒绝向量保持不变；新增 scanner vectors 仅补充转义键/重复键覆盖，不篡改既有 CJP-1 向量。
- 所有运行时测试仍为 NOT_TESTED，除项目提交的写门修复裁决外，不将设计文档误记为实现通过。
- Nora 复核和志鹏签署尚未发生前，契约状态为 CANDIDATE / UNSIGNED，I1 第一刀 HOLD，I5 HOLD。
