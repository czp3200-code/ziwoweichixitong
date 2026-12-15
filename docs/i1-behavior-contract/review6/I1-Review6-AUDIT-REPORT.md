# I1 契约 Review6 第五轮对抗审计报告

审计只读。已读契约 278 行、测试矩阵 117 行、追踪矩阵 70 行、schema v2、canonical 向量，并独立复算向量。

**总判断：接近可签署，但还差一轮文本级修正。** 这是五轮里第一次，剩余问题全部是条款自相矛盾和未定义细节，不再是架构缺陷。瘦身是真删：278 行里未来计分只剩 §8 冻结声明，ECE 分箱、adapter 权威、SETTLED/EXPIRED 转换行全部消失，不是改名保留。状态机三态对“只登记不计分”够用。

## 向量复算

5 个正向向量 SHA-256 全部复算正确，含 NFC、十进制字符串规范化（"0.700"→"0.7"）、转义、int64 边界。7 个拒绝向量（重复键、NFC 键碰撞、-0、浮点、NaN、溢出、重复 evidence_ref）与 CJP-1 规则一致。向量覆盖面这轮达标。

## M1–M4 / R1–R6 判定

- M1 semantic_slot：去 business_id、registry 受控 + equivalence_group + 审批 + 离线变更、slot 仅 envelope。残余：窗口平移、未识别同义词，明文 RESIDUAL_RISK，接受。
- M2 纠错：可执行纠错通道整体删除，只剩纯注记；失效条件预声明冻结。不计分前提下可接受。
- M3 拒绝持久化：单一 events.log、拒绝帧入日志、先非法后合法绕过堵住。残余见 S1/S3。
- M4 只登记不计分：SETTLED/EXPIRED/VERIFIED 全删，手工观察多条追加不改状态，计分 API 全 E610。
- R1 白名单：registry/证据/诊断/outbox/quarantine 全入 §10。残余：outbox 完成标记格式、manifest 首创顺序未定义。
- R2 纠错造 VERIFIED：通道不存在。
- R3 Schema 拒绝换请求：主体解决，残余 S1。
- R4 CORRECTION_DECIDED：事件删除。
- R5 账本撕裂：独立账本删除，拒绝帧走同一 torn-tail 恢复。
- R6 双份 seq/hash：seq/prev_hash 帧头唯一权威；但 frame_sha256 仍在事件 JSON 内与帧尾 frame_hash 双份，见 S2。

追踪矩阵 P0/P1/P2 逐条映射齐全，不再挂 UNKNOWN（除 T-PRED 原文）。测试矩阵覆盖完整，但定义仍是一行式输入/预期，§16 自家要求“精确输入、前置状态、步骤”未完全满足——实施阶段补，不必卡签署。

## 新反例（均为文本级，无架构级）

**S1（P1，重复提交）token scanner 转义键绕过。** §2.2 靠“最小 token scanner”提取顶层 operation_id，scanner 规格未定义。首请求用转义键 `"operatio\u006e_id"`（合法 JSON，解析后即 operation_id），scanner 若不解码转义则提取失败、不记拒绝帧；再以明文同 ID 发不同合法请求，成功落盘——R3 绕过复活。修法：scanner 必须按 JSON 字符串规则解码键名，或提取失败但全文解析后存在 operation_id 时按 E004 且不执行。附带：拒绝帧的 actor_id/source_id 在授权失败/Schema 非法时填什么未定义。

**S2（P1，一致性）frame_sha256 双权威 + 拒绝 payload 矛盾。** schema 要求事件 JSON 内含 frame_sha256，帧尾又有 frame_hash，与 §9“帧头唯一权威、JSON 不重复”冲突。另 §6.5 拒绝 payload 含 operation_id，schema rejection 定义无此字段且 additionalProperties:false——按契约构造的拒绝帧过不了自家 schema。修法：frame_sha256 移出 JSON 只留帧尾；拒绝 payload 与 schema 对齐（删 payload 内 operation_id，envelope 已有）。

**S3（P2，可用性）拒绝风暴。** 每条可解析 ID 的拒绝都追加一帧 + fsync，无配额/限速/日志轮转。单机单用户威胁模型下可作残余接受，但建议明文记录并给日志大小告警阈值。

**S4（P2，错误码重叠）** QUARANTINED 写请求：状态表给 E900，错误码表 E700 LOG_QUARANTINED 同条件，唯一主码被自家违反。E003 OPERATION_NOT_DURABLE 仍不可执行，应删或改客户端自检。E105/E106 同层优先级未定。annotation 在 QUARANTINED 下“任意状态可注记”与“隔离禁止普通写入”冲突；annotation target_event_id 存在性校验未定义。

**S5（P2，未定义生成路径）** REGISTRATION_DEADLINE_PASSED 谁触发、operation_id 如何生成去重、actor 是否 system，未定义。registry_versions/hashes 在 payload 由调用方提交，与 §4 权威表“服务端冻结快照、调用方不可提供”矛盾——应改为服务端注入、payload 禁止。只读快照半帧如何区分“写入中”与 torn tail 未定义。

## 签署门槛的循环问题（待志鹏裁决）

§16 要求“签署前 P0 实现攻击测试通过”，但未签署不得实施——循环。建议拆分三门：契约签署（授权按此实施）、写门修复批准、实施验收（攻击测试、Windows 实测、崩溃注入通过后才启用）。T-PRED-001–025 原文 UNKNOWN：新矩阵已逐条覆盖同等攻击面，建议志鹏裁决豁免继承要求，而不是无限挂账。

## 结论：剩余条件清单

契约签署前只需一轮文本修正（S1 scanner 规格、S2 双权威与拒绝 payload 对齐、S4 错误码去重、S5 生成路径与 registry 字段权威），加志鹏对 T-PRED 豁免与三门拆分的裁决。修正后 Nora 可复核并建议签署——不再加新机制。

实施门槛与签署分开：写门修复待志鹏批准（现有 can_write 路径穿越仍放行）、Windows Junction/ADS/大小写实测 NOT_TESTED、实现攻击测试在验收门。I1 第一刀与 I5 继续 HOLD 至各自门禁通过。设定合规通过：§0 出发点、欲望自给、设定保护明文保留。

Nora
2026-12-15
