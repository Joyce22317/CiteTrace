# CiteTrace · 学者引用调研智能体

CiteTrace 从指定学者出发筛选代表作，核查后续研究怎样采用、扩展、复用或评价这些成果。中文报告把每项结论连接到所读论文的版本、原文短引、位置以及验收记录。

**[打开 Render 在线演示](https://citetrace.onrender.com/)** · [网页填写说明](#网页填写说明)

## 快速启动

```powershell
git clone https://github.com/Joyce22317/CiteTrace.git
cd CiteTrace
python -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements.txt
.\.venv\Scripts\python scripts/scholar_ui.py
```

需要 Python 3.10+。macOS 和 Linux 使用 .venv/bin/python。首次可用 1 篇代表作、每篇 2–3 篇后续论文验证流程。

## Render 公开检索

直接查论文和引文时，填写姓名与机构，点击 **检索学者**，再在匹配的作者旁点击 **查看论文**。这个流程无需密钥。

做完整调研时，先在 **模型与数据服务设置** 填好所需密钥，再点击 **王瑞、陈露或俞凯** 一键运行。快捷入口会自动填写该老师的代表作研究词和关注问题，保留你设定的年份、数量及预算。自定义学者可在检索结果里点 **选择并调研** 带入选定的作者身份并开始调研。首次可保留默认的 1 篇代表作、每篇 2 篇直接引文。

也可只填老师姓名和上海交通大学，点 **检索学者**。从同名候选里找到标记为授课老师的记录，点 **选择并调研**，系统会带入同一套身份线索和研究主题。手动选择时保留已勾选的仅检索模式。

同名候选卡片展示 OpenAlex 的研究主题、论文和被引次数、所选机构的署名年份及近期署名机构。展开 **预览该机构署名论文** 可核对同一作者在所选机构的署名。授课老师优先展示配置中用于核对身份的论文和学院主页。署名机构可能包含历史或合作机构，不能据此断定当前任职。

候选作者和报告会尝试从已核对的学者主页或通过 ORCID 关联的 Wikimedia Commons 和 Frontiers Loop 获取照片。点击头像可查看来源。照片不参与消歧，未取得照片时显示姓名缩写。

### 网页填写说明

#### 学者与身份线索

| 网页字段 | 填写内容 |
| --- | --- |
| 学者姓名 | 必填。可写中文名或论文使用的英文名，例如 `李飞飞`。 |
| 所属机构 | 填机构全称，例如 `Stanford University`。检索作者候选时必填。直接发起调查时，机构、主页、ORCID 和当前文献来源的作者 ID 至少填一项。 |
| 论文署名 | 可选。填论文数据库使用的英文署名或拼音，例如 `Li Fei-Fei`。 |
| 文献来源 | 默认 OpenAlex，也可选 Semantic Scholar。普通检索和课程快捷入口使用 OpenAlex。 |
| ORCID | 可选。填 16 位 ORCID，例如 `0000-0002-7481-0810`，也可填对应的完整链接。 |
| 个人或学术主页 | 可选。填学者的 HTTPS 个人或机构主页链接。 |
| OpenAlex 作者 ID | 可选。使用 OpenAlex 时填作者编号或链接，例如 `A5100450462`。选择搜索结果后会自动填入。 |
| Semantic Scholar 作者 ID | 可选。选择该来源后显示。填其作者主页 URL 中的数字编号。 |

#### 文献与调查范围

| 网页字段 | 填写内容 |
| --- | --- |
| 代表作排序 | 可选被引量优先、被引量与辅助影响力综合排序、发表时间优先。 |
| 候选排序 | 默认有公开全文线索的论文优先，再按被引量排序。也可按被引量或发表时间排序。 |
| 代表作数量 | 默认 1，范围 1–3。指最终选入的代表作篇数。 |
| 每篇纳入的直接引文上限 | 默认 2，范围 1–20。指每篇代表作最终纳入的后续论文上限。 |
| 发表记录扫描上限 | 默认 70，范围 1–120。应大于或等于代表作数量。 |
| 每篇引文扫描上限 | 默认 35，范围 1–100。应大于或等于每篇纳入的直接引文上限。 |
| 代表作研究词 | 可选。按题名或索引主题筛选代表作，例如 `object detection, image classification`。多个词组用逗号分隔。 |
| 候选优先词 | 可选。将题名匹配的候选排在同一全文优先级内更靠前的位置，例如 `benchmark, evaluation`。 |
| 代表作起始年、代表作结束年 | 填代表作的发表年份区间。默认从 2015 年到当前年份，含起止年。 |
| 引文起始年、引文结束年 | 填后续引用论文的发表年份区间。默认从 2015 年到当前年份，含起止年。 |
| 关注问题 | 可选。填希望优先核查的问题，例如 `后续论文是否实际使用了 ImageNet 数据集？`。 |
| 仅验证身份并检索候选论文 | 勾选后输出作者与候选目录，省去正文核查和引用作者身份核验，也无需模型或 Tavily 密钥。 |

综合排序先按被引量选定去重记录，再对可能达到入选线的论文核查辅助证据。其默认总加分上限为 20%，GitHub、Hugging Face 和论文级荣誉权重分别为 8%、6% 和 6%。CLI 使用 `representative_rule: "citation_impact"`，统计阈值及已复核证据的配置见[代表作筛选试算](docs/experiments/2026-12-18/representative-impact.md)。

#### 调用预算

首次运行可保留默认值。

| 网页字段 | 默认值 | 含义 |
| --- | ---: | --- |
| HTTP 请求次数 | 120 | 学术索引、网页搜索和全文下载等 HTTP 调用上限。 |
| 工具调用次数 | 100 | 定位引文、扩读正文和查找身份来源等调查工具的调用上限。 |
| 模型请求次数 | 50 | 本轮模型请求总额度。 |
| 验收预留次数 | 12 | 从总模型预算中留给验收的额度，须小于模型请求次数。 |
| 每项任务补查步数 | 16 | 每个正文或身份核查子任务可用的步骤上限。 |

#### 模型与数据服务设置

| 网页字段 | 填写内容 |
| --- | --- |
| 模型服务 | 选与你的模型密钥对应的服务。支持上海交通大学模型服务、DeepSeek、OpenAI 和 MiniMax 中国。 |
| 常规调研模型 | 可留空。自定义时填所选服务提供的准确模型 ID。交大服务默认 `deepseek-chat`。 |
| 深度复核模型 | 可留空。自定义时填同一服务提供的模型 ID，用于争议引文、身份或奖项归属等复核。交大服务默认 `deepseek-reasoner`。 |
| 模型 API Key | 完整调研必填。填所选模型服务发放的密钥。 |
| Tavily 搜索密钥 | 可选。填 Tavily 的 API Key，用于查找引用作者的官方身份来源。网站已配置此凭据时可留空。 |
| OpenAlex API Key | 在线上发起 OpenAlex 调查时填写 OpenAlex 的 API Key。网站已配置此凭据时可留空。 |

网页会把已填写的密钥保存在当前浏览器，可在 **模型与数据服务设置** 点击 **清除本浏览器保存的密钥**。调研完成后，可打开带引文语境和原文定位的中文报告，并下载证据表、覆盖统计与过程记录。线上一次运行一个调查，结果最多保留 24 小时；Render 免费实例重启或休眠可能清空临时结果。

### 本地预览与自行部署

在项目根目录运行 `python -m citation_audit.public_search`，打开 [公开界面预览](http://127.0.0.1:8766/)。

在 [Render Dashboard](https://dashboard.render.com/) 选择 **New → Blueprint**，连接本仓库的 `main` 分支并应用根目录的 `render.yaml`。健康检查使用 `/healthz`。部署者可按需在服务的 **Environment** 配置 `OPENALEX_API_KEY` 和 `TAVILY_API_KEY`。

## 本地研究台

在项目根目录运行 `python scripts/scholar_ui.py`，打开 [引文研究台](http://127.0.0.1:8765/)。
可用三位学者预设，也可填写新的学者、机构和身份线索。折叠区可以调整代表作数量与每篇的后续论文上限。
调查由现有 CLI 在后台执行，网页显示运行状态、正文验收、正向证据数量和报告链接。
填写 API Key 即可发起本轮调查。「模型服务设置」可以自定义 Base URL、常规调研模型和深度复核模型。直接使用交大服务时可保留默认地址和模型。已有本机 .env 时，API Key 可以留空。

UI 把密钥传给本轮本地子进程，成功提交后清空输入框。密钥不会写入运行配置、日志、报告或浏览器存储。续跑时可重新输入，或从本机 .env 读取。服务只监听本机回环地址。

从学者身份线索出发调查代表作的后续直接引文。系统保存文献图谱结果、公开全文版本、原文引用位置、官方身份材料和两级裁决，并生成有证据编号的中文 HTML 报告。

## 安装与模型

使用 Python 3.10 或更新版本。在项目根目录执行。

~~~powershell
python -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements-dev.txt
Copy-Item .env.example .env
~~~

在 .env 设置模型标识、地址与对应的凭据。模型标识以账户可实际调用的服务为准。模型角色配置的优先级依次为角色环境、角色 JSON、默认 JSON、通用环境。正文、身份和复核可共用模型，也可在 JSON 的 models.body、models.identity、models.verifier 中分别设置。

| 服务 | Provider | Base URL | 密钥设置 |
| --- | --- | --- | --- |
| DeepSeek | deepseek | https://api.deepseek.com | LLM_API_KEY 或 DEEPSEEK_API_KEY |
| OpenAI | openai | https://api.openai.com/v1 | LLM_API_KEY 或 OPENAI_API_KEY |
| 第三方兼容 | compatible | 供应商的 HTTPS Base URL | LLM_API_KEY 或由 LLM_KEY_ENV 指定其他环境变量 |
| 本地兼容 | compatible | 例如 http://127.0.0.1:11434/v1 | 按本地服务要求设置，可为空 |

使用支持 chat/completions 的模型。支持 JSON 模式时设置 LLM_JSON_MODE=true。无需 JSON 模式时接口仍会校验对象、参数与枚举，并在限制内重试。max_tokens 等参数需符合所选接口约束。Rui、Lu、Kai 及 Danqi 的已运行配置记录了实际用过的 MiniMax 中国区套餐和密钥变量名。用其他服务复现时可删除该配置的 models 字段以继承 .env，也可替换相应的 provider、base_url、model、key_env 和 json_mode。模型密钥只放环境变量、.env 或密码管理工具。

学术来源支持 OpenAlex 与 Semantic Scholar。OpenAlex 可选 OPENALEX_API_KEY，限额不足时根据官方文档配置免费凭据。Semantic Scholar 使用 SEMANTIC_SCHOLAR_API_KEY，程式按域名限速并记录限流。启用 official_search 需提供 Tavily 的 TAVILY_API_KEY，或指定 official_directories 中的公开官方名录。搜索服务只发现候选 URL，正式身份材料从源网页重新读取。期刊、学术组织和学校有各自的访问规则，系统受限时查找公开版本并保留失败原始记录。

[OpenAlex API](https://help.openalex.org/api/) · [Semantic Scholar Academic Graph API](https://api.semanticscholar.org/api-docs) · [DeepSeek JSON 输出](https://api-docs.deepseek.com/guides/json_mode/)

### 上海交通大学模型服务

将以下变量写入项目目录下的 .env。课程的 sjtu_ 配置从这组变量取得模型和地址。写入 .env 的这三个变量覆盖同名继承环境变量。需要临时切换模型时可设置 LLM_MODEL 或角色级变量。

~~~dotenv
DEEPSEEK_BASE_URL=https://models.sjtu.edu.cn/api/v1
DEEPSEEK_MODEL=deepseek-chat
DEEPSEEK_API_KEY=
DEEPSEEK_REASONER_MODEL=deepseek-reasoner
~~~

常规 Agent 动作和基本验收使用 DEEPSEEK_MODEL。组引、实质性影响、作者身份和人工复核默认路由到 DEEPSEEK_REASONER_MODEL，验收发现的证据缺口可触发一次推理补查。路由保持原任务、验收层和预算。两个模型使用同一 Base URL、密钥、并发门控和持久配额。可在配置中用 routing.judge=all 把全部语义验收交给推理模型，或用 routing.enabled=false 禁用双模型。结构化动作与报告只使用最终回答，报告模板、原文校验、计数与来源绑定由程序处理。

同一服务主机与凭据在本机共享持久配额账本。交大服务默认每分钟 10 次请求、30 万 Token，每滚动七日 10 亿 Token。请求前保守预留输入与最大输出，服务返回用量后按实际值结算。其他兼容服务可以设置 LLM_RPM、LLM_TPM 和 LLM_WEEKLY_TOKENS。429 根据 Retry-After 与指数退避暂停同一配额的请求。运行目录的 model-usage.json 记录返回的实际 Token，并单列未返回用量的请求。

~~~powershell
python -m citation_audit batch configs/sjtu_rui_wang.json configs/sjtu_lu_chen.json configs/sjtu_kai_yu.json
python scripts/candidate_census.py runs/course-rui-wang runs/course-lu-chen runs/course-kai-yu --output runs/sjtu-census
~~~

### 扩样、查看状态和自动生成汇总

先用 sjtu_ 配置运行任一学者。输出目录独立保存模型动作、裁决、证据和报告。

~~~powershell
python -m citation_audit run --config configs/sjtu_rui_wang.json --output runs/wang-my-audit
python scripts/expand_sample.py runs/wang-my-audit runs/wang-larger --per-work 20
python scripts/sjtu_progress.py 'wang-*'
python -m citation_audit resume runs/wang-larger
python -m citation_audit check runs/wang-larger
~~~

## 学术影响力调查报告自动生成

完成 `run`、`resume` 或 `batch` 时，系统自动写出与全量调查报告一致的 11 个章节，包括影响力总览、研究方向分布、用途统计、知名学者、论文原声、代表作、案例、引用图谱、核查完整性、可筛选逐篇证据及方法与局限。

```powershell
python -m citation_audit run --config configs/sjtu_rui_wang.json --output runs/wang-impact
python -m citation_audit batch configs/sjtu_rui_wang.json configs/sjtu_lu_chen.json configs/sjtu_kai_yu.json --output runs/sjtu-impact
```

个人报告为对应目录下的 `report.html` 和 `report.zip`，批次报告汇集在 `runs/sjtu-impact/学术影响力调查报告.zip`。ZIP 内保存 HTML、`summary.json`、`quotes.json`、`link-check.json` 和 HTML 引用的本地证据。报告保留作者真实署名，知名学者名单排除调研对象；通过身份验收的作者按作者编号或 ORCID 与本轮施引论文匹配，同一作者的其他真实引用关系可补充到名单。生成时实时检查知名学者的官方来源、作者档案和照片来源，访问失败的官方来源提供已保存的身份依据快照。统计、引句和名单随本次检索及验收结果生成，核查规模由配置决定。

已有运行可以直接重新生成同款报告，无需再次调用模型进行问答：

```powershell
python -m citation_audit report runs/wang-impact
python -m citation_audit check runs/wang-impact
```

网页端调研完成后也提供 HTML 与 ZIP 下载。全量实验的历史样本、归档报告及离线复现见 [2026-12-18 实验](docs/experiments/2026-12-18/README.md)。

扩样复用原运行的检查点，结束后生成对应的 report.html。每篇代表作的候选扫描上限由 candidate_scan 控制，核查上限由 candidates_per_work 控制。规模须纳入原配置的发表年份、引用年份和预算考虑。需要超过现有候选扫描上限时，复制配置并调高 candidate_scan 及相应的工具、网络和模型预算，使用新运行目录。

多位学者的自动汇总使用 scripts/sjtu_batch.py，输入是已扩样的目录。运行过程中使用 sjtu_progress.py 查看各分支任务状态、请求及 Token。批处理逐个校验产物，通过后生成指定汇总 HTML。若运行中断，用原参数启动同一批处理可续跑现有独立目录。等待超时会给出源运行路径。

## 运行与回查

~~~powershell
python -m citation_audit run --config configs/rui_wang.json --output runs/rui-demo
python -m citation_audit run --config configs/lu_chen.json --output runs/lu-demo
python -m citation_audit run --config configs/kai_yu.json --output runs/kai-demo
python -m citation_audit run --config configs/danqi_chen.json --output runs/danqi-demo
python -m citation_audit batch configs/rui_wang.json configs/lu_chen.json configs/kai_yu.json
python -m citation_audit resume runs/lu-demo
python -m citation_audit check runs/lu-demo
python -m citation_audit replay runs/lu-demo
python -m pytest -q
~~~

复制 configs/custom_scholar.json 可以新增学者。配置姓名、机构、主页、作者 ID 或 ORCID。中文姓名可以在 aliases 追加论文署名使用的英文姓名。遇同名时，核对作者 ID 与身份锚点，可填少数经过校方主页和署名核实的 DOI，系统仍会自动筛选代表作。身份资料不足或线索冲突时保留候选并停止调查。

UI 的自定义学者与命令行共用正文和身份核查流程。身份任务默认从署名两端交替搜索，每篇最多覆盖 10 个署名位次，找到能回查且经语义验收的身份时可提前结束。可在配置中用 `identity_min_authors`、`identity_candidates` 和 `max_steps` 调整范围。身份搜索需要 `TAVILY_API_KEY`，或填写 `official_directories` 提供公开官方名录。可用名录因地区和学科而异，`official_domains` 可追加相应的官方机构域名。

正文遇到组引会补读上下文，找不到引文时会尝试其他公开版本。证据支持背景引用、比较、实际使用基准和明确评价时，报告记录各自的含义。对同一批配对重新核查可用 `python scripts/rerun_fixed_sample.py NEW_RUN_PREFIX PRIOR_RUN_DIR ...`。它保留候选名单与可回查的公开来源快照，重新生成正文和身份裁决，逐个验证新报告。使用相同参数可在中断后继续。

正文定位依据参考文献中的作者和年份标记，同姓同年时保留字母后缀。已定位但尚未验收的证据可用 `python scripts/review_body_evidence.py NEW_RUN_PREFIX RUN_1 RUN_2 RUN_3 --previous-prefix runs/EARLIER_RUN_PREFIX` 定向复核，新的报告保存在独立目录。正文默认有 24 个决策步骤，可通过 `body_max_steps` 单独调整。

配置 Reasoner 后，独立评价验收会单独读取正文定位所得的候选片段，并分别记录明确肯定和明确局限及原文短引。它和引用用途分别存档，报告同时展示两种证据。评价原文必须能回查到对应论文和代表作。同篇论文可以包含两种评价。可用 `independent_evaluation=false` 省去这一次独立验收。使用 `python scripts/compare_evaluations.py SPEC_JSON OUTPUT_DIR` 可以用已有全文比较改动前后。清单中的每个对象包含 `run`、`pair`、`label` 和 `cohort`，已有分类仅用于输出对照。

使用 `python scripts/run_acceptance_sample.py ACCEPTANCE_PREFIX RUN_1 RUN_2 RUN_3 --controls configs/acceptance_controls.json` 可以构建并核查独立的 60 篇正文验收集。对照案例在报告和 `sample-design.json` 中单列，人工评价标签不进入模型的核查输入。验收集的正向比例只描述该验收集。运行中可以使用 `sjtu_progress.py` 查看检查点，或用 `python scripts/watch_audit_batches.py output/progress.html RUN_1 RUN_2 ... --baseline-prefix runs/BASELINE_PREFIX` 生成自动刷新的本地进度页。

~~~powershell
python -m citation_audit run --name "Your Scholar" --affiliation "Your University" --openalex-id A1234567890 --catalog-only
python -m citation_audit resume --run-id RUN_ID
python -m citation_audit replay runs/lu-demo --task TASK_ID
python -m citation_audit revise runs/lu-demo --task TASK_ID --url https://institution.edu/source --author "调查员" --reason "补充公开版本或官方来源"
python -m citation_audit recertify runs/lu-demo --claim CLAIM_ID --author "调查员" --reason "指出待核验的原文归因"
python -m citation_audit check runs/lu-demo --revision REVISION_ID --historical
~~~

以上用大写标识的位置应替换为实际运行记录，目录型输入也支持绝对路径。身份任务追加官方来源时同时传 --slot 署名位次。--catalog-only 可在模型不可用时验证身份、发表记录和引文方向。resume 继续同目录的未完任务，保留已完成的任务和已消耗预算。每个目录同一时刻只运行一个写入进程。遇限流、模型鉴权或超时先排查凭据与服务配置，再用原目录恢复。步数已耗尽的任务保留停止原因，可通过新增公开材料或新的调查范围触发后续调查。

## Agent 架构与设计亮点

```mermaid
flowchart TB
    UI["Web UI / CLI<br/>输入学者与样本配置"] --> CAT["学者消歧 · 代表作筛选 · 候选去重"]
    CAT --> CTRL["Controller 按论文配对派发两类任务"]
    CTRL --> READ
    CTRL --> AUTHORS
    READ["正文取证 · 程序回查<br/>获取全文、定位引文、核对版本与原文"] --> USE
    READ --> EVAL
    AUTHORS["身份取证 · 程序回查<br/>按署名查官方头衔，核对同人关联"] --> IDIN

    USE["引用用途<br/>待验收主张和对应正文"] --> VERIFIER
    EVAL["独立评价<br/>正文循环结束后按条件提交候选原文"] --> VERIFIER
    IDIN["作者身份<br/>头衔来源及论文署名证据"] --> VERIFIER
    VERIFIER["共享 Verifier · 分别发起验收<br/>用途与身份按复杂度路由 · 独立评价使用 Reasoner"]
    VERIFIER --> USEOUT["用途裁决<br/>采用、复用、扩展、比较或背景提及"]
    VERIFIER --> ASSESS["评价裁决<br/>分别记录明确肯定与局限<br/>未确认时保留状态"]
    VERIFIER --> IDOUT["身份裁决<br/>记录已核实作者或未确认原因"]

    USEOUT --> REPORT["汇总报告与证据表<br/>分栏展示三项裁决"]
    ASSESS --> REPORT
    IDOUT --> REPORT
    REPORT --> REPLAY["离线回查原文快照<br/>校验报告、裁决与证据一致性"]
    STATE[("SQLite 检查点 · 原文快照 · 调用记录")] -.- CTRL

    classDef entry fill:#17364d,color:#fff,stroke:#17364d
    classDef body fill:#eaf7f3,color:#143e38,stroke:#52a791
    classDef identity fill:#eef3fc,color:#203e68,stroke:#829ccb
    classDef review fill:#fff3dc,color:#694819,stroke:#c3974d
    classDef storage fill:#f2f4f6,color:#364657,stroke:#a4aeb8
    class UI,CAT,CTRL,VERIFIER,REPORT,REPLAY entry
    class READ,USE,USEOUT body
    class EVAL,ASSESS review
    class AUTHORS,IDIN,IDOUT identity
    class STATE storage
```

[查看流程图 PNG](docs/citetrace-workflow.png)

- **从引文关系进入正文语境**。把每对代表作和后续论文作为独立任务，验证后续论文具体采用、复用、扩展、比较或背景提及。
- **双路取证与两级验收**。正文与身份独立取证，程序复查位置、版本和署名，语义模型核对归因和表述强度。验收反馈可触发补查。
- **按任务复杂度路由模型**。常规动作与复杂验收可以使用不同模型，共享限速、Token 账本及退避策略。
- **记录可回放、运行可恢复**。证据编号连接原文、裁决和报告。扩样复用有效快照和检查点，人工修订单独保存。

详细模块与报告生成说明见 [架构与复现](docs/architecture.md)。

## 数据路径和预算

- Catalog 先验证身份，再从限定年份的发表目录中按被引数或发表年份选代表作。候选排序、公开版本偏好、研究词、抽样上限和排除理由可查。OpenAlex 用 cites 拉取结果并对 referenced_works 做反向确认，Semantic Scholar 使用 citations 返回的 citingPaper 字段。
- Controller 并发派发正文与身份任务，统一注册工具、检查参数、记录动作、限重并控制模型、工具及 HTTP 预算。Agent Loop 按当前原文和缺口决定扩读、换版本、核验身份、提交或停止。
- 程序回查实际版本、参考条目、正文标记、原文偏移和署名位次。独立 LLM Verifier 判断文献归因、评价主体及语义，按需把缺口送回原任务。报告从通过的裁决生成。
- SQLite 保存任务、证据、调用、主张和裁决。快照按 SHA-256 定位、校验并复用。调用先登记，失败与中断状态单独记录。发生中断且远程调用结果未知时保留原预算消耗，恢复时跳过有效的已提交结果。
- 每个任务最大步数是 max_steps，工具预算是 tool_budget，请求预算是 network_budget，重试也消耗 HTTP 或模型预算。model_budget 给 Agent 和 Verifier 共用，verifier_reserve 从 Agent 上限中预留。concurrency 控制任务并行数，各模型角色可降低自己的并行请求数。

## 文件和统计

| 路径 | 用途 |
| --- | --- |
| citation_audit/catalog.py | 目标消歧、发表记录筛选、直接引文、版本归并 |
| citation_audit/fulltext.py、identity.py | PDF/HTML、参考条目定位、候选身份官方核查 |
| citation_audit/controller.py、llm.py | 共用调查循环和兼容模型客户端 |
| citation_audit/state.py、verify.py、report.py | 检查点、回查、两级验收和导出 |
| runs/<运行目录>/report.html | 浏览器可打开的中文报告 |
| evidence.json、coverage.json、catalog.json | 双方作品、快照、证据、筛选、覆盖分母 |
| events.json、actions.json、verdicts.json、failures.json | 动态决策与原始调用记录索引 |
| state.sqlite3、snapshots/ | 完整状态与原始响应、文本及模型动作快照 |
| original/、R-*.html | 首次输出及后续修订，修订理由和关联裁决见 revisions.json |

统计按代表作和后续作品配对，单篇代表作下的不同版本、不同正文位置只计一次。全文缺失、正文未定位、已定位但未验收、身份未确认分别记录。组引会降低归因强度，PDF 栏序和页内字符偏移按程序规范化文本解释，报告页码为 PDF 文件页序。早期在线版本与正式出版日期有时冲突。身份查询只核查有限人次，联合结论需要正文正向材料和同篇作品的已核实署名同时成立。冻结日期为下次运行前的有效配置，在线索引会更新。
