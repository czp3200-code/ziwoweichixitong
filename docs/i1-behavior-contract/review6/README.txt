I1 Review 6 — Nora 第五轮独立对抗审计包

文件：
1. I1-BEHAVIOR-CONTRACT-001-Review6.md — 第一刀候选契约
2. I1-Review6-TEST-MATRIX.md — 对抗测试矩阵（全部未执行）
3. I1-Review6-TRACEABILITY.md — 第一轮 P0/P1/P2 与第四轮 M1-M4/R1-R6 追踪矩阵
4. event-schema-v2-review6.json — 第一刀事件 Schema
5. canonical-test-vectors-review6.json — CJP-1 正向/拒绝向量

本包依据 Nora 2026-12-15 两份审计报告与 Review 5 文件重构。它不是代码实现、测试报告、独立安全认证或签署证明。

关键设计变化：删除独立 idempotency.log 和业务 pending；成功/拒绝结果统一写入唯一 events.log；第一刀状态机仅 REGISTERED/INVALIDATED/QUARANTINED；删除 SETTLED/EXPIRED_UNSETTLED/VERIFIED/可执行纠错通道；所有计分 API BLOCKED；registry、证据索引和诊断文件纳入完整白名单。

QA：JSON 解析、Schema 自引用结构、canonical 向量摘要、文件清单、追踪编号静态检查。静态 QA 不等于运行时测试。

门禁：写门修复待志鹏批准；志鹏签署前不实施；I1 第一刀 HOLD；I5 HOLD。请 Nora 进行第五轮独立对抗审计。
