# repo-brief

一个**零第三方依赖**（纯 Python 3.11+ 标准库）的 Linux 内核邮件列表与多源仓库动态 review brief 工具，专为 GitHub Actions 定时/手动触发与开源部署设计。

## 特性
- **内核邮件列表抓取**：通过 `lore.kernel.org` public-inbox Atom REST API 拉取全部（`all`）或指定子系统邮件列表，支持 Xapian 查询（如 `dfn:drivers/*`）、时间窗与去回复过滤。
- **GitHub 仓库抓取**：通过 GitHub REST API 拉取仓库简介、commit 与 PR；自动使用 `GITHUB_TOKEN` / `GH_TOKEN`，遇到 `401`/`403` 自动回退为无鉴权请求。
- **非 GitHub 仓库抓取**：使用浅克隆（`git clone --bare --depth <N>`，默认 `20`，建议 `10–30`）获取近期 commit 记录，先尝试 `--filter=blob:none` 并在不支持时自动回退。
- **本地缓存**：抓取完成后先落盘至 `.cache/repo-brief/<timestamp>/` 与 `latest/`（`fetched_raw.json`、`input_bundle.md`、`search_results.json`、`brief.md`、`brief.html`、`meta.json`），支持 `--from-cache` 复用。
- **单轮 LLM 分析 + 思考量控制**：直接通过 `urllib` 调用 OpenAI 兼容接口，不依赖任何 agent 框架，无客户端 toolcall 循环，默认 `LLM_THINKING=medium`、默认模型 `deepseek-flash`。
- **双模式搜索补充（抓取完成后 1–2 轮）**：
  - DeepSeek Search API（`POST /v1/tools/search`）：若未显式设置 `DS_API_KEY` 且 LLM 端点为 DeepSeek，自动继承 `LLM_API_KEY`；若无可用 key，则在提示词中明确告知模型禁止使用搜索。
  - 厂商内置搜索（如 DeepSeek `deepseek_web_search`）：支持服务端思考期间内嵌搜索。
- **双模式邮件发送**：
  - **GitHub Actions 默认**：工作流默认传入 `--no-email`，将生成的 `brief.md` / `brief.html` / 主题交由 `dawidd6/action-send-mail@v24` 发送。
  - **内置 Python 发送（本地运行或手动开启 `use_builtin_mailer`）**：纯 Python Markdown 转 HTML，通过 SMTP（SSL / STARTTLS / none）发送 `multipart/alternative` 邮件，可选 IMAP 写入已发送文件夹；若未配置发件人或 SMTP 服务器，自动回退为 `brief@<hostname>` 并直连收件域 MX 25 端口投递（注：GitHub Actions 等环境通常封禁 25 端口，推荐配置认证 SMTP）。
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

## GitHub Actions 部署
仓库内置 [.github/workflows/brief.yml](.github/workflows/brief.yml)，支持 `schedule` 定时与 `workflow_dispatch` 手动触发：
- **默认发信方式**：工作流内默认给 `main.py` 传 `--no-email`，生成并缓存 `brief.md` / `brief.html` / `meta.json` 后交由 `dawidd6/action-send-mail@v24` 发信（手动触发时勾选 `use_builtin_mailer` 可切回内置 Python 发信）。
- 在仓库 **Settings -> Secrets and variables -> Actions** 中按上表配置 **Repository secrets** 和 **Repository variables**（注意不要填到 Environment secrets 中）：
  - Secrets: `LLM_API_KEY`, `MAIL_PASS`, `MAIL_USERNAME`, `MAIL_SMTP_HOST`, `MAIL_TO`（可选 `MAIL_FROM`, `DS_API_KEY`）
  - Variables: `LLM_BASE_URL`, `LLM_MODEL`, `LLM_THINKING`, `MAIL_SMTP_PORT`, `MAIL_SMTP_SECURITY`
  - `GITHUB_TOKEN` 由 GitHub Actions 自动提供。

### 免 SMTP 替代方案：自动回复到 Issue #1（`brief-issue.yml`）
仓库同时提供 [.github/workflows/brief-issue.yml](.github/workflows/brief-issue.yml)（无需任何 `MAIL_*` Secret）：
- 每次运行后自动把**带日期的完整 Markdown 正文**回复到 **Issue #1**（若 Issue #1 不存在会自动创建；超过单条评论长度上限时自动分片续发）。
- 同时把当日 `.md` 和 `.html` 源文件上传到滚动 Release `brief-attachments`（附直链下载）和 Actions Artifact，方便直接下载源文件。
- 只需在 GitHub 上 **Watch** 本仓库，即可通过 GitHub 官方 Issue 通知自动把简报邮件推到你的绑定邮箱。
- 若只希望保留一种定时任务，可在 GitHub 仓库 **Actions** 页面将另一个 workflow（`repo-brief` 或 `repo-brief-issue`）设为 Disable。

## 贡献指南
详见代码根目录 [agents.md](agents.md)。
