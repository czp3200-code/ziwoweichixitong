# I1 Review 6 — 原始审计追踪矩阵

状态：设计映射，不是实现通过证明。所有测试均 NOT_TESTED，除原始材料缺失明确标 UNKNOWN。

## 第一轮 P0 全量映射

| 原始项 | 审计缺陷 | Review 6 条款 | 测试 | 当前状态 |
|---|---|---|---|---|
| P0-1 | 路径穿越/ADS/大小写/尾随点 | §10–11 | T-P0-01、T-WIN-01 | NOT_TESTED；写门待批准 |
| P0-2 | symlink/Junction/TOCTOU | §11 | T-P0-02、T-WIN-01 | NOT_TESTED；TOCTOU残余边界明示 |
| P0-3 | 状态校验必须在锁内 | §3、§9、§12 | T-P0-03、T-LOCK-01 | NOT_TESTED |
| P0-4 | pending 复活/恢复授权 | §2、§9 | T-P0-04、T-P1-01 | 设计删除 pending；实现 NOT_TESTED |
| P0-5 | operation_id 提交前持久化/崩溃重试 | §2、§9 | T-P0-05、T-R3、T-R5 | NOT_TESTED |
| P0-6 | ID 唯一性/引用完整性 | §5–6 | T-P0-06、T-SEM-01 | NOT_TESTED |
| P0-7 | 事后失效/选择性结算 | §3、§8 | T-P0-07、T-M4-03 | 第一刀不计分；NOT_TESTED |
| P0-8 | 回填预测/时间资格 | §8、§13 | T-P0-08 | BLOCKED_BY_DESIGN（无评分） |
| P0-9 | 字段权威/主体冒充 | §4、§13 | T-P0-09 | NOT_TESTED |
| P0-10 | correction_seq/指纹矛盾 | §4、§7、§9 | T-P0-10、T-R6 | 设计删除双序；NOT_TESTED |
| P0-11 | 纠错改 outcome/无证据 | §6.4、§14–15 | T-P0-11、T-R2 | 设计删除可执行纠错；NOT_TESTED |

## 第一轮 P1 全量映射

| 原始项 | 原始问题 | Review 6 条款 | 测试 | 状态 |
|---|---|---|---|---|
| P1-1 | 撕裂写/尾帧恢复 | §9 | T-P1-01 | NOT_TESTED |
| P1-2 | 哈希链、比特翻转、尾部截断/删除 | §9 | T-P1-02 | 本地同时回滚锚点 RESIDUAL_RISK |
| P1-3 | 锁类型、Windows 语义、TTL | §12 | T-P1-03、T-LOCK-02 | NOT_TESTED |
| P1-4 | seq 重复/回退/空洞/复用 | §9 | T-P1-04 | NOT_TESTED |
| P1-5 | canonical JSON 数值/Unicode/重复键/数组顺序 | §7 | T-P1-05、T-CANON-01..06 | NOT_TESTED |
| P1-6 | registry/SCHEMA 首写竞态、半成品 | §5、§10 | T-P1-06、T-SEM-02 | NOT_TESTED |
| P1-7 | ECE 分箱事后操纵 | §8 | T-P1-07、T-SCORE-01 | BLOCKED_BY_DESIGN；无评分输出 |
| P1-8 | confidence/outcome 语义、重复刷样本 | §6、§8 | T-P1-08、T-SCORE-01 | BLOCKED_BY_DESIGN |
| P1-9 | 时钟回拨/时间格式/deadline | §6.1、§13 | T-P1-09 | NOT_TESTED |
| P1-10 | 只读快照中途读到半行 | §12、§15 | T-P1-10、T-READ-01 | NOT_TESTED |
| P1-11 | correction_seq 与 stream_seq 双序 | §4、§9 | T-P1-11、T-R6 | correction_seq 删除；NOT_TESTED |
| P1-12 | fsync/Windows目录语义 | §9 | T-P1-12 | NOT_TESTED；平台能力不足须 BLOCKED |

## 第一轮 P2 全量映射

| 原始项 | 原始报告内容 | Review 6 条款 | 测试 | 状态 |
|---|---|---|---|---|
| P2-1 | T-PRED-026 缺号；T-PRED-001–025 正文缺失 | §16；测试矩阵 G | T-P2-01 | UNKNOWN：旧定义仍需从仓库恢复 |
| P2-2 | 四种事件 payload Schema 缺失 | §6；附带 event-schema-v2 | T-P2-02 | NOT_TESTED |
| P2-3 | event_id 格式/熵未要求 | §4、§14 | T-P2-03 | NOT_TESTED |
| P2-4 | 写门与 evidence_refs 交互未定义 | §10–11、§15 | T-P2-04 | NOT_TESTED |
| P2-5 | quarantine 位置/权限/保留未定义 | §9–10、§15 | T-P2-05 | NOT_TESTED |

## Review 5 第四轮 M1–M4 与 R1–R6

| 项 | Review 5 反例 | Review 6 处置 | 测试 | 状态 |
|---|---|---|---|---|
| M1 | payload semantic_slot、重复键、registry 治理缺失、同义绕过、窗口规范化缺失 | semantic_slot 仅 envelope；严格 payload Schema；版本化 registry/equivalence_group；UTC 微秒窗口 | R6-M1-01..05 | NOT_TESTED |
| M2 | correction 白名单可升级 verification/source/result_known_at；proposed_value 无 Schema；错误码冲突 | 删除可执行纠错；仅纯注记；无 VERIFIED 类型；唯一 E502/E001 | R6-M2-01..04 | NOT_TESTED |
| M3 | idempotency.log 不在布局/白名单；帧格式歧义；Schema 拒绝不入账；跨日志顺序；撕裂无恢复 | 删除独立账本；成功/拒绝同一日志；operation_id 全阶段入账；单帧、单日志恢复 | R6-M3-01..07 | NOT_TESTED |
| M4 | SETTLED/EXPIRED 仍在状态机/schema/error code；手工观察状态归属不清 | 第一刀删除结算/过期计分状态；manual observation 不改 REGISTERED；可多条追加 | R6-M4-01..03 | NOT_TESTED |
| R1 | 日志/registry/checkpoint/diagnostics 白名单冲突 | 唯一日志；全部文件逐项列入精确布局 | T-R1 | NOT_TESTED |
| R2 | correction 升级 VERIFIED/source | 删除可执行纠错与升级字段 | T-R2 | NOT_TESTED |
| R3 | Schema 拒绝不入账，同 ID 可换合法请求 | 可解析 operation_id 的拒绝必须同日志持久化 | T-R3 | NOT_TESTED |
| R4 | CORRECTION_DECIDED 任意状态 | 删除该事件/转换 | T-R4 | NOT_TESTED |
| R5 | idempotency.log 撕裂冻结 | 删除独立账本，拒绝帧纳入唯一日志恢复 | T-R5 | NOT_TESTED |
| R6 | 帧头/payload 双份 seq/hash | 帧头唯一存储权威；payload 不含 seq/prev hash | T-R6 | NOT_TESTED |

## 未关闭事项与明确边界

1. `T-PRED-001–025` 原文未包含在第一轮 PDF，不能声称继承；需从原仓库恢复。
2. 第一轮 P0/P1/P2 均未通过实现攻击测试；本矩阵只是设计映射。
3. Windows Junction/ADS/尾随点/大小写与句柄级 TOCTOU 仍 NOT_TESTED。
4. 同权限管理员同时回滚本地日志与 manifest 的攻击无法由纯本地方案可靠检测，RESIDUAL_RISK。
5. 语义等价 registry 治理降低同义绕过，但无法自动证明所有自然语言等价，RESIDUAL_RISK。
6. 写门修复待志鹏批准；I1 第一刀 HOLD；I5 HOLD；未获签署不得实施。
