# repo-brief

一个**零第三方依赖**（纯 Python 3.11+ 标准库）的 Linux 内核邮件列表与多源仓库动态 review brief 工具，专为 GitHub Actions 定时/手动触发与开源部署设计。

## 特性
- **内核邮件列表抓取**：通过 `lore.kernel.org` public-inbox Atom REST API 拉取全部（`all`）或指定子系统邮件列表，支持 Xapian 查询、时间窗与去回复过滤。
- **GitHub 仓库抓取**：通过 GitHub REST API 拉取仓库简介、commit 与 PR；自动使用 `GITHUB_TOKEN` / `GH_TOKEN`，遇到 `401`/`403` 自动回退为无鉴权请求。
- **非 GitHub 仓库抓取**：使用浅克隆（`git clone --bare --depth <N>`，默认 `20`，建议 `10–30`）获取近期 commit 记录，先尝试 `--filter=blob:none` 并在不支持时自动回退。
- **本地缓存**：抓取完成后先落盘至 `.cache/repo-brief/<timestamp>/` 与 `latest/`（`fetched_raw.json`、`input_bundle.md`），支持 `--from-cache` 复用。
- **单轮 LLM 分析 + 思考量控制**：直接通过 `urllib` 调用 OpenAI 兼容接口，不依赖任何 agent 框架，无客户端 toolcall 循环，默认 `LLM_THINKING=medium`。
- **双模式搜索补充（抓取完成后 1–2 轮）**：
  - DeepSeek Search API（`POST /v1/tools/search`）：若未显式设置 `DS_API_KEY` 且 LLM 端点为 DeepSeek，自动继承 `LLM_API_KEY`；若无可用 key，则在提示词中明确告知模型禁止使用搜索。
  - 厂商内置搜索（如 DeepSeek `deepseek_web_search`）：支持服务端思考期间内嵌搜索。
- **邮件发送**：纯 Python Markdown 转 HTML，通过 SMTP（SSL / STARTTLS / none）发送 `multipart/alternative` 邮件，可选 IMAP 写入已发送文件夹；若未配置发件人或 SMTP 服务器，自动回退为 `brief@<hostname>` 并直连收件域 MX 25 端口投递（注：GitHub Actions 等环境通常封禁 25 端口，推荐配置认证 SMTP）。
- **TOML 配置 + 环境变量隔离敏感信息**：所有非敏感参数放在 `config.toml`，API key / token / 邮箱密码全部从环境变量读取。

## 快速开始
```bash
cp config.example.toml config.toml
# 编辑 config.toml 配置邮件列表、目标仓库、SMTP 服务器与个性化 prompt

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

## GitHub Actions 部署
仓库内置 [.github/workflows/brief.yml](.github/workflows/brief.yml)，支持 `schedule` 定时与 `workflow_dispatch` 手动触发：
- **默认发信方式**：工作流内默认给 `main.py` 传 `--no-email`，生成并缓存 `brief.md` / `brief.html` / `meta.json` 后交由 `dawidd6/action-send-mail@v24` 发信（同时完整保留内置 Python SMTP / 直连 MX 发信能力，手动触发时勾选 `use_builtin_mailer` 即可切回）。
- 在仓库 **Settings -> Secrets and variables -> Actions** 中配置（Repository 级）：
  - Secrets: `LLM_API_KEY`, `MAIL_PASS`, `MAIL_USERNAME`, `MAIL_SMTP_HOST`, `MAIL_TO`（以及可选 `MAIL_FROM`, `DS_API_KEY`；因 `action-send-mail` 的 `from` 为必填项，未设 `MAIL_FROM` 时自动回退 `MAIL_USERNAME`）
  - Variables: `LLM_BASE_URL`, `LLM_MODEL`, `LLM_THINKING`, `MAIL_SMTP_PORT`, `MAIL_SMTP_SECURITY`
  - `GITHUB_TOKEN` 由 GitHub Actions 自动提供。

## 许可与贡献
详见代码根目录 [agents.md](agents.md)。所有 Python 源文件顶部均包含作者协作声明与 SQLite 祝福语。
