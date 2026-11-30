# Watch Voice Memory（手表语音记忆库）

> 别急着多买一台容易吃灰的 AI 录音硬件：用已经戴在手腕上的 **Apple Watch** + Mac 本地开源 **Qwen3-ASR (MLX)**，零额外硬件、零 API 费用、100% 本地离线，把现实世界的高密度语音上下文低摩擦沉淀成 AI 可直接提炼分析的 Markdown 记忆库。

[English README](./README_EN.md) · [AI 提炼分析接入指南](./prompts/README.md) · [输出样例](./examples/sample-transcript.md)

> [!NOTE]
> **当前版本：`v0.1`（Quiet Release · 个人真实工作流沉淀）**
> 本项目是一名产品经理为解决自己“日常聊天、面试、通勤冒出好想法却总忘记录音”的真实痛点，结合 AI Vibe Coding 搭建并日常自用的开源工作流。
> - **已验证环境**：Apple Silicon Mac（M1–M4，macOS）+ Apple Watch（Ultra 系列支持侧边操作按钮盲按；普通款可用表盘复杂功能）+ iCloud 语音备忘录同步。
> - **维护边界**：开源分享按需自取，**不承诺 Windows / Linux / Intel Mac 适配或全平台客服支持**；欢迎提 PR 一起完善。

---

## 为什么做这套东西？（而不是买 AI 录音挂坠或搞 24 小时全自动录音）

1. **不想多带一个容易忘带的硬件**：市面上的 AI 录音卡片/挂坠动辄上千且常伴随云端转写订阅费，少带一天就断档；手表本来就天天戴在腕上。
2. **24 小时无感录音大多是伪需求**：watchOS 底层不允许第三方 App 在无操作时偷偷开麦；就算硬录十小时，90% 也是环境废话和隐私雷区。我们老忘记录音，往往不是不想按，而是**掏手机 → 解锁 → 找 App** 要 5–6 秒，聊到兴头上大脑会本能放弃。
3. **把记录摩擦压到 0.5 秒，同时守住本地隐私**：手腕盲按半秒开录 → 停录后自动同步回 Mac → 本机跑开源模型原封不动落盘 Markdown → 回到电脑前一句大白话让 AI 提炼复盘。数据 100% 留在你自己的硬盘里。

---

## 整体工作流架构

```mermaid
flowchart LR
    A["Apple Watch / iPhone<br/>0.5s 盲按原生语音备忘录"] --> B["iCloud 静默同步<br/>.qta / .m4a + 元数据"]
    B --> C["Mac 后台 launchd 守护<br/>空载 ~15MB 内存"]
    C --> D["macOS 原生 afconvert<br/>零 ffmpeg 依赖转 16k WAV"]
    D --> E["本地 Qwen3-ASR (MLX)<br/>子进程按需加载 + 热词纠偏"]
    E --> F["Markdown 逐字稿落盘<br/>transcripts/YYYY-MM-DD_*.md"]
    F --> G["AI Agent / Obsidian 提炼分析<br/>Antigravity · Claude Code · Cursor"]
```

### 核心特性

- **零额外成本 & 100% 本地离线**：使用 Apple Silicon MLX 运行开源 [Qwen3-ASR](https://huggingface.co/Qwen/Qwen3-ASR-1.7B)，首次缓存模型后全程断网可跑；实测 55 秒中英混杂音频在 M4 Max 上仅需约 **2.7 秒**。
- **零 `ffmpeg` 依赖**：直接调用 macOS 内置 `afconvert` / `afinfo` / `osascript`，环境极其干净。
- **空载极低内存**：常驻监听进程只占 ~15MB 内存；检测到新录音才启动独立子进程加载模型，转写完成自动释放全部 GPU/内存。
- **兼容苹果最新格式**：完整支持经典 `.m4a` 与新版 QuickTime `.qta` 容器，只读解析 `CloudRecordings.db` 获取标题与时长，内置纯 Python 苹果原生 `tsrp` 逐字稿提取器（支持 `--engine compare` 一键对照评测）。
- **个人热词纠偏**：在 `config.json` 配置高频行业术语/英文词后，显著减少中英混杂转写错字（如 `Vibe Coding`、`AIGC`、`MCP`）。
- **开箱即用的「提炼分析」闭环**：内置 [prompts/](./prompts/README.md) 规则与模板，直接对接 Antigravity / Claude Code / Cursor / Obsidian。

---

## 5 分钟快速上手

### 第 1 步：配置 Apple Watch 0.5 秒盲录（推荐姿势）

- **Apple Watch Ultra 系列**：在手表或 iPhone「Watch」App → **操作按钮** → 绑定原生 **语音备忘录**。想录时手腕盲按 0.5 秒即开录。
- **Apple Watch 普通款**：在常用表盘角落放一个原生「语音备忘录」复杂功能，抬腕点一下即录。
- **防亮屏打断技巧**：开录后顺手按一下表冠回表盘、手掌轻盖屏幕息屏，或打开控制中心的**「影院模式」**，抬手喝水也不会一直亮着红色录音波形。
- **开启 iCloud 同步**：确保手表、iPhone 与 Mac 登录同一 Apple ID，并在系统设置 → iCloud → 语音备忘录中开启同步（且在 Mac 上打开过一次「语音备忘录」App）。

### 第 2 步：克隆并一键安装（Mac 端）

```bash
git clone https://github.com/asikamonaadore-cmd/watch-voice-memory.git
cd watch-voice-memory
chmod +x scripts/install.sh scripts/uninstall.sh
./scripts/install.sh
```

安装脚本会自动完成：
1. 创建隔离 `.venv` 并安装 `mlx-qwen3-asr` 与 `numpy`（优先使用 `uv`，未安装则自动回退 `python3 -m venv`）；
2. 从 `config.example.json` 生成你的本地 `config.json`（已被 `.gitignore` 忽略，绝不会被提交）；
3. 尝试标记历史录音为基线（`--baseline`），**默认只转写安装后的新录音**，不会把你过去几年的老录音全刷一遍；
4. 安装并启动 macOS `launchd` 后台守护服务（开机自启、自动保活）；
5. 运行 `--doctor` 自检并打印权限提示。

### 第 3 步：授予 macOS「完全磁盘访问权限」（关键一步！）

macOS 保护 `~/Library/Group Containers/group.com.apple.VoiceMemos.shared/Recordings` 目录，因此需要给虚拟环境指向的**真实 Python 可执行文件**放行权限：

1. 运行自检命令获取本机准确路径：
   ```bash
   ./.venv/bin/python src/watch_voice_memos.py --doctor
   ```
2. 若看到 `Permission denied`，复制终端里打印出的真实路径（`-> /.../python3.x`）；
3. 打开 **系统设置 → 隐私与安全性 → 完全磁盘访问权限** → 点击左下角 `+` → 按 `Cmd + Shift + G` 粘贴刚才的路径并添加勾选；
4. 补跑一次基线初始化并重启后台服务：
   ```bash
   ./.venv/bin/python src/watch_voice_memos.py --baseline
   launchctl kickstart -k "gui/$(id -u)/com.watchvoicememory.watcher"
   ```

现在在手表上录一段 10 秒测试语音，停录后等几秒同步到 Mac，桌面就会弹出通知，并在 `transcripts/` 中生成干净的 Markdown 文件！

### 第 4 步：接入你的 AI Agent 完成「提炼分析」闭环

打开 [prompts/README.md](./prompts/README.md)，按你常用的工具（Antigravity / Claude Code / Cursor / Obsidian）复制对应规则文件到工作区。之后回到电脑前，直接用大白话对 AI 说：

> “读一下最新的语音备忘录，按面试复盘模板帮我提炼关键问答和改进点。”

---

## 常用命令行

```bash
PY="./.venv/bin/python"
APP="src/watch_voice_memos.py"

# 1. 环境、权限与后台服务一键自检
$PY $APP --doctor

# 2. 查看最近生成的 10 条逐字稿
$PY $APP --list 10

# 3. 手动转写任意外部/历史音频文件（支持 .m4a / .qta / .wav / .mp3）
$PY $APP --file "/path/to/audio.m4a"

# 4. 对照评测神器：同一条录音同时输出「Qwen3-ASR vs 苹果原生 tsrp」
$PY $APP --file "/path/to/recording.qta" --engine compare

# 5. 查看实时后台日志
tail -f logs/watcher.log

# 6. 一键卸载后台服务（不会删除 transcripts/ 与 config.json）
./scripts/uninstall.sh
```

---

## 配置说明（`config.json`）

安装后编辑根目录的 `config.json` 即可自定义行为（例如将 `output_dir` 直接指向你的 Obsidian 仓库）：

```json
{
  "engine": "qwen",
  "model": "Qwen/Qwen3-ASR-1.7B",
  "language": null,
  "hotwords": ["Apple Watch", "Vibe Coding", "Agent", "MCP"],
  "voice_memos_dir": "~/Library/Group Containers/group.com.apple.VoiceMemos.shared/Recordings",
  "output_dir": "./transcripts",
  "poll_interval_sec": 3,
  "stability_wait_sec": 6,
  "min_file_bytes": 4096,
  "notify_on_complete": true
}
```

- `engine`：`qwen`（默认本地 Qwen3-ASR）、`apple-tsrp`（零模型直接提取苹果内嵌逐字稿）、`compare`（双引擎对照）。
- `hotwords`：填入你常说的行业词、英文词或项目名，会作为上下文词表喂给 Qwen3-ASR 提升专词准确率。
- `language`：留 `null` 自动识别中英混杂；如纯英文可填 `"English"`。

---

## 隐私与合规提醒

- **数据隔离**：本项目所有音频解析与 ASR 推理均 100% 在本机完成，不上传任何第三方语音 API；`.gitignore` 已默认屏蔽 `transcripts/`、`config.json`、`state.json`、`logs/` 及所有音频后缀，防止误提交个人隐私。
- **沟通体面与合规底线**：如果你在面对面交谈、面试或多人会议中记录语音，**请务必提前礼貌告知并征得对方同意**。关闭手表亮屏只是为了不让亮红波形打断交流节奏，切勿用于未经同意的偷录。

---

## Roadmap（`v0.1` → `v1.0`）

- [x] `v0.1`：Apple Watch / iCloud 自动监听 + Qwen3-ASR (MLX) 本地转写 + `.qta`/`.m4a` 苹果 `tsrp` 解析 + 一键安装脚本 + `--doctor` 自检 + AI 提炼分析规则模板
- [ ] `v0.2`：补充 4 类真实嘈杂环境压测基准表（咖啡馆 / 街头有风 / 袖口遮挡 / 外放会议，含 `Qwen3-ASR` vs 苹果原生对照数据）
- [ ] `v0.3`：超长录音（45–60 分钟）稳定性验证与可选本地降噪 / 说话人分离探索
- [ ] `v1.0`：补齐实拍一镜到底 GIF 演示与完整视频拆解链接

---

## 致谢（Acknowledgements）

本项目站在优秀开源基础设施的肩膀上构建，特别感谢：
- [Qwen3-ASR](https://huggingface.co/Qwen/Qwen3-ASR-1.7B)（Alibaba Qwen Team）
- [mlx-qwen3-asr](https://pypi.org/project/mlx-qwen3-asr/) & [Apple MLX](https://github.com/ml-explore/mlx)

## License

[MIT License](./LICENSE)
