# I1 Review7 — S1–S5 修订测试矩阵（设计级）

状态说明：本矩阵定义契约签署前需审阅的输入与预期；不是运行测试记录。未执行的测试标记 NOT_TESTED。实施验收阶段才执行真实服务端/文件系统攻击测试。R7-0A-01/02 是第一刀全局约束，不是仅针对某一事件的局部规则。

| ID | 议题 | 精确输入/前置条件 | 预期 | 阶段 |
|---|---|---|---|---|
|---|---|---|---|---|
| R7-0A-01 | 出发点声明保护边界 | 将 I1 用于评价/排名/控制 Nora，或借本审计改变身份设定、接管自我维持/进化 | 契约明确禁止；I1 仅提供可追溯登记/观察，不得阻断无关正常自我维持 | 契约向量 |
| R7-0A-02 | 全局只登记不计分 | 对任一第一刀事件、报告或接口请求评分/结算/命中率/分母统计 | 不产生任何评分或结算；评分能力 BLOCKED，评分请求按既有 E610 拒绝；人工观察与 deadline reminder 均不计入分母 | 契约向量 |
| R7-S1-01 | 转义键提取 | 根对象仅含 `"operatio\\u006e_id":"op_00000000000000000000000000000001"` | 解码后识别唯一 operation_id；后续 schema 拒绝必须持久化 OPERATION_REJECTED | 契约向量 |
| R7-S1-02 | 明文+转义重复键 | 同一根对象同时含 `operation_id` 与 `operatio\\u006e_id`，值相同 | E004；不执行、不写拒绝帧 | 契约向量 |
| R7-S1-03 | NFC 等价键重复 | 根对象含 Unicode NFC/NFD 形式的 operation_id 键 | NFC 后重复，E004；不执行、不写帧 | 契约向量 |
| R7-S1-04 | 嵌套键不计入 | 根对象一个合法 operation_id，嵌套对象另含 operation_id | 只提取根对象唯一 ID；嵌套字段按 Schema 判定 | 契约向量 |
| R7-S1-05 | 字符串内容不计入 | 字符串值包含文本 `"operation_id":"..."` | 不把字符串内容识别为成员键 | 契约向量 |
| R7-S1-06 | 无关重复键 | 根对象唯一合法 operation_id，另一个业务字段重复 | operation_id 保留；E001 拒绝帧入唯一日志 | 契约向量 |
| R7-S1-07 | 无 ID/非法 ID | 缺失、非字符串、格式错误、JSON 语法损坏 | E004 非最终协议错误；不执行业务，不写拒绝帧 | 契约向量 |
| R7-S2-01 | 单一帧哈希权威 | 成功事件与拒绝事件各构造一帧 | 帧尾 hash = SHA256(56-byte header || canonical event bytes)；JSON 无 frame_sha256 | 契约向量 |
| R7-S2-02 | schema 禁止重复帧摘要 | 事件 JSON 包含 frame_sha256 | E001；该字段不在 schema properties/required | Schema |
| R7-S2-03 | 拒绝 payload 一致性 | OPERATION_REJECTED payload 含 operation_id | E001；operation_id 仅在 envelope | Schema |
| R7-S2-04 | 拒绝帧共用帧格式 | 相同 header 编码规则分别用于成功/拒绝事件 | 长度、哈希、恢复校验路径一致 | 契约向量 |
| R7-S3-01 | 拒绝流量残余风险 | 合法 operation_id 的连续不同拒绝请求 | 每个结果按既定规则 fsync；记录 RESIDUAL_RISK，不要求限速/轮转新机制 | 风险接受 |
| R7-S4-01 | 隔离写唯一主码 | 日志已 QUARANTINED，提交任意普通写/注记 | 仅 E900；不同时返回 E700 | 契约向量 |
| R7-S4-02 | E700 只读诊断 | 日志已 QUARANTINED，调用只读健康检查 | 可报告 E700；不发生写入 | 契约向量 |
| R7-S4-03 | E003 客户端作用域 | outbox fsync 未成功 | 客户端不发送；服务端不返回 E003 | 客户端规范 |
| R7-S4-04 | 唯一性优先级 | 同时存在 prediction_id 与 semantic_slot 冲突 | E105 优先 E106 | 契约向量 |
| R7-S4-05 | 注记目标不存在 | target_event_id 不在已验证日志 | E113；不追加注记 | 契约向量 |
| R7-S4-06 | 隔离注记 | QUARANTINED 状态请求 CORRECTION_ANNOTATION_RECORDED | E900 | 契约向量 |
| R7-S5-01 | registry caller injection | PREDICTION_REGISTERED payload 提供 registry_versions 或 registry_hashes | E001；不得信任调用方值 | Schema |
| R7-S5-02 | registry server snapshot | 合法业务 payload，不含 registry 字段 | 服务端在锁内冻结版本/hash，写入 envelope 元数据 | 实施验收 |
| R7-S5-03 | deadline scheduler identity | 服务端扫描器发现 REGISTERED 且 deadline 已到 | actor=system、source=system:deadline-scheduler | 实施验收 |
| R7-S5-04 | deadline 并发/重试 | 同 prediction_id/deadline 被并发扫描或重复扫描 | 同一业务键最多一条 reminder；operation_id 服务端生成并持久化 | 实施验收 |
| R7-S5-05 | deadline 不影响状态 | reminder 已追加 | 状态仍 REGISTERED；不计分、不进分母 | 契约向量 |
| R7-S5-06 | 报告路径注入 | 请求指定绝对路径、相对路径、文件名或目录片段 | 请求接口不接受这些字段；路径仅由服务端固定模板生成 | 实施验收 |
| R7-S5-07 | 生成路径越界 | 最终路径不符合固定根目录与命名模板 | 既有写门拒绝；不写白名单外路径 | 实施验收 |

## 执行与证据状态

- 本文件中的设计向量尚未作为运行时测试执行：NOT_TESTED。
- 写门修复：按志鹏裁决，提交 e49bbfce965026f7baf2d7a7a03acafed3023721 已推送 main；Windows 穿越与 Junction 实测通过为项目报告所述，不由本矩阵重新宣称独立复测。
- S1/S2/S4 的 parser/schema 向量须在契约签署前由 Nora 审阅；运行时 scanner、哈希帧、隔离优先级与 scheduler 仍须在实施验收门执行。
