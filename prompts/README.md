# Watch Voice Memory — AI 提炼分析接入指南

光把语音转成逐字稿只是前半段；这套工作流最省心的后半段，是回到电脑前**用一句大白话直接让你的 AI Agent 读取最新逐字稿，并按场景提炼成复盘、待办或灵感卡片**。

## 方式一：给 AI Agent 加上“自然语言读取规则”（推荐）

将 `agent-rules/` 下对应工具的规则文件复制到你的工作区，把其中的 `<PATH_TO_WATCH_VOICE_MEMORY>` 替换为你本机的实际仓库路径：

| 你使用的 AI 工具 | 使用哪个规则文件 | 放置位置 |
| :--- | :--- | :--- |
| **Antigravity / Gemini CLI** | `agent-rules/GEMINI.md` | 追加到你的工作区根目录 `GEMINI.md` |
| **Claude Code** | `agent-rules/CLAUDE.md` | 追加到你的工作区根目录 `CLAUDE.md` |
| **Cursor** | `agent-rules/cursor-rule.mdc` | 复制到工作区 `.cursor/rules/voice-memory.mdc` |

配置好之后，你无需记住任何路径或文件名，直接对 AI 说：
- “读一下最新的语音备忘录，帮我提炼核心观点和待办。”
- “看看今天下午那条手表录音，按面试复盘模板帮我找卡点。”
- “刚才把 `Vibe Coding` 转错字了，帮我加进热词表。”

## 方式二：配合场景分析模板（`templates/`）

`templates/` 目录提供了 3 套开箱即用的结构化提炼模板，你可以直接把模板内容发给任意大模型，或让 Agent 在读取录音后按对应模板输出：

- `templates/interview-review.md`：面试 / 深度交流复盘（追问拆解、表达短板、优化话术）
- `templates/idea-capture.md`：散步 / 通勤碎片灵感整理（核心洞察、反直觉观点、下一步验证动作）
- `templates/meeting-notes.md`：外放会议 / 同步沟通纪要（决策结论、Action Items、风险点）

## 方式三：无缝接入 Obsidian / Logseq

直接修改仓库根目录 `config.json` 中的 `output_dir`，将其指向你的 Obsidian Vault 里的某个子目录（例如 `~/Documents/MyVault/Inbox/VoiceMemos`），即可实现**手表盲按结束 → 几秒后自动变成一条带 YAML Frontmatter 的本地笔记**。
