# Smart Recurring Events & `update_event` Implementation Plan

> **For agentic workers:** Use TDD — write failing tests, implement minimal clean code, verify passing output, and commit incrementally.

**Goal:** Add RFC 5545 smart recurring events (`RRULE` + `EXDATE` + computed occurrence preview) and context-aware `update_event` across the Flask backend and single-page web UI.

**Architecture:** Isolate deterministic recurrence validation, `RRULE` formatting, `EXDATE` merging, semester calendar summary formatting, and occurrence expansion in a pure-Python `recurrence.py` module. Wire `CREATE_EVENT_TOOL` (`recurrence`) and `UPDATE_EVENT_TOOL` into `app.py`'s `/parse-event` endpoint with sanitized `existing_events` and `semester_context`. Update `templates/index.html` to send context, handle in-place `update_event` (`UID` + incremented `SEQUENCE`), emit RFC 5545 `RRULE`/`EXDATE` in `.ics` and `&recur=` in Google Calendar links, and display recurrence + skipped-date previews.

**Tech Stack:** Python 3.11+, Flask, OpenAI SDK (OpenRouter), pytz, vanilla JavaScript / HTML, unittest, Node.js for frontend JS assertions.

---

### Task 1: Pure-Python `recurrence.py` Module (TDD)
- **Files:** Create `test_recurrence.py`, create `recurrence.py`
- Write unit tests covering `validate_and_normalize_recurrence`, `build_rrule`, `expand_occurrences` (DAILY, WEEKLY with BYDAY & interval, MONTHLY, YEARLY, COUNT, UNTIL timed/all-day, EXDATE filtering including 13-week semester scenario, max_occurrences cap), `merge_recurrence_exdates`, and `build_semester_calendar_summary`.
- Verify tests fail before implementation, implement `recurrence.py`, verify all pass.

### Task 2: Backend Tools, Context Injection & Enrichment in `app.py` (TDD)
- **Files:** Modify `app.py`, modify `test_app.py`
- Add `recurrence` property to `CREATE_EVENT_TOOL` and define `UPDATE_EVENT_TOOL`.
- Accept and sanitize optional `existing_events` and `semester_context` in `POST /parse-event`, injecting them into `build_system_prompt`.
- Increase `max_tokens` to `900` in `/parse-event` and pass `UPDATE_EVENT_TOOL` in `tools`.
- Enrich `create_event` and `update_event` responses with normalized `recurrence`, `rrule`, `occurrences`, and `skipped_dates`.
- Add mocked unit tests in `test_app.py` and verify all tests pass.

### Task 3: Frontend Web UI, `.ics` `RRULE`/`EXDATE`/`SEQUENCE`, and `update_event` Handler
- **Files:** Modify `templates/index.html`
- Send `existing_events` and `semester_context` on `POST /parse-event`.
- Update `buildVEventLines` to emit `SEQUENCE`, `RRULE`, and RFC 5545 `EXDATE` (UTC for timed events, `VALUE=DATE` for all-day events), and update `generateCancelICS` to increment `SEQUENCE`.
- Update `generateGoogleCalendarUrl` to append `&recur=RRULE:...` when recurring.
- Add `update_event` handling in the Single Event submit handler (UID/title/date matching, field merge, `add_exdates`/`remove_exdates` merge, `sequence` increment, updated `.ics` download, rich status output).
- Show recurrence badge and skipped dates in the Saved Events table.
- Verify frontend JS syntax and behavior via Node.js test harness.

### Task 4: Full Verification & Commit
- Run `./venv/bin/python -m unittest discover -v` and Node.js frontend verification script.
- Review `git diff` and commit cleanly.
