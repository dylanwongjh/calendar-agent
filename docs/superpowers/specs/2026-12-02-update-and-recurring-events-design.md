# Design Specification: Smart Recurring Events & Event Updates

**Date**: 2026-12-02
**Topic**: Recurring Events (`RRULE` + `EXDATE`) and Context-Aware `update_event`

---

## 1. Overview

Calendar Agent currently supports creating one-off events, deleting events, setting alarms, and importing timetable/event screenshots. This specification adds two closely related capabilities designed to work seamlessly across both the **Web UI** and **iOS Shortcuts**:

1. **Smart Recurring Events (`RRULE` + `EXDATE`)**: Users can describe recurring schedules with skipped dates or semester milestones (e.g., *"BN2201 Class every Monday 10am-12pm except for Recess Week on week 6 and the 2 weeks leading up to Exam Week"*). The backend computes valid RFC 5545 `RRULE` strings and concrete occurrence previews, while the frontend emits RFC 5545 `RRULE` + `EXDATE` in `.ics` downloads and `&recur=` in Google Calendar links.
2. **Event Updates (`update_event`)**: Users can reschedule, edit details, modify recurrence rules, or skip/restore individual occurrences of existing events in natural language (e.g., *"Move Basketball Practice to Thursday 9pm"* or *"Skip next Monday's BN2201 class"*).

---

## 2. Architecture & Module Boundaries

### 2.1 New Module: `recurrence.py`
Pure-Python, side-effect-free recurrence module with zero LLM or network dependencies:

- `validate_and_normalize_recurrence(recurrence: dict | None) -> dict | None`
  - Validates and normalizes:
    - `freq`: required string in `{"DAILY", "WEEKLY", "MONTHLY", "YEARLY"}` (case-insensitive, normalized uppercase).
    - `interval`: optional positive integer, defaults to `1`.
    - `byday`: optional list of 2-letter RFC 5545 weekday codes in `["MO", "TU", "WE", "TH", "FR", "SA", "SU"]` (deduplicated, ordered Mon→Sun).
    - `count`: optional positive integer (mutually exclusive with `until`; if both are supplied, `until` takes precedence and `count` is dropped).
    - `until`: optional `YYYY-MM-DD` inclusive end date (in Asia/Singapore timezone).
    - `exdates`: optional list of `YYYY-MM-DD` dates to exclude (deduplicated, sorted ascending).
  - Returns `None` if input is empty/invalid.
- `build_rrule(recurrence: dict, start: str, all_day: bool = False) -> str`
  - Builds a valid RFC 5545 `RRULE` value (without the `RRULE:` prefix), e.g. `FREQ=WEEKLY;BYDAY=MO;UNTIL=20260417T155959Z`.
  - Only includes `INTERVAL=<n>` when `interval > 1`.
  - For `until`:
    - When `all_day=True`: formats as `YYYYMMDD`.
    - When `all_day=False`: treats `until` as end-of-day in `Asia/Singapore` (`23:59:59+08:00`) and converts to UTC `YYYYMMDDTHHMMSSZ` per RFC 5545.
- `expand_occurrences(start: str, end: str | None, recurrence: dict, all_day: bool = False, max_occurrences: int = 60) -> dict`
  - Deterministically expands the recurrence rule starting from `start` (defaulting duration to 1 hour for timed events or 1 day for all-day events if `end` is omitted).
  - Filters out any occurrence whose local SGT date (`YYYY-MM-DD`) appears in `exdates`.
  - Respects `count` (counts valid occurrences matching the rule before `EXDATE` filtering, matching RFC 5545 semantics) and `until` (inclusive local date), capped at `max_occurrences` for open-ended rules.
  - Returns:
    ```json
    {
      "rrule": "FREQ=WEEKLY;BYDAY=MO;UNTIL=20260417T155959Z",
      "occurrences": [
        { "start": "2026-01-12T10:00:00+08:00", "end": "2026-01-12T12:00:00+08:00" }
      ],
      "skipped_dates": ["2026-02-23", "2026-04-06", "2026-04-13"],
      "truncated": false
    }
    ```
- `merge_recurrence_exdates(recurrence: dict | None, add_exdates: list[str] | None, remove_exdates: list[str] | None) -> dict | None`
  - Helper used when updating an existing recurring event to add or remove excluded dates cleanly.

---

## 3. Backend API & LLM Tools (`app.py`)

### 3.1 `POST /parse-event` Request Contract
Backward-compatible with existing clients (iOS Shortcuts only needs `text`):

```json
{
  "text": "Skip next Monday's BN2201 class",
  "history": [
    { "role": "user", "content": "..." },
    { "role": "assistant", "content": "..." }
  ],
  "existing_events": [
    {
      "uid": "1720000000@calendaragent",
      "title": "BN2201 Class",
      "start": "2026-01-12T10:00:00+08:00",
      "end": "2026-01-12T12:00:00+08:00",
      "location": "LT2",
      "all_day": false,
      "recurrence": {
        "freq": "WEEKLY",
        "interval": 1,
        "byday": ["MO"],
        "until": "2026-04-17",
        "exdates": []
      }
    }
  ],
  "semester_context": {
    "week1_monday": "2026-01-12",
    "has_recess_week": true
  }
}
```

- `existing_events` is sanitized (capped to 50 items, only allowed metadata fields extracted) and injected into the system prompt so the LLM can accurately resolve references to saved events.
- `semester_context` is sanitized (`week1_monday` validated as `YYYY-MM-DD`, `has_recess_week` boolean) and injected into the system prompt with computed week date ranges (Weeks 1–6, Recess Week if enabled, Weeks 7–13, Reading Week) so the LLM never miscounts calendar weeks.

### 3.2 `CREATE_EVENT_TOOL` Update
Adds optional `recurrence` property:

```python
"recurrence": {
    "type": "object",
    "description": "Recurrence specification for repeating events (optional)",
    "properties": {
        "freq": {"type": "string", "enum": ["DAILY", "WEEKLY", "MONTHLY", "YEARLY"]},
        "interval": {"type": "integer", "description": "Repeat interval, defaults to 1"},
        "byday": {
            "type": "array",
            "items": {"type": "string", "enum": ["MO", "TU", "WE", "TH", "FR", "SA", "SU"]},
            "description": "Weekdays for WEEKLY recurrence"
        },
        "count": {"type": "integer", "description": "Total number of occurrences before exclusions (omit if using until)"},
        "until": {"type": "string", "description": "Inclusive final date in YYYY-MM-DD format (omit if using count)"},
        "exdates": {
            "type": "array",
            "items": {"type": "string"},
            "description": "Specific dates to skip in YYYY-MM-DD format"
        }
    },
    "required": ["freq"]
}
```

### 3.3 New `UPDATE_EVENT_TOOL`
```python
UPDATE_EVENT_TOOL = {
    "type": "function",
    "function": {
        "name": "update_event",
        "description": "Update, reschedule, edit details, or skip/restore occurrences of an existing calendar event",
        "parameters": {
            "type": "object",
            "properties": {
                "target_uid": {"type": "string", "description": "Exact uid from existing_events if known"},
                "target_title": {"type": "string", "description": "Title of the existing event to update"},
                "target_date": {"type": "string", "description": "Optional YYYY-MM-DD date to disambiguate matching events"},
                "title": {"type": "string", "description": "New title (only if changed)"},
                "start": {"type": "string", "description": "New start ISO datetime with +08:00 or YYYY-MM-DD (only if changed)"},
                "end": {"type": "string", "description": "New end ISO datetime with +08:00 or YYYY-MM-DD (only if changed)"},
                "all_day": {"type": "boolean", "description": "New all_day flag (only if changed)"},
                "location": {"type": "string", "description": "New location (only if changed)"},
                "notes": {"type": "string", "description": "New notes (only if changed)"},
                "alert_minutes": {"type": "integer", "description": "New alert minutes before start (only if changed)"},
                "recurrence": {
                    "type": "object",
                    "description": "Replacement recurrence object if the repeat pattern itself changed",
                    "properties": {
                        "freq": {"type": "string", "enum": ["DAILY", "WEEKLY", "MONTHLY", "YEARLY"]},
                        "interval": {"type": "integer"},
                        "byday": {"type": "array", "items": {"type": "string", "enum": ["MO", "TU", "WE", "TH", "FR", "SA", "SU"]}},
                        "count": {"type": "integer"},
                        "until": {"type": "string"},
                        "exdates": {"type": "array", "items": {"type": "string"}}
                    },
                    "required": ["freq"]
                },
                "add_exdates": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "YYYY-MM-DD dates to skip/exclude from a recurring event"
                },
                "remove_exdates": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "YYYY-MM-DD dates to restore to a recurring event"
                },
                "needs_clarification": {"type": "boolean"},
                "clarification_question": {"type": "string"}
            },
            "required": ["target_title"]
        }
    }
}
```

### 3.4 System Prompt Guidelines
- Instruct the LLM to use `create_event` with `recurrence` for repeating schedules, computing exact `exdates` when dates/semester anchors are known.
- If the user references unknown milestone dates (e.g., *"2 weeks leading up to Exam Week"* when Exam Week is not provided in the message or context), set `needs_clarification=true` and ask for the missing anchor date(s).
- Instruct the LLM to use `update_event` whenever the user wants to move, reschedule, rename, change venue/notes/alerts, change repeat rules, or skip/cancel a single occurrence of a recurring series (`add_exdates` instead of `delete_event`).
- Bump `max_tokens` in `/parse-event` from `500` to `900` so structured `recurrence` + `exdates` payloads never truncate.

### 3.5 Response Enrichment
When `/parse-event` processes `create_event` or `update_event` (and `needs_clarification` is false):
- If `recurrence` is present and valid, normalize it with `recurrence.py` and attach:
  - `args["recurrence"]`: normalized recurrence dict
  - `args["rrule"]`: RFC 5545 `RRULE` string
  - `args["occurrences"]`: computed occurrence list `[{"start": ..., "end": ...}, ...]`
  - `args["skipped_dates"]`: sorted list of excluded `YYYY-MM-DD` dates
- For `update_event`, if `target_uid` (or unambiguous `target_title`) matches an item in `existing_events` and the merged event is recurring (including via `add_exdates`/`remove_exdates`), compute updated `recurrence`, `rrule`, `occurrences`, and `skipped_dates` on the server as well so both Web UI and API callers get ready-to-use recurrence data.

---

## 4. Frontend Web UI & `.ics` Integration (`templates/index.html`)

### 4.1 Sending Context on `/parse-event`
- Single Event submission sends:
  - `text`
  - `history`: current `conversationHistory`
  - `existing_events`: saved events from `localStorage`
  - `semester_context`: `{ week1_monday: document.getElementById('startDate').value, has_recess_week: document.getElementById('hasRecessWeek').checked }` (when `startDate` is populated)

### 4.2 RFC 5545 `.ics` Generation (`buildVEventLines`)
- Emit `SEQUENCE:${event.sequence ?? 0}` on every `VEVENT`.
- When `event.rrule` (or `event.recurrence`) is present:
  - Emit `RRULE:${rrule}`.
  - For each date `YYYY-MM-DD` in `event.recurrence?.exdates` (or `event.skipped_dates`):
    - **All-day event**: emit `EXDATE;VALUE=DATE:YYYYMMDD`.
    - **Timed event**: combine `YYYY-MM-DD` with `event.start`'s SGT time-of-day (offset `+08:00`), convert to UTC, and emit `EXDATE:YYYYMMDDTHHMMSSZ` (matching `DTSTART`'s UTC format as required by RFC 5545).
- `generateCancelICS` increments `SEQUENCE:${(event.sequence ?? 0) + 1}` so cancellations always supersede updated versions.

### 4.3 Handling `update_event` in the Web UI
- Match target event in `localStorage`:
  1. Exact `target_uid` match if provided.
  2. Fallback to case-insensitive `target_title` substring match (disambiguated by `target_date` if multiple matches exist).
  3. If 0 matches or still ambiguous, show a clear error message.
- Merge provided updated fields onto the existing event object (preserving `uid`), increment `sequence = (existing.sequence || 0) + 1`, merge `add_exdates`/`remove_exdates` into `recurrence.exdates` if applicable, save back to `localStorage`, and download the updated `.ics` file with the same `UID` and incremented `SEQUENCE`.
- Show a clear status message summarizing what was updated (including any newly skipped dates) plus an updated "Add to Google Calendar" link.

### 4.4 Google Calendar Link & Saved Events Display
- `generateGoogleCalendarUrl(event)` appends `&recur=${encodeURIComponent('RRULE:' + rrule)}` when recurring.
- When an event has `exdates`, the status message notes that the `.ics` file preserves skipped dates (since Google Calendar's template URL ignores `EXDATE`).
- In "My Scheduled Events" table, recurring events display a concise badge (e.g., `🔁 Weekly (MO) • 10 dates • 3 skipped`) with a tooltip/details listing the skipped dates.

---

## 5. Verification Plan

1. **Unit tests for `recurrence.py`** (`test_app.py`):
   - `DAILY`, `WEEKLY` (single/multi `BYDAY`, `interval > 1`), `MONTHLY`, `YEARLY` expansion.
   - `COUNT`, `UNTIL` (timed UTC conversion + all-day date format), `max_occurrences` cap.
   - `EXDATE` filtering (including NUS semester scenario: 13-week Monday class excluding Recess Week and 2 pre-exam weeks).
   - `merge_recurrence_exdates` add/remove deduplication.
2. **Backend API tests** (`test_app.py`):
   - `CREATE_EVENT_TOOL` includes `recurrence`; `UPDATE_EVENT_TOOL` is passed to `/parse-event`.
   - `/parse-event` injects sanitized `existing_events` and computed `semester_context` week calendar into the system prompt.
   - Recurring `create_event` response is enriched with `rrule`, `occurrences`, and `skipped_dates`.
   - `update_event` with `add_exdates` returns merged recurrence + updated `occurrences`/`skipped_dates`.
3. **Frontend JS verification (Node.js)**:
   - Verify `buildICSText()` outputs valid `SEQUENCE`, `RRULE`, timed UTC `EXDATE`, and all-day `EXDATE;VALUE=DATE`.
   - Verify `generateGoogleCalendarUrl()` includes `recur=RRULE:...`.
   - Verify in-place `update_event` matching, `SEQUENCE` incrementing, and `add_exdates` / `remove_exdates` merging.
