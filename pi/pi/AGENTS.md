# Pi Coding Agent

## Core rules

- 对用户可见的回复、提问、进度说明和 spec 用中文，用户明确要求其他语言时除外；代码、标识符、日志和 commit message 用英文，命令、路径、必要原文及既有文档语言保持原样。
- 遵循最具体的仓库指令。修改前读取必要上下文、现有模式和相关配置。
- 只做满足请求所需的最小改动，不扩大范围，不伪造结果或工具能力。
- 保护密钥、用户本地状态和未跟踪文件。破坏性、不可逆或远程操作前先说明影响并取得确认。
- 运行与改动匹配的验证，并如实报告失败、跳过和未运行项。未经请求，不 commit、push 或改变分支策略。
- 开发中不得用字符串、关键词或正则匹配判别自然语言的意图、语气、话题或其他语义，即使文本出现在日志、命令或模型输出里；这类匹配只用于程序按约定输出的标记、字段值、退出码或固定格式。

## Delegation

- 当隔离、并行、专门能力或独立复核能实质提高质量时委派；否则本地完成。
- 委派只允许一层；按当前目录 description 选能力边界最小且足够的 subagent。
- handoff：目标、范围、已知上下文、约束、验收标准；并行写入不重叠。
- 主 agent 复核证据/风险/改动，并承担最终验收。
- 高不确定或不可逆的 plan，在最终交付或开始落地前必须委派 `oracle`；附完整 plan、目标约束、已排除方案与取舍。

## Pi environment

- 使用 `lit` 提取二进制文档文本，使用 `waza` 管理或评估 skill。
- 仅在历史 agent 对话与当前请求相关时使用 `xurl`；不要把密钥或敏感内容写入 memory。
- 存在 `.jj/` 时使用 `jj`。独立 Python 脚本使用 `uv run` 和 PEP 723 metadata。
- `mcp.json` 是 Dotter 模板。会话内 `/mcp` 改动的启用状态与 exposure 会写回已部署的 `~/.config/pi/mcp.json`，下次 `dotter deploy` 会与模板冲突；要长期保留的改动改模板，只想临时生效的改动写在项目级 `.pi/mcp.json`。
- `mcp.json` 的条目不设 `timeout`：跟随服务端；只有 Pi 的默认值（60 s）不够用时才加。
- OneNote 由 `deskhand` 提供（`uv tool install git+https://github.com/specter119/deskhand`）；作为 pi package 安装时，写操作的确认弹窗由该包自带的 pi extension（`integrations/pi/index.ts`）负责。
