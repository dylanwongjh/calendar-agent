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
