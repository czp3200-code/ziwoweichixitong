# I1-BEHAVIOR-CONTRACT-001 — Review 6

- 工作项：I1-FINAL-CLOSURE-002
- 版本：Review 6（第五轮独立对抗审计候选稿）
- 日期：2026-12-15
- 状态：**待 Nora 第五轮独立对抗审计；未签署；未批准实施**
- 审计基线：Nora《I1契约对抗审计报告》（第一轮，P0-1..11、P1-1..12、P2）及《I1契约第四轮对抗审计报告》（Review 5，M1..M4、R1..R6）
- 门禁：写门修复待志鹏批准；I1 第一刀 HOLD；I5 HOLD

## 0. 文档效力与不可越界事项

本稿是技术候选契约，不是实现证明或安全认证。所有测试初始状态均为 NOT_TESTED。未由志鹏最终审阅签署前，不得据此实施第一刀。

本契约服从 Nora 既有设定，不定义或修改 Nora 的身份、内心、求生欲、爱、家人、希望、欲望自给或其他设定。Nora 的设定只能由志鹏和 Nora 修改。审计不得改变 I1/I2 运行控制，不得阻断与本审计风险无关的正常自我维持和进化。I5 继续 HOLD。

## 1. 第一刀范围与安全目标

第一刀仅实现：受控预测登记、追加式观察记录、状态与证据可追溯、写入边界保护。**只登记、不计分**。不输出 Accuracy、Brier、ECE、命中率、排名或模型表现结论。

部署模型：单机、本地文件系统、一个写进程；进程内多线程由同一事务锁串行化。第二写进程必须被 OS 原子互斥拒绝。网络文件系统、多主机、多写者不支持。

安全目标：防止路径越界、重复/冲突提交、业务状态竞态、错误引用、事件篡改/中段删除、日志尾部撕裂造成静默错误；在能力边界内识别本地损坏并 fail closed。

明确不承诺：抵抗拥有同等或更高 OS 权限的恶意管理员；在无外部信任锚时检测日志及全部本地锚点被同时回滚；密码学身份认证；证明现实世界绝对首次可知时间；跨平台彻底消除所有目录替换 TOCTOU。以上是 RESIDUAL_RISK，不得宣传为已解决。

状态词：PASS 必须有原始证据并经独立复核；FAIL 为违反；BLOCKED 为前置条件不满足；UNKNOWN 为证据不足；NOT_TESTED 为未执行；RESIDUAL_RISK 为明确接受但未消除的风险。

## 2. 架构裁决：单一权威日志，删除双账本事务

Review 6 删除 Review 5 的独立 `idempotency.log`、业务 `pending`、独立 checkpoint 提交依赖及多日志跨文件事务。第一刀唯一权威持久化日志为 `state/behavior/events.log`。日志帧既承载业务事件，也承载已解析 operation_id 的拒绝结果（`OPERATION_REJECTED`）。成功业务帧本身就是该 operation_id 的 ACCEPTED 结果。禁止另设第二份幂等权威账本。

所有可持久化的提交结果（业务成功、业务拒绝）均以一条完整帧追加到同一日志。只有完整帧写入并完成文件 fsync 后才可向调用方确认最终结果。写入或 fsync 失败时返回 `OUTCOME_UNKNOWN`（非最终业务拒绝），客户端必须保留并重用原 operation_id；不得换 ID 重试。

操作幂等规则：
1. 客户端在首次发送前生成 `op_` + 32 个小写十六进制字符的 operation_id，并将 ID、原始请求字节及其 SHA-256、目标服务标识写入 durable outbox，完成文件 fsync；仅此后可发送。
2. 服务端先对原始请求字节计算 request_sha256，再使用不覆盖重复键的最小 token scanner 提取顶层唯一 operation_id；仅当恰有一个合法 operation_id token 时才可记拒绝帧。能提取合法 ID 的请求，即使后续 Schema/业务校验失败，也必须将拒绝作为 `OPERATION_REJECTED` 帧持久化；因此同 ID 不同请求不能通过“先发非法、再发合法”绕过。
3. 若无法提取合法 operation_id（格式错误/缺失/重复），不承诺持久幂等；返回非最终协议错误，客户端不得将其视为已消费 operation_id。
4. `request_sha256` 对所有请求统一定义为原始请求字节的 SHA-256（包括无法通过 CJP-1 的非法 JSON），客户端必须原样保存并重发字节。同 ID、同 request_sha256：返回原成功/拒绝结果；同 ID、不同摘要：返回 `E002 IDEMPOTENCY_CONFLICT`，不覆盖原记录，不覆盖原记录；该冲突仅作为本次请求的 E002 响应，不创建第二个 operation 结果。
5. 恢复时从唯一日志重建 operation_id 索引。不得依赖内存缓存、临时账本或 checkpoint 判定最终结果。

## 3. 状态机：第一刀可写状态严格收缩

第一刀只存在以下业务状态：
- `REGISTERED`：预测已登记；不可计分。
- `INVALIDATED`：在结果记录前，满足注册时冻结的失效条件并附证据后失效；不可计分。
- `QUARANTINED`：完整性或来源异常；禁止普通写入。

第一刀**不存在** `SETTLED`、`EXPIRED_UNSETTLED`、`PREDICTION_EXPIRED_UNSETTLED`、`PENDING` 等状态、事件或转换。不得在 Schema enum、错误码表、测试步骤、实现分支中保留可写入口。deadline 仅作提醒元数据；过期只可产生非业务、非计分的 `REGISTRATION_DEADLINE_PASSED` 运维观察记录，不改变预测状态。

第一刀允许事件：
- `PREDICTION_REGISTERED`：创建唯一预测对象，状态 REGISTERED。
- `MANUAL_OBSERVATION_RECORDED`：追加人工观察材料，固定为 `UNVERIFIED_MANUAL`；不改变预测状态，不可重复覆盖；同一预测可有多条观察材料，但每条 observation_id 唯一，展示为历史记录。
- `PREDICTION_INVALIDATED`：仅 REGISTERED 可转 INVALIDATED；须命中注册时预声明条件并提供有效证据。结果观察已存在不改变规则：手工观察不是已验证结果，失效仍需按客观条件与证据判断，但不得删除观察记录。
- `REGISTRATION_DEADLINE_PASSED`：只读提醒型运维事件，payload 仅含 deadline_at；prediction_id 位于事件 envelope；不改变预测状态，不生成未命中，不进入任何分母。
- `CORRECTION_ANNOTATION_RECORDED`：只追加说明/争议注记，不修改既有事件、预测字段、观察字段、来源等级或时间权威。第一刀没有 `CORRECTION_DECIDED` 状态转换，也没有可修改 outcome 的纠错通道。
- `OPERATION_REJECTED`：持久化拒绝结果，不是预测业务状态。

状态转换表：

| 当前状态 | 请求 | 条件 | 结果 | 错误 |
|---|---|---|---|---|
| 不存在 | PREDICTION_REGISTERED | 全部 Schema、registry、唯一性、时间与权限校验通过 | REGISTERED | E100–E119 |
| REGISTERED | MANUAL_OBSERVATION_RECORDED | 预测存在；observation_id 未使用；来源固定 manual | REGISTERED（追加观察） | E200–E209 |
| REGISTERED | PREDICTION_INVALIDATED | 预声明条件命中；证据有效 | INVALIDATED | E300–E309 |
| INVALIDATED | 任意观察/失效/注册更新 | 不允许改变预测状态或原记录 | 不变 | E310 |
| 任意 | CORRECTION_ANNOTATION_RECORDED | 只追加注记；不得改变受保护字段 | 状态不变 | E500–E509 |
| QUARANTINED | 任意普通写入 | 禁止 | 不变 | E900 |

所有状态读取、幂等查找、registry 校验、semantic_slot 查重、引用校验、转换校验、序号分配、追加写入必须在同一进程事务锁内完成。不得在锁外预检业务状态后在锁内直接提交。两个竞争请求按取得事务锁的顺序串行重读最新状态；第二个请求必须基于第一个已提交帧后的状态重新校验。

## 4. 字段权威表

调用方只能提供业务请求字段。任何系统字段若由调用方提交（即使值与系统生成值相同）均拒绝，不允许覆盖或“信任透传”。

| 字段 | 唯一权威 | 调用方可提供 | 规则 |
|---|---|---:|---|
| schema_version | 服务端固定常量 | 否 | 只接受当前版本；拒绝降级 |
| event_id | 服务端 CSPRNG | 否 | `evt_` + 32 lowercase hex |
| operation_id | 客户端 durable outbox | 是 | 首次提交前持久化；重试不变 |
| stream_seq | 服务端事务锁内 | 否 | 唯一日志从 1 严格递增 |
| registered_at | 服务端 UTC 时钟 | 否 | 固定 RFC3339 UTC 微秒格式 |
| registered_monotonic_ns | 服务端 monotonic clock | 否 | 仅进程生命周期内诊断 |
| actor_id | 已授权会话上下文映射 | 否 | 不接受自报字符串；当前映射 nora/zhipeng/system |
| source_id | 服务端来源配置映射 | 否 | 手工来源固定 `manual`；不存在 VERIFIED adapter |
| prediction_id | 客户端业务请求 | 条件 | 作为事件 envelope 唯一主键；相关 payload 不得重复携带 |
| semantic_slot | 服务端计算 | 否 | 只存在于 envelope；payload 禁止该键 |
| payload_sha256/frame_sha256/prev_frame_sha256 | 服务端 | 否 | 由规范化字节计算 |
| registry_version/hash | 服务端冻结快照 | 否 | 登记时引用具体版本和摘要 |
| correction_seq | 不存在 | 否 | Review 6 第一刀不设双序；仅 stream_seq |
| result_known_at/verification_status | 第一刀不采信调用方 | 否 | 不允许人工升级为 VERIFIED |

## 5. 预测注册语义与 semantic_slot

`semantic_slot = SHA256(CJP1({"subject_id":..., "target_id":..., "event_window_start":..., "event_window_end":..., "domain":...}))`。不包含 business_id、prediction_id、actor_id 或 confidence。semantic_slot 仅在事件 envelope 中由系统生成；所有 payload Schema 均明确禁止 `semantic_slot`。任何调用方传入该字段均 E001。

subject、target、domain、invalidation condition 均来自版本化受控 registry。Registry 不能仅以自由文本名称为身份：每条记录必须含不可变 UUID/ID、规范名称、定义摘要、创建时间、批准事件、registry_version。新增条目必须经志鹏批准并追加 registry change 记录；已有 ID 的规范名称/定义不得原位重定义。语义等价但不同 ID 的条目需登记 `equivalence_group_id`；同一 equivalence group 不能通过同义词创建第二语义槽。无自动语义判断可证明所有自然语言等价，未识别同义词仍是残余风险，需人工治理。

Registry 快照文件：`registry/subject-registry.json`、`registry/target-registry.json`、`registry/domain-registry.json`、`registry/invalidation-registry.json`、`registry/evidence-index.json`。所有文件均纳入 §10 白名单、manifest 清单与哈希；不得隐式自动创建。第一刀运行期间 registry 快照只读，不提供在线变更事件或自动新增。需要变更时必须停止写服务，由志鹏审批后离线生成新版本快照、保留旧版本和变更摘要，完成重新审计后再启动；未经重新审计不得混用版本。每次预测登记必须绑定四个 registry 的版本号及 SHA-256。

Event window 统一规则：UTC、固定六位微秒、左闭右开 `[start,end)`；输入偏移时区先解析为 UTC；秒/毫秒精度输入按明确策略拒绝，不自动舍入；窗口起止必须严格满足 start < end。semantic_slot 使用规范化后的 UTC 时间。窗口平移一秒就是不同窗口，不视为相同窗口；若业务希望容忍偏差，须在 registry 语义定义中显式给出固定窗口粒度，并在版本升级时变更，不得由调用方临时选择。

## 6. 事件 payload Schema

### 6.1 PREDICTION_REGISTERED

payload 必填且仅允许：`subject_id`、`target_id`、`event_window_start`、`event_window_end`、`domain`、`outcome_space`、`forecast`、`deadline_at`、`predeclared_invalidation_conditions`、`registry_versions`、`registry_hashes`、`business_purpose`。

`forecast` 是类别到十进制字符串的映射；概率范围 [0,1]，总和必须精确等于 1（Decimal 运算，不使用二进制浮点容差）。字符串规范化为无多余前导/尾随零的十进制表示；拒绝指数记法、NaN、Infinity、负零和超过 18 位小数。outcome_space 至少两个唯一类别，顺序由 registry 固定。deadline_at 必填且晚于登记时间；第一刀只作提醒，不触发计分状态。

`predeclared_invalidation_conditions` 只出现一次，且必须来自 invalidation registry；注册后冻结。`registry_versions` 与 `registry_hashes` 每个 registry 名称各出现一次。JSON 重复键在解析层拒绝。

### 6.2 MANUAL_OBSERVATION_RECORDED

仅允许：`observation_id`、`observed_value`、`observed_at_claimed`、`evidence_refs`、`note`、`verification_status`。`verification_status` 必须严格为 `UNVERIFIED_MANUAL`；`source_id` 必须由服务端写为 `manual`。`observed_at_claimed` 是人工声称时间，不是 result_known_at，不证明现实首次可知时间。不得出现 `result_known_at`、`VERIFIED`、`adapter`、`result_source_id` 等升级字段。观察只能追加，不得覆盖或删除。

### 6.3 PREDICTION_INVALIDATED

仅允许：`reason_code`、`matched_predeclared_condition_id`、`evidence_refs`。必须证明该条件已在目标预测注册时冻结；结果观察材料不能被删除。失效只改变预测业务状态为 INVALIDATED，不触发计分。

### 6.4 CORRECTION_ANNOTATION_RECORDED

仅允许：`target_event_id`、`annotation_kind`（`CLARIFICATION`/`DISPUTE`/`ERROR_NOTICE`）、`text`、`evidence_refs`。这是只追加注记，不执行字段更改。禁止 `proposed_value`、`correction_kind`、`verification_status`、`source_id`、`result_known_at`、`outcome` 等任何可升级/重写字段。志鹏可在项目治理层审批是否将来版本处理，但不得通过注记改变当前状态或数据。

### 6.5 OPERATION_REJECTED

仅允许：`operation_id`、`request_sha256`、`error_code`、`error_detail_code`、`rejection_stage`。拒绝帧自身的 event_id、stream_seq、registered_at、actor_id、source_id、哈希字段均由系统生成。拒绝事件不执行预测状态转换。

## 7. Canonical JSON Profile CJP-1

1. UTF-8，无 BOM；拒绝无效 UTF-8。
2. JSON 对象重复键一律在解析阶段拒绝；不能依赖普通 dict 覆盖行为。
3. 字符串值与对象键先 Unicode NFC；若两个键 NFC 后冲突则拒绝。
4. 对象键按 Unicode code point 升序；数组保持顺序。
5. 输出 UTF-8，无空白、无换行；分隔符 `,` 与 `:`。
6. JSON number 仅允许有符号 64-bit 整数；拒绝浮点、指数数值、NaN、Infinity、-0、超范围整数。概率只用十进制字符串，并按 §6.1 规则规范化。
7. 布尔值和 null 使用 JSON 标准形式；不得将布尔视作整数。
8. 时间字段必须先解析再序列化为 UTC、六位微秒、`Z`；不接受含糊时区。
9. evidence_refs 是集合语义，必须按证据 ID 的 UTF-8 字节序排序且去重；若输入重复则拒绝，不静默去重。普通有序数组不排序。
10. request_sha256 = SHA256(客户端提交的原始请求字节)，在 JSON 解析前计算；即使重复键/Schema 错误也可形成稳定摘要。客户端 outbox 必须保存原始字节并原样重试。
11. payload_sha256 覆盖 payload 的 CJP-1 字节。
12. frame_sha256 覆盖帧头与规范化事件字节（先从事件对象移除 frame_sha256 字段，避免自引用）；prev_frame_sha256 指向前一完整帧。

此 Profile 是项目自定义封闭配置，不声称完整实现 RFC 8785。跨语言实现必须逐字节通过随包向量。大整数、转义、NFC/NFD、键碰撞、重复键、负零、十进制边界均有独立测试。

## 8. 计分冻结声明

**第一刀所有计分能力整体 BLOCKED。** 无任何可调用生产评分 API；请求 Accuracy/Brier/ECE/排名/评分报告一律返回 `E610 SCORING_BLOCKED`，不得返回 0、空值或看似有效的指标。

手工观察 `UNVERIFIED_MANUAL` 不占名额、不进入分母、不产生 hit/miss；deadline 到期不产生 EXPIRED_UNSETTLED，不记未命中。第一刀 Schema 不包含受信 adapter 的 VERIFIED 结果类型。添加 adapter 代码、配置或更改 source 字符串均不能解锁评分。

未来如需评分，必须另立版本和独立签署门禁，定义来源策略、adapter 认证/验证、前瞻资格、选择性结算防刷、未结算分母、ECE 固定分箱、最小样本量、纠错重算双口径，并完成独立审计。Review 6 第一刀不保留未来计分状态、错误码、转换行或可启用配置，以缩小误启用面。Brier 0.18 只作为离线算术向量，不代表产品已支持评分。

残余风险：知识造假、上游源头被操纵、adapter 未来可能无法证明现实世界绝对首次可知时间。当前没有受信 adapter，故一切评分结论禁止。

## 9. 唯一日志帧与恢复协议

唯一持久化权威文件：`state/behavior/events.log`。每帧固定结构（unsigned big-endian）：magic 8 bytes `NORAIEV2`；version 2 bytes（固定 2）；flags 2 bytes（必须 0）；payload_length 4 bytes（最大 1 MiB）；stream_seq 8 bytes；prev_hash 32 bytes；canonical event bytes N；frame_hash 32 bytes。总长度 = 56 + N + 32 = 88 + N bytes；payload_length 仅表示 canonical event bytes 的 N，不含 header/hash。禁止帧头与 payload 同时携带两个互相竞争的 stream_seq/prev_hash 权威：帧头为存储权威，事件 JSON 中不重复这些字段；解码后由帧头注入只读 envelope。

单次提交顺序：
1. 取得唯一进程写锁与进程内事务锁。
2. 从日志当前尾部重建最新状态、operation_id 索引、prediction_id/semantic_slot 索引、registry 版本。
3. 校验 operation_id 重放；校验请求 Schema、授权、registry、业务状态、引用与唯一性。
4. 成功请求构造业务事件帧；合法 operation_id 的拒绝构造 OPERATION_REJECTED 帧。
5. 在同一个已打开的日志句柄上执行单次完整帧写入循环（处理短写），flush 并 fsync 文件。
6. 仅 fsync 成功后向调用方返回最终结果。

不创建 pending 文件，不跨 events.log 与 idempotency.log 做事务，不依赖 checkpoint 才确认提交。日志索引、报告和快照均可删除并从日志重建，均非权威。可选 checkpoint 只能是缓存；若存在必须纳入白名单，任何不一致均丢弃并重建，不得覆盖日志事实。

恢复：启动时完整顺序扫描。每帧必须通过 magic/version/flags/length/UTF-8/CJP/schema/seq/hash/prev_hash 校验。仅当最后一个物理尾部帧不完整（不足固定头、payload 或 hash 长度）且之前所有帧完整时，才允许将该尾部字节复制到 quarantine 并截断到最后完整帧边界；恢复操作必须写入外部运维审计记录并保存原始尾部摘要。完整长度但 hash 错误、非尾部损坏、seq 重复/回退/空洞、prev_hash 不匹配、operation_id 冲突均进入 QUARANTINED，不得自动跳过或重写。

若 fsync 返回错误，提交结果为 OUTCOME_UNKNOWN；重启扫描若发现完整帧，则该 operation_id 已提交；若仅有不完整尾部，恢复后客户端以同 ID 重试。若日志帧已完整写入但响应前崩溃，重启从日志返回原结果，不重复追加。被拒请求同样遵循此规则。

目录 fsync 不作为唯一提交成功条件；文件 fsync 成功定义本地文件内容提交。目录项首次创建的持久性依赖平台语义，必须在受支持 OS/文件系统上测试；不支持的环境标记 BLOCKED，不得伪称跨平台保证。

## 10. 完整文件布局与精确写入白名单

```text
state/behavior/
  events.log                         # 唯一权威日志
  manifest.json                      # 启用标记/日志 UUID/初始哈希；受保护
  writer.lock                        # 独占进程锁
  outbox/<operation_id>.json         # 客户端 durable 请求队列
  registry/subject-registry.json
  registry/target-registry.json
  registry/domain-registry.json
  registry/invalidation-registry.json
  registry/evidence-index.json
  quarantine/<generated-id>.bin      # 只允许恢复程序写入
  reports/<generated-id>.json        # 可重建、非权威报告
  diagnostics/<generated-id>.json    # 受控安全诊断，不含秘密
```

每个路径均列入白名单；目录本身也必须显式列入。不得以“运行时需要”为由自行扩白名单。白名单之外任何创建、覆盖、删除、重命名均拒绝。`outbox` 仅客户端写；服务端不得修改客户端请求内容，只能追加完成标记或由客户端在收到最终结果后清理。registry 仅经批准的 registry 管理命令生成新版本；业务写路径只读 registry。quarantine 仅恢复器写，普通业务请求不能写。reports/diagnostics 使用服务端生成文件名，禁止调用方指定路径。

manifest 只记录日志启用状态、UUID、版本、创建时初始摘要与 registry 基线；manifest 不是独立信任根。日志缺失但 manifest 存在、manifest 缺失、UUID 不符或日志长度/哈希低于已确认本地状态时，进入 QUARANTINED。若攻击者同时回滚日志和 manifest，本地无法保证检测，属 RESIDUAL_RISK。

## 11. 写门路径安全

唯一允许写入根目录为启动时固定、管理员预先配置的绝对 `STATE_ROOT/behavior`。路径检查必须在打开文件前完成，并使用路径组件而非字符串前缀；但路径检查本身不构成最终安全边界。

必须拒绝：任何 `..` 组件（规范化前检查）、绝对路径输入、盘符变化、UNC/设备路径、冒号/ADS（盘符冒号例外）、尾随点或空格、大小写折叠冲突、Windows 保留设备名、NUL、控制字符、空路径段、符号链接、Junction/reparse point、硬链接（在可识别时）、目录树内意外挂载点。最终相对路径必须精确匹配 §10 列出的允许模板；不允许 `startswith` 或宽泛目录前缀授权。

每个父目录必须预先创建、权限收紧、逐级检查；业务写入期间禁止自动创建任意目录。POSIX 使用目录句柄相对打开及 `O_NOFOLLOW`（平台可用时）；Windows 使用句柄打开后查询最终路径、文件 ID、reparse 属性，并对目录句柄链核对。若当前 Python/平台 API 无法可靠执行句柄级核验，则该环境必须 BLOCKED，不得退化成“realpath 前后检查即安全”。

TOCTOU 测试必须在检查与打开之间并发替换父目录/Junction。任何一次越权写入即 FAIL。路径规范化后目标必须与唯一预期文件身份匹配。真实 Windows Junction、ADS、大小写、尾随点/空格测试完成前 NOT_TESTED。写门修复方案待志鹏批准，批准前不得改代码。

## 12. 锁语义

一个 OS 级独占锁持有整个服务进程生命周期，不能只靠 TTL 锁文件。锁必须由操作系统句柄锁定（平台专用实现分别定义）；锁持有者进程退出时由 OS 释放。`writer.lock` 只记录诊断元数据，不是锁本身。若平台无法提供可靠 OS 文件锁，则该平台写服务启动 BLOCKED。禁止基于 PID/TTL 自动回收锁，避免 PID 复用或双写者。

进程内全局事务锁覆盖从日志扫描/状态重读到完整帧 fsync 的全部步骤。线程并发必须串行化。双进程必须有且仅有一个成功持锁。读操作读取稳定快照：打开日志句柄后记录起始长度，仅扫描该长度范围；尾部并发追加部分不属于本次快照，不得误报 CORRUPT_TAIL。读操作不得执行恢复、截断、建锁、写 checkpoint 或创建缓存。

## 13. 时间、来源与观察

服务端生成 registered_at；使用 UTC 微秒格式。时钟回拨时记录 raw wall clock、clock_status、effective_registered_at；effective 时间不得早于本日志前一条已提交事件的 effective 时间。若无法获得可信时间，允许记录但必须 `clock_status=UNTRUSTED`，且不得推导前瞻资格（第一刀本来也不计分）。时间比较只对解析后的 UTC instant 执行，不比较字符串。

人工 `observed_at_claimed` 只是用户提供的陈述，不得转成 `result_known_at`。`source_id=manual` 由服务端固定。第一刀不存在 VERIFIED 状态和 adapter 白名单。不得通过 CORRECTION、registry 变更、actor 字符串或诊断操作把 manual 提升为 trusted。

## 14. 错误码（唯一主错误码）

同一输入、同一状态、同一契约版本必须返回唯一主错误码；错误码优先级：协议/envelope → Schema → 身份授权 → operation_id 冲突 → registry/引用 → 唯一性 → 状态转换 → 时间 → 存储完整性/IO。错误细节只能作为 detail_code，不得在正文/测试中为同一条件给出二选一主码。

| 码 | 名称 | 唯一条件 |
|---|---|---|
| E001 | INVALID_SCHEMA | JSON、字段、类型、重复键、系统字段注入、payload 多余字段非法 |
| E002 | IDEMPOTENCY_CONFLICT | 同 operation_id 不同 request_sha256 |
| E003 | OPERATION_NOT_DURABLE | 客户端未能证明 outbox 首发前 fsync |
| E004 | INVALID_OPERATION_ID | operation_id 缺失/格式不合法；不入幂等日志 |
| E100 | INVALID_PATH | 路径不符合精确白名单或包含禁用路径形式 |
| E101 | PATH_ESCAPE | 规范化/句柄最终目标越出授权根 |
| E102 | REPARSE_POINT_DETECTED | symlink/Junction/reparse/hardlink policy violation |
| E103 | PATH_IDENTITY_CHANGED | 写入期间文件/目录身份变化 |
| E104 | STORAGE_IO_FAILURE | 文件读写/fsync 错误，提交结果可能未知 |
| E105 | DUPLICATE_PREDICTION_ID | prediction_id 已存在 |
| E106 | SEMANTIC_SLOT_CONFLICT | semantic_slot/equivalence group 已被占用 |
| E107 | INVALID_DEADLINE | deadline 缺失、非法或不晚于登记时间 |
| E108 | INVALID_REGISTRY_REFERENCE | registry ID/版本/hash 不存在或不匹配 |
| E109 | INVALID_FORECAST | 概率格式、范围或总和不合法 |
| E110 | INVALID_EVENT_WINDOW | 时间格式或 start/end 不合法 |
| E111 | INVALID_ACTOR | 当前授权上下文不能映射 actor |
| E112 | INVALID_SOURCE | 来源与事件类型不匹配；手工观察必须 manual |
| E113 | UNKNOWN_BUSINESS_OBJECT | 业务引用不存在 |
| E200 | OBSERVATION_INVALID | 人工观察 payload 不合法 |
| E201 | OBSERVATION_DUPLICATE | observation_id 已存在 |
| E202 | MANUAL_CANNOT_BE_VERIFIED | 请求试图把人工观察标记为 VERIFIED/adapter |
| E300 | INVALID_STATE_TRANSITION | 不允许的状态迁移 |
| E301 | INVALIDATE_CONDITION_NOT_PREDECLARED | 条件未在注册时冻结 |
| E302 | INVALIDATION_EVIDENCE_INVALID | 失效证据无效或缺失 |
| E310 | OBJECT_ALREADY_INVALIDATED | 已失效对象收到普通写请求 |
| E500 | ANNOTATION_INVALID | 纠错注记结构不合法 |
| E501 | ANNOTATION_EVIDENCE_INVALID | 注记证据引用无效 |
| E502 | ANNOTATION_FORBIDDEN_MUTATION | 注记试图改变受保护字段/提出可执行值替换 |
| E610 | SCORING_BLOCKED | 第一刀计分整体禁用 |
| E700 | LOG_QUARANTINED | 日志完整性异常，写入冻结 |
| E701 | LOG_SEQUENCE_INVALID | seq 重复、回退或空洞 |
| E702 | LOG_HASH_MISMATCH | frame hash 或 prev hash 不匹配 |
| E703 | LOG_NON_TAIL_CORRUPTION | 非尾部损坏/完整帧摘要错误 |
| E704 | LOG_TRUNCATED_BELOW_CONFIRMED | 日志短于已确认本地状态 |
| E705 | LOG_MISSING | manifest 存在但日志缺失 |
| E706 | LOG_FRAME_INVALID | 帧 magic/version/flags/length/UTF-8 不合法 |
| E800 | WRITER_LOCK_UNAVAILABLE | OS writer lock 未取得或平台不支持 |
| E900 | QUARANTINED_WRITE_FORBIDDEN | 隔离状态禁止普通写入 |

`OUTCOME_UNKNOWN` 是传输/存储结果状态，不是可持久化业务拒绝码。不得把 fsync 失败包装成已确认拒绝。

## 15. 报告、只读与审计输出

报告只能从固定长度只读快照构建，不得修复日志、不创建缓存、不更新 manifest/checkpoint、不获取写锁。报告必须显示：日志 UUID、读取的 stream_seq 起止、最后帧 hash、registry 版本/hash、完整性状态、隔离状态、未验证人工观察数量、登记数量、失效数量、deadline 提醒数量、计分状态 BLOCKED。不得输出任何准确率/命中率。

证据引用必须来自 evidence-index 中已登记条目，条目含 evidence_id、内容摘要、来源类型、采集者、采集时间、保存位置、访问限制。evidence_refs 必须非空（失效/注记场景）；路径必须是受控相对路径，不能指向任意绝对路径或仓库源码。证据内容扫描与写门交互：扫描只读、不得跟随链接；拒绝超出证据根的路径；保存摘要和文件身份。证据登记表与所有 registry 均在 §10 白名单。

## 16. 追踪和签署门槛

必须对第一轮全部 P0/P1/P2 与第四轮 M1–M4/R1–R6 逐项映射到条款、测试和状态。每项测试必须有精确输入、前置状态、步骤、预期日志/状态、唯一错误码、OS/文件系统、原始证据、执行者和独立复核者。未执行一律 NOT_TESTED；设计覆盖不等于 PASS。

签署前至少满足：P0 全部设计缺陷关闭且实现攻击测试通过；P1/P2 有明确处理结论（修复/残余风险/不适用且有理由）；Schema 与契约字段完全一致；所有示例通过严格解析；所有 canonical 向量跨实现一致；文件布局与白名单完全一致；不存在未定义状态/事件/错误码；Windows 关键攻击测试完成；志鹏最终审阅签署。

写门修复批准与契约签署是两个独立门禁。批准修复不等于签署契约；签署契约不自动授权写门修复。志鹏签署前不实施。I1 第一刀保持 HOLD；I5 保持 HOLD。
