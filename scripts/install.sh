#!/usr/bin/env bash
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "$0")/.." && pwd)"
VENV_DIR="$REPO_ROOT/.venv"
LABEL="com.watchvoicememory.watcher"
PLIST_PATH="$HOME/Library/LaunchAgents/${LABEL}.plist"

echo "==> Installing Watch Voice Memory into: $REPO_ROOT"

if [[ "$(uname -s)" != "Darwin" || "$(uname -m)" != "arm64" ]]; then
  echo "[WARN] This workflow is optimized for Apple Silicon macOS (M1/M2/M3/M4)."
fi

# 1. Create virtual environment & install dependencies
if command -v uv >/dev/null 2>&1; then
  echo "==> Using uv to create .venv and install dependencies..."
  uv venv "$VENV_DIR" --python 3.12 --allow-existing 2>/dev/null || uv venv "$VENV_DIR" --allow-existing
  uv pip install --python "$VENV_DIR/bin/python" -r "$REPO_ROOT/requirements.txt"
else
  echo "==> Using python3 -m venv to create .venv and install dependencies..."
  python3 -m venv "$VENV_DIR"
  "$VENV_DIR/bin/pip" install --upgrade pip
  "$VENV_DIR/bin/pip" install -r "$REPO_ROOT/requirements.txt"
fi

# 2. Initialize config.json from config.example.json if not present
if [[ ! -f "$REPO_ROOT/config.json" ]]; then
  cp "$REPO_ROOT/config.example.json" "$REPO_ROOT/config.json"
  echo "==> Created config.json from config.example.json (edit hotwords/output_dir as needed)."
else
  echo "==> Keeping existing config.json."
fi

mkdir -p "$REPO_ROOT/logs" "$REPO_ROOT/transcripts"

# 3. Initialize baseline (skip historical Voice Memos; only transcribe NEW ones)
echo "==> Attempting to initialize baseline for existing recordings..."
if ! "$VENV_DIR/bin/python" "$REPO_ROOT/src/watch_voice_memos.py" --baseline; then
  echo "[INFO] Baseline skipped for now (likely awaiting macOS Full Disk Access permission)."
  echo "       After granting Full Disk Access, run:"
  echo "       $VENV_DIR/bin/python $REPO_ROOT/src/watch_voice_memos.py --baseline"
fi

# 4. Install macOS launchd background service
mkdir -p "$HOME/Library/LaunchAgents"
cat > "$PLIST_PATH" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>Label</key>
    <string>${LABEL}</string>

    <key>ProgramArguments</key>
    <array>
        <string>${VENV_DIR}/bin/python</string>
        <string>${REPO_ROOT}/src/watch_voice_memos.py</string>
        <string>--watch</string>
    </array>

    <key>WorkingDirectory</key>
    <string>${REPO_ROOT}</string>

    <key>EnvironmentVariables</key>
    <dict>
        <key>LC_ALL</key>
        <string>en_US.UTF-8</string>
        <key>LANG</key>
        <string>en_US.UTF-8</string>
        <key>PYTHONUNBUFFERED</key>
        <string>1</string>
        <key>PATH</key>
        <string>/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin</string>
    </dict>

    <key>RunAtLoad</key>
    <true/>

    <key>KeepAlive</key>
    <true/>

    <key>ThrottleInterval</key>
    <integer>10</integer>

    <key>StandardOutPath</key>
    <string>${REPO_ROOT}/logs/launchd_stdout.log</string>

    <key>StandardErrorPath</key>
    <string>${REPO_ROOT}/logs/launchd_stderr.log</string>
</dict>
</plist>
EOF

UID_NUM="$(id -u)"
launchctl bootout "gui/${UID_NUM}/${LABEL}" 2>/dev/null || true
launchctl bootstrap "gui/${UID_NUM}" "$PLIST_PATH"
echo "==> Loaded launchd daemon: ${LABEL}"

# 5. Run diagnostics so user sees exact Full Disk Access path if needed
echo ""
"$VENV_DIR/bin/python" "$REPO_ROOT/src/watch_voice_memos.py" --doctor || true
