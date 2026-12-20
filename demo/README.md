# CiteTrace Demo

Demo 复用当前分支的 CiteTrace 调查与验收后端。王瑞、陈露和俞凯通过「调查预设」填充表单，提交后读取 `docs/experiments/demo-samples.zip` 内对应的调查结果。自定义任务的摘要和完整报告由同一轮输出生成。

## 本地启动

```powershell
python -m pip install -r requirements.txt
python -m citation_audit.demo
```

本地地址为 `http://127.0.0.1:8766/`。运行自定义调查前，在启动服务的环境配置所需的模型和检索密钥。仅检索模式只生成候选目录，使用 OpenAlex 时仅需配置 OpenAlex。服务每实例同一时间运行一个调查，结果最多可访问 24 小时。点击「终止运行」会结束本地调查进程，进程退出后可提交下一项任务。

调查表单的必填区常驻显示七类输入。学者姓名用论文中的英文署名，身份线索至少填写机构、主页或 ORCID 中的一项。Token 预算适用于本次完整调查的所有模型角色，下次请求的估算消耗先占用预算，再根据服务返回的用量结算。响应缺少用量时保留调用前的估算。

## Render 配置

独立 Python Web Service 使用 `demo/research-console` 分支。构建命令为 `pip install -r requirements.txt`，启动命令为 `python -m citation_audit.demo`，健康检查为 `/healthz`。

在服务的 **Environment** 添加需要的变量。

| 变量 | 用途 |
| --- | --- |
| `CITETRACE_DEMO_MODEL_KEY` | 完整调查所需的交大模型密钥。模型地址为 `https://models.sjtu.edu.cn/api/v1`，默认 `deepseek-chat` 和 `deepseek-reasoner`。 |
| `CITETRACE_DEMO_ACCESS_CODE` | 选填。扩样完整调查使用此访问码。公开小样本、仅检索和页面上的三个调查预设无需访问码。 |
| `OPENALEX_API_KEY` | 使用 OpenAlex 检索作者、候选论文或发起调查时所需的服务端密钥。 |
| `TAVILY_API_KEY` | 可选，供施引作者的官方身份取证。 |

模型和 OpenAlex 密钥仅从运行环境读取。历史样例和报告下载无需配置密钥。 [Render 环境变量](https://render.com/docs/configure-environment-variables)
