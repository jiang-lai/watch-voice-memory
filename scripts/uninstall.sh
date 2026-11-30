#!/usr/bin/env bash
set -euo pipefail

LABEL="com.watchvoicememory.watcher"
PLIST_PATH="$HOME/Library/LaunchAgents/${LABEL}.plist"
UID_NUM="$(id -u)"

echo "==> Stopping and removing launchd daemon: ${LABEL}"
launchctl bootout "gui/${UID_NUM}/${LABEL}" 2>/dev/null || true
if [[ -f "$PLIST_PATH" ]]; then
  rm -f "$PLIST_PATH"
  echo "==> Removed $PLIST_PATH"
else
  echo "==> Plist not found (already uninstalled)."
fi

echo "==> Done. Your local transcripts/ and config.json were NOT deleted."
