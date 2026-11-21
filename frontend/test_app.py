"""
test_app.py — Tests for the HUD window and its link to the backend (backend/ui_linker.py).
Runs the real window, hidden, on spare ports, so a running Chloro is never disturbed.
Run from the frontend folder with: ..\\.venv\\Scripts\\python -m unittest test_app
"""

import os
import socket
import sys
import time
import tkinter as tk
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "backend"))

import app  # noqa: E402
import ui_linker  # noqa: E402


def spare_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class HudCase(unittest.TestCase):
    def setUp(self):
        hud_port, input_port = spare_port(), spare_port()
        for module in (app, ui_linker):
            for name, port in (("HUD_PORT", hud_port), ("INPUT_PORT", input_port)):
                patcher = patch.object(module, name, port)
                patcher.start()
                self.addCleanup(patcher.stop)
        self.hud = app.ChloroPremiumUI()
        self.hud.withdraw()  # tested hidden, so nothing flashes on screen
        self.addCleanup(self.close)
        time.sleep(0.1)  # let the HUD's listener start

    def close(self):
        try:
            self.hud.destroy()
        except tk.TclError:
            pass  # a test already closed it

    def wait_for(self, condition, timeout=3.0) -> bool:
        end = time.time() + timeout
        while time.time() < end:
            try:
                self.hud.update()
            except tk.TclError:
                return condition()  # the window was closed
            if condition():
                return True
            time.sleep(0.01)
        return False

    def chat_text(self) -> str:
        return self.hud.chat.get("1.0", "end")


class TestBackendToHud(HudCase):
    def test_state_changes_reach_the_orb(self):
        ui_linker.set_chloro_ui_state("thinking")
        self.assertTrue(self.wait_for(lambda: self.hud.assistant_state == "thinking"))

    def test_chat_lines_appear_in_order(self):
        ui_linker.show_chat("you", "open spotify")
        ui_linker.show_chat("chloro", "Opening Spotify, Sir.")
        self.assertTrue(self.wait_for(lambda: "Opening Spotify" in self.chat_text()))
        self.assertIn("YOU  open spotify\nCHLORO  Opening Spotify, Sir.\n", self.chat_text())

    def test_long_replies_arrive_whole(self):
        headlines = "Here are the top headlines, Sir. " + "Headline. " * 1000
        ui_linker.show_chat("chloro", headlines)
        self.assertTrue(self.wait_for(lambda: headlines in self.chat_text()))

    def test_quit_closes_the_hud(self):
        ui_linker.close_hud()

        def closed():
            try:
                return not self.hud.winfo_exists()
            except tk.TclError:
                return True

        self.assertTrue(self.wait_for(closed))


class TestTyping(HudCase):
    def test_typed_text_reaches_the_backend(self):
        received = []
        server = ui_linker.listen_for_typing(received.append)
        self.addCleanup(server.close)
        self.hud.entry.insert(0, "what's the weather?")
        self.hud.send_typed()
        self.assertTrue(self.wait_for(lambda: received == ["what's the weather?"]))
        self.assertEqual(self.hud.entry.get(), "")

    def test_text_is_kept_when_the_backend_is_down(self):
        self.hud.entry.insert(0, "open discord")
        self.hud.send_typed()
        self.assertEqual(self.hud.entry.get(), "open discord")
        self.assertIn("backend isn't running", self.chat_text())

    def test_empty_box_sends_nothing(self):
        before = self.chat_text()
        self.hud.send_typed()
        self.assertEqual(self.chat_text(), before)


class TestChatPanel(HudCase):
    def test_old_lines_are_dropped(self):
        for i in range(app.MAX_CHAT_LINES + 100):
            self.hud.add_chat("chloro", f"line {i}")
        lines = int(self.hud.chat.index("end-1c").split(".")[0])
        self.assertLessEqual(lines, app.MAX_CHAT_LINES + 1)
        self.assertIn(f"line {app.MAX_CHAT_LINES + 99}", self.chat_text())

    def test_junk_messages_are_ignored(self):
        for junk in (b"not json", b"[1, 2, 3]", b'{"state": "nonsense"}'):
            with socket.create_connection(("127.0.0.1", app.HUD_PORT)) as s:
                s.sendall(junk)
        ui_linker.show_chat("you", "still working")
        self.assertTrue(self.wait_for(lambda: "still working" in self.chat_text()))
        self.assertEqual(self.hud.assistant_state, "listening")


if __name__ == "__main__":
    unittest.main(verbosity=2)
