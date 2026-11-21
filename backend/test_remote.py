"""
test_remote.py — Tests for the phone link: the PC's /ask endpoint and the phone script's PC-or-phone choice.
Uses a real server on a spare port with a fake Chloro behind it, so no model is needed.
Run with: python -m unittest test_remote
"""

import json
import os
import socket
import sys
import unittest
import urllib.error
import urllib.request
from unittest.mock import patch

from remote import start_remote

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "phone"))
import chloro_phone  # noqa: E402

TOKEN = "test-token"


class ServerCase(unittest.TestCase):
    # One server per class: starting one costs about a second on Windows
    @classmethod
    def setUpClass(cls):
        cls.asked = []
        cls.server = start_remote(lambda text: cls.asked.append(text) or f"PC heard: {text}", TOKEN, port=0)
        cls.url = f"http://127.0.0.1:{cls.server.server_address[1]}"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        self.asked.clear()

    def post(self, body, token=TOKEN, path="/ask"):
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
        headers = {"Authorization": f"Bearer {token}"} if token else {}
        try:
            with urllib.request.urlopen(urllib.request.Request(self.url + path, data=data, headers=headers)) as r:
                return r.status, json.load(r)
        except urllib.error.HTTPError as e:
            return e.code, json.load(e)


class TestEndpoint(ServerCase):
    def test_answers_with_the_right_token(self):
        self.assertEqual(self.post({"text": "open spotify"}), (200, {"reply": "PC heard: open spotify"}))

    def test_wrong_or_missing_token_is_refused_before_chloro_hears_it(self):
        for token in ("nope", None):
            with self.subTest(token=token):
                self.assertEqual(self.post({"text": "close discord"}, token=token)[0], 401)
        self.assertEqual(self.asked, [])

    def test_bad_requests(self):
        for body in (b"not json", {"wrong": "field"}, {"text": "   "}, {"text": "x" * 5000}):
            with self.subTest(body=str(body)[:30]):
                self.assertEqual(self.post(body)[0], 400)
        self.assertEqual(self.post({"text": "hi"}, path="/other")[0], 404)
        self.assertEqual(self.asked, [])


class TestPhoneChoosesPcOrPhone(ServerCase):
    def phone(self, pc_url):
        patches = [patch.object(chloro_phone, "PC_URL", pc_url), patch.object(chloro_phone, "TOKEN", TOKEN),
                   patch.object(chloro_phone, "ask_phone", side_effect=lambda text: f"phone heard: {text}")]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

    def test_at_home_the_pc_answers(self):
        self.phone(self.url)
        self.assertEqual(chloro_phone.answer("open spotify"), "PC heard: open spotify")

    def test_away_from_home_the_phone_answers(self):
        spare = socket.socket()
        spare.bind(("127.0.0.1", 0))
        port = spare.getsockname()[1]
        spare.close()  # nothing listens there now, like the PC's home address seen from outside
        self.phone(f"http://127.0.0.1:{port}")
        self.assertEqual(chloro_phone.answer("what's the weather?"), "phone heard: what's the weather?")

    def test_not_set_up_means_phone_only(self):
        self.phone("")
        self.assertEqual(chloro_phone.answer("hello"), "phone heard: hello")
        self.assertEqual(self.asked, [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
