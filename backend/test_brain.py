"""
test_brain.py — Tests for the local model path and the hardware-facing modules.
Requests stop at a fake Ollama server, so Ollama doesn't need to be running.
Run with: python -m unittest test_brain
"""

import importlib
import io
import json
import os
import socket
import subprocess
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

        # No real internet lookups in tests; test_web covers them
        self.live_info = patch.object(brain, "live_info", return_value="").start()
        self.news_answer = patch.object(brain, "news_answer", return_value=None).start()
        self.media_answer = patch.object(brain, "media_answer", return_value=None).start()  # test_media covers it
        # test_memory covers these; stubbed so tests never read or write your real chats
        self.memory_answer = patch.object(brain, "memory_answer", return_value=None).start()
        self.memory_context = patch.object(brain, "memory_context", return_value="").start()
        self.addCleanup(patch.stopall)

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

    def test_live_info_rides_along_with_this_turn(self):
        self.use_server()
        self.live_info.return_value = "[LIVE INFO, fetched just now]\nWeather in Manila. Now: rain\n"
        brain.ask_chloro("what's the weather?", context="[SYSTEM METRICS]\n")

        self.live_info.assert_called_once_with("what's the weather?")
        self.assertEqual(self.sent()["messages"][-1]["content"],
                         "[SYSTEM METRICS]\n[LIVE INFO, fetched just now]\nWeather in Manila. Now: rain\nwhat's the weather?")

    def test_memory_rides_along_and_skips_the_live_turns(self):
        self.use_server()
        self.memory_context.return_value = '[MEMORY]\n- Sir said: "my dog is Max"\n'
        history = [{"role": "user", "content": "hi"}, {"role": "assistant", "content": "Hello, Sir."}]
        brain.ask_chloro("what's my dog's name?", history=history, context="[SYSTEM METRICS]\n")

        self.memory_context.assert_called_once_with("what's my dog's name?", 1)
        self.assertEqual(self.sent()["messages"][-1]["content"],
                         '[SYSTEM METRICS]\n[MEMORY]\n- Sir said: "my dog is Max"\nwhat\'s my dog\'s name?')

    def test_remember_is_handled_without_the_model(self):
        self.use_server()
        self.memory_answer.return_value = "I'll remember that, Sir."
        self.assertEqual(brain.ask_chloro("remember to start the oven"), "I'll remember that, Sir.")
        self.assertEqual(self.requests, [])

    def test_news_is_read_without_the_model(self):
        self.use_server()
        self.news_answer.return_value = "Here are the top headlines, Sir. Typhoon nears Luzon."
        self.assertEqual(brain.ask_chloro("what's the news?"), "Here are the top headlines, Sir. Typhoon nears Luzon.")
        self.assertEqual(self.requests, [])

    def test_code_is_written_without_the_local_model(self):
        self.use_server()
        with patch.object(brain, "code_answer", return_value="I've saved two_sum.py to your workspace, Sir."):
            self.assertIn("two_sum.py", brain.ask_chloro("solve two sum"))
        self.assertEqual(self.requests, [])

    def test_never_claims_to_send_or_delete(self):
        self.use_server()
        for question in ('message ross on facebook this "game time"', "send it", "can you email my boss",
                         "uninstall discord", "delete the files in my downloads"):
            with self.subTest(question=question):
                self.assertIn("I can't", brain.ask_chloro(question))
        self.assertEqual(self.requests, [])

    def test_false_claim_from_the_model_is_replaced(self):
        self.use_server(body=reply("Sending the message to Ross on Facebook, Sir."))
        self.assertIn("nothing was done", brain.ask_chloro("tell ross on facebook it's game time"))

    def test_returns_text(self):
        self.use_server(body=reply("  Hello, Sir.\n"))
        self.assertEqual(brain.ask_chloro("Hello"), "Hello, Sir.")

    def test_echoed_live_info_tag_is_not_spoken(self):
        self.use_server(body=reply("It is 32 degrees in Manila, Sir. [LIVE INFO]"))
        self.assertEqual(brain.ask_chloro("weather?"), "It is 32 degrees in Manila, Sir.")


INSTALLED_APPS = [
    ("Notepad",               "Microsoft.WindowsNotepad_8wekyb3d8bbwe!App"),
    ("Calculator",            "Microsoft.WindowsCalculator_8wekyb3d8bbwe!App"),
    ("Spotify",               "SpotifyAB.SpotifyMusic_zpdnekdrzrea0!Spotify"),
    ("Microsoft Edge",        "MSEdge"),
    ("Visual Studio Code",    "Microsoft.VisualStudioCode"),
    ("Discord",               "com.squirrel.Discord.Discord"),
    ("Uninstall Discord",     "discord-uninstaller"),
    ("Steam",                 r"{7C5A40EF-A0FB-4BFC-874A-C0F2E0B9FA8E}\Steam\Steam.exe"),
    ("Google Chrome",         "Chrome"),
    ("Chrome Remote Desktop", "ChromeRemote"),
]


class TestLocalActions(ModelCase):
    def setUp(self):
        self.use_server()
        for name, kwargs in (("_installed_apps", {"return_value": INSTALLED_APPS}), ("_open_uri", {})):
            patcher = patch.object(brain, name, **kwargs)
            setattr(self, name, patcher.start())
            self.addCleanup(patcher.stop)

    def test_installed_apps_open_without_the_model(self):
        cases = {
            "open notepad"                : ("Notepad",            "Microsoft.WindowsNotepad_8wekyb3d8bbwe!App"),
            "can you open spotify?"       : ("Spotify",            "SpotifyAB.SpotifyMusic_zpdnekdrzrea0!Spotify"),
            "can you open edge for me?"   : ("Microsoft Edge",     "MSEdge"),
            "please launch the calculator": ("Calculator",         "Microsoft.WindowsCalculator_8wekyb3d8bbwe!App"),
            "open vs code"                : ("Visual Studio Code", "Microsoft.VisualStudioCode"),
            "open discord"                : ("Discord",            "com.squirrel.Discord.Discord"),
            "can you launch steam?"       : ("Steam",              r"{7C5A40EF-A0FB-4BFC-874A-C0F2E0B9FA8E}\Steam\Steam.exe"),
            "open chrome please"          : ("Google Chrome",      "Chrome"),
        }
        for question, (title, app_id) in cases.items():
            with self.subTest(question=question):
                self._open_uri.reset_mock()
                self.assertEqual(brain.ask_chloro(question, context="[SYSTEM METRICS]\n"), f"Opening {title}, Sir.")
                self._open_uri.assert_called_once_with(rf"shell:AppsFolder\{app_id}")
        self.assertEqual(self.requests, [])

    def test_sentences_that_are_not_app_requests_go_to_the_model(self):
        questions = [
            "open a discussion about Python",
            "spotify is great, start a story",   # app named before the verb
            "how can i have you open or have a skill that can open an applications",
        ]
        for question in questions:
            brain.ask_chloro(question)
        self._open_uri.assert_not_called()
        self.assertEqual(len(self.requests), len(questions))

    def test_missing_app_is_never_claimed_as_opened(self):
        self._installed_apps.return_value = [("Microsoft Edge", "MSEdge")]
        cases = {
            "open discord"            : "I couldn't find an app called discord on this PC, Sir.",
            "open my knowledge notes" : "I couldn't find an app called knowledge notes on this PC, Sir.",
        }
        for question, expected in cases.items():
            with self.subTest(question=question):
                self.assertEqual(brain.ask_chloro(question), expected)
        self._open_uri.assert_not_called()   # "knowledge" must not open Edge
        self.assertEqual(self.requests, [])

    def test_app_list_failure_is_spoken(self):
        self._installed_apps.side_effect = subprocess.TimeoutExpired("powershell", 30)
        self.assertEqual(brain.ask_chloro("open discord"), "I couldn't check which apps are installed, Sir.")
        self.assertEqual(self.requests, [])


class TestCloseApps(unittest.TestCase):
    WINDOWS = {  # hwnd: (title, window class, pid, program path)
        1: ("Tory Lanez - The Color Violet", "Chrome_WidgetWin_0", 100, r"C:\WindowsApps\Spotify.exe"),
        2: ("app.py - chloro - Visual Studio Code", "Chrome_WidgetWin_1", 200, r"C:\VS Code\Code.exe"),
        3: ("Downloads", "CabinetWClass", 300, r"C:\Windows\explorer.exe"),
        4: ("Program Manager", "Progman", 300, r"C:\Windows\explorer.exe"),
        5: ("My notes - Google Chrome", "Chrome_WidgetWin_1", 400, r"C:\Chrome\chrome.exe"),
        6: ("Chloro Visual Input Stream", "Main HighGUI class", os.getpid(), r"C:\Python\python.exe"),
        7: ("Calculator", "ApplicationFrameWindow", 500, r"C:\Windows\ApplicationFrameHost.exe"),
    }

    def setUp(self):
        self.closed = []
        windows = self.WINDOWS
        fakes = [
            (brain, "_installed_apps", {"return_value": INSTALLED_APPS + [("File Explorer", "explorer"), ("Sticky Notes", "notes")]}),
            (brain, "process_path", {"side_effect": lambda pid: next(w[3] for w in windows.values() if w[2] == pid)}),
            (brain.win32gui, "EnumWindows", {"side_effect": lambda callback, extra: [callback(h, extra) for h in windows]}),
            (brain.win32gui, "GetWindowText", {"side_effect": lambda h: windows[h][0]}),
            (brain.win32gui, "GetClassName", {"side_effect": lambda h: windows[h][1]}),
            (brain.win32gui, "IsWindowVisible", {"return_value": True}),
            (brain.win32gui, "PostMessage", {"side_effect": lambda h, msg, *_: self.closed.append((h, msg))}),
            (brain.win32process, "GetWindowThreadProcessId", {"side_effect": lambda h: (0, windows[h][2])}),
        ]
        for target, name, kwargs in fakes:
            patcher = patch.object(target, name, **kwargs)
            patcher.start()
            self.addCleanup(patcher.stop)

    def closes(self, question, reply, hwnds):
        self.closed.clear()
        self.assertEqual(brain.handle_local_action(question), reply)
        self.assertEqual(self.closed, [(h, brain.win32con.WM_CLOSE) for h in hwnds])

    def test_closes_the_named_app_like_clicking_x(self):
        self.closes("close spotify", "Closing Spotify, Sir.", [1])
        self.closes("can you close vs code?", "Closing Visual Studio Code, Sir.", [2])
        self.closes("close calculator", "Closing Calculator, Sir.", [7])

    def test_file_explorer_closes_folders_not_the_desktop(self):
        self.closes("close file explorer", "Closing File Explorer, Sir.", [3])

    def test_never_closes_chloro_itself(self):
        self.closes("close python", "python doesn't seem to be open, Sir.", [])

    def test_a_word_in_another_window_title_is_not_a_match(self):
        self.closes("close notes", "Sticky Notes doesn't seem to be open, Sir.", [])  # Chrome's "My notes" stays

    def test_app_that_is_not_open(self):
        self.closes("quit discord", "Discord doesn't seem to be open, Sir.", [])

    def test_vague_requests_close_nothing(self):
        for question in ("close it", "close everything", "close all apps"):
            with self.subTest(question=question):
                self.closes(question, "Which app should I close, Sir?", [])

    def test_questions_about_closing_go_to_the_model(self):
        self.closes("how do I exit vim?", None, [])


class TestInstalledApps(unittest.TestCase):
    def setUp(self):
        brain._installed_apps.cache_clear()
        self.addCleanup(brain._installed_apps.cache_clear)

    def read(self, powershell_json):
        done = subprocess.CompletedProcess([], 0, stdout=powershell_json)
        with patch.object(brain.subprocess, "run", return_value=done):
            return brain._installed_apps()

    def test_reads_every_app(self):
        apps = self.read('[{"Name":"Notepad","AppID":"np!App"},{"Name":"Steam","AppID":"steam.exe"}]')
        self.assertEqual(apps, [("Notepad", "np!App"), ("Steam", "steam.exe")])

    def test_reads_a_lone_app(self):
        self.assertEqual(self.read('{"Name":"Notepad","AppID":"np!App"}'), [("Notepad", "np!App")])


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
            "blue + green what color will it be",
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
    def test_scan_finds_job_mail_and_leaves_it_unread(self):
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
        api.batchModify.assert_not_called()
        api.modify.assert_not_called()

    def test_failed_scan_leaves_mail_unread(self):
        gmail = MagicMock()
        api = gmail.users.return_value.messages.return_value
        api.list.return_value.execute.return_value = {"messages": [{"id": "a"}]}
        api.get.return_value.execute.side_effect = OSError("network down")

        self.assertEqual(google_agent.check_job_emails(gmail), [])
        api.batchModify.assert_not_called()


if __name__ == "__main__":
    unittest.main(verbosity=2)
