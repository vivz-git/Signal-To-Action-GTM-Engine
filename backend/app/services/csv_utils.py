"""Shared CSV parsing and validation helpers."""

from __future__ import annotations

import csv
import io
import json
import uuid
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from fastapi import UploadFile
from pydantic import ValidationError

MAX_CSV_BYTES = 5 * 1024 * 1024  # 5 MB safety limit
MAX_CSV_ROWS = 10_000


class CSVFormatError(ValueError):
    """Raised when an uploaded CSV file cannot be decoded or lacks required columns."""


async def read_bounded_upload(
    file: UploadFile,
    *,
    max_bytes: int = MAX_CSV_BYTES,
) -> bytes:
    """Read an uploaded file up to max_bytes, rejecting oversized payloads early."""
    chunks: list[bytes] = []
    total = 0
    chunk_size = 64 * 1024
    while True:
        remaining_budget = (max_bytes + 1) - total
        chunk = await file.read(min(chunk_size, remaining_budget))
        if not chunk:
            break
        total += len(chunk)
        if total > max_bytes:
            raise CSVFormatError(
                f"CSV file exceeds maximum allowed size of {max_bytes // (1024 * 1024)} MB."
            )
        chunks.append(chunk)
    return b"".join(chunks)


@dataclass(frozen=True)
class ParsedCSVRow:
    """Normalized CSV row paired with its 1-based data row number (header = row 1)."""

    row_number: int
    data: dict[str, str]


def parse_csv_rows(
    csv_bytes: bytes,
    *,
    required_columns: set[str],
    max_bytes: int = MAX_CSV_BYTES,
    max_rows: int = MAX_CSV_ROWS,
) -> tuple[list[str], list[ParsedCSVRow]]:
    """Decode UTF-8 CSV bytes, validate required headers, and yield non-empty rows."""
    if not csv_bytes or not csv_bytes.strip():
        raise CSVFormatError("Uploaded CSV file is empty.")

    if len(csv_bytes) > max_bytes:
        raise CSVFormatError(f"CSV file exceeds maximum allowed size of {max_bytes // (1024 * 1024)} MB.")

    try:
        text = csv_bytes.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise CSVFormatError("CSV file must be valid UTF-8 encoded text.") from exc

    reader = csv.DictReader(io.StringIO(text, newline=""))
    if not reader.fieldnames:
        raise CSVFormatError("CSV file is missing a header row.")

    headers = [h.strip() for h in reader.fieldnames if h is not None and h.strip()]
    header_set = set(headers)
    missing = sorted(required_columns - header_set)
    if missing:
        raise CSVFormatError(f"CSV is missing required column(s): {', '.join(missing)}")

    rows: list[ParsedCSVRow] = []
    for row_number, raw_row in enumerate(reader, start=2):
        cleaned: dict[str, str] = {}
        for key, value in raw_row.items():
            if key is None:
                continue
            norm_key = key.strip()
            if not norm_key:
                continue
            cleaned[norm_key] = (value or "").strip()

        # Skip completely blank lines
        if not any(cleaned.values()):
            continue

        if len(rows) >= max_rows:
            raise CSVFormatError(f"CSV exceeds maximum allowed row count ({max_rows}).")

        rows.append(ParsedCSVRow(row_number=row_number, data=cleaned))

    if not rows:
        raise CSVFormatError("CSV contains headers but no data rows.")

    return headers, rows


def format_validation_error(exc: ValidationError) -> tuple[str | None, str]:
    """Extract the first concise field name and message from a Pydantic ValidationError."""
    errors = exc.errors()
    if not errors:
        return None, str(exc)
    first = errors[0]
    loc = ".".join(str(part) for part in first.get("loc", [])) or None
    msg = first.get("msg", "Invalid value")
    return loc, msg


_FORMULA_TRIGGER_CHARS = frozenset({"=", "+", "-", "@"})


def _is_control_or_whitespace(ch: str) -> bool:
    return ch.isspace() or ord(ch) < 32 or ord(ch) == 127


def sanitize_csv_cell(value: Any) -> str:
    """Format a scalar or structured cell safely and defend against spreadsheet formula injection.

    Numeric types (int, float, Decimal) are formatted directly without modification.
    Text values whose first character is tab/CR/LF, or whose first non-whitespace/non-control
    character is '=', '+', '-', or '@', are prefixed with a single quote.
    """
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float, Decimal)):
        return str(value)
    if isinstance(value, datetime):
        dt = value if value.tzinfo is not None else value.replace(tzinfo=UTC)
        return dt.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    if isinstance(value, uuid.UUID):
        return str(value)
    if isinstance(value, (dict, list, tuple)):
        text_val = json.dumps(value, ensure_ascii=False, sort_keys=True)
    else:
        text_val = str(value)

    if not text_val:
        return ""

    idx = 0
    length = len(text_val)
    while idx < length and _is_control_or_whitespace(text_val[idx]):
        idx += 1

    starts_with_tab_or_newline = text_val[0] in {"\t", "\r", "\n"}
    first_significant_is_trigger = idx < length and text_val[idx] in _FORMULA_TRIGGER_CHARS
    if starts_with_tab_or_newline or first_significant_is_trigger:
        return f"'{text_val}"
    return text_val


def render_csv_document(
    headers: Sequence[str],
    rows: Iterable[Sequence[Any]],
) -> bytes:
    """Render headers and rows into a formula-safe UTF-8 CSV document."""
    buf = io.StringIO(newline="")
    writer = csv.writer(buf, lineterminator="\n")
    writer.writerow([sanitize_csv_cell(h) for h in headers])
    for row in rows:
        writer.writerow([sanitize_csv_cell(cell) for cell in row])
    return buf.getvalue().encode("utf-8")
