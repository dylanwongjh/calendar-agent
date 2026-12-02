"""Pure-Python RFC 5545 recurrence helpers for Calendar Agent."""

from __future__ import annotations

import calendar
import re
from datetime import date, datetime, timedelta
from typing import Any

import pytz

SGT = pytz.timezone("Asia/Singapore")
VALID_FREQS = {"DAILY", "WEEKLY", "MONTHLY", "YEARLY"}
WEEKDAY_TO_INDEX = {"MO": 0, "TU": 1, "WE": 2, "TH": 3, "FR": 4, "SA": 5, "SU": 6}
DATE_ONLY_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def parse_date_str(value: Any) -> date | None:
    """Parse a strict YYYY-MM-DD date string, returning None if invalid."""
    if not isinstance(value, str):
        return None
    cleaned = value.strip()
    if not DATE_ONLY_RE.match(cleaned):
        return None
    try:
        return date.fromisoformat(cleaned)
    except ValueError:
        return None


def _parse_datetime_sgt(value: Any) -> datetime | None:
    """Parse an ISO 8601 datetime string and normalize it to Asia/Singapore."""
    if not isinstance(value, str) or not value.strip():
        return None
    raw = value.strip()
    if raw.endswith("Z"):
        raw = raw[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(raw)
    except ValueError:
        return None
    if dt.tzinfo is None:
        return SGT.localize(dt)
    return dt.astimezone(SGT)


def validate_and_normalize_recurrence(recurrence: Any) -> dict[str, Any] | None:
    """Validate and normalize a structured recurrence dictionary.

    Returns None when the input is missing or does not contain a valid `freq`.
    If both `until` and `count` are provided, `until` takes precedence per spec.
    """
    if not isinstance(recurrence, dict):
        return None

    freq = recurrence.get("freq")
    if not isinstance(freq, str):
        return None
    freq = freq.strip().upper()
    if freq not in VALID_FREQS:
        return None

    raw_interval = recurrence.get("interval", 1)
    try:
        interval = int(raw_interval) if raw_interval is not None else 1
    except (TypeError, ValueError):
        interval = 1
    if interval < 1:
        interval = 1

    normalized: dict[str, Any] = {
        "freq": freq,
        "interval": interval,
    }

    raw_byday = recurrence.get("byday")
    if isinstance(raw_byday, list):
        seen: set[str] = set()
        valid_days: list[str] = []
        for item in raw_byday:
            if isinstance(item, str):
                code = item.strip().upper()
                if code in WEEKDAY_TO_INDEX and code not in seen:
                    seen.add(code)
                    valid_days.append(code)
        valid_days.sort(key=lambda code: WEEKDAY_TO_INDEX[code])
        if valid_days:
            normalized["byday"] = valid_days

    until_date = parse_date_str(recurrence.get("until"))
    if until_date is not None:
        normalized["until"] = until_date.isoformat()
    else:
        raw_count = recurrence.get("count")
        if raw_count is not None:
            try:
                count = int(raw_count)
                if count >= 1:
                    normalized["count"] = count
            except (TypeError, ValueError):
                pass

    exdates_set: set[str] = set()
    raw_exdates = recurrence.get("exdates")
    if isinstance(raw_exdates, list):
        for item in raw_exdates:
            parsed = parse_date_str(item)
            if parsed is not None:
                exdates_set.add(parsed.isoformat())
    normalized["exdates"] = sorted(exdates_set)

    return normalized


def build_rrule(recurrence: dict[str, Any], start: str, all_day: bool = False) -> str:
    """Build an RFC 5545 RRULE value string (without the leading `RRULE:`)."""
    norm = validate_and_normalize_recurrence(recurrence)
    if norm is None:
        raise ValueError("Invalid recurrence specification")

    is_all_day = bool(all_day or parse_date_str(start) is not None)
    parts = [f"FREQ={norm['freq']}"]

    if norm["interval"] > 1:
        parts.append(f"INTERVAL={norm['interval']}")

    if norm.get("byday"):
        parts.append(f"BYDAY={','.join(norm['byday'])}")

    if norm.get("until"):
        until_date = date.fromisoformat(norm["until"])
        if is_all_day:
            parts.append(f"UNTIL={until_date.strftime('%Y%m%d')}")
        else:
            sgt_end = SGT.localize(
                datetime(until_date.year, until_date.month, until_date.day, 23, 59, 59)
            )
            utc_end = sgt_end.astimezone(pytz.UTC)
            parts.append(f"UNTIL={utc_end.strftime('%Y%m%dT%H%M%SZ')}")
    elif norm.get("count"):
        parts.append(f"COUNT={norm['count']}")

    return ";".join(parts)


def _iter_candidate_dates(start_date: date, norm: dict[str, Any], hard_limit: int):
    """Yield chronological local dates matching the recurrence rule starting at start_date."""
    freq = norm["freq"]
    interval = norm["interval"]
    yielded = 0

    if freq == "DAILY":
        step = 0
        while yielded < hard_limit:
            yield start_date + timedelta(days=step * interval)
            step += 1
            yielded += 1
    elif freq == "WEEKLY":
        byday = norm.get("byday")
        weekday_indices = (
            [WEEKDAY_TO_INDEX[d] for d in byday] if byday else [start_date.weekday()]
        )
        week0_monday = start_date - timedelta(days=start_date.weekday())
        week_num = 0
        while yielded < hard_limit:
            base_monday = week0_monday + timedelta(weeks=week_num * interval)
            for wd in weekday_indices:
                candidate = base_monday + timedelta(days=wd)
                if candidate >= start_date:
                    yield candidate
                    yielded += 1
                    if yielded >= hard_limit:
                        return
            week_num += 1
    elif freq == "MONTHLY":
        month_offset = 0
        attempts = 0
        max_attempts = hard_limit * 12 + 48
        while yielded < hard_limit and attempts < max_attempts:
            total_months = (start_date.year * 12 + (start_date.month - 1)) + month_offset
            year, zero_month = divmod(total_months, 12)
            month = zero_month + 1
            last_day = calendar.monthrange(year, month)[1]
            if start_date.day <= last_day:
                yield date(year, month, start_date.day)
                yielded += 1
            month_offset += interval
            attempts += 1
    elif freq == "YEARLY":
        year_offset = 0
        attempts = 0
        max_attempts = hard_limit * 8 + 16
        while yielded < hard_limit and attempts < max_attempts:
            year = start_date.year + year_offset
            last_day = calendar.monthrange(year, start_date.month)[1]
            if start_date.day <= last_day:
                yield date(year, start_date.month, start_date.day)
                yielded += 1
            year_offset += interval
            attempts += 1


def expand_occurrences(
    start: str,
    end: str | None,
    recurrence: dict[str, Any],
    all_day: bool = False,
    max_occurrences: int = 60,
) -> dict[str, Any]:
    """Deterministically expand a recurring event into concrete occurrences and skipped dates."""
    norm = validate_and_normalize_recurrence(recurrence)
    if norm is None:
        raise ValueError("Invalid recurrence specification")

    is_all_day = bool(all_day or parse_date_str(start) is not None)
    rrule = build_rrule(norm, start=start, all_day=is_all_day)
    exdates_set = set(norm.get("exdates", []))
    until_date = date.fromisoformat(norm["until"]) if norm.get("until") else None
    count_limit = norm.get("count")

    if is_all_day:
        start_date = parse_date_str(start)
        if start_date is None:
            parsed_dt = _parse_datetime_sgt(start)
            if parsed_dt is None:
                raise ValueError(f"Invalid start date: {start}")
            start_date = parsed_dt.date()

        end_date = parse_date_str(end) if end else None
        if end_date is None and end:
            parsed_end_dt = _parse_datetime_sgt(end)
            if parsed_end_dt is not None:
                end_date = parsed_end_dt.date()
        span_days = max(0, (end_date - start_date).days) if end_date else 0
        start_time = None
        duration = None
    else:
        start_dt = _parse_datetime_sgt(start)
        if start_dt is None:
            raise ValueError(f"Invalid start datetime: {start}")
        end_dt = _parse_datetime_sgt(end) if end else None
        if end_dt is None or end_dt <= start_dt:
            duration = timedelta(hours=1)
        else:
            duration = end_dt - start_dt
        start_date = start_dt.date()
        start_time = start_dt.time()
        span_days = 0

    occurrences: list[dict[str, str]] = []
    truncated = False
    rule_instances_seen = 0
    hard_limit = max_occurrences + len(exdates_set) + 400

    for candidate_date in _iter_candidate_dates(start_date, norm, hard_limit=hard_limit):
        if until_date is not None and candidate_date > until_date:
            break
        if count_limit is not None and rule_instances_seen >= count_limit:
            break

        rule_instances_seen += 1
        date_iso = candidate_date.isoformat()
        if date_iso in exdates_set:
            continue

        if len(occurrences) >= max_occurrences:
            truncated = True
            break

        if is_all_day:
            occ_end_date = candidate_date + timedelta(days=span_days)
            occurrences.append({
                "start": date_iso,
                "end": occ_end_date.isoformat(),
            })
        else:
            occ_start = SGT.localize(datetime.combine(candidate_date, start_time))
            occ_end = occ_start + duration
            occurrences.append({
                "start": occ_start.isoformat(),
                "end": occ_end.isoformat(),
            })

    return {
        "rrule": rrule,
        "occurrences": occurrences,
        "skipped_dates": sorted(exdates_set),
        "truncated": truncated,
    }


def merge_recurrence_exdates(
    recurrence: Any,
    add_exdates: list[str] | None = None,
    remove_exdates: list[str] | None = None,
) -> dict[str, Any] | None:
    """Return a normalized recurrence dict with `add_exdates` added and `remove_exdates` removed."""
    norm = validate_and_normalize_recurrence(recurrence)
    if norm is None:
        return None

    exdates_set = set(norm.get("exdates", []))
    if isinstance(add_exdates, list):
        for item in add_exdates:
            parsed = parse_date_str(item)
            if parsed is not None:
                exdates_set.add(parsed.isoformat())
    if isinstance(remove_exdates, list):
        for item in remove_exdates:
            parsed = parse_date_str(item)
            if parsed is not None:
                exdates_set.discard(parsed.isoformat())

    norm["exdates"] = sorted(exdates_set)
    return norm


def build_semester_calendar_summary(semester_context: Any) -> str:
    """Format a compact week-by-week academic calendar block for LLM prompt context."""
    if not isinstance(semester_context, dict):
        return ""
    week1_monday = parse_date_str(semester_context.get("week1_monday"))
    if week1_monday is None:
        return ""

    has_recess = bool(semester_context.get("has_recess_week", True))
    lines = ["Academic semester calendar context (from user's Timetable settings):"]

    def _fmt_range(monday: date) -> str:
        sunday = monday + timedelta(days=6)
        return f"{monday.isoformat()} to {sunday.isoformat()}"

    for w in range(1, 7):
        monday = week1_monday + timedelta(weeks=w - 1)
        lines.append(f"- Week {w}: {_fmt_range(monday)}")

    offset = 6
    if has_recess:
        recess_monday = week1_monday + timedelta(weeks=offset)
        lines.append(f"- Recess Week: {_fmt_range(recess_monday)}")
        offset += 1

    for w in range(7, 14):
        monday = week1_monday + timedelta(weeks=offset)
        lines.append(f"- Week {w}: {_fmt_range(monday)}")
        offset += 1

    reading_monday = week1_monday + timedelta(weeks=offset)
    lines.append(f"- Reading Week: {_fmt_range(reading_monday)}")
    exam1_monday = week1_monday + timedelta(weeks=offset + 1)
    exam2_monday = week1_monday + timedelta(weeks=offset + 2)
    lines.append(f"- Exam Week 1 (estimated): {_fmt_range(exam1_monday)}")
    lines.append(f"- Exam Week 2 (estimated): {_fmt_range(exam2_monday)}")

    return "\n".join(lines)
