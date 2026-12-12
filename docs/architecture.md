# 架构与复现

[查看完整运行流程图](../README.md#agent-架构与设计亮点)

| 模块 | 职责 |
| --- | --- |
| citation_audit/catalog.py | 消歧、发表记录、代表作筛选、直接引文、版本归并 |
| citation_audit/fulltext.py、identity.py | 论文全文、正文引文、官方身份与署名核查 |
| citation_audit/controller.py、prompts.py | 工具注册、有限步预测与行动、并发、反馈补查 |
| citation_audit/verify.py | 证据回查和独立验收 |
| citation_audit/evaluation.py | 正文用途处理后，独立送审可回查的评价原文，分别保存肯定及局限 |
| citation_audit/llm.py、quota.py、net.py | 兼容模型路由、跨进程配额管理、数据源访问 |
| citation_audit/state.py | SQLite 状态、哈希快照、续跑 |
| citation_audit/report.py、visuals.py | 通用学者 HTML 报告与可视化 |
| scripts/scholar_ui.py、scholar_ui.html | 本地调查入口 |
| scripts/expand_sample.py、sjtu_batch.py、sjtu_summary.py | 扩样、批次验收和综合报告 |
| scripts/sjtu_editorial_report.py、refresh_sjtu_reports.py | 已完成课程样本的复核与展示 |

正文证据绑定实际版本、引文标记、短引与位置。身份记录另行绑定作者署名位次、机构、头衔与官方来源。组引、基线比较、方法采用和数据集复用的结论范围不同。每次重要判断都可从报告里的证据编号回查；check 检查 HTML 与证据表一致性，replay 输出决策事件。

Controller 并行安排正文和身份任务。程序先回查证据，再通过共享的 Verifier 分别发起引用用途、作者身份和独立评价的验收。引用用途和身份按任务复杂度选择模型。正文循环结束后，在有有效引文片段且启用并配置 Reasoner 时，同一 Verifier 单独调用 Reasoner 复核评价原文，即使用途分支尚未发布裁决。明确肯定与明确局限可以同时记录。没有明确评价、评价无法归因、模型调用未完成分别保留状态。

运行 run 或 resume 会自动生成个人 HTML。已有独立运行时可汇总：

~~~powershell
python scripts/sjtu_summary.py runs/run-a runs/run-b runs/run-c --output output/summary.html
~~~

课程专用脚本读取本地生成的对应运行目录。PDF 导出需要 ReportLab 和 Microsoft YaHei 字体。PPTX 脚本需要 Codex Artifact Tool 和演示文稿工具包，可通过 CITETRACE_RUNTIME_DIR 和 CITETRACE_PRESENTATION_SKILL 指定路径。普通 HTML 报告无需这些依赖。

正向统计按代表作与后续论文的配对去重。开放全文、PDF 提取和官方资料覆盖会影响结论。身份未核实、全文不可得与缺少正文证据分别保留。仓库包含程序、配置模板和测试，运行状态、原文快照、生成报告及本地 API Key 由用户保存在本机。
