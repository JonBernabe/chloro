"""
test_main.py — Unit tests for enhanced Chloro main.py
Run with: python test_main.py
"""

import sys
import time
import queue
import threading
import unittest
from collections import deque
from unittest.mock import patch, MagicMock, call

# ─────────────────────────────────────────────
# MOCK EXTERNAL DEPENDENCIES
# so we don't need Chloro's actual modules installed
# ─────────────────────────────────────────────

sys.modules["win32gui"]      = MagicMock()
sys.modules["win32con"]      = MagicMock()
sys.modules["brain"]         = MagicMock()
sys.modules["ears"]          = MagicMock()
sys.modules["voice"]         = MagicMock()
sys.modules["eye"]           = MagicMock()
sys.modules["google_agent"]  = MagicMock()

# Now safe to import main
import main as M

# ─────────────────────────────────────────────
# HELPERS
# ─────────────────────────────────────────────

def reset_state():
    """Reset shared state between tests."""
    M.conversation_history.clear()
    M.muted = False
    M.shutdown_event.clear()
    while not M.text_input_queue.empty():
        M.text_input_queue.get_nowait()
    while not M.speak_queue.empty():
        try:
            M.speak_queue.get_nowait()
        except queue.Empty:
            break
    M.system_state.update({
        "unread_job_alerts"  : 0,
        "active_interviews"  : ["Job A", "Job B"],
        "pending_follow_ups" : 0,
        "last_sync_time"     : "Never",
        "last_vision_frame"  : None,
    })

# ─────────────────────────────────────────────
# TESTS
# ─────────────────────────────────────────────

class TestSafeSpeak(unittest.TestCase):
    """Tests for the non-blocking _safe_speak() enqueue."""

    def setUp(self):
        reset_state()

    def test_enqueues_text(self):
        M._safe_speak("Hello Sir.")
        self.assertEqual(M.speak_queue.get_nowait(), "Hello Sir.")

    def test_drops_when_full(self):
        """Queue full — should not raise, just drop."""
        for i in range(M.SPEAK_QUEUE_MAXSIZE):
            M.speak_queue.put_nowait(f"line {i}")
        # This should not raise even though queue is full
        try:
            M._safe_speak("overflow line")
        except Exception as e:
            self.fail(f"_safe_speak raised unexpectedly: {e}")

    def test_multiple_items_ordered(self):
        M._safe_speak("first")
        M._safe_speak("second")
        self.assertEqual(M.speak_queue.get_nowait(), "first")
        self.assertEqual(M.speak_queue.get_nowait(), "second")


class TestVoiceWorker(unittest.TestCase):
    """Tests for the voice worker thread."""

    def setUp(self):
        reset_state()

    def test_worker_calls_speak(self):
        spoken = []
        with patch.object(M, "speak", side_effect=spoken.append):
            M.speak_queue.put("Test line.")
            t = threading.Thread(target=M.voice_worker, daemon=True)
            t.start()
            time.sleep(0.3)
            M.shutdown_event.set()
            t.join(timeout=1)
        self.assertIn("Test line.", spoken)

    def test_worker_respects_mute(self):
        M.muted = True
        spoken = []
        with patch.object(M, "speak", side_effect=spoken.append):
            M.speak_queue.put("Should not be spoken.")
            t = threading.Thread(target=M.voice_worker, daemon=True)
            t.start()
            time.sleep(0.3)
            M.shutdown_event.set()
            t.join(timeout=1)
        self.assertEqual(spoken, [], "speak() should not be called when muted")

    def test_worker_stops_on_shutdown(self):
        M.shutdown_event.set()
        t = threading.Thread(target=M.voice_worker, daemon=True)
        t.start()
        t.join(timeout=1)
        self.assertFalse(t.is_alive(), "Voice worker should exit when shutdown_event is set")


class TestConversationHistory(unittest.TestCase):
    """Tests for conversation history deque."""

    def setUp(self):
        reset_state()

    def test_appends_user_and_assistant(self):
        M.conversation_history.append({"role": "user",      "content": "Hi"})
        M.conversation_history.append({"role": "assistant", "content": "Hello Sir."})
        self.assertEqual(len(M.conversation_history), 2)

    def test_maxlen_respected(self):
        maxlen = M.MAX_HISTORY_TURNS * 2
        for i in range(maxlen + 5):
            M.conversation_history.append({"role": "user", "content": f"msg {i}"})
        self.assertEqual(len(M.conversation_history), maxlen)

    def test_clear_empties_history(self):
        M.conversation_history.append({"role": "user", "content": "test"})
        M.conversation_history.clear()
        self.assertEqual(len(M.conversation_history), 0)

    def test_oldest_dropped_on_overflow(self):
        maxlen = M.MAX_HISTORY_TURNS * 2
        for i in range(maxlen):
            M.conversation_history.append({"role": "user", "content": f"msg {i}"})
        M.conversation_history.append({"role": "user", "content": "newest"})
        contents = [t["content"] for t in M.conversation_history]
        self.assertNotIn("msg 0", contents)
        self.assertIn("newest", contents)


class TestAskWithRetry(unittest.TestCase):
    """Tests for retry logic and history injection in ask_with_retry()."""

    def setUp(self):
        reset_state()

    def test_returns_response_on_first_try(self):
        with patch.object(M, "ask_chloro", return_value="I'm here Sir."):
            result = M.ask_with_retry("Hello")
        self.assertEqual(result, "I'm here Sir.")

    def test_retries_on_empty_response(self):
        responses = ["", "", "Got it on third try."]
        with patch.object(M, "ask_chloro", side_effect=responses):
            with patch.object(M.time, "sleep"):
                result = M.ask_with_retry("Retry test")
        self.assertEqual(result, "Got it on third try.")

    def test_retries_on_exception(self):
        with patch.object(M, "ask_chloro", side_effect=[Exception("API down"), Exception("still down"), "Recovered."]):
            with patch.object(M.time, "sleep"):
                result = M.ask_with_retry("Exception test")
        self.assertEqual(result, "Recovered.")

    def test_returns_fallback_after_max_retries(self):
        with patch.object(M, "ask_chloro", side_effect=Exception("always fails")):
            with patch.object(M.time, "sleep"):
                result = M.ask_with_retry("Will fail")
        self.assertIn("could not process", result.lower())

    def test_history_injected_into_query(self):
        M.conversation_history.append({"role": "user",      "content": "What time is it?"})
        M.conversation_history.append({"role": "assistant", "content": "It's 9 AM Sir."})

        captured = []
        def capture(q):
            captured.append(q)
            return "Noted."

        with patch.object(M, "ask_chloro", side_effect=capture):
            M.ask_with_retry("And now?")

        self.assertTrue(any("What time is it?" in c for c in captured),
                        "History should be injected into the query")
        self.assertTrue(any("It's 9 AM Sir." in c for c in captured))


class TestHandleCommand(unittest.TestCase):
    """Tests for built-in command handler."""

    def setUp(self):
        reset_state()

    def test_status_command(self):
        with patch("builtins.print") as mock_print:
            result = M.handle_command("status")
        self.assertTrue(result)
        printed = " ".join(str(c) for c in mock_print.call_args_list)
        self.assertIn("Unread job alerts", printed)

    def test_mute_command(self):
        M.muted = False
        result = M.handle_command("mute")
        self.assertTrue(result)
        self.assertTrue(M.muted)

    def test_unmute_command(self):
        M.muted = True
        with patch.object(M, "speak"):
            result = M.handle_command("unmute")
        self.assertTrue(result)
        self.assertFalse(M.muted)

    def test_clear_history_command(self):
        M.conversation_history.append({"role": "user", "content": "something"})
        result = M.handle_command("clear history")
        self.assertTrue(result)
        self.assertEqual(len(M.conversation_history), 0)

    def test_help_command(self):
        with patch("builtins.print") as mock_print:
            result = M.handle_command("help")
        self.assertTrue(result)
        printed = " ".join(str(c) for c in mock_print.call_args_list)
        self.assertIn("status", printed.lower())

    def test_unknown_command_returns_false(self):
        result = M.handle_command("play music")
        self.assertFalse(result, "Unknown input should return False and go to AI")

    def test_case_insensitive(self):
        result = M.handle_command("STATUS")
        self.assertTrue(result)

    def test_mute_suppresses_voice_worker(self):
        M.handle_command("mute")
        spoken = []
        with patch.object(M, "speak", side_effect=spoken.append):
            M.speak_queue.put("Should be silent.")
            t = threading.Thread(target=M.voice_worker, daemon=True)
            t.start()
            time.sleep(0.3)
            M.shutdown_event.set()
            t.join(timeout=1)
        self.assertEqual(spoken, [])


class TestBuildContextHeader(unittest.TestCase):
    """Tests for context header generation."""

    def setUp(self):
        reset_state()

    def test_contains_job_alerts(self):
        M.system_state["unread_job_alerts"] = 3
        header = M.build_context_header()
        self.assertIn("3", header)

    def test_contains_last_sync(self):
        M.system_state["last_sync_time"] = "2026-07-01 12:00:00"
        header = M.build_context_header()
        self.assertIn("2026-07-01 12:00:00", header)

    def test_contains_interviews(self):
        M.system_state["active_interviews"] = ["Job A", "Job B"]
        header = M.build_context_header()
        self.assertIn("Job A", header)
        self.assertIn("Job B", header)

    def test_thread_safe(self):
        """Rapid concurrent reads should not crash."""
        errors = []
        def read():
            try:
                M.build_context_header()
            except Exception as e:
                errors.append(e)
        threads = [threading.Thread(target=read) for _ in range(20)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(errors, [])


class TestGreeting(unittest.TestCase):
    """Tests for time-based greeting."""

    def setUp(self):
        reset_state()

    def _run_greeting(self, hour):
        with patch("main.datetime") as mock_dt:
            mock_dt.now.return_value = MagicMock(hour=hour)
            spoken = []
            with patch.object(M, "_safe_speak", side_effect=spoken.append):
                with patch("builtins.print"):
                    M.greeting()
        return spoken

    def test_morning_greeting(self):
        spoken = self._run_greeting(8)
        self.assertTrue(any("morning" in s.lower() for s in spoken))

    def test_afternoon_greeting(self):
        spoken = self._run_greeting(14)
        self.assertTrue(any("afternoon" in s.lower() for s in spoken))

    def test_evening_greeting(self):
        spoken = self._run_greeting(20)
        self.assertTrue(any("evening" in s.lower() for s in spoken))


class TestEmailMonitorWorker(unittest.TestCase):
    """Tests for background email monitor behavior."""

    def setUp(self):
        reset_state()

    def test_updates_system_state(self):
        mock_gmail  = MagicMock()
        mock_sheets = MagicMock()
        alerts = [{"sender": "recruiter@company.com"}]

        with patch.object(M, "get_google_services", return_value=(mock_gmail, mock_sheets)):
            with patch.object(M, "check_job_emails", return_value=alerts):
                with patch.object(M, "_safe_speak"):
                    # Run one iteration then shut down
                    def run():
                        M.email_monitor_worker()
                    M.shutdown_event.set()  # will exit after first loop
                    t = threading.Thread(target=run, daemon=True)
                    # Reset so it runs once
                    M.shutdown_event.clear()
                    t.start()
                    time.sleep(0.3)
                    M.shutdown_event.set()
                    t.join(timeout=2)

        # Check state was updated
        self.assertEqual(M.system_state["unread_job_alerts"], 1)
        self.assertNotEqual(M.system_state["last_sync_time"], "Never")

    def test_suppresses_announcement_when_input_pending(self):
        """Email alert should not speak if user is mid-typing."""
        M.text_input_queue.put("some pending input")
        spoken = []

        mock_gmail  = MagicMock()
        mock_sheets = MagicMock()
        alerts = [{"sender": "jobs@company.com"}]

        with patch.object(M, "get_google_services", return_value=(mock_gmail, mock_sheets)):
            with patch.object(M, "check_job_emails", return_value=alerts):
                with patch.object(M, "_safe_speak", side_effect=spoken.append):
                    M.shutdown_event.clear()
                    t = threading.Thread(target=M.email_monitor_worker, daemon=True)
                    t.start()
                    time.sleep(0.3)
                    M.shutdown_event.set()
                    t.join(timeout=2)

        self.assertEqual(spoken, [], "Should not announce while input is pending")


# ─────────────────────────────────────────────
# RUNNER
# ─────────────────────────────────────────────

if __name__ == "__main__":
    print("=" * 50)
    print("     CHLORO MAIN.PY ENHANCEMENT TEST SUITE     ")
    print("=" * 50)
    unittest.main(verbosity=2)