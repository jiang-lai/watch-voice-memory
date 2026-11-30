# Watch Voice Memory Rules

When the user asks to read, summarize, or review their latest voice memo / Apple Watch recording (e.g., "read my latest voice memo", "review what I just recorded", "summarize today's recordings"):

1. **Transcript directory**: `<PATH_TO_WATCH_VOICE_MEMORY>/transcripts/`
   - Contains local Markdown transcripts named `YYYY-MM-DD_HHMM_<title>.md`.
   - Pick the newest `.md` file by filename/mtime unless the user specifies a date or count.
2. **Sync/transcription fallback**: If a just-finished recording hasn't appeared yet, inspect `<PATH_TO_WATCH_VOICE_MEMORY>/logs/watcher.log` to check whether iCloud sync or local MLX transcription is still in progress.
3. **Read-only archive**: Never modify or overwrite files inside `transcripts/`. Present summaries, action items, or structured notes in the conversation (or write derived notes to a separate folder if requested).
4. **Hotword tuning**: If the user reports a misrecognized term/jargon, append the exact spelling to `hotwords` in `<PATH_TO_WATCH_VOICE_MEMORY>/config.json`.
