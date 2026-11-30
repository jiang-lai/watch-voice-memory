#!/usr/bin/env python3
"""Watch Voice Memory: Apple Watch / iCloud Voice Memos -> Local Qwen3-ASR (MLX) -> AI-Ready Markdown.

Watches macOS iCloud Voice Memos directory for NEW .m4a / .qta recordings,
converts via native macOS `afconvert` (zero ffmpeg dependency), transcribes
100% locally via Qwen3-ASR on Apple Silicon MLX (or extracts Apple's embedded
`tsrp` transcript), and writes clean Markdown files ready for AI Agents.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import logging
import os
import platform
import re
import signal
import sqlite3
import subprocess
import sys
import tempfile
import time
import wave
from pathlib import Path
from typing import Any, Optional

SRC_DIR = Path(__file__).resolve().parent
REPO_ROOT = SRC_DIR.parent
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from tsrp_extractor import extract_apple_tsrp  # noqa: E402

DEFAULT_CONFIG_PATH = REPO_ROOT / "config.json"
EXAMPLE_CONFIG_PATH = REPO_ROOT / "config.example.json"
STATE_PATH = REPO_ROOT / "state.json"
LOG_DIR = REPO_ROOT / "logs"
LAUNCHD_LABEL = "com.watchvoicememory.watcher"
AUDIO_EXTENSIONS = {".m4a", ".qta", ".wav", ".mp3", ".aac"}
APPLE_EPOCH_OFFSET = 978307200  # 2001-01-01 00:00:00 UTC

_STOP_REQUESTED = False


def _setup_logging(verbose: bool = False, log_to_file: bool = True) -> logging.Logger:
    level = logging.DEBUG if verbose else logging.INFO
    handlers: list[logging.Handler] = [logging.StreamHandler(sys.stdout)]
    if log_to_file:
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        handlers.insert(0, logging.FileHandler(LOG_DIR / "watcher.log", encoding="utf-8"))
    logging.basicConfig(
        level=level,
        format="%(asctime)s [%(levelname)s] %(message)s",
        handlers=handlers,
        force=True,
    )
    return logging.getLogger("watch_voice_memory")


def resolve_config_path(cli_config: Optional[str] = None) -> tuple[Path, bool]:
    """Return (config_path, is_example_fallback)."""
    if cli_config:
        p = Path(cli_config).expanduser().resolve()
        if not p.is_file():
            raise FileNotFoundError(f"Config file not found: {p}")
        return p, False
    if DEFAULT_CONFIG_PATH.is_file():
        return DEFAULT_CONFIG_PATH, False
    if EXAMPLE_CONFIG_PATH.is_file():
        return EXAMPLE_CONFIG_PATH, True
    raise FileNotFoundError(
        f"Neither {DEFAULT_CONFIG_PATH} nor {EXAMPLE_CONFIG_PATH} exists. "
        "Copy config.example.json to config.json first."
    )


def _resolve_path_relative_to(raw_path: str, base_dir: Path) -> str:
    p = Path(raw_path).expanduser()
    if not p.is_absolute():
        p = (base_dir / p).resolve()
    return str(p)


def load_config(config_path: Path) -> dict[str, Any]:
    with config_path.open("r", encoding="utf-8") as f:
        cfg = json.load(f)
    base_dir = config_path.parent
    cfg["voice_memos_dir"] = _resolve_path_relative_to(
        cfg.get(
            "voice_memos_dir",
            "~/Library/Group Containers/group.com.apple.VoiceMemos.shared/Recordings",
        ),
        base_dir,
    )
    cfg["output_dir"] = _resolve_path_relative_to(cfg.get("output_dir", "./transcripts"), base_dir)
    return cfg


def load_state(state_path: Path = STATE_PATH) -> dict[str, Any]:
    if not state_path.exists():
        return {"processed": {}}
    try:
        with state_path.open("r", encoding="utf-8") as f:
            data = json.load(f)
        if "processed" not in data or not isinstance(data["processed"], dict):
            return {"processed": {}}
        return data
    except Exception:
        return {"processed": {}}


def save_state(state: dict[str, Any], state_path: Path = STATE_PATH) -> None:
    tmp = state_path.with_suffix(".json.tmp")
    with tmp.open("w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=2)
    os.replace(tmp, state_path)


def list_voice_memo_files(memos_dir: Path) -> list[Path]:
    """Return non-hidden top-level audio files in Voice Memos directory."""
    if not memos_dir.is_dir():
        return []
    files: list[Path] = []
    for entry in memos_dir.iterdir():
        if not entry.is_file():
            continue
        if entry.name.startswith("."):
            continue
        if entry.suffix.lower() in {".m4a", ".qta"}:
            files.append(entry)
    return sorted(files, key=lambda p: p.name)


def get_recording_metadata(audio_path: Path, memos_dir: Optional[Path] = None) -> dict[str, Any]:
    """Read title, recording time, and duration from CloudRecordings.db (read-only) + afinfo."""
    meta: dict[str, Any] = {
        "title": "",
        "recorded_at": None,
        "duration_sec": None,
    }

    # 1. Try reading CloudRecordings.db in strict read-only mode (never mutates DB)
    db_dir = memos_dir or audio_path.parent
    db_path = db_dir / "CloudRecordings.db"
    if db_path.is_file():
        conn = None
        try:
            conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=2.0)
            cur = conn.cursor()
            cur.execute(
                """
                SELECT ZCUSTOMLABEL, ZENCRYPTEDTITLE, ZDATE, ZDURATION
                FROM ZCLOUDRECORDING
                WHERE ZPATH = ?
                LIMIT 1
                """,
                (audio_path.name,),
            )
            row = cur.fetchone()
            if row:
                custom_label, enc_title, zdate, zduration = row
                meta["title"] = (custom_label or enc_title or "").strip()
                if zdate is not None:
                    ts = float(zdate) + APPLE_EPOCH_OFFSET
                    meta["recorded_at"] = dt.datetime.fromtimestamp(ts)
                if zduration is not None and float(zduration) > 0:
                    meta["duration_sec"] = float(zduration)
        except Exception:
            pass
        finally:
            if conn is not None:
                try:
                    conn.close()
                except Exception:
                    pass

    # 2. Fallback: parse timestamp from filename like "20261128 191500-ABCD1234.qta"
    if meta["recorded_at"] is None:
        m = re.match(r"^(\d{4})(\d{2})(\d{2})\s+(\d{2})(\d{2})(\d{2})", audio_path.stem)
        if m:
            try:
                meta["recorded_at"] = dt.datetime(
                    int(m.group(1)),
                    int(m.group(2)),
                    int(m.group(3)),
                    int(m.group(4)),
                    int(m.group(5)),
                    int(m.group(6)),
                )
            except ValueError:
                pass
    if meta["recorded_at"] is None:
        meta["recorded_at"] = dt.datetime.fromtimestamp(audio_path.stat().st_mtime)

    # 3. Fallback duration via macOS built-in afinfo
    if meta["duration_sec"] is None:
        meta["duration_sec"] = probe_duration_afinfo(audio_path)

    if not meta["title"] or re.match(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$", meta["title"]):
        meta["title"] = "语音记录"

    return meta


def probe_duration_afinfo(audio_path: Path) -> Optional[float]:
    try:
        proc = subprocess.run(
            ["/usr/bin/afinfo", str(audio_path)],
            capture_output=True,
            text=True,
            timeout=15,
        )
        if proc.returncode != 0:
            return None
        for line in proc.stdout.splitlines():
            if "estimated duration:" in line:
                m = re.search(r"estimated duration:\s*([0-9.]+)\s*sec", line)
                if m:
                    return float(m.group(1))
    except Exception:
        return None
    return None


def convert_to_wav_16k_mono(input_path: Path, output_wav: Path) -> None:
    """Convert .m4a / .qta / audio to 16kHz mono 16-bit PCM WAV using macOS afconvert."""
    cmd = [
        "/usr/bin/afconvert",
        "-f",
        "WAVE",
        "-d",
        "LEI16@16000",
        "-c",
        "1",
        str(input_path),
        str(output_wav),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
    if proc.returncode != 0 or not output_wav.is_file() or output_wav.stat().st_size <= 44:
        raise RuntimeError(
            f"afconvert failed (rc={proc.returncode}): {proc.stderr.strip() or proc.stdout.strip()}"
        )


def format_mmss(seconds: float) -> str:
    total = max(0, int(round(seconds)))
    hrs, rem = divmod(total, 3600)
    mins, secs = divmod(rem, 60)
    if hrs > 0:
        return f"{hrs:02d}:{mins:02d}:{secs:02d}"
    return f"{mins:02d}:{secs:02d}"


def sanitize_filename(name: str, max_len: int = 36) -> str:
    cleaned = re.sub(r'[\\/:*?"<>|\r\n\t]+', "_", name).strip(" ._")
    if not cleaned:
        return "语音记录"
    return cleaned[:max_len]


def send_macos_notification(title: str, subtitle: str, message: str) -> None:
    def _esc(s: str) -> str:
        return s.replace("\\", "\\\\").replace('"', '\\"').replace("\n", " ")

    script = (
        f'display notification "{_esc(message)}" '
        f'with title "{_esc(title)}" subtitle "{_esc(subtitle)}"'
    )
    try:
        subprocess.run(["/usr/bin/osascript", "-e", script], capture_output=True, timeout=5)
    except Exception:
        pass


def load_wav_16k_float32(wav_path: Path):
    """Read 16kHz mono 16-bit PCM WAV directly into float32 numpy array (no ffmpeg needed)."""
    import numpy as np

    with wave.open(str(wav_path), "rb") as wf:
        sr = wf.getframerate()
        ch = wf.getnchannels()
        sw = wf.getsampwidth()
        if sr != 16000 or ch != 1 or sw != 2:
            raise RuntimeError(f"Unexpected WAV format: sr={sr}, ch={ch}, sampwidth={sw}")
        raw = wf.readframes(wf.getnframes())
    pcm = np.frombuffer(raw, dtype=np.int16)
    return pcm.astype(np.float32) / 32768.0


def resolve_local_or_hf_model(model_id: str) -> str:
    """Use already-cached HuggingFace snapshot offline when available (0 network latency)."""
    if Path(model_id).exists():
        return model_id
    try:
        from huggingface_hub import snapshot_download

        return snapshot_download(model_id, local_files_only=True)
    except Exception:
        return model_id


def transcribe_with_qwen(
    audio_path: Path,
    model_id: str,
    hotwords: list[str],
    language: Optional[str],
) -> dict[str, Any]:
    """Run local Qwen3-ASR on Apple Silicon via MLX."""
    os.environ.setdefault("HF_HUB_DISABLE_PROGRESS_BARS", "1")
    resolved_model = resolve_local_or_hf_model(model_id)
    if resolved_model != model_id:
        os.environ["HF_HUB_OFFLINE"] = "1"
    import mlx_qwen3_asr  # Lazy import so idle watcher stays tiny (~15MB RAM)

    context = "、".join(w.strip() for w in hotwords if w.strip())
    with tempfile.TemporaryDirectory(prefix="watch_voice_mem_") as tmpdir:
        wav_path = Path(tmpdir) / "audio_16k.wav"
        convert_to_wav_16k_mono(audio_path, wav_path)
        audio_np = load_wav_16k_float32(wav_path)
        t0 = time.time()
        res = mlx_qwen3_asr.transcribe(
            audio_np,
            model=resolved_model,
            context=context,
            language=language,
            return_chunks=True,
            verbose=False,
        )
        elapsed = time.time() - t0
        detected_lang = res.language or ""
        if not detected_lang and res.chunks:
            for ch in res.chunks:
                if ch.get("language"):
                    detected_lang = ch["language"]
                    break
        return {
            "text": (res.text or "").strip(),
            "language": detected_lang or "unknown",
            "chunks": res.chunks or [],
            "elapsed_sec": round(elapsed, 2),
        }


def build_markdown(
    meta: dict[str, Any],
    source_path: Path,
    engine: str,
    model_id: str,
    qwen_result: Optional[dict[str, Any]] = None,
    apple_text: Optional[str] = None,
) -> str:
    recorded_at: dt.datetime = meta["recorded_at"]
    title: str = meta["title"]
    duration_sec: Optional[float] = meta.get("duration_sec")
    dur_human = format_mmss(duration_sec) if duration_sec is not None else "unknown"
    now_str = dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    rec_str = recorded_at.strftime("%Y-%m-%d %H:%M:%S")
    heading_time = recorded_at.strftime("%Y-%m-%d %H:%M")

    language = (qwen_result or {}).get("language", "unknown")
    engine_label = (
        model_id
        if engine == "qwen"
        else (f"{model_id} + apple-tsrp" if engine == "compare" else "apple-tsrp")
    )
    elapsed_line = ""
    if qwen_result and "elapsed_sec" in qwen_result:
        elapsed_line = f"transcribe_elapsed_sec: {qwen_result['elapsed_sec']}\n"

    frontmatter = (
        "---\n"
        f"recorded_at: {rec_str}\n"
        f"title: {json.dumps(title, ensure_ascii=False)}\n"
        f"duration_sec: {round(duration_sec, 1) if duration_sec is not None else 'null'}\n"
        f"duration_human: {dur_human}\n"
        f"language: {language}\n"
        f"engine: {engine_label}\n"
        f"source_file: {json.dumps(source_path.name, ensure_ascii=False)}\n"
        f"transcribed_at: {now_str}\n"
        f"{elapsed_line}"
        "---\n\n"
    )

    lines = [frontmatter, f"# {heading_time} {title}\n\n"]

    if engine in {"qwen", "compare"} and qwen_result is not None:
        header = (
            "## 完整逐字稿（Qwen3-ASR 本地高精版）\n\n"
            if engine == "compare"
            else "## 完整逐字稿\n\n"
        )
        lines.append(header)
        chunks = qwen_result.get("chunks") or []
        if len(chunks) > 1:
            for ch in chunks:
                ch_text = (ch.get("text") or "").strip()
                if not ch_text:
                    continue
                start_s = format_mmss(float(ch.get("start", 0.0)))
                end_s = format_mmss(float(ch.get("end", 0.0)))
                lines.append(f"**[{start_s} - {end_s}]** {ch_text}\n\n")
        else:
            body = qwen_result.get("text") or "（未检测到有效语音）"
            lines.append(f"{body}\n\n")

    if engine in {"apple-tsrp", "compare"}:
        header = (
            "## 苹果原生自带转写（tsrp 对照）\n\n"
            if engine == "compare"
            else "## 完整逐字稿（Apple 原生 tsrp）\n\n"
        )
        lines.append(header)
        lines.append((apple_text or "（该录音文件暂未包含苹果原生 tsrp 转写数据）") + "\n\n")

    return "".join(lines)


def transcribe_single_file(
    audio_path: Path,
    cfg: dict[str, Any],
    engine_override: Optional[str] = None,
    output_dir_override: Optional[Path] = None,
    notify: bool = True,
    logger: Optional[logging.Logger] = None,
) -> Path:
    """Transcribe a single audio file and atomically write Markdown to output_dir."""
    log = logger or logging.getLogger("watch_voice_memory")
    engine = engine_override or cfg.get("engine", "qwen")
    model_id = cfg.get("model", "Qwen/Qwen3-ASR-1.7B")
    hotwords = cfg.get("hotwords", [])
    language = cfg.get("language")
    out_dir = output_dir_override or Path(cfg["output_dir"])
    out_dir.mkdir(parents=True, exist_ok=True)

    meta = get_recording_metadata(audio_path, Path(cfg["voice_memos_dir"]))
    log.info(
        "Transcribing %s (title=%s, dur=%s, engine=%s)",
        audio_path.name,
        meta["title"],
        format_mmss(meta["duration_sec"]) if meta["duration_sec"] else "?",
        engine,
    )

    qwen_result: Optional[dict[str, Any]] = None
    apple_text: Optional[str] = None

    if engine in {"qwen", "compare"}:
        qwen_result = transcribe_with_qwen(audio_path, model_id, hotwords, language)
    if engine in {"apple-tsrp", "compare"}:
        apple_text = extract_apple_tsrp(audio_path)

    md_content = build_markdown(
        meta=meta,
        source_path=audio_path,
        engine=engine,
        model_id=model_id,
        qwen_result=qwen_result,
        apple_text=apple_text,
    )

    ts_prefix = meta["recorded_at"].strftime("%Y-%m-%d_%H%M")
    safe_title = sanitize_filename(meta["title"])
    suffix = "_compare" if engine == "compare" else ("_apple" if engine == "apple-tsrp" else "")
    md_path = out_dir / f"{ts_prefix}_{safe_title}{suffix}.md"
    if md_path.exists():
        short_id = (
            audio_path.stem.split("-")[-1][:6]
            if "-" in audio_path.stem
            else str(int(time.time()))[-4:]
        )
        md_path = out_dir / f"{ts_prefix}_{safe_title}_{short_id}{suffix}.md"

    tmp_md = md_path.with_suffix(".md.tmp")
    tmp_md.write_text(md_content, encoding="utf-8")
    os.replace(tmp_md, md_path)

    log.info("Saved transcript -> %s", md_path)
    if notify and cfg.get("notify_on_complete", True):
        preview = (qwen_result or {}).get("text") or apple_text or "已完成"
        preview = preview[:60] + ("…" if len(preview) > 60 else "")
        send_macos_notification("Watch Voice Memory", md_path.name, preview)
    return md_path


def run_worker_subprocess(
    audio_path: Path,
    config_path: Path,
    engine_override: Optional[str],
    output_dir_override: Optional[Path],
    no_notify: bool,
) -> Path:
    """Spawn a clean subprocess to transcribe one file so GPU/RAM is 100% freed afterward."""
    cmd = [
        sys.executable,
        str(Path(__file__).resolve()),
        "--config",
        str(config_path),
        "--worker-file",
        str(audio_path),
    ]
    if engine_override:
        cmd.extend(["--engine", engine_override])
    if output_dir_override:
        cmd.extend(["--output-dir", str(output_dir_override)])
    if no_notify:
        cmd.append("--no-notify")

    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        err = (proc.stderr or proc.stdout).strip()
        raise RuntimeError(f"Worker failed (rc={proc.returncode}): {err[-800:]}")
    for line in reversed(proc.stdout.splitlines()):
        if line.startswith("OUTPUT_MD:"):
            return Path(line.split("OUTPUT_MD:", 1)[1].strip())
    raise RuntimeError(f"Worker completed without OUTPUT_MD marker. stdout={proc.stdout[-400:]}")


def cmd_baseline(cfg: dict[str, Any], logger: logging.Logger) -> None:
    """Mark all currently existing Voice Memos as baseline so only NEW ones are transcribed."""
    memos_dir = Path(cfg["voice_memos_dir"])
    state = load_state()
    files = list_voice_memo_files(memos_dir)
    now_str = dt.datetime.now().isoformat(timespec="seconds")
    added = 0
    for f in files:
        if f.name not in state["processed"]:
            state["processed"][f.name] = {
                "status": "skipped_baseline",
                "marked_at": now_str,
            }
            added += 1
    save_state(state)
    logger.info(
        "Baseline initialized: %d existing recordings marked skipped (%d total tracked).",
        added,
        len(state["processed"]),
    )


def cmd_list(cfg: dict[str, Any], limit: int = 10) -> None:
    """Print the latest N Markdown transcripts in output_dir."""
    out_dir = Path(cfg["output_dir"])
    if not out_dir.is_dir():
        print(f"No transcripts directory yet: {out_dir}")
        return
    files = sorted(
        (p for p in out_dir.glob("*.md") if p.is_file()),
        key=lambda p: (p.name, p.stat().st_mtime),
        reverse=True,
    )
    if not files:
        print(f"No transcripts found in: {out_dir}")
        return
    for p in files[: max(1, limit)]:
        size_kb = p.stat().st_size / 1024.0
        print(f"{p.name}  ({size_kb:.1f} KB)  ->  {p}")


def cmd_doctor(config_path: Path, is_example: bool, cfg: dict[str, Any]) -> int:
    """Run environment, permission, model, and daemon diagnostics."""
    print("=== Watch Voice Memory Doctor ===")
    issues = 0

    # 1. OS & Arch
    sys_name = platform.system()
    arch = platform.machine()
    if sys_name == "Darwin" and arch == "arm64":
        print(f"[OK] Platform: macOS Apple Silicon ({arch})")
    else:
        print(f"[WARN] Platform: {sys_name} ({arch}) — MLX acceleration requires Apple Silicon macOS")
        issues += 1

    # 2. Config
    if is_example:
        print(f"[WARN] Using fallback {config_path.name}. Copy it to config.json to customize.")
    else:
        print(f"[OK] Config: {config_path}")

    # 3. macOS audio utilities
    for bin_path in ("/usr/bin/afconvert", "/usr/bin/afinfo"):
        if Path(bin_path).is_file():
            print(f"[OK] Native tool: {bin_path}")
        else:
            print(f"[FAIL] Missing macOS native tool: {bin_path}")
            issues += 1

    # 4. Python dependencies & model cache
    try:
        import mlx_qwen3_asr  # noqa: F401
        import numpy  # noqa: F401

        print("[OK] Python deps: mlx-qwen3-asr & numpy installed")
    except Exception as exc:
        print(f"[FAIL] Missing Python dependency: {exc}")
        print("       Run: pip install -r requirements.txt")
        issues += 1

    model_id = cfg.get("model", "Qwen/Qwen3-ASR-1.7B")
    resolved = resolve_local_or_hf_model(model_id)
    if resolved != model_id:
        print(f"[OK] Local model cache ready: {model_id}")
    else:
        print(f"[INFO] Model not cached locally yet: {model_id} (will auto-download on first run)")

    # 5. Voice Memos directory & Full Disk Access
    memos_dir = Path(cfg["voice_memos_dir"])
    real_py = os.path.realpath(sys.executable)
    try:
        if not memos_dir.exists():
            print(f"[WARN] Voice Memos directory not found yet: {memos_dir}")
            print("       Open macOS Voice Memos app once and enable iCloud Voice Memos sync.")
            issues += 1
        else:
            entries = list(memos_dir.iterdir())
            audio_cnt = sum(
                1
                for e in entries
                if e.is_file() and not e.name.startswith(".") and e.suffix.lower() in {".m4a", ".qta"}
            )
            print(f"[OK] Voice Memos readable: {memos_dir} ({audio_cnt} recordings detected)")
    except PermissionError:
        print(f"[FAIL] Permission denied reading: {memos_dir}")
        print("       Grant macOS Full Disk Access to the real Python binary:")
        print(f"       -> {real_py}")
        print("       System Settings -> Privacy & Security -> Full Disk Access -> '+' -> Cmd+Shift+G -> paste path above.")
        issues += 1

    # 6. Output directory
    out_dir = Path(cfg["output_dir"])
    print(f"[OK] Output directory: {out_dir}")

    # 7. LaunchAgent status
    plist_path = Path.home() / "Library" / "LaunchAgents" / f"{LAUNCHD_LABEL}.plist"
    if plist_path.is_file():
        uid = os.getuid()
        proc = subprocess.run(
            ["launchctl", "print", f"gui/{uid}/{LAUNCHD_LABEL}"],
            capture_output=True,
            text=True,
        )
        if proc.returncode == 0:
            print(f"[OK] launchd service loaded: {LAUNCHD_LABEL}")
        else:
            print(f"[WARN] launchd plist exists but service is not loaded: {plist_path}")
    else:
        print(f"[INFO] launchd service not installed yet (run ./scripts/install.sh to enable background daemon)")

    print("=================================")
    if issues == 0:
        print("All core checks passed!")
        return 0
    print(f"Completed with {issues} issue(s) to address above.")
    return 1


def cmd_watch(
    cfg: dict[str, Any],
    config_path: Path,
    engine_override: Optional[str],
    output_dir_override: Optional[Path],
    no_notify: bool,
    logger: logging.Logger,
) -> None:
    """Continuously watch iCloud Voice Memos directory for new recordings."""
    global _STOP_REQUESTED

    def _handle_signal(signum, _frame):
        global _STOP_REQUESTED
        logger.info("Received signal %s, shutting down gracefully...", signum)
        _STOP_REQUESTED = True

    signal.signal(signal.SIGTERM, _handle_signal)
    signal.signal(signal.SIGINT, _handle_signal)

    memos_dir = Path(cfg["voice_memos_dir"])
    poll_sec = max(1, int(cfg.get("poll_interval_sec", 3)))
    stability_sec = max(2, int(cfg.get("stability_wait_sec", 6)))
    min_bytes = int(cfg.get("min_file_bytes", 4096))

    pending: dict[str, tuple[int, float, float]] = {}

    logger.info("Watcher started. Monitoring: %s", memos_dir)
    logger.info(
        "Output directory: %s | Engine: %s",
        output_dir_override or cfg["output_dir"],
        engine_override or cfg.get("engine"),
    )

    permission_warned = False

    while not _STOP_REQUESTED:
        try:
            state = load_state()
            processed = state["processed"]
            files = list_voice_memo_files(memos_dir)
            if permission_warned:
                logger.info("Voice Memos directory access restored! Resuming normal watch.")
                permission_warned = False
            current_names = {f.name for f in files}

            for stale in list(pending.keys()):
                if stale not in current_names or stale in processed:
                    pending.pop(stale, None)

            now = time.time()
            for f in files:
                if f.name in processed:
                    continue
                try:
                    st = f.stat()
                except FileNotFoundError:
                    continue
                if st.st_size < min_bytes:
                    continue

                prev = pending.get(f.name)
                if prev is None or prev[0] != st.st_size or prev[1] != st.st_mtime:
                    pending[f.name] = (st.st_size, st.st_mtime, now)
                    continue

                if now - prev[2] < stability_sec:
                    continue

                if probe_duration_afinfo(f) is None:
                    pending[f.name] = (st.st_size, st.st_mtime, now)
                    continue

                logger.info("Detected new stable recording: %s (%d bytes)", f.name, st.st_size)
                try:
                    out_md = run_worker_subprocess(
                        audio_path=f,
                        config_path=config_path,
                        engine_override=engine_override,
                        output_dir_override=output_dir_override,
                        no_notify=no_notify,
                    )
                    state = load_state()
                    state["processed"][f.name] = {
                        "status": "done",
                        "output": str(out_md),
                        "processed_at": dt.datetime.now().isoformat(timespec="seconds"),
                    }
                    save_state(state)
                    pending.pop(f.name, None)
                except Exception as exc:
                    logger.error("Failed to transcribe %s: %s", f.name, exc)
                    state = load_state()
                    retries = int(state["processed"].get(f.name, {}).get("retries", 0)) + 1
                    if retries >= 3:
                        state["processed"][f.name] = {
                            "status": "error",
                            "error": str(exc)[:300],
                            "retries": retries,
                            "processed_at": dt.datetime.now().isoformat(timespec="seconds"),
                        }
                        save_state(state)
                        pending.pop(f.name, None)
                    else:
                        pending[f.name] = (st.st_size, st.st_mtime, now + 15)
        except PermissionError:
            if not permission_warned:
                real_py = os.path.realpath(sys.executable)
                logger.warning(
                    "Waiting for macOS Full Disk Access on: %s "
                    "(System Settings -> Privacy & Security -> Full Disk Access)",
                    real_py,
                )
                permission_warned = True
            for _ in range(10):
                if _STOP_REQUESTED:
                    break
                time.sleep(1)
            continue
        except Exception as exc:
            logger.exception("Watcher loop error: %s", exc)

        for _ in range(poll_sec):
            if _STOP_REQUESTED:
                break
            time.sleep(1)

    logger.info("Watcher stopped.")


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Watch Voice Memory: Apple Watch / Voice Memos local AI transcriber"
    )
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--watch", action="store_true", help="Run continuous background watcher")
    group.add_argument(
        "--baseline",
        action="store_true",
        help="Mark existing recordings as skipped baseline so only NEW ones are transcribed",
    )
    group.add_argument("--file", type=str, help="Manually transcribe a single audio file")
    group.add_argument("--doctor", action="store_true", help="Run environment & permission self-check")
    group.add_argument(
        "--list",
        type=int,
        nargs="?",
        const=10,
        metavar="N",
        help="List latest N transcribed Markdown files (default: 10)",
    )
    group.add_argument("--worker-file", type=str, help=argparse.SUPPRESS)

    parser.add_argument(
        "--config",
        type=str,
        default=None,
        help="Path to config.json (default: ./config.json)",
    )
    parser.add_argument(
        "--engine",
        choices=["qwen", "apple-tsrp", "compare"],
        default=None,
        help="Override transcription engine (default from config.json)",
    )
    parser.add_argument(
        "--output-dir",
        type=str,
        default=None,
        help="Override output Markdown directory",
    )
    parser.add_argument("--no-notify", action="store_true", help="Disable macOS notification")
    parser.add_argument("--verbose", action="store_true", help="Verbose logging")
    args = parser.parse_args()

    config_path, is_example = resolve_config_path(args.config)
    cfg = load_config(config_path)
    out_override = Path(args.output_dir).expanduser().resolve() if args.output_dir else None

    if args.doctor:
        sys.exit(cmd_doctor(config_path, is_example, cfg))

    if args.list is not None:
        if out_override:
            cfg["output_dir"] = str(out_override)
        cmd_list(cfg, limit=args.list)
        return

    logger = _setup_logging(verbose=args.verbose, log_to_file=True)

    if args.baseline:
        cmd_baseline(cfg, logger)
    elif args.watch:
        cmd_watch(cfg, config_path, args.engine, out_override, args.no_notify, logger)
    elif args.file:
        audio_path = Path(args.file).expanduser().resolve()
        if not audio_path.is_file():
            logger.error("File not found: %s", audio_path)
            sys.exit(1)
        out_md = transcribe_single_file(
            audio_path=audio_path,
            cfg=cfg,
            engine_override=args.engine,
            output_dir_override=out_override,
            notify=not args.no_notify,
            logger=logger,
        )
        print(f"Saved: {out_md}")
    elif args.worker_file:
        audio_path = Path(args.worker_file).expanduser().resolve()
        out_md = transcribe_single_file(
            audio_path=audio_path,
            cfg=cfg,
            engine_override=args.engine,
            output_dir_override=out_override,
            notify=not args.no_notify,
            logger=logger,
        )
        print(f"OUTPUT_MD:{out_md}")


if __name__ == "__main__":
    main()
