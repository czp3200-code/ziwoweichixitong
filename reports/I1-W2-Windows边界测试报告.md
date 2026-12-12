# I1-W2 Windows 文件系统边界测试报告（2026-12-12）

执行：志鹏在 Windows 11 / Python 3.12.10 目标机运行 reports/i1_w2_windows.py，隔离沙盒，未触碰生产代码与 main。原始输出 i1-w2-raw.log。沙盒快照时间为种子时间，故 collect 多为 stale，属预期。

## 结果

| 检查 | 结果 | 对 I1 的意义 |
|---|---|---|
| 大小写不敏感路径 | SNAPSHOT.JSON 与 snapshot.json 为同一文件 | Windows 下路径大小写不构成隔离；I1 固定小写路径，行为确定 |
| Junction 替换整个 state/ 目录（伪造 beats=999999） | I1 静默读入伪造数据 | 与 Linux 符号链接结论一致：I1 对目录级替换无防御，靠 state/ 目录可信 |
| ADS（snapshot.json:hidden） | 可写可读，目录列表不可见；I1 读主数据流不受影响 | ADS 不影响 I1 读数，但可藏匿数据，审计清单（按文件名）看不到 ADS 内容 |
| 保留文件名与尾随点/空格变体 | CON/AUX 实际建出文件；snapshot.json. 与 snapshot.json␣ 写入直接覆盖了 snapshot.json 本体，collect 变为 16 条 error | **真实发现**：尾随点/空格变体与本体同文件，可被用来破坏快照；破坏结果是 error 而非静默伪造 |
| UNC 路径读快照 | \\localhost\c$\... 可读 | 本机管理员共享可达 state 文件，属系统权限面，非 I1 问题 |

## 结论

Windows 边界行为与 Linux 结论一致：I1 对损坏报 error、对伪造静默接受、无崩溃。新增确认两点：Junction 目录替换与 Linux 符号链接等效；尾随点/空格变体可覆盖快照本体（结果为可检测的 error）。ADS 与 UNC 不影响 I1 读数正确性。残余风险清单与 I1-F 一致，防御在部署层（state/ 目录权限与可信），不在 I1 内。

## 补测（2026-12-12 晚，真实 state 副本 + 剩余路径）

- 真实 state 审计：35 个真实文件，三份清单（before / after-tests / after-readpath）逐字节一致，测试与读路径均未改动任何文件。证据 reports/evidence-windows.json 与三份 state-manifest-*-windows.json（提交 0436eb0）。
- Junction 替换（真实 state 副本）：静默读入伪造 beats=999999，与先前结论一致。
- 长路径（>260 字符）：Windows 报 WinError 3 找不到路径，长路径支持未开启时深层 state 路径不可达。
- 相对路径与正斜杠：读取正常（2470 字节）。
- 驱动器相对路径（C:Users\...）：被拒，找不到文件。
- Device path（\\?\ 前缀）：读取正常，2470 字节，与普通路径一致。原始输出见 i1-w2-raw.log（2026-12-12 19:26 目标机运行，真实 state 副本 beats=71）。

## 轻量交叉核对（2026-12-12）

- Windows 真实 state 三份清单逐字节一致（35 文件），与 evidence-windows.json 记录一致。
- W2 原始日志与本报告结论逐项对应：Junction 静默接受、尾随变体 error、长路径拒绝、相对/正斜杠/Device path 正常、驱动器相对拒绝。
- 冻结源码 Blob 未变（introspection.py 84a643d6…、tests 1dda8ee5…），main 未动，I2 未启动。
