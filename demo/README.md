# CiteTrace Demo

Demo 复用当前分支的 CiteTrace 调查与验收后端。首页可直接浏览王瑞、陈露与俞凯的公开历史报告，实时任务的摘要和完整报告由同一轮输出生成。历史样例始终使用 `docs/experiments/2026-12-18` 已公开归档。

## 本地启动

```powershell
python -m pip install -r requirements.txt
python -m citation_audit.demo
```

本地地址为 `http://127.0.0.1:8766/`。默认界面支持自行提供模型和检索密钥。实时调查有完整模式与仅检索模式，后者只生成候选目录。服务每实例同一时间运行一个调查，结果最多可访问 24 小时。

## Render 配置

独立 Python Web Service 使用 `demo/research-console` 分支。构建命令为 `pip install -r requirements.txt`，启动命令为 `python -m citation_audit.demo`，健康检查为 `/healthz`。

在服务的 **Environment** 添加需要的变量。

| 变量 | 用途 |
| --- | --- |
| `CITETRACE_DEMO_MODEL_KEY` | 可选。提供服务端交大模型密钥。模型地址为 `https://models.sjtu.edu.cn/api/v1`，默认 `deepseek-chat` 和 `deepseek-reasoner`。服务端凭据用于标准小样本。 |
| `CITETRACE_DEMO_ACCESS_CODE` | 可选。为服务端模型凭据配置共享访问码。访问码启用后，用户可以输入访问码，或使用自己的模型密钥。 |
| `OPENALEX_API_KEY` | 供服务端检索及调查。也可在发起单次调查时提交自己的密钥。 |
| `TAVILY_API_KEY` | 可选，供施引作者的官方身份取证。 |

密钥与访问码填写在 Render 环境配置中。网页在任务提交成功后清空凭据输入框。 [Render 环境变量](https://render.com/docs/configure-environment-variables)
