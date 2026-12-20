# 代表作综合排序试算

使用 12 月 18 日全量实验的历史代表作候选集。该实验按作者署名及机构或实验室名单核实作品，要求本地引文图中至少存在 3 篇可调查的直接施引论文，再按被引量和论文 ID 排序。本次仅回放代表作排序环节。

`representative-impact-candidates.json` 保存从 12 月 13 日 `autonomous-20261213/selection.json` 和 `works.json` 提取的去重合格候选。`plan.json` 独立提供实际实验的代表作 ID。三个候选集分别包含王瑞 24 篇、陈露 16 篇、俞凯 46 篇。

## 配置和评分

`representative_rule` 设置为 `citation_impact`，其余排序方式仍可配置。默认权重使用基点记录，1 基点为 0.01%。

```json
{
  "representative_rule": "citation_impact",
  "representative_impact": {
    "weights_bp": {"github": 800, "huggingface": 600, "award": 600},
    "github_stars": 100,
    "huggingface_downloads": 1000,
    "huggingface_window_days": 30,
    "discover_paper_links": true
  }
}
```

评分为 `(cited + 1) * (1 + 0.08*G + 0.06*H + 0.06*A)`，各档为 0、0.5、1。使用 20,000 倍的整数分排序，并按被引量和 ID 处理并列。辅助证据不可核实时按零计分，并保留核查状态。

默认从论文摘要、作者备注及经论文标题核对的关联项目页中识别明确发布的 GitHub 或 Hugging Face 资源。资源的 Star 或下载数从平台接口取得。`representative_evidence` 可按论文 ID 补充已复核的论文级资源归属、独立下游工作和官方奖项。参照 `representative-impact-reviewed.json` 中的格式。每条资源归属记录含 `url`、`association_url`、`verified` 与 `paper_specific`，独立复用记录还需明确 `key`、`url`、`verified` 和 `independent`。同一独立工作跨平台出现时只使用一次。论文级奖项需提供官方名单的 `url`、`name`、`level`（`half` 或 `full`）、`verified` 与 `paper_specific`。通过人工或上游取证核实后再设置 `verified`。没有核实的关联、共享资源归属和奖项均按零计分。

## 初步 5.5% 试算结果

| 老师 | 合格候选 | 原名单保留 | 原顺序保留 | 极端情形最小分差 |
| --- | ---: | ---: | ---: | ---: |
| 王瑞 | 24 | 12/12 | 12/12 | 2.085 |
| 陈露 | 16 | 12/12 | 12/12 | 1.305 |
| 俞凯 | 46 | 12/12 | 第 6、7 名互换 | 0.170 |

极端情形将全部入选论文设为零加分、全部未入选论文设为满档加分，仍保留 36 篇代表作。该保证限于历史候选集及历史被引量。

真实取证试算使用 `representative-impact-reviewed.json` 的已核实资源归属，以及 GitHub 和 Hugging Face 所返回的公开指标。试算中 F5-TTS 获 3.85% 辅助加分，MMAR 获 1.925%，LGESQL 获 1.1%。进一步查询确认 *Deep feature for text-dependent speaker verification* 获 ISCA 论文奖，在 5.5% 的总体方案中获 1.65% 加分，俞凯的第 6、7 名互换。未核实的荣誉和资源保持零加分。Hugging Face 在本地通用网络层出现 DNS 解析失败时，试算另行取得两条官方 API 响应并导入运行缓存，保留对应 API 响应快照及操作记录。

## 提高权重的补充试算

进一步核查了 20% 上限下可能超过原入选线的五篇未入选作品。VoiceFlow 的官方 GitHub 仓库达到 Star 门槛，计半档；其余四篇未获得符合要求的加分证据。以下记录以本次已核实证据为准，不能据此断言未来不会发现其他证据。

| 论文 | 被引量 | 核查线索 |
| --- | ---: | --- |
| Sentence Selection and Weighting for Neural Machine Translation Domain Adaptation | 52 | [期刊目录](https://signalprocessingsociety.org/sites/default/files/uploads/newsletter/docs/toc/nov18/T-ASLP%20October%202018%2C%20Vol.%2026%2C%20no.%2010.pdf)，[第三方论文汇总](https://github.com/yhy1117/DA4NMT/blob/master/README.md) |
| Lattice-Based Transformer Encoder for Neural Machine Translation | 52 | [原论文](https://aclanthology.org/P19-1298.pdf)，[ACL 奖项清单](https://www.aclweb.org/aclwiki/Best_Paper_Awards) |
| Agent-Aware Dropout DQN for Safe and Efficient On-line Dialogue Policy Learning | 48 | [原论文](https://aclanthology.org/D17-1260/)，[EMNLP 2017 官方手册](https://aclanthology.org/anthology-files/handbooks/emnlp/2017.emnlp.handbook.pdf) |
| Multi-task learning for text-dependent speaker verification | 105 | [原论文](https://www.isca-archive.org/interspeech_2015/chen15c_interspeech.html)，[ISCA 奖项清单](https://www.isca-speech.org/ISCA-Awards) |
| VoiceFlow | 100 | [官方仓库](https://github.com/X-LANCE/VoiceFlow-TTS)，试算查询 377 Stars；[会议录用记录](https://cmsworkshops.com/ICASSP2024/papers/accepted_papers.php) |

| GitHub / Hugging Face / 荣誉 | 总加分上限 | 原 36 篇全部保留 | 原顺序 | 实测入选线最小分差（王瑞 / 陈露 / 俞凯） |
| --- | ---: | --- | --- | --- |
| 3.2% / 2.4% / 2.4% | 8% | 是 | 俞凯 6、7 名互换 | 5 / 4 / 6 |
| 4% / 3% / 3% | 10% | 是 | 俞凯 6、7 名互换 | 5 / 4 / 6 |
| 6% / 4.5% / 4.5% | 15% | 是 | 俞凯 6、7 名互换 | 5 / 4 / 6 |
| 8% / 6% / 6% | 20% | 是 | 俞凯 6、7 名互换 | 5 / 4 / 6 |
| 8% / 6% / 0.5% | 14.5% | 是 | 全部一致 | 5 / 4 / 6 |

最终采用 20% 方案（GitHub 8%、Hugging Face 6%、论文荣誉 6%），保留原有 36 篇代表作的成员。VoiceFlow 得 105.04 分，仍低于俞凯原第 12 名的 112 分。原第 7 名论文的 ISCA 奖项使该论文得分从 175 提升至 185.5，超过第 6 名的 176。若需要复现原名单的内部顺序，将荣誉权重限制为 0.5% 时该论文得分为 175.875，仍低于 176。5.6% 及以下才可在所有候选的任意证据档位下保证原 36 篇的成员一致。

复现入口如下。程序保存逐篇评分、证据、排序和最不利情形验证结果。

```powershell
python scripts/validate_representative_impact.py --output output/representative-impact-pilot
python scripts/validate_representative_impact.py --output output/representative-impact-pilot --weights-bp 800 600 600
python scripts/validate_representative_impact.py --output output/representative-impact-pilot --weights-bp 800 600 50 --require-order
```

测试可离线运行。真实查询时平台指标会随时间发生变化，无法访问的维度按未核实处理。

```powershell
python -m pytest tests/test_representative_impact.py -q
```
