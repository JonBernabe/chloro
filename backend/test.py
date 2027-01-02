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
sys.modules["ui_linker"]     = MagicMock()
sys.modules["memory"]        = MagicMock()  # keeps tests away from your real saved chats


class FakeChloroError(Exception):
    pass


sys.modules["brain"].ChloroError = FakeChloroError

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


class TestHudLink(unittest.TestCase):
    def setUp(self):
        reset_state()

    def test_everything_chloro_says_shows_in_the_hud(self):
        with patch.object(M, "show_chat") as show:
            M._safe_speak("Good evening Sir!")
        show.assert_called_once_with("chloro", "Good evening Sir!")

    def test_hud_typing_is_queued_like_console_typing(self):
        M.input_ready_event.clear()
        M.queue_typed_input("open spotify")
        self.assertEqual(M.text_input_queue.get_nowait(), "open spotify")
        self.assertTrue(M.input_ready_event.is_set())

    def test_shutdown_closes_the_hud(self):
        with patch.object(M, "close_hud") as close, patch.object(M.time, "sleep"), \
                patch.object(M.sys, "exit"):
            M.terminate_chloro_system("test")
        close.assert_called_once()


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

    def test_worker_flags_speaking_around_speech(self):
        events = []
        with patch.object(M, "speak", side_effect=lambda text: events.append("speak")):
            with patch.object(M, "set_speaking", side_effect=events.append):
                M.speak_queue.put("Test line.")
                t = threading.Thread(target=M.voice_worker, daemon=True)
                t.start()
                time.sleep(0.3)
                M.shutdown_event.set()
                t.join(timeout=1)
        self.assertEqual(events, [True, "speak", False])

    def test_worker_clears_speaking_when_speak_fails(self):
        flags = []
        with patch.object(M, "speak", side_effect=RuntimeError("no audio device")):
            with patch.object(M, "set_speaking", side_effect=flags.append):
                M.speak_queue.put("Test line.")
                t = threading.Thread(target=M.voice_worker, daemon=True)
                t.start()
                time.sleep(0.3)
                M.shutdown_event.set()
                t.join(timeout=1)
        self.assertEqual(flags, [True, False])

    def test_hud_answers_while_speaking(self):
        events = []
        with patch.object(M, "speak", side_effect=lambda text: events.append("speak")):
            with patch.object(M, "set_chloro_ui_state", side_effect=events.append):
                M.speak_queue.put("Test line.")
                t = threading.Thread(target=M.voice_worker, daemon=True)
                t.start()
                time.sleep(0.3)
                M.shutdown_event.set()
                t.join(timeout=1)
        self.assertEqual(events, ["answering", "speak", "listening"])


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


class TestGetAiResponse(unittest.TestCase):
    """Tests for how get_ai_response() passes history and records turns."""

    def setUp(self):
        reset_state()

    def test_returns_response_and_records_turn(self):
        with patch.object(M, "ask_chloro", return_value="I'm here Sir."):
            result = M.get_ai_response("Hello")
        self.assertEqual(result, "I'm here Sir.")
        self.assertEqual(list(M.conversation_history), [
            {"role": "user",      "content": "Hello"},
            {"role": "assistant", "content": "I'm here Sir."},
        ])

    def test_query_reaches_brain_without_header_or_history(self):
        """Regression: the local app launcher only matches the raw text of the query."""
        M.conversation_history.append({"role": "user",      "content": "What time is it?"})
        M.conversation_history.append({"role": "assistant", "content": "It's 9 AM Sir."})

        with patch.object(M, "ask_chloro", return_value="Noted.") as ask:
            M.get_ai_response("open spotify")

        self.assertEqual(ask.call_args.args, ("open spotify",))

    def test_history_passed_as_structured_turns(self):
        M.conversation_history.append({"role": "user",      "content": "What time is it?"})
        M.conversation_history.append({"role": "assistant", "content": "It's 9 AM Sir."})

        with patch.object(M, "ask_chloro", return_value="Noted.") as ask:
            M.get_ai_response("And now?")

        self.assertEqual(ask.call_args.kwargs["history"], [
            {"role": "user",      "content": "What time is it?"},
            {"role": "assistant", "content": "It's 9 AM Sir."},
        ])

    def test_context_sent_but_not_stored(self):
        with patch.object(M, "ask_chloro", return_value="Noted.") as ask:
            M.get_ai_response("Hello")

        self.assertIn("SYSTEM METRICS", ask.call_args.kwargs["context"])
        self.assertNotIn("SYSTEM METRICS", str(list(M.conversation_history)))

    def test_failed_turn_is_spoken_but_not_stored(self):
        error = FakeChloroError("I can't reach Ollama, Sir. Please make sure it is running.")
        with patch.object(M, "ask_chloro", side_effect=error):
            result = M.get_ai_response("Hello")

        self.assertEqual(result, "I can't reach Ollama, Sir. Please make sure it is running.")
        self.assertEqual(len(M.conversation_history), 0)

    def test_hud_thinks_during_the_call(self):
        for outcome in ("Noted.", FakeChloroError("boom")):
            with self.subTest(outcome=outcome):
                events = []

                def ask(*args, **kwargs):
                    events.append("ask")
                    if isinstance(outcome, Exception):
                        raise outcome
                    return outcome

                with patch.object(M, "ask_chloro", side_effect=ask):
                    with patch.object(M, "set_chloro_ui_state", side_effect=events.append):
                        M.get_ai_response("Hello")
                self.assertEqual(events, ["thinking", "ask", "listening"])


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

    def test_contains_current_time(self):
        from datetime import datetime
        with patch("main.datetime") as mock_dt:
            mock_dt.now.return_value = datetime(2026, 11, 21, 13, 5)
            header = M.build_context_header()
        self.assertIn("Now: Saturday November 21 2026, 01:05 PM", header)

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
        alerts = [{"sender": "recruiter@company.com", "id": "a"}]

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
        alerts = [{"sender": "jobs@company.com", "id": "a"}]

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

    def scan_repeatedly(self, announced, while_running=lambda: None):
        """Runs several quick scans that all find the same two unread emails; returns what was spoken and saved."""
        spoken, saved = [], []
        alerts = [{"sender": "hr@acme.com", "subject": "Interview", "id": "a"},
                  {"sender": "hr@globex.com", "subject": "Offer", "id": "b"}]
        with patch.object(M, "get_google_services", return_value=(MagicMock(), MagicMock())), \
             patch.object(M, "check_job_emails", return_value=alerts) as scan, \
             patch.object(M, "announced_emails", return_value=set(announced)), \
             patch.object(M, "save_announced_email", side_effect=saved.append), \
             patch.object(M, "_safe_speak", side_effect=spoken.append), \
             patch.object(M, "EMAIL_POLL_INTERVAL", 0.01):
            t = threading.Thread(target=M.email_monitor_worker, daemon=True)
            t.start()
            time.sleep(0.2)
            while_running()
            time.sleep(0.2)
            M.shutdown_event.set()
            t.join(timeout=2)
            self.assertGreater(scan.call_count, 1)
        return spoken, saved

    def test_each_email_is_announced_once(self):
        spoken, saved = self.scan_repeatedly(announced=[])
        self.assertEqual(len(spoken), 2)
        self.assertEqual(saved, ["a", "b"])

    def test_emails_announced_before_a_restart_are_skipped(self):
        spoken, saved = self.scan_repeatedly(announced=["a"])
        self.assertEqual(saved, ["b"])
        self.assertIn("globex", spoken[0])

    def test_email_held_back_by_typing_is_announced_later(self):
        M.text_input_queue.put("pending")
        spoken, _ = self.scan_repeatedly(announced=[], while_running=M.text_input_queue.get_nowait)
        self.assertEqual(len(spoken), 2)


# ─────────────────────────────────────────────
# RUNNER
# ─────────────────────────────────────────────

if __name__ == "__main__":
    print("=" * 50)
    print("     CHLORO MAIN.PY ENHANCEMENT TEST SUITE     ")
    print("=" * 50)
    unittest.main(verbosity=2)