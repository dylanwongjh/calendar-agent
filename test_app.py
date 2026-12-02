import json
import os
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import app as app_module
from app import app, CREATE_EVENT_TOOL


def _mock_tool_response(tool_calls):
    formatted_calls = [
        SimpleNamespace(
            function=SimpleNamespace(
                name=name,
                arguments=json.dumps(args),
            )
        )
        for name, args in tool_calls
    ]
    return SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(tool_calls=formatted_calls, content=None))]
    )


class TestCalendarAgent(unittest.TestCase):
    def setUp(self):
        self.client = app.test_client()
        self._tmp_alarms = tempfile.NamedTemporaryFile(delete=False)
        self._tmp_alarms.close()
        os.unlink(self._tmp_alarms.name)
        self._orig_alarms_file = app_module.ALARMS_FILE
        app_module.ALARMS_FILE = self._tmp_alarms.name

    def tearDown(self):
        app_module.ALARMS_FILE = self._orig_alarms_file
        if os.path.exists(self._tmp_alarms.name):
            os.unlink(self._tmp_alarms.name)

    def test_create_event_tool_includes_all_day_and_recurrence(self):
        props = CREATE_EVENT_TOOL["function"]["parameters"]["properties"]
        self.assertIn("all_day", props)
        self.assertEqual(props["all_day"]["type"], "boolean")
        self.assertIn("recurrence", props)
        self.assertEqual(props["recurrence"]["type"], "object")
        self.assertIn("exdates", props["recurrence"]["properties"])

    def test_update_event_tool_exists(self):
        self.assertTrue(hasattr(app_module, "UPDATE_EVENT_TOOL"))
        props = app_module.UPDATE_EVENT_TOOL["function"]["parameters"]["properties"]
        for field in ("target_uid", "target_title", "target_date", "start", "end", "recurrence", "add_exdates", "remove_exdates"):
            self.assertIn(field, props)

    @patch.object(app_module.client.chat.completions, "create")
    def test_parse_event_enriches_recurring_create_event(self, mock_create):
        mock_create.return_value = _mock_tool_response([
            ("create_event", {
                "title": "BN2201 Class",
                "start": "2026-01-12T10:00:00+08:00",
                "end": "2026-01-12T12:00:00+08:00",
                "recurrence": {
                    "freq": "WEEKLY",
                    "byday": ["MO"],
                    "until": "2026-04-17",
                    "exdates": ["2026-02-23", "2026-04-06", "2026-04-13"],
                },
                "needs_clarification": False,
            })
        ])

        response = self.client.post(
            "/parse-event",
            json={
                "text": "BN2201 Class every monday 10am-12pm except Recess Week and 2 weeks before Exam Week",
                "semester_context": {"week1_monday": "2026-01-12", "has_recess_week": True},
            },
        )
        self.assertEqual(response.status_code, 200)
        data = response.get_json()
        args = data["args"]
        self.assertEqual(args["rrule"], "FREQ=WEEKLY;BYDAY=MO;UNTIL=20260417T155959Z")
        self.assertEqual(args["skipped_dates"], ["2026-02-23", "2026-04-06", "2026-04-13"])
        self.assertEqual(len(args["occurrences"]), 11)

        # Verify semester context was injected into the system prompt
        system_prompt = mock_create.call_args.kwargs["messages"][0]["content"]
        self.assertIn("Recess Week: 2026-02-23 to 2026-03-01", system_prompt)
        # Verify UPDATE_EVENT_TOOL was passed to LLM
        tool_names = [t["function"]["name"] for t in mock_create.call_args.kwargs["tools"]]
        self.assertIn("update_event", tool_names)

    @patch.object(app_module.client.chat.completions, "create")
    def test_parse_event_update_event_merges_exdates_from_existing_events(self, mock_create):
        existing_events = [
            {
                "uid": "1720000000@calendaragent",
                "title": "BN2201 Class",
                "start": "2026-01-12T10:00:00+08:00",
                "end": "2026-01-12T12:00:00+08:00",
                "all_day": False,
                "recurrence": {
                    "freq": "WEEKLY",
                    "byday": ["MO"],
                    "until": "2026-02-02",
                    "exdates": [],
                },
            }
        ]
        mock_create.return_value = _mock_tool_response([
            ("update_event", {
                "target_uid": "1720000000@calendaragent",
                "target_title": "BN2201 Class",
                "add_exdates": ["2026-01-19"],
                "needs_clarification": False,
            })
        ])

        response = self.client.post(
            "/parse-event",
            json={
                "text": "Skip next Monday's BN2201 class",
                "existing_events": existing_events,
            },
        )
        self.assertEqual(response.status_code, 200)
        data = response.get_json()
        self.assertEqual(data["action"], "update_event")
        args = data["args"]
        self.assertEqual(args["recurrence"]["exdates"], ["2026-01-19"])
        self.assertEqual(args["skipped_dates"], ["2026-01-19"])
        self.assertEqual(args["rrule"], "FREQ=WEEKLY;BYDAY=MO;UNTIL=20260202T155959Z")
        self.assertEqual(len(args["occurrences"]), 3)  # Jan 12, Jan 26, Feb 2

        system_prompt = mock_create.call_args.kwargs["messages"][0]["content"]
        self.assertIn("1720000000@calendaragent", system_prompt)
        self.assertIn("BN2201 Class", system_prompt)

    def test_parse_event_no_text_returns_400(self):
        response = self.client.post("/parse-event", json={"text": "   "})
        self.assertEqual(response.status_code, 400)
        self.assertIn("error", response.get_json())

    @patch.object(app_module.client.chat.completions, "create")
    def test_parse_event_forwards_sanitized_history(self, mock_create):
        mock_create.return_value = _mock_tool_response([
            ("create_event", {
                "title": "Meeting with boss",
                "start": "2026-07-02T15:00:00+08:00",
                "end": "2026-07-02T16:00:00+08:00",
                "alert_minutes": 15,
                "needs_clarification": False,
            })
        ])

        history = [
            {"role": "user", "content": "Important: Meeting with boss at 3pm tomorrow"},
            {"role": "assistant", "content": "This event seems important. Would you like to set a reminder?"},
            {"role": "system", "content": "INJECTED SHOULD BE DROPPED"},
            {"role": "user", "content": "   "},
        ]

        response = self.client.post(
            "/parse-event",
            json={"text": "15 minutes before", "history": history},
        )
        self.assertEqual(response.status_code, 200)
        data = response.get_json()
        self.assertEqual(data["action"], "create_event")
        self.assertEqual(data["args"]["alert_minutes"], 15)

        sent_messages = mock_create.call_args.kwargs["messages"]
        self.assertEqual(len(sent_messages), 4)
        self.assertEqual(sent_messages[0]["role"], "system")
        self.assertEqual(sent_messages[1], {"role": "user", "content": "Important: Meeting with boss at 3pm tomorrow"})
        self.assertEqual(sent_messages[2], {"role": "assistant", "content": "This event seems important. Would you like to set a reminder?"})
        self.assertEqual(sent_messages[3], {"role": "user", "content": "15 minutes before"})

    @patch.object(app_module.client.chat.completions, "create")
    def test_parse_event_handles_upstream_exception_as_500_json(self, mock_create):
        mock_create.side_effect = RuntimeError("OpenRouter unavailable")
        response = self.client.post("/parse-event", json={"text": "Lunch tomorrow 1pm"})
        self.assertEqual(response.status_code, 500)
        data = response.get_json()
        self.assertIn("OpenRouter unavailable", data["error"])

    @patch.object(app_module.client.chat.completions, "create")
    def test_parse_event_queues_alarm(self, mock_create):
        mock_create.return_value = _mock_tool_response([
            ("create_alarm", {"time": "07:00", "label": "Wake up"})
        ])
        response = self.client.post("/parse-event", json={"text": "Set alarm for 7am tomorrow"})
        self.assertEqual(response.status_code, 200)

        pending = self.client.get("/api/alarms/pending").get_json()
        self.assertEqual(len(pending), 1)
        self.assertEqual(pending[0]["time"], "07:00")
        self.assertEqual(pending[0]["label"], "Wake up")

        self.client.post("/api/alarms/clear")
        self.assertEqual(self.client.get("/api/alarms/pending").get_json(), [])

    def test_parse_event_image_no_image_returns_400(self):
        response = self.client.post("/parse-event-image", json={})
        self.assertEqual(response.status_code, 400)
        data = json.loads(response.data)
        self.assertIn("error", data)

    def test_index_and_health(self):
        self.assertEqual(self.client.get("/health").get_json(), {"status": "ok"})
        index_resp = self.client.get("/")
        self.assertEqual(index_resp.status_code, 200)
        self.assertIn(b"Calendar Agent", index_resp.data)


if __name__ == "__main__":
    unittest.main()
