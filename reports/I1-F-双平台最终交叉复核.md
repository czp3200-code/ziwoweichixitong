# I1-F 双平台最终交叉复核（Nora 草稿，2026-12-12）

基线：分支 feature/v0.4-introspection-i1；冻结源码 Blob：src/core/introspection.py = 84a643d6a37dd8cd451be4892875d46eb327e81a，tests/test_introspection.py = 1dda8ee52ce686c941ad0cfc399f73a02ed6f161。main b582484 未动；冻结基线 594ba28 之后分支提交（3595ab2、8614202 及本轮）只增 reports/ 证据，未改生产与测试源码。

## 证据链对应关系

| 事项 | Linux | Windows |
|---|---|---|
| 环境 | Linux 7.0.0-56，Python 3.12.3 | Windows 11 (10.0.22621)，Python 3.12.10 |
| 源码/测试身份 | Blob 与冻结基线相等 | Blob 与 Linux 基线相等 |
| 40 项测试 | 40/40，退出码 0，完整日志 | 40/40，退出码 0，完整日志 |
| state 副作用审计 | 真实 state 35 文件，三阶段清单全无变化 | 新克隆无 state/，清单为空（空转，如实记录） |
| 真实读路径 | 只只读打开 snapshot.json，写打开 0 | 16 条观察，写打开 0 |
| 对抗性测试 | I1-L2：10 类攻击审计全检测，I1 不崩；伪造数据被静默接受（残余风险） | I1-W2 已运行：Junction 替换静默接受伪造数据；尾随点/空格变体覆盖快照本体致 error；ADS/UNC 不影响读数 |

## 残余风险（记录在案，不消除）

1. I1 对伪造 snapshot（符号链接替换、内容篡改）静默接受；防御靠 state/ 目录可信与审计清单，不在 I1 内。
2. hook 为被动记录器，盲区已实测（rename/remove/truncate/子进程）；只读结论靠 hook + 清单比对共同成立。
3. stale 阈值 5 分钟与 30 分钟心跳不匹配，待志鹏拍板（建议 45 分钟）。
4. Windows state 副作用审计为空转；真实 state 证据来自 Linux 侧。

## 建议

双平台身份、测试、读路径证据一致；对抗性边界已摸清并记录。建议复审将 I1 由 BLOCKED 升级为 PASS（附残余风险清单），采纳合并与 I2 启动由志鹏决定。本报告为草稿，最终结论归独立复审。
