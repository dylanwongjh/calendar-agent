# Design Specification: Event Screenshot Parser for Calendar Agent

**Date**: 2026-07-31
**Topic**: Event Screenshot Parsing & Batch Calendar Event Extraction

---

## 1. Overview
The Calendar Agent currently parses natural-language text into single calendar events (`/parse-event`) and extracts weekly university class timetables (`/parse-timetable`). Users frequently have screenshots or pictures of event schedules, flyers, monthly calendars, or semester dates that they want to add to their calendars without manual entry.

This feature adds an **Event Screenshot Parser** capability (`POST /parse-event-image`) and a dedicated UI tab in the web playground to extract arbitrary upcoming calendar events directly from uploaded images.

---

## 2. Architecture & Data Flow

### 2.1 Backend Endpoint (`POST /parse-event-image`)
* **Endpoint**: `/parse-event-image`
* **HTTP Method**: `POST`
* **Request Body**:
  ```json
  {
    "image": "data:image/png;base64,..."
  }
  ```

### 2.2 LLM Tool Definition (`BATCH_CREATE_EVENTS_TOOL`)
```python
BATCH_CREATE_EVENTS_TOOL = {
    "type": "function",
    "function": {
        "name": "batch_create_events",
        "description": "Extract all upcoming events, schedules, or key dates from an image screenshot",
        "parameters": {
            "type": "object",
            "properties": {
                "events": {
                    "type": "array",
                    "description": "List of calendar events found in the screenshot",
                    "items": {
                        "type": "object",
                        "properties": {
                            "title": {"type": "string"},
                            "start": {"type": "string", "description": "ISO 8601 datetime with +08:00 offset or YYYY-MM-DD for all-day"},
                            "end": {"type": "string", "description": "ISO 8601 datetime with +08:00 offset or YYYY-MM-DD for all-day"},
                            "all_day": {"type": "boolean"},
                            "location": {"type": "string"},
                            "notes": {"type": "string"},
                            "alert_minutes": {"type": "integer"}
                        },
                        "required": ["title", "start"]
                    }
                }
            },
            "required": ["events"]
        }
    }
}
```

### 2.3 System Prompt Rules
- **Timezone**: Default to `Asia/Singapore` (SGT / UTC+8). Output ISO 8601 strings formatted with `+08:00` offset or `YYYY-MM-DD` for all-day events.
- **Year Inference**: Compute missing years relative to current SGT date/time. If a date has already passed in the current calendar year, infer the following year.
- **Duration Inference**: If only start time is present, default end time to start time + 1 hour. If only date is present, mark `all_day=true`.

---

## 3. Frontend Web UI Specifications (`templates/index.html`)

1. **Tab Navigation**:
   - Add a 3rd tab: **"Event Screenshot"**.
2. **Upload Component**:
   - Drag-and-drop file zone with image preview and file picker.
   - Extract button with loading spinner state.
3. **Interactive Event Preview Cards**:
   - Renders each parsed event in a card with:
     - Editable Title, Start, End, Location, Notes, All-Day badge.
     - Single event action buttons: Copy JSON, Download `.ics` event file, Delete card.
   - Batch actions bar:
     - **"Copy All Events JSON"**: Copies standard actions JSON array for iOS Shortcuts / external API consumption.
     - **"Download All (.ics)"**: Generates an `.ics` calendar bundle file containing all parsed events for 1-click import into Apple Calendar / Google Calendar / Outlook.

---

## 4. Error Handling & Edge Cases
- **No Events Detected**: Return clear user-friendly message (`{"error": "No event dates detected in screenshot"}`).
- **Invalid / Empty Image Payload**: Return HTTP 400 with relevant error string.
- **API Errors**: Return HTTP 500 with exception details safely captured.

---

## 5. Verification Plan
- **Backend**: Test `/parse-event-image` with single-event flyer screenshot and multi-event schedule table screenshot.
- **Frontend**: Verify upload workflow, card list rendering, inline editing, and `.ics` / JSON export capabilities in web browser.
