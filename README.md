# repo-brief

一个**零第三方依赖**（纯 Python 3.11+ 标准库）的 Linux 内核邮件列表与多源仓库动态 review brief 工具，专为 GitHub Actions 定时/手动触发与开源部署设计。

## 能获取的信息
- 内核邮件列表（支持不同兴趣方向）
- git 仓库的comments review
- github 仓库release review

## 特性
- **内核邮件列表抓取**：通过 `lore.kernel.org` public-inbox Atom REST API 拉取全部（`all`）或指定子系统邮件列表，支持 Xapian 查询（如 `dfn:drivers/*`）、时间窗与去回复过滤。
- **GitHub 仓库抓取**：通过 GitHub REST API 拉取仓库简介、**Releases**、commit 与 PR；每个仓库可通过 `interest = ["releases", "commits", "prs"]` 自由组合关注项（固定优先拉取并展示 Release）。自动使用 `GITHUB_TOKEN` / `GH_TOKEN`，遇到 `401`/`403` 自动回退为无鉴权请求。
- **Release 汇总与可选 Review**：无论是否开启 Review，正文最前方都会固定列出近期发版的仓库、版本号和 Release 链接；开启 `[release].review = true` 且配置了 LLM 时，会仅基于 Release 说明单独生成 Release Review。
- **非 GitHub 仓库抓取**：使用浅克隆（`git clone --bare --depth <N>`，默认 `20`，建议 `10–30`）获取近期 commit 记录，先尝试 `--filter=blob:none` 并在不支持时自动回退。
- **本地缓存**：抓取完成后先落盘至 `.cache/repo-brief/<timestamp>/` 与 `latest/`（`fetched_raw.json`、`input_bundle.md`、`search_results.json`、`brief.md`、`brief.html`、`meta.json`），支持 `--from-cache` 复用。
- **单轮 LLM 分析 + 思考量控制**：直接通过 `urllib` 调用 OpenAI 兼容接口，不依赖任何 agent 框架，无客户端 toolcall 循环，默认 `LLM_THINKING=medium`、默认模型 `deepseek-flash`。默认流式接收，每 100 个 token 输出一行 `received N tokens in T seconds.`（适配不支持进度条的 CI 日志）。
- **两种总结模式**：`detailed`（详细评审，默认）与 `concise`（精简：只列出新增/变更了什么，不解释，commit/链接可省略），通过 `[general].mode` 或 `--mode` 切换。
- **双模式搜索补充（抓取完成后 1–2 轮）**：
  - DeepSeek Search API（`POST /v1/tools/search`）：若未显式设置 `DS_API_KEY` 且 LLM 端点为 DeepSeek，自动继承 `LLM_API_KEY`；若无可用 key，则在提示词中明确告知模型禁止使用搜索。
  - 厂商内置搜索（如 DeepSeek `deepseek_web_search`）：支持服务端思考期间内嵌搜索。
- **投递方式**：
  - **GitHub Actions（默认）**：发布到 Issue（带日期正文 + `.md`/`.html` Release 附件），再通过 Server酱 推送微信通知。
  - **内置 Python 邮件（本地运行）**：纯 Python Markdown 转 HTML，通过 SMTP（SSL / STARTTLS / none）发送 `multipart/alternative` 邮件，可选 IMAP 写入已发送文件夹；若未配置发件人或 SMTP 服务器，自动回退为 `brief@<hostname>` 并直连收件域 MX 25 端口投递。
  - **Server酱微信推送（本地也可用）**：`python3 -m repo_brief.serverchan --title ... --desp-file ...`，SendKey 从环境变量或 `.env` 的 `SERVERCHAN_SENDKEY` 读取。
- **TOML 配置 + 环境变量隔离敏感信息**：所有非敏感参数放在 `config.toml`，API key / token / 邮箱密码全部从环境变量读取。

## 快速开始
```bash
cp config.example.toml config.toml
# 编辑 config.toml 配置邮件列表、目标仓库、LLM、搜索、个性化 prompt 与邮件参数

export LLM_BASE_URL="https://api.deepseek.com"
export LLM_API_KEY="your-api-key"
export LLM_THINKING="medium"
export MAIL_PASS="your-mail-password"

# 仅抓取并缓存
python3 main.py --config config.toml --fetch-only

# 试运行（生成报告并缓存，不发邮件）
python3 main.py --config config.toml --dry-run

# 精简模式（只列出变更）
python3 main.py --config config.toml --mode concise --lookback-days 1 --dry-run

# 正式运行并发送邮件
python3 main.py --config config.toml
```

## `MAIL_*` 环境变量使用说明
所有 `MAIL_*` 环境变量优先级均**高于** `config.toml` 的 `[mail]` 段；若未设置，则回退使用 TOML 配置或内置默认值。

| 变量名 | 作用 | GitHub Actions 存放位置 | 默认值 / 回退规则 |
| --- | --- | --- | --- |
| `MAIL_SMTP_HOST` | SMTP 服务器地址（如 `smtp.example.com`） | Repository **Secret** | 回退 `[mail].smtp_host`；均为空时本地内置发信切为直连 MX 25 端口，Action 发信跳过 |
| `MAIL_SMTP_PORT` | SMTP 端口（常见 `465` / `587` / `994`） | Repository **Variable** | 回退 `[mail].smtp_port`（默认 `465`） |
| `MAIL_SMTP_SECURITY` | 加密方式：`ssl` / `starttls` / `none` | Repository **Variable** | 回退 `[mail].smtp_security`（默认 `ssl`）；在 workflow 中会显式转为 `action-send-mail` 的 `secure` / `require_tls`（兼容 `994` 等非 `465` 的 SSL 端口） |
| `MAIL_USERNAME` | SMTP 登录账号（通常与发信邮箱相同；兼容别名 `MAIL_USER`） | Repository **Secret** | 回退 `[mail].username` |
| `MAIL_PASS` | SMTP 密码或授权码（兼容别名 `MAIL_PASSWORD`，可通过 `[mail].password_env` 自定义变量名） | Repository **Secret** | **仅从环境变量读取**，绝不写入配置文件或日志 |
| `MAIL_FROM` | 发件人地址（支持纯邮箱或 `显示名 <邮箱>`） | Repository **Secret**（可选） | 未设时回退 `MAIL_USERNAME`；内置发信仍为空时回退 `brief@<hostname>`（`action-send-mail` 中 `from` 为必填项，需至少设置 `MAIL_FROM` 或 `MAIL_USERNAME`） |
| `MAIL_FROM_NAME` | 内置发信时使用的发件人显示名 | 可选环境变量 | 回退 `[mail].from_name`（默认 `"Repo Brief"`） |
| `MAIL_TO` | 收件人地址，多个地址用英文逗号 `,` 分隔 | Repository **Secret** | 回退 `[mail].to_addrs` |

## Fork 部署快速配置（环境变量）
Fork 本仓库后，到你仓库的 **Settings → Secrets and variables → Actions** 配置以下项即可启用每日精简汇报（Issue #2）与每周详细汇报（Issue #1）：

- **Repository secrets**（加密存储）：
  - `LLM_API_KEY`：大模型 API Key（不填也可跑通，但会跳过 Release Review 与 LLM 总结）
  - `SERVERCHAN_SENDKEY`：Server酱 SendKey（可选，不填则跳过微信推送）
  - `DS_API_KEY`：DeepSeek 搜索 Key（可选；`LLM_BASE_URL` 为 `https://api.deepseek.com` 时自动继承 `LLM_API_KEY`）
- **Repository variables**（非敏感）：
  - `LLM_BASE_URL`：如 `https://api.deepseek.com`
  - `LLM_MODEL`：如 `deepseek-flash`
  - `LLM_THINKING`：默认 `medium`
- **自动提供**：`GITHUB_TOKEN` 由 GitHub Actions 自动注入（工作流仅需 `contents: read` 与 `issues: write`，不会在本仓库发布 Release）。

## GitHub Actions 部署
仓库内置两个工作流（均支持定时与 `workflow_dispatch` 手动触发）：

| 工作流 | 时间 | 模式 | 回看 | 搜索 | 发布到 |
| --- | --- | --- | --- | --- | --- |
| [daily-concise.yml](.github/workflows/daily-concise.yml) | 每天 08:00（UTC+8） | `concise` | 1 天 | 定时运行时关闭 | Issue **#3** |
| [weekly-detailed.yml](.github/workflows/weekly-detailed.yml) | 每周一 09:00（UTC+8） | `detailed` | 7 天 | 开启 | Issue **#1** |
| [release-only-sample.yml](.github/workflows/release-only-sample.yml) | 仅手动触发 | `concise`（仅 Release） | 可输入 | 关闭 | Actions Summary & Artifact |

每次运行流程：
1. 生成简报（日志中每 100 token 输出一次进度）。
2. 把**带日期的完整正文**回复到对应 Issue（不存在会自动创建；超长自动分段），并把 `.md` / `.html` 等缓存打包为 Actions Artifact（不发布 Release）。
3. 通过 Server酱 推送微信：标题为 `YYYY-MM-DD 仓库更改概要（每日精简/每周详细）`，正文依次为 Issue 评论地址、`.md` 文件地址和本次完整正文（超过约 30KB 时截断）。

在仓库 **Settings -> Secrets and variables -> Actions** 中配置 Repository 级：
- Secrets: `LLM_API_KEY`, `SERVERCHAN_SENDKEY`（可选 `DS_API_KEY`；未设 `SERVERCHAN_SENDKEY` 时跳过微信推送）
- Variables: `LLM_BASE_URL`, `LLM_MODEL`, `LLM_THINKING`
- `GITHUB_TOKEN` 由 GitHub Actions 自动提供（工作流已声明 `contents: write` 与 `issues: write`）。

> Server酱免费版每天 5 条：每日任务 1 条 + 每周任务 1 条，手动调试时可取消勾选 `notify` 节省额度。

## 贡献指南
详见代码根目录 [agents.md](agents.md)。
