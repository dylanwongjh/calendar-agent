# Event Screenshot Parsing Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Allow users to upload screenshot images containing lists/schedules/flyers of events and extract structured calendar events (`batch_create_events`) via a new API endpoint (`POST /parse-event-image`) and interactive Web UI tab.

**Architecture:** Add `BATCH_CREATE_EVENTS_TOOL` and endpoint `/parse-event-image` in `app.py` using `google/gemini-2.5-flash` vision model via OpenRouter API. Update `templates/index.html` with an "Event Screenshot" tab, file uploader, preview cards, editable fields, single/batch JSON copy, and `.ics` calendar file downloads.

**Tech Stack:** Python 3, Flask, OpenAI SDK (OpenRouter API), HTML5, Vanilla JavaScript, CSS3.

---

### Task 1: Backend Tool Schema & Endpoint (`POST /parse-event-image`)

**Files:**
- Create: `test_app.py`
- Modify: `app.py`

- [ ] **Step 1: Write unit test for `/parse-event-image` endpoint validation**

Create `test_app.py`:
```python
import unittest
import json
from app import app

class TestParseEventImage(unittest.TestCase):
    def setUp(self):
        self.client = app.test_client()

    def test_parse_event_image_no_image_returns_400(self):
        response = self.client.post('/parse-event-image', json={})
        self.assertEqual(response.status_code, 400)
        data = json.loads(response.data)
        self.assertIn("error", data)

if __name__ == '__main__':
    unittest.main()
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m unittest test_app.py`
Expected: FAIL with 404 Not Found for `/parse-event-image`.

- [ ] **Step 3: Implement `BATCH_CREATE_EVENTS_TOOL` and `parse_event_image` route in `app.py`**

In `app.py`:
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

@app.route("/parse-event-image", methods=["POST"])
def parse_event_image():
    data = request.get_json(silent=True) or {}
    image_data_url = data.get("image", "").strip()
    if not image_data_url:
        return jsonify({"error": "No image data provided"}), 400

    now = datetime.now(SGT)
    system_prompt = f"""You are a calendar event extraction assistant. Current date/time: {now.isoformat()} (Singapore time, SGT/UTC+8).

Extract all calendar events, key dates, deadlines, and schedules from the screenshot and call batch_create_events.
- Always assume Asia/Singapore timezone (SGT / UTC+8).
- For all-day events without specific times, set all_day=true and format start/end as YYYY-MM-DD.
- For events with specific times, output ISO 8601 strings with +08:00 offset.
- Infer missing years using current date ({now.year}). If a date has already passed this year, infer next year ({now.year + 1}).
- If no duration is given for a timed event, default to 1 hour.
- Be thorough: extract all events listed in tables, flyer text, or lists in the image.
"""

    try:
        response = client.chat.completions.create(
            model=MODEL,
            messages=[
                {"role": "system", "content": system_prompt},
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": "Extract all upcoming events, key dates, and schedules from this image."},
                        {"type": "image_url", "image_url": {"url": image_data_url}}
                    ]
                }
            ],
            tools=[BATCH_CREATE_EVENTS_TOOL],
            tool_choice={"type": "function", "function": {"name": "batch_create_events"}},
            max_tokens=2000,
        )

        message = response.choices[0].message
        if message.tool_calls:
            args = json.loads(message.tool_calls[0].function.arguments)
            events = args.get("events", [])
            actions = [
                {
                    "action": "create_event",
                    "args": evt
                }
                for evt in events
            ]
            return jsonify({
                "action": "batch_create_events",
                "events": events,
                "actions": actions,
                "count": len(events)
            })

        return jsonify({"error": "Failed to parse events from image", "raw": message.content}), 400
    except Exception as e:
        return jsonify({"error": str(e)}), 500
```

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m unittest test_app.py`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add app.py test_app.py
git commit -m "feat: add /parse-event-image backend endpoint and batch_create_events tool"
```

---

### Task 2: Frontend Web UI (Event Screenshot Tab & Interactive Cards)

**Files:**
- Modify: `templates/index.html`

- [ ] **Step 1: Add "Event Screenshot" tab header button and container**

In `templates/index.html`:
Add tab button:
`<button class="tab-btn" onclick="switchTab('event-image')">Event Screenshot</button>`

Add tab content container `#tab-event-image`:
- Upload dropzone `#eventUploadZone` with hidden file input `#eventFileInput`, thumbnail preview `#eventImagePreview`, and "Extract Events from Screenshot" button `#extractEventsBtn`.
- Result container `#eventImageResult` with batch control toolbar ("Copy All JSON", "Download All .ics") and event card container `#eventCardsContainer`.

- [ ] **Step 2: Add JavaScript event handler and `.ics` export generation**

Add JavaScript handlers for:
1. `handleEventImageFile(file)` - reads file as Data URL base64.
2. `extractEventsFromImage()` - POSTs to `/parse-event-image` and renders resulting event cards.
3. `renderEventCards(events)` - renders interactive cards with editable title/start/end/location/notes and quick action buttons.
4. `downloadICS(events, filename)` - constructs standard iCalendar `.ics` file content blob and triggers browser download for single or all events.

- [ ] **Step 3: Test Web UI locally**

Run: `python app.py` and open `http://localhost:7860` in browser. Verify tab switching, image upload interface, and card rendering styling.

- [ ] **Step 4: Commit**

```bash
git add templates/index.html
git commit -m "feat: add Event Screenshot tab with interactive cards and .ics export"
```

---

### Task 3: End-to-End Verification

**Files:**
- Test: `test_app.py`
- Manual UI testing in browser

- [ ] **Step 1: Run unit tests**

Run: `python -m unittest test_app.py`
Expected: PASS

- [ ] **Step 2: Manual End-to-End Verification**
- Upload a schedule image screenshot via Web UI.
- Verify extracted events, inline editing, `.ics` file generation, and JSON copy.
