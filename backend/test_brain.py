"""
test_brain.py — Tests for the local model path and the hardware-facing modules.
Requests stop at a fake Ollama server, so Ollama doesn't need to be running.
Run with: python -m unittest test_brain
"""

import importlib
import io
import json
import socket
import sys
import unittest
import urllib.error
from unittest.mock import MagicMock, patch

import numpy as np

import brain
import eye
import google_agent


def reply(text="Hello, Sir."):
    return {"model": brain.MODEL, "message": {"role": "assistant", "content": text}, "done": True}


class ModelCase(unittest.TestCase):
    """Base case that answers brain's requests from a fake Ollama server."""

    def use_server(self, body=None, error=None):
        self.requests = []

        def urlopen(request, timeout):
            self.requests.append(request)
            if error:
                raise error
            return io.BytesIO(json.dumps(reply() if body is None else body).encode())

        patcher = patch.object(brain.urllib.request, "urlopen", side_effect=urlopen)
        patcher.start()
        self.addCleanup(patcher.stop)

    def sent(self):
        return json.loads(self.requests[-1].data)


class TestRequest(ModelCase):
    def test_request_settings(self):
        self.use_server()
        brain.ask_chloro("Hello")

        body = self.sent()
        self.assertEqual(self.requests[-1].full_url, "http://127.0.0.1:11434/api/chat")
        self.assertEqual(body["model"], brain.MODEL)
        self.assertIs(body["stream"], False)
        self.assertEqual(body["options"], {"num_predict": brain.MAX_TOKENS})
        self.assertEqual(body["messages"][0], {"role": "system", "content": brain.SYSTEM_PROMPT})

    def test_history_then_context_on_new_turn_only(self):
        self.use_server()
        history = [
            {"role": "user",      "content": "What time is it?"},
            {"role": "assistant", "content": "It's 9 AM, Sir."},
        ]
        brain.ask_chloro("And now?", history=history, context="[SYSTEM METRICS]\n")

        self.assertEqual(self.sent()["messages"][1:], [
            *history,
            {"role": "user", "content": "[SYSTEM METRICS]\nAnd now?"},
        ])

    def test_returns_text(self):
        self.use_server(body=reply("  Hello, Sir.\n"))
        self.assertEqual(brain.ask_chloro("Hello"), "Hello, Sir.")


class TestLocalActions(ModelCase):
    def test_app_launch_skips_the_model(self):
        self.use_server()
        with patch.object(brain, "_launch") as launch:
            result = brain.ask_chloro("open notepad", context="[SYSTEM METRICS]\n")

        launch.assert_called_once()
        self.assertEqual(result, "Opening Notepad, Sir.")
        self.assertEqual(self.requests, [])

    def test_unknown_app_goes_to_the_model(self):
        self.use_server()
        brain.ask_chloro("open a discussion about Python")
        self.assertEqual(len(self.requests), 1)


class TestVision(ModelCase):
    def setUp(self):
        self.use_server()

    def last_message(self):
        return self.sent()["messages"][-1]

    def test_everyday_questions_never_send_a_frame(self):
        questions = [
            "what is the capital of France",
            "this is a great idea",
            "I'll see you tomorrow",
            "show me the weather",
        ]
        with patch.object(brain, "get_snapshot_jpeg", return_value=b"jpeg") as snapshot:
            for question in questions:
                brain.ask_chloro(question)
        snapshot.assert_not_called()

    def test_trigger_word_in_context_does_not_send_a_frame(self):
        with patch.object(brain, "get_snapshot_jpeg", return_value=b"jpeg") as snapshot:
            brain.ask_chloro("Hello", context="[Interviewing: Look At Me Inc]\n")
        snapshot.assert_not_called()

    def test_look_request_attaches_the_frame(self):
        with patch.object(brain, "get_snapshot_jpeg", return_value=b"jpeg"):
            brain.ask_chloro("What am I holding?")

        self.assertEqual(self.last_message(), {
            "role": "user",
            "content": "What am I holding?",
            "images": ["anBlZw=="],
        })

    def test_camera_off_falls_back_to_text(self):
        with patch.object(brain, "get_snapshot_jpeg", return_value=None):
            brain.ask_chloro("What am I holding?")
        self.assertEqual(self.last_message(), {"role": "user", "content": "What am I holding?"})


class TestFailures(ModelCase):
    def assert_spoken_error(self, expected):
        with self.assertRaises(brain.ChloroError) as caught:
            brain.ask_chloro("Hello")
        self.assertIn(expected, str(caught.exception))

    def http_error(self, code):
        return urllib.error.HTTPError(brain.OLLAMA_URL, code, "error", {}, io.BytesIO(b"{}"))

    def test_empty_response(self):
        self.use_server(body=reply(""))
        self.assert_spoken_error("didn't get a response")

    def test_model_not_pulled(self):
        self.use_server(error=self.http_error(404))
        self.assert_spoken_error(f"ollama pull {brain.MODEL}")

    def test_server_error(self):
        self.use_server(error=self.http_error(500))
        self.assert_spoken_error("HTTP 500")

    def test_ollama_not_running(self):
        self.use_server(error=urllib.error.URLError(ConnectionRefusedError()))
        self.assert_spoken_error("can't reach Ollama")

    def test_slow_reply(self):
        self.use_server(error=socket.timeout("timed out"))
        self.assert_spoken_error("took too long")

    def test_slow_connect(self):
        self.use_server(error=urllib.error.URLError(TimeoutError()))
        self.assert_spoken_error("took too long")


class TestSnapshot(unittest.TestCase):
    def test_no_frame_means_no_snapshot(self):
        with patch.object(eye, "_latest_frame", None):
            self.assertIsNone(eye.get_snapshot_jpeg())

    def test_frame_encodes_to_jpeg(self):
        frame = np.zeros((720, 1280, 3), dtype=np.uint8)
        with patch.object(eye, "_latest_frame", frame):
            self.assertTrue(eye.get_snapshot_jpeg().startswith(b"\xff\xd8"))


class TestEars(unittest.TestCase):
    def setUp(self):
        fake_sr = MagicMock()
        fake_sr.UnknownValueError = type("UnknownValueError", (Exception,), {})
        fake_sr.RequestError = type("RequestError", (Exception,), {})

        sys.modules.pop("ears", None)
        with patch.dict(sys.modules, {"speech_recognition": fake_sr}):
            self.ears = importlib.import_module("ears")
        self.addCleanup(sys.modules.pop, "ears", None)

        self.recognizer = MagicMock()
        self.recognizer.recognize_google.return_value = "hello chloro"

    def hear(self):
        self.ears._bg_callback(self.recognizer, "audio")

    def test_ignored_while_speaking(self):
        self.ears.set_speaking(True)
        self.hear()
        self.recognizer.recognize_google.assert_not_called()
        self.assertTrue(self.ears.voice_queue.empty())

    def test_ignored_just_after_speaking(self):
        self.ears.set_speaking(True)
        self.ears.set_speaking(False)
        self.hear()
        self.recognizer.recognize_google.assert_not_called()

    def test_hears_again_after_the_tail(self):
        self.ears.set_speaking(True)
        with patch.object(self.ears.time, "monotonic", return_value=100.0):
            self.ears.set_speaking(False)
        with patch.object(self.ears.time, "monotonic", return_value=100.0 + self.ears.SPEECH_TAIL_SECONDS + 0.1):
            self.hear()
        self.assertEqual(self.ears.voice_queue.get_nowait(), "hello")

    def test_speech_without_wake_word_is_ignored(self):
        self.recognizer.recognize_google.return_value = "the weather is nice today"
        self.hear()
        self.assertTrue(self.ears.voice_queue.empty())

    def test_wake_word_is_stripped(self):
        cases = {
            "chloro what time is it"    : "what time is it",
            "Hey Chloro, stop"          : "stop",
            "what time is it, Chloro?"  : "what time is it",
            "Cloro open notepad"        : "open notepad",
            "chloro"                    : None,
            "turn up the TV"            : None,
            "I like colorful shirts"    : None,
        }
        for heard, expected in cases.items():
            with self.subTest(heard=heard):
                self.assertEqual(self.ears.strip_wake_word(heard), expected)


class TestGmailScan(unittest.TestCase):
    def test_whole_scan_marked_read_in_one_call(self):
        gmail = MagicMock()
        api = gmail.users.return_value.messages.return_value
        api.list.return_value.execute.return_value = {"messages": [{"id": "a"}, {"id": "b"}, {"id": "c"}]}
        api.get.return_value.execute.side_effect = [
            {"payload": {"headers": [{"name": "From", "value": "hr@acme.com"},
                                     {"name": "Subject", "value": "Interview invitation"}]}},
            {"payload": {"headers": [{"name": "From", "value": "noreply@indeed.com"},
                                     {"name": "Subject", "value": "Interview tips"}]}},
            {"payload": {"headers": [{"name": "From", "value": "friend@mail.com"},
                                     {"name": "Subject", "value": "Lunch?"}]}},
        ]

        alerts = google_agent.check_job_emails(gmail)

        self.assertEqual([a["id"] for a in alerts], ["a"])
        api.batchModify.assert_called_once_with(
            userId="me", body={"ids": ["a", "b", "c"], "removeLabelIds": ["UNREAD"]},
        )

    def test_failed_scan_leaves_mail_unread(self):
        gmail = MagicMock()
        api = gmail.users.return_value.messages.return_value
        api.list.return_value.execute.return_value = {"messages": [{"id": "a"}]}
        api.get.return_value.execute.side_effect = OSError("network down")

        self.assertEqual(google_agent.check_job_emails(gmail), [])
        api.batchModify.assert_not_called()


if __name__ == "__main__":
    unittest.main(verbosity=2)
