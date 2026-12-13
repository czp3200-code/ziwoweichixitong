# I2-03：Checker 报告比较递归边界修复与双平台验证

日期：2026-12-13  
仓库：`czp3200-code/ziwoweichixitong`  
开发分支：`fix/i2-checker-report-depth-guard`  
验证提交：`a9607457582ddbb2010f10c895c2413c89a19513`

## 1. 发现

复核 `src/core/introspection_consistency.py` 时发现，Observation JSON 输入验证已有深度上限，但 Checker 的 `_strict_equal` 对待检查报告中的嵌套 Mapping / list / tuple 缺少独立的比较深度上限。list/tuple 分支虽有异常捕获，Mapping 分支仍可能在较低解释器递归限制或恶意嵌套报告输入下触发递归异常。

这属于报告输入边界问题，不是 I1 观察值的现实真实性问题。

## 2. 修复

- 为 Checker 的严格比较增加独立最大深度常量 `_MAX_COMPARE_DEPTH = 64`。
- 每次递归比较均增加深度；超过上限返回不相等，不向调用方泄漏递归异常。
- 保留 bool/int 严格类型区分、Mapping 键和值比较、序列顺序比较及循环结构拒绝逻辑。
- 不修改 I1 Observation、报告字段、批次分类规则或其他模块。

## 3. 回归测试

新增 `test_report_value_comparison_has_an_independent_depth_limit`：
- 构造 256 层嵌套 list；
- 构造 256 层嵌套 Mapping；
- 将 Python recursion limit 临时降至 150；
- 验证两种比较均安全返回 False，随后恢复原递归限制。

## 4. 真实仓库运行证据

GitHub Actions 工作流：  
https://github.com/czp3200-code/ziwoweichixitong/actions/runs/49073456005

- Ubuntu latest / Python 3.11：完整仓库 unittest，104 tests，OK。
- Windows latest / Python 3.11：完整仓库 unittest，104 tests，OK。
- 两个平台的测试步骤均为真实 GitHub-hosted runner 执行，不是隔离 harness 或模拟结果。
- 两个平台均上传原始 `i2-test.log` artifact。

Artifact SHA256（ZIP）：
- Ubuntu：`4864c4aeca41f7a8685260af23a7e44ef942d4b1c4501269089f738608b0e5df`
- Windows：`03f48582b571e049caae8088c701682b8c7ae66bf92448e57fbe92da8c36a250`

已下载并核对 artifact ZIP SHA256 与 GitHub Actions artifact 元数据一致；两个日志尾部均明确记录 `Ran 104 tests`、`OK`。

## 5. 变更范围

- `src/core/introspection_consistency.py`：比较递归深度上限。
- `tests/test_introspection_consistency.py`：嵌套 Mapping / list 对抗测试。
- `.github/workflows/i2-checker-depth-guard.yml`：Ubuntu / Windows 完整 unittest 工作流及原始日志 artifact。

本报告仅记录本次增量；不覆盖 I2-01/I2-02 的历史结论。

## 6. 尚未完成的验收门槛

- 未获得运行主机真实 `state/` 目录访问；没有本轮真实 state 文件清单、SHA256、mtime 前后比较。
- GitHub 仓库工作树中的测试不等于真实运行主机状态目录副作用审计。
- 尚未完成 I2 全部语义审查、完整状态副作用审计及最终验收。
- I3 必须等待 I1、I2 正式验收；I4 必须等待 I3 验收。
- 当前可见架构资料明确列出 I1–I4；仓库搜索未找到 I5 对应架构文件或契约。I5 不得凭空定义或提前实现。

## 7. 结论

本次 Checker 比较深度边界修复已提交，并在真实 Ubuntu / Windows GitHub Actions runner 上通过完整仓库 104 项测试。该结论只覆盖本次代码与自动化测试范围。**I2 整体仍未验收**；真实运行主机 `state/` 副作用审计和其他阶段门槛继续保持未完成状态。
