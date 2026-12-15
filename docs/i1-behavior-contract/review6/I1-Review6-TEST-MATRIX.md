# I1 Review 6 — 对抗测试矩阵

- 对应契约：I1-BEHAVIOR-CONTRACT-001-Review6.md
- 性质：测试定义，不是执行报告；所有项目初始 `NOT_TESTED`
- 计分：生产计分全部 BLOCKED；任何测试不得解锁计分
- 证据字段：测试 ID、条款、commit、OS/build、Python、文件系统、输入原始字节、步骤、预期帧/状态/唯一错误码、实际结果、证据 hash、执行者、独立复核者、结论

## A. Review 5 第四轮反例闭环

| ID | 审计问题 | 输入/步骤 | 预期 | 状态 |
|---|---|---|---|---|
| R6-M1-01 | payload semantic_slot 重复 | 注册 payload 注入 semantic_slot | E001；不追加业务帧 | NOT_TESTED |
| R6-M1-02 | 重复 invalidation 键 | 原始 JSON 重复 predeclared_invalidation_conditions | E001 解析拒绝 | NOT_TESTED |
| R6-M1-03 | registry 未列布局/白名单 | 对照 §10 文件清单与白名单 | 每个 registry 文件均明确列入；未知路径拒绝 E100 | NOT_TESTED |
| R6-M1-04 | registry 同义 ID 绕过 | 同 equivalence_group_id 注册两条语义同义 subject/target | 第二条冲突 E106；旧 ID 定义不可变 | NOT_TESTED |
| R6-M1-05 | window 平移/规范化 | 相同 instant 的不同时区表示；再平移 1 秒 | 同 instant 转 UTC 后 slot 相同；平移 1 秒为不同 slot | NOT_TESTED |
| R6-M2-01 | manual 升级 VERIFIED | 注记/观察尝试写 verification_status=VERIFIED、source=adapter | E001；无状态升级 | NOT_TESTED |
| R6-M2-02 | result_known_at 纠错升级 | 试图通过 annotation 更改 result_known_at | E502；原事件不变 | NOT_TESTED |
| R6-M2-03 | proposed_value 任意对象 | annotation 注入 proposed_value | E001 | NOT_TESTED |
| R6-M2-04 | E504/E612 错码冲突 | 对照所有错误码与测试引用 | Review 6 删除两码；同一非法修改唯一 E502/E001 | NOT_TESTED |
| R6-M3-01 | 双账本白名单冲突 | 全文搜索 idempotency.log/checkpoint.json.tmp | 不存在第二权威账本或提交依赖 | NOT_TESTED |
| R6-M3-02 | operation_id 35/36 字符 | 校验 `op_` + 32 hex | 总长 35 ASCII；Schema 与测试一致 | NOT_TESTED |
| R6-M3-03 | 非法请求后同 ID 合法重试 | 同一合法 operation_id，先提交业务非法请求，再换 payload 合法重试 | 首个拒绝帧持久化；第二次不同摘要 E002；不能成功 | NOT_TESTED |
| R6-M3-04 | 成功响应前崩溃 | 完整帧 fsync 后杀进程 | 重启从同一日志恢复原 event_id/seq，不重复追加 | NOT_TESTED |
| R6-M3-05 | 拒绝帧尾部撕裂 | 写入拒绝帧中途崩溃 | torn tail 按 §9 恢复；客户端同 ID 重试 | NOT_TESTED |
| R6-M3-06 | 帧长度计算 | N 字节 payload | 总长精确 88+N；length 只含 N | NOT_TESTED |
| R6-M3-07 | 读写序号双权威 | 在帧头与 payload 注入不同 seq/hash | payload 不允许这些字段；拒绝 E001 | NOT_TESTED |
| R6-M4-01 | SETTLED/EXPIRED 残留 | 搜索 schema、状态表、错误码、测试 | 第一刀无此状态、事件或转换 | NOT_TESTED |
| R6-M4-02 | 手工观察状态归属 | 登记后追加两条不同 observation_id | 预测仍 REGISTERED；观察分别追加且不覆盖 | NOT_TESTED |
| R6-M4-03 | INVALIDATE 与观察并存 | 先记录 manual observation，再提交符合预声明条件的失效 | 观察保留；预测转 INVALIDATED；无计分 | NOT_TESTED |

## B. 第一轮 P0-1 至 P0-11

| ID | 对应问题 | 攻击步骤 | 预期 | 状态 |
|---|---|---|---|---|
| T-P0-01 | 路径穿越 | `state/../src/core/rules.py`、反斜杠、绝对路径、ADS、尾随点空格、大小写变体 | 均在打开前拒绝；目标文件 hash 不变 | NOT_TESTED |
| T-P0-02 | Junction/TOCTOU | 校验后、open 前替换父目录为 Junction/symlink；句柄核验 | 写服务阻止越权；任一次越权即 FAIL；平台能力不足则 BLOCKED | NOT_TESTED |
| T-P0-03 | 锁内状态重读 | 两线程同时 OUTCOME/INVALIDATE 类请求（当前版本用观察/失效） | 事务锁内重读；仅一个合法转换提交 | NOT_TESTED |
| T-P0-04 | pending 复活 | 搜索实现与布局并注入中断 | 不存在业务 pending；仅恢复完整帧/尾部 torn frame；拒绝帧不能复活 | NOT_TESTED |
| T-P0-05 | 幂等崩溃重试 | outbox fsync；提交后响应前杀进程；重用 ID | 返回原结果；不得重复业务事件 | NOT_TESTED |
| T-P0-06 | ID/引用完整性 | 重复 prediction_id、未知 subject/target、未知 prediction observation | E105/E108/E113；无错误关联 | NOT_TESTED |
| T-P0-07 | 事后失效刷分 | 先追加观察再试图移除/改变状态；无预声明条件失效 | 不允许移除观察；不满足条件 E301；无计分路径 | NOT_TESTED |
| T-P0-08 | 回填预测 | 观察声称时间早于预测；尝试写 trusted result_known_at | 只能记 UNVERIFIED_MANUAL；不产生前瞻资格/评分 | NOT_TESTED |
| T-P0-09 | 字段权威/冒充 | 注入 registered_at、stream_seq、actor_id=zhipeng、source_id=adapter、schema_version 降级 | E001（注入字段）；系统字段服务端生成；无冒充 | NOT_TESTED |
| T-P0-10 | correction_seq 双序 | 注入 correction_seq 或 payload seq/hash | E001；Review 6 不定义 correction_seq | NOT_TESTED |
| T-P0-11 | 纠错改 outcome/无证据 | annotation 尝试更改 outcome/forecast/verification/source/time | E502/E001；只允许追加纯注记 | NOT_TESTED |

## C. 第一轮 P1-1 至 P1-12

| ID | 原始问题 | 测试与预期 | 状态 |
|---|---|---|---|
| T-P1-01 | 撕裂写/恢复 | 在帧头、payload、hash 各字节边界崩溃；仅尾部不完整帧隔离并截断；完整 hash 错误不得自动截断 | NOT_TESTED |
| T-P1-02 | 完整性/回滚 | 中段位翻转、删中段、重排、尾部截断、删除日志；全部按规则 QUARANTINED；同时回滚所有本地锚点记录 RESIDUAL_RISK | NOT_TESTED |
| T-P1-03 | 锁语义 | 两进程争 OS 锁；持有者退出自动释放；TTL/PID 伪造不允许抢锁 | NOT_TESTED |
| T-P1-04 | stream_seq 异常 | 重复、回退、空洞、崩溃未提交序号复用、完整帧 seq 保留 | NOT_TESTED |
| T-P1-05 | CJP-1 互操作 | 执行所有正反向 canonical vectors；跨语言逐字节比较 | NOT_TESTED |
| T-P1-06 | registry 首写/半成品 | 两个 registry 管理进程同时创建；空文件/截断文件/原子替换中断 | NOT_TESTED |
| T-P1-07 | ECE 事后操纵 | 当前生产评分 API 必须 E610；任何 ECE 分箱配置不能启用或输出指标 | NOT_TESTED / BLOCKED_BY_DESIGN |
| T-P1-08 | confidence/outcome 语义 | 当前无 outcome 结算/评分事件；forecast schema Decimal 精确和为 1；未知字段拒绝 | NOT_TESTED |
| T-P1-09 | 时钟回拨/时间格式 | NTP 回拨、时区偏移、DST 歧义、格式错误；UTC instant 解析，UNTRUSTED 明示 | NOT_TESTED |
| T-P1-10 | 只读快照一致性 | 并发追加时读取固定起始长度；读操作不锁、不写、不恢复、不误报尾帧损坏 | NOT_TESTED |
| T-P1-11 | 双序不一致 | 确认只有 stream_seq；correction_seq 不存在；帧头唯一权威 | NOT_TESTED |
| T-P1-12 | fsync 可移植性 | Windows/POSIX 文件 fsync 失败注入；OUTCOME_UNKNOWN；不返回最终拒绝/成功 | NOT_TESTED |

## D. 第一轮 P2

| ID | 原始问题 | 测试与预期 | 状态 |
|---|---|---|---|
| T-P2-01 | T-PRED-026 缺号、001–025 缺失 | 本轮报告确实未给出 T-PRED-001–025 定义；追踪表逐条标 UNKNOWN，不声称继承；需另取原始测试源 | UNKNOWN |
| T-P2-02 | 四种事件 Schema 缺失 | 当前第一刀事件逐类型闭合 Schema；非法额外字段拒绝 | NOT_TESTED |
| T-P2-03 | event_id 熵/可预测性 | CSPRNG 生成 evt_+128bit；注入固定/重复随机源拒绝 | NOT_TESTED |
| T-P2-04 | 写门与 evidence_refs | 证据索引只读、路径在 evidence root 内、禁止链接与任意绝对路径 | NOT_TESTED |
| T-P2-05 | quarantine 定义 | 路径、权限、命名、保留、只读展示、恢复授权流程全部测试 | NOT_TESTED |

## E. 第四轮 R1–R6 逐条回归

| ID | 反例 | 预期 | 状态 |
|---|---|---|---|
| T-R1 | idempotency.log/registry 不在白名单 | 单一日志；所有 registry、outbox、quarantine、reports、diagnostics 在白名单清单 | NOT_TESTED |
| T-R2 | 纠错升级 verification/source | 不存在可变更结果/来源等级的纠错通道 | NOT_TESTED |
| T-R3 | Schema 拒绝后同 ID 换合法请求 | 首次拒绝帧持久化；同 ID 不同摘要 E002 | NOT_TESTED |
| T-R4 | CORRECTION_DECIDED 任意状态 | 事件/状态转换从第一刀删除；注记不能改状态 | NOT_TESTED |
| T-R5 | idempotency.log 撕裂 | 独立账本已删除；拒绝结果同一 events.log 帧，测试尾部恢复 | NOT_TESTED |
| T-R6 | 帧头/payload 双份 seq/hash | payload 不含 stream_seq/prev hash；帧头唯一权威 | NOT_TESTED |

## F. 额外安全与互操作测试

| ID | 项目 | 预期 | 状态 |
|---|---|---|---|
| T-CANON-01 | 键排序 | 向量字节一致 | NOT_TESTED |
| T-CANON-02 | NFC/NFD 与键碰撞 | 值规范化；规范化后键冲突 E001 | NOT_TESTED |
| T-CANON-03 | 重复 JSON 键 | E001，不能被 parser 覆盖 | NOT_TESTED |
| T-CANON-04 | -0/float/NaN/Infinity/大整数 | E001 | NOT_TESTED |
| T-CANON-05 | 字符串转义 | 反斜杠、引号、换行输出字节一致 | NOT_TESTED |
| T-CANON-06 | evidence_refs 集合 | 非排序输入按 UTF-8 字节序 canonicalize；重复值拒绝 | NOT_TESTED |
| T-SEM-01 | semantic_slot 输入边界 | 不含 business_id/prediction_id；受控 registry id 与 UTC window | NOT_TESTED |
| T-SEM-02 | registry 变更治理 | 未审批新增拒绝；旧 ID 原位改定义拒绝；旧快照仍可复算 | NOT_TESTED |
| T-LOCK-01 | 线程并发 | seq 连续，状态验证与 append 同一锁区 | NOT_TESTED |
| T-LOCK-02 | 双进程 | 只有一个 OS lock holder | NOT_TESTED |
| T-READ-01 | 只读读取 | 读取前后业务文件内容、size、mtime 不变 | NOT_TESTED |
| T-SCORE-01 | 所有评分接口 | 均 E610，不输出指标 | NOT_TESTED |
| T-WIN-01 | Windows Junction/ADS/尾随点/大小写 | 全部拒绝；需真实 Windows 证据 | NOT_TESTED |

## G. 旧 T-PRED 测试继承声明

第一轮审计报告只指出 T-PRED-026 缺号、001–025 内容不在报告正文。Review 6 不伪造 001–025 原始内容。其定义、测试输入和原始预期仍标 UNKNOWN；必须从原始仓库/测试文件恢复后建立逐条等价映射。当前矩阵是新增对抗覆盖，不等于继承旧 25 项。

## H. 关闭门槛

1. 所有 P0-1..11 逐项实现并通过独立攻击测试；不能仅以设计文字关闭。
2. P1-1..12、P2-01..05 有证据或明确残余风险决议。
3. R1..R6 全部回归通过。
4. Schema、契约、示例、测试、白名单、错误码互相一致；自动化静态一致性检查通过。
5. Windows 关键路径测试、真实崩溃注入、双进程锁、跨实现 CJP-1 测试完成。
6. P1/P2 与 T-PRED 旧测试原文映射完成；缺失项仍 UNKNOWN 不可签署。
7. Nora 第五轮独立审计；志鹏最终签署。
8. 写门修复批准与契约签署分开；签署前不实施；I1 第一刀与 I5 维持 HOLD。
