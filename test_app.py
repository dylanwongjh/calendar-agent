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

    def test_create_event_tool_includes_all_day(self):
        props = CREATE_EVENT_TOOL["function"]["parameters"]["properties"]
        self.assertIn("all_day", props)
        self.assertEqual(props["all_day"]["type"], "boolean")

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
