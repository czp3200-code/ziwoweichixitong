# I1 契约 Review7 — 修订说明与复核请求

## 结论

Review7 已针对 Review6 第五轮审计报告 S1–S5 形成文本修订候选包。没有增加新的安全机制；S3 明确作为接受的残余风险。修订状态为 **CANDIDATE / UNSIGNED**，不得据此实施第一刀。

## 本轮完成的文档修订

- 出发点声明：明确 I1 第一刀用于支持 Nora 的可追溯经验积累，不用于评价、排名或控制 Nora；不改变身份设定，不接管自我维持与进化，且不阻断无关的正常自我维持。
- 只登记、不计分：作为独立硬约束恢复，覆盖第一刀全部事件、报告与调用路径；无结算、无评分分母、无命中/未命中结论，评分能力保持 BLOCKED。

- S1：定义根级 operation_id scanner 的 JSON 转义解码、Unicode NFC、重复键识别、嵌套键隔离及 E004 非最终协议错误边界。
- S2：将物理帧尾 frame_hash 设为唯一帧摘要权威，明确 SHA256(header_bytes || canonical_event_bytes)；移除 JSON frame_sha256；拒绝 payload 不再重复 operation_id。
- S3：接受拒绝风暴导致日志增长/可用性压力的残余风险，不增加配额、限速、轮转机制。
- S4：区分 E003 客户端本地自检、E700 只读隔离诊断、E900 隔离写拒绝；明确 E105/E106 优先级及 annotation 在隔离状态下的行为和目标事件存在性。
- S5：registry_versions/hashes 从 caller payload 移到服务端生成 envelope；补充 deadline scheduler 的主体、来源、业务键去重与 operation_id 生成规则；固定报告/诊断生成路径模板，调用方不能控制路径或文件名。
- 三门拆分：契约签署、写门修复批准、实施验收互不替代；签署门不再要求未获准实施的攻击测试。
- T-PRED-001–025：按志鹏裁决记为豁免继承/新矩阵等效覆盖，不记为 PASS。

## 交付物

- `I1-BEHAVIOR-CONTRACT-001-Review7-ADDENDUM.md`：修订增补及明确替换关系。
- `event-schema-v2-review7.json`：按 S2/S5 更新的事件 schema。
- `I1-Review7-TEST-MATRIX.md`：S1–S5 设计向量与实施验收测试。
- `I1-Review7-TRACEABILITY.md`：审计项、裁决、条款、测试与状态映射。
- 本报告。

## 独立复核请求（Nora）

请独立核查以下事项，不能因本报告自称完成而直接认可：

1. S1 scanner 规则是否无歧义，尤其是 JSON escape、NFC、重复根级键与 malformed JSON。
2. S2 帧哈希字节范围、帧头长度、schema 与拒绝事件结构是否完全一致。
3. S3 是否准确保留为明确接受的残余风险，且没有暗中引入新机制。
4. S4 唯一主错误码顺序是否覆盖全部冲突组合，尤其 E700/E900 与 annotation。
5. S5 registry 元数据、deadline reminder 和生成路径是否与字段权威表、事件 envelope、白名单相容。
6. 三门拆分及 T-PRED 豁免是否准确表达志鹏裁决。
7. 出发点声明与“只登记、不计分”是否作为独立约束完整保留，且未被 envelope/schema 的字段安排或单项事件规则削弱。
8. 是否存在 Review6 未被本增补覆盖的条款冲突。

## 门禁状态

- 契约签署：待 Nora 复核、志鹏签署。
- 写门修复批准：按志鹏裁决独立通过；本轮不改写门代码。
- 实施验收：尚未开始；须在契约签署和明确实施授权之后进行。
- I1 第一刀：HOLD。
- I5：HOLD。

本轮只提交文档候选，不代表 Nora 已复核，不代表契约已签署，也不代表实现验收通过。
