# I2-04：Checker 报告条目集合边界审查记录

日期：2026-12-13  
仓库：`czp3200-code/ziwoweichixitong`  
目标分支：`fix/i2-report-builder-observation-validation`  
当前代码提交：`1eff495adfb4b139be8b47d32a1c3dbe56cacd87`

## 1. 新发现

复核 `check_report()` 时发现，报告的 `facts` 与 `unknowns` 虽然要求为 tuple/list，但 Checker 会逐项遍历整个集合，没有集合级条目数量上限。与 I1 字段数量相比，报告构造器最多为每个已知字段输出一个 Fact 或 Unknown；恶意或损坏报告仍可传入异常庞大的列表，造成不必要的 CPU 与结果集合增长。

## 2. 修复内容

- 新增 `_MAX_REPORT_ENTRIES = _MAX_OBSERVATION_COUNT * 2`。
- 在分类条目之前先检查 facts / unknowns 的长度。
- 超限时分别添加 `facts.count` / `unknowns.count` mismatch，并只处理有界前缀。
- 上限设为 I1 字段数的两倍，而不是字段数本身：保留 Checker 对重复声明的独立分类能力，避免把合法的单次重复检测误判为单纯超限。
- 新增超量 facts 与 unknowns 的回归测试。

## 3. 真实运行结果与失败处理

GitHub Actions run：  
https://github.com/czp3200-code/ziwoweichixitong/actions/runs/49073812704

该次运行对应较早的中间提交 `3c057dd57e837cffebd039d3de6d9e510b5d67b8`，不是当前修正后的 HEAD。Ubuntu 与 Windows 均执行了 105 项测试，均失败。原始日志明确显示：

- 新增 unknowns 测试夹具错误：完整成功报告没有 Unknown 项，测试错误访问空 tuple。
- 新集合上限过严：原有重复 Fact 测试被提前截断，未能产生预期的 duplicate-key mismatch。

随后已修正测试夹具，并将上限调整为字段数的两倍，以保留重复声明检测。进一步复核发现 unknowns 测试数据仍未超过新上限，已将该用例输入扩大到严格超过两倍字段数。最终验证提交为 `1eff495adfb4b139be8b47d32a1c3dbe56cacd87`。

最终提交的真实双平台完整仓库运行：  
https://github.com/czp3200-code/ziwoweichixitong/actions/runs/49074164138

- Ubuntu / Python 3.11：105 tests，OK。
- Windows / Python 3.11：105 tests，OK。
- 两个平台均运行完整 `python -m unittest discover -s tests -v`，不是目标测试子集。
- 两个平台均上传原始测试日志。

Artifact ZIP SHA256：
- Ubuntu：`9b708b19feb31a31acda2f66492a499dee38e50ee15d4ae1c2aedf581c9d087a`
- Windows：`7d63bfe35f24fe16ee51323d2e3f1c035895c9e9a3fb7d87ec5f18169cc5ba6e`

两份原始日志均明确记录 `Ran 105 tests` 和 `OK`。这只证明该提交在上述两个托管 runner 的完整 unittest 测试通过，不替代真实运行主机的状态目录审计。

## 4. 当前状态

- Checker 集合边界代码已提交。
- 超量 facts / unknowns 回归测试已提交。
- 初次双平台运行失败及其两类原因已保留。
- 最终修正提交已在 Ubuntu / Windows 两个平台通过 105 项完整 unittest，并保留日志 artifact。
- 真实运行主机 `state/` 前后文件清单、SHA256 与 mtime 审计仍未完成。
- I2 整体仍未验收；I3/I4 仍受前置验收门槛约束。

本记录不将失败运行描述为通过，也不以历史 104 项成功运行替代当前 HEAD 的验证。
