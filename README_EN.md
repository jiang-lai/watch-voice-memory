# Watch Voice Memory

> Turn the **Apple Watch** already on your wrist into a **$0 hardware, $0 API fee, 100% offline local AI voice memory pipeline** on Apple Silicon Macs — powered by native Voice Memos, iCloud sync, local **Qwen3-ASR (MLX)**, and ready-to-use AI Agent analysis rules.

[中文文档](./README.md) · [AI Analysis Prompts](./prompts/README.md) · [Sample Output](./examples/sample-transcript.md)

> [!NOTE]
> **Status: `v0.1` (Quiet Release)**
> Built by a Product Manager via AI Vibe Coding to solve a real daily friction: capturing high-density spoken context (meetings, interviews, walks, brainstorms) in **0.5 seconds** without buying another AI pendant or sending private audio to cloud APIs.
> - **Tested on**: Apple Silicon macOS (M1–M4) + Apple Watch + iCloud Voice Memos.
> - **Scope**: Shared as-is as a personal workflow; Windows/Linux/Intel Mac support is not promised. PRs are welcome!

---

## Architecture

```mermaid
flowchart LR
    A["Apple Watch / iPhone<br/>0.5s Native Voice Memos"] --> B["iCloud Silent Sync<br/>.qta / .m4a + Metadata"]
    B --> C["macOS launchd Watcher<br/>~15MB Idle RAM"]
    C --> D["macOS Native afconvert<br/>Zero ffmpeg Dependency"]
    D --> E["Local Qwen3-ASR (MLX)<br/>Subprocess + Custom Hotwords"]
    E --> F["Markdown Transcripts<br/>transcripts/YYYY-MM-DD_*.md"]
    F --> G["AI Agent / Obsidian Analysis<br/>Antigravity · Claude Code · Cursor"]
```

## Key Highlights

- **$0 Extra Hardware & 100% Local**: Runs open-source [Qwen3-ASR](https://huggingface.co/Qwen/Qwen3-ASR-1.7B) natively on Apple Silicon via MLX. Once cached locally, zero network calls are needed (~2.7s for a 55s bilingual recording on M4 Max).
- **Zero `ffmpeg` Dependency**: Uses macOS built-in `afconvert`, `afinfo`, `osascript`, and `launchd`.
- **Tiny Idle Footprint**: The background daemon uses ~15MB RAM when idle; transcription spawns an isolated subprocess that releases 100% of GPU/unified memory immediately after completion.
- **Full `.qta` & `.m4a` Support**: Read-only SQLite lookup on `CloudRecordings.db` for titles/timestamps, plus a pure-Python extractor for Apple's embedded `tsrp` transcript atom (`--engine compare` lets you benchmark Qwen3-ASR vs Apple side by side).
- **End-to-End AI Analysis Layer**: Includes drop-in rules for Antigravity (`GEMINI.md`), Claude Code (`CLAUDE.md`), Cursor (`.cursor/rules/`), Obsidian, and structured review templates in [prompts/](./prompts/README.md).

## Quick Start (5 Minutes)

1. **Watch Setup**: Map your Apple Watch Ultra Action Button (or a Watch Face complication) to native **Voice Memos**, and enable iCloud sync for Voice Memos on Watch, iPhone, and Mac.
2. **Install on Mac**:
   ```bash
   git clone https://github.com/asikamonaadore-cmd/watch-voice-memory.git
   cd watch-voice-memory
   chmod +x scripts/install.sh scripts/uninstall.sh
   ./scripts/install.sh
   ```
3. **Grant macOS Full Disk Access**:
   Run `./.venv/bin/python src/watch_voice_memos.py --doctor` to print the exact resolved Python binary path, then add it under **System Settings → Privacy & Security → Full Disk Access**.
4. **Baseline & Restart**:
   ```bash
   ./.venv/bin/python src/watch_voice_memos.py --baseline
   launchctl kickstart -k "gui/$(id -u)/com.watchvoicememory.watcher"
   ```
5. **Connect Your AI Agent**: Follow [prompts/README.md](./prompts/README.md) so you can simply ask your agent *"read my latest voice memo and summarize action items"*.

## CLI Commands

```bash
PY="./.venv/bin/python"
APP="src/watch_voice_memos.py"

$PY $APP --doctor                                    # Self-check OS, deps, permissions, daemon
$PY $APP --list 10                                   # List latest 10 Markdown transcripts
$PY $APP --file "/path/to/audio.m4a"                 # Manually transcribe a file
$PY $APP --file "/path/to/memo.qta" --engine compare # Compare Qwen3-ASR vs Apple native tsrp
./scripts/uninstall.sh                               # Remove launchd daemon (keeps transcripts)
```

## Privacy & Consent

All audio conversion and speech recognition run strictly on your local Mac. Personal recordings, `transcripts/`, `config.json`, `state.json`, and `logs/` are explicitly ignored via `.gitignore`. When recording conversations involving other people, always inform them and obtain consent beforehand.

## Acknowledgements & License

Powered by [Qwen3-ASR](https://huggingface.co/Qwen/Qwen3-ASR-1.7B), [mlx-qwen3-asr](https://pypi.org/project/mlx-qwen3-asr/), and [Apple MLX](https://github.com/ml-explore/mlx). Released under the [MIT License](./LICENSE).
