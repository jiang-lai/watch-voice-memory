"""Pure-Python extractor for Apple Voice Memos embedded `tsrp` transcript atom.

Supports both:
- Classic MP4 `.m4a` `tsrp` box
- Newer QuickTime `.qta` (`MooV`) `meta -> keys ("com.apple.VoiceMemos.tsrp") -> ilst -> data`
"""

from __future__ import annotations

import json
import struct
from pathlib import Path
from typing import Any, Optional

CONTAINER_ATOMS = {b"moov", b"udta", b"trak", b"mdia", b"minf", b"stbl", b"ilst"}


def _iter_atoms(data: bytes, start: int = 0, end: Optional[int] = None):
    """Recursively yield (atom_type, payload_bytes) from an MP4/QuickTime binary."""
    if end is None:
        end = len(data)
    pos = start
    while pos + 8 <= end:
        size, atom_type = struct.unpack(">I4s", data[pos : pos + 8])
        header_len = 8
        if size == 1:
            if pos + 16 > end:
                break
            size = struct.unpack(">Q", data[pos + 8 : pos + 16])[0]
            header_len = 16
        elif size == 0:
            size = end - pos
        if size < header_len or pos + size > end:
            break

        payload_start = pos + header_len
        payload_end = pos + size
        yield atom_type, data[payload_start:payload_end]

        if atom_type in CONTAINER_ATOMS:
            yield from _iter_atoms(data, payload_start, payload_end)
        elif atom_type == b"meta":
            # ISO MP4 `meta` is a FullBox (+4 bytes version/flags); QuickTime `meta` is not.
            if payload_start + 8 <= payload_end:
                _, first_child = struct.unpack(">I4s", data[payload_start : payload_start + 8])
                if first_child in {b"hdlr", b"keys", b"ilst"}:
                    yield from _iter_atoms(data, payload_start, payload_end)
                elif payload_start + 4 < payload_end:
                    yield from _iter_atoms(data, payload_start + 4, payload_end)
        pos += size


def _parse_qta_meta_tsrp(data: bytes) -> Optional[bytes]:
    """Parse QuickTime `meta` containing `keys` ('com.apple.VoiceMemos.tsrp') + `ilst`."""
    marker = b"VoiceMemos.tsrp"
    marker_idx = data.find(marker)
    if marker_idx == -1:
        return None

    ilst_idx = data.find(b"ilst", marker_idx, marker_idx + 2048)
    if ilst_idx == -1 or ilst_idx < 4:
        return None
    ilst_size = struct.unpack(">I", data[ilst_idx - 4 : ilst_idx])[0]
    ilst_start = ilst_idx + 4
    ilst_end = min(len(data), ilst_idx - 4 + ilst_size)

    pos = ilst_start
    while pos + 8 <= ilst_end:
        entry_size = struct.unpack(">I", data[pos : pos + 4])[0]
        if entry_size < 16 or pos + entry_size > ilst_end:
            break
        entry = data[pos + 8 : pos + entry_size]
        if b"attributedString" in entry or b"runs" in entry:
            data_idx = entry.find(b"data")
            if data_idx != -1 and data_idx >= 4:
                dsize = struct.unpack(">I", entry[data_idx - 4 : data_idx])[0]
                # `data` box payload has 8-byte type+locale header before raw bytes
                return entry[data_idx + 12 : min(len(entry), data_idx - 4 + dsize)]
            return entry
        pos += entry_size
    return None


def _find_tsrp_payload(data: bytes) -> Optional[bytes]:
    """Locate the `tsrp` transcript payload in either `.qta` or `.m4a` containers."""
    # 1. Newer QuickTime `.qta` metadata format (com.apple.VoiceMemos.tsrp)
    qta_payload = _parse_qta_meta_tsrp(data)
    if qta_payload:
        return qta_payload

    # 2. Classic MP4 `.m4a` `tsrp` box
    for atom_type, payload in _iter_atoms(data):
        if atom_type == b"tsrp":
            return payload

    # 3. Fallback scan for standalone `tsrp` box
    idx = 0
    while True:
        idx = data.find(b"tsrp", idx)
        if idx == -1 or idx < 4:
            return None
        size = struct.unpack(">I", data[idx - 4 : idx])[0]
        if 8 < size <= len(data) - (idx - 4):
            payload = data[idx + 4 : idx - 4 + size]
            if b"{" in payload[:64]:
                return payload
        idx += 4


def _extract_text_from_json(obj: Any) -> str:
    """Extract clean transcript text from Apple's AttributedString JSON payload."""
    if not isinstance(obj, dict):
        return ""

    attr = obj.get("attributedString")
    if isinstance(attr, dict):
        runs = attr.get("runs")
        if isinstance(runs, list):
            parts = [item for item in runs if isinstance(item, str)]
            if parts:
                return "".join(parts).strip()
        text = attr.get("string") or attr.get("text")
        if isinstance(text, str):
            return text.strip()

    if isinstance(attr, list):
        parts = [item for item in attr if isinstance(item, str)]
        if parts:
            return "".join(parts).strip()

    if isinstance(obj.get("runs"), list):
        parts = [item for item in obj["runs"] if isinstance(item, str)]
        if parts:
            return "".join(parts).strip()
    if isinstance(obj.get("text"), str):
        return obj["text"].strip()
    return ""


def extract_apple_tsrp(audio_path: str | Path) -> Optional[str]:
    """Extract Apple's built-in on-device transcript from a Voice Memos .m4a/.qta file."""
    path = Path(audio_path)
    if not path.is_file():
        return None
    data = path.read_bytes()
    payload = _find_tsrp_payload(data)
    if not payload:
        return None

    json_start = payload.find(b"{")
    if json_start == -1:
        return None
    raw = payload[json_start:]
    try:
        obj = json.loads(raw.decode("utf-8", errors="ignore"))
    except json.JSONDecodeError:
        last_brace = raw.rfind(b"}")
        if last_brace == -1:
            return None
        try:
            obj = json.loads(raw[: last_brace + 1].decode("utf-8", errors="ignore"))
        except json.JSONDecodeError:
            return None

    text = _extract_text_from_json(obj)
    return text or None
