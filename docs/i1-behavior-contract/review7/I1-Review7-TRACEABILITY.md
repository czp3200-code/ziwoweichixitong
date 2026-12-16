# I1 Review7 — 追踪与裁决矩阵

| 来源/审计项 | Review7 处置 | 对应条款/测试 | 状态语义 |
|---|---|---|---|
|---|---|---|---|
| 第一刀出发点声明 | 明确 I1 用于可追溯经验积累，不用于评价/排名/控制 Nora；保护既有身份、自主性、自我维持与进化 | R7-0A；R7-0A-01 | 顶层设计约束；非运行时能力声明 |
| 第一刀只登记不计分 | 明确全局无结算、无评分、无命中/未命中、无分母；评分能力保持 BLOCKED | R7-0A；R7-0A-02；R7-S5-05 | 独立硬约束；评分 NOT_ENABLED |
| S1 scanner 转义键绕过 | 明确 JSON escape 解码、根级成员、NFC 比较、重复键计数及非最终 E004 | R7-S1；R7-S1-01..07 | 设计修订；运行时 NOT_TESTED |
| S2 frame_sha256 双权威 | 删除 JSON frame_sha256，仅保留物理帧尾 frame_hash；定义 SHA256(header||canonical bytes) | R7-S2；R7-S2-01..04 | schema 已修订；实现 NOT_TESTED |
| S2 拒绝 payload 冲突 | operation_id 只在 envelope，rejection payload 不重复 | R7-S2；R7-S2-03 | schema 已修订 |
| S3 拒绝风暴 | 明确接受日志增长/可用性残余风险，不加限速/配额/轮转 | R7-S3；R7-S3-01 | RESIDUAL_RISK / ACCEPTED_BY_SCOPE |
| S4 E700/E900 重叠 | E700 只读诊断；E900 隔离写唯一主码 | R7-S4；R7-S4-01..02 | 设计修订 |
| S4 E003 不可执行 | 限定为客户端 outbox 本地自检，不是服务端错误码 | R7-S4；R7-S4-03 | 设计修订 |
| S4 E105/E106 顺序 | prediction_id 冲突 E105 优先 semantic_slot E106 | R7-S4；R7-S4-04 | 设计修订 |
| S4 annotation/quarantine | 隔离时注记也拒绝 E900；target_event_id 必须指向已验证日志事件 | R7-S4；R7-S4-05..06 | 设计修订 |
| S5 registry authority | caller payload 禁止 registry_versions/hashes；服务端锁内快照写入 envelope | R7-S5；R7-S5-01..02 | schema/设计修订；实现 NOT_TESTED |
| S5 deadline generation | system scheduler、system actor/source、业务键去重、服务端 operation_id | R7-S5；R7-S5-03..05 | 设计补全；实现 NOT_TESTED |
| S5 report/diagnostic paths | 固定目录/扩展名/命名模板，调用方无路径控制权 | R7-S5；R7-S5-06..07 | 设计补全；实现 NOT_TESTED |
| T-PRED-001–025 | 按志鹏裁决豁免继承；新矩阵覆盖同等攻击面；旧测试不冒称 PASS | R7-0；Review7 matrix | WAIVED_BY_DECISION；非测试通过 |
| 三门循环 | 签署、写门批准、实施验收独立 | R7-0 | 签署不要求未授权实现测试 |
| 写门修复 | 已裁决提交 e49bbfc；Windows 穿越/Junction 结果按项目报告记载 | R7-0 | WRITE_GATE_APPROVAL 按志鹏裁决通过 |
| I1 第一刀 | 等待契约签署与后续实施授权/验收 | R7-0 | HOLD |
| I5 | 不在本轮范围 | R7-0 | HOLD |

## Envelope 权威边界

事件 envelope 是事件身份、主体/来源、业务对象引用及服务端生成元数据的唯一逻辑权威；payload 只承载该事件允许的业务内容，不得重复或覆盖 envelope 字段。物理帧头对 stream_seq/prev_hash 有最终存储权威，帧尾 32-byte frame_hash 对帧摘要有最终权威；解码器可将这些物理字段注入只读 envelope 视图，但不得序列化回 canonical event bytes。request_sha256 与 payload_sha256 分别只摘要原始请求字节和 canonical payload bytes。见 R7-S2 与 schema 顶层 `$comment`。

## 证据边界

本矩阵证明的是文档追踪关系，不证明运行时实现。Review6 原始 T-PRED-001–025 定义缺失仍作为历史事实保留；治理豁免不等于恢复原测试正文或重新执行。写门提交与测试结论来自项目裁决/报告，不由本次文档编辑独立复测。
