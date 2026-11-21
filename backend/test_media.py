"""
test_media.py — Tests for the Spotify controls.
Spotify's window and the media keys are faked, so nothing plays or opens.
Run with: python -m unittest test_media
"""

import unittest
from unittest.mock import patch

import media


class MediaCase(unittest.TestCase):
    """Fakes Spotify's window title and records media key presses and opened URIs."""

    title = "Tory Lanez - The Color Violet"

    def setUp(self):
        self.pressed, self.opened, self.shown = [], [], []
        for name, fake in (("spotify_title", lambda: self.title),
                           ("_press", self.pressed.append),
                           ("_show_spotify", lambda: self.shown.append(True))):
            patcher = patch.object(media, name, side_effect=fake)
            patcher.start()
            self.addCleanup(patcher.stop)
        patcher = patch.object(media.os, "startfile", side_effect=self.opened.append)
        patcher.start()
        self.addCleanup(patcher.stop)

    def ask(self, question):
        return media.media_answer(question)


class TestNowPlaying(MediaCase):
    def test_reads_the_song_from_spotify(self):
        for question in ("what's playing?", "what is the current song that i'm playing", "what song is this"):
            with self.subTest(question=question):
                self.assertEqual(self.ask(question), "You're listening to Tory Lanez - The Color Violet, Sir.")

    def test_paused(self):
        self.title = "Spotify Free"
        self.assertEqual(self.ask("what's playing"), "Spotify is paused right now, Sir.")

    def test_closed(self):
        self.title = None
        self.assertEqual(self.ask("what's playing"), "Spotify isn't open, Sir.")


class TestControls(MediaCase):
    def test_skip_and_back(self):
        self.assertEqual(self.ask("next song"), "Skipping to the next song, Sir.")
        self.assertEqual(self.ask("can you skip this song"), "Skipping to the next song, Sir.")
        self.assertEqual(self.ask("previous song"), "Going back to the previous song, Sir.")
        self.assertEqual(self.pressed, [media.VK_MEDIA_NEXT_TRACK, media.VK_MEDIA_NEXT_TRACK, media.VK_MEDIA_PREV_TRACK])

    def test_pause_only_when_playing(self):
        self.assertEqual(self.ask("pause the music"), "Paused, Sir.")
        self.title = "Spotify Free"
        self.assertEqual(self.ask("pause"), "Nothing is playing on Spotify, Sir.")
        self.assertEqual(self.pressed, [media.VK_MEDIA_PLAY_PAUSE])  # a second press would have resumed it

    def test_resume_only_when_paused(self):
        self.assertEqual(self.ask("resume"), "Spotify is already playing, Sir.")
        self.title = "Spotify Free"
        self.assertEqual(self.ask("play music"), "Resuming, Sir.")
        self.assertEqual(self.pressed, [media.VK_MEDIA_PLAY_PAUSE])

    def test_natural_phrasings(self):
        cases = {
            "go to the next song"          : media.VK_MEDIA_NEXT_TRACK,
            "play the next one"            : media.VK_MEDIA_NEXT_TRACK,
            "skip"                         : media.VK_MEDIA_NEXT_TRACK,
            "go back"                      : media.VK_MEDIA_PREV_TRACK,
            "play the last song"           : media.VK_MEDIA_PREV_TRACK,
            "could you play the previous track please": media.VK_MEDIA_PREV_TRACK,
            "stop playing the music"       : media.VK_MEDIA_PLAY_PAUSE,
        }
        for question, key in cases.items():
            with self.subTest(question=question):
                self.pressed.clear()
                self.ask(question)
                self.assertEqual(self.pressed, [key])

    def test_resume_phrasings(self):
        self.title = "Spotify Premium"
        for question in ("resume playing", "continue the music", "unpause", "play it again", "play"):
            with self.subTest(question=question):
                self.assertEqual(self.ask(question), "Resuming, Sir.")

    def test_other_sentences_with_music_words_are_not_commands(self):
        for question in ("what's next on my schedule", "pause the video", "go back to the main menu",
                         "continue the story", "how do i stop procrastinating"):
            with self.subTest(question=question):
                self.assertIsNone(self.ask(question))
        self.assertEqual(self.pressed, [])

    def test_nothing_pressed_when_spotify_is_closed(self):
        self.title = None
        for question in ("next song", "resume"):
            with self.subTest(question=question):
                self.assertIn("Spotify isn't open", self.ask(question))
        self.assertEqual(self.pressed, [])


class TestPlaySearch(MediaCase):
    def test_play_opens_a_spotify_search(self):
        self.assertEqual(self.ask("play kings of leons on spotify any song"),
                         "I opened a Spotify search for kings of leons, Sir. Press play on the song you want.")
        self.assertEqual(self.opened, ["spotify:search:kings%20of%20leons"])

    def test_every_search_brings_spotify_to_the_front(self):
        self.ask("play kings of leon")
        self.ask("play tory lanez")
        self.assertEqual(len(self.opened), 2)
        self.assertEqual(self.shown, [True, True])  # the bug: only the first search was ever visible

    def test_song_by_artist(self):
        self.ask("can you play songs by tory lanez")
        self.assertEqual(self.opened, ["spotify:search:tory%20lanez"])

    def test_complaints_are_not_commands(self):
        for question in ("it did not play do it again", "it did not play the song why is that",
                         "explain your error code if it did not play", "what is the capital of Japan?",
                         "open spotify", "stop talking about music please"):
            with self.subTest(question=question):
                self.assertIsNone(self.ask(question))
        self.assertEqual(self.pressed, [])
        self.assertEqual(self.opened, [])


class TestSpotifyWindow(unittest.TestCase):
    def test_ignores_spotifys_hidden_helper_windows(self):
        windows = {  # hwnd: (title, class) -- the helpers come first, as they can in Windows' window order
            1: ("Default IME", "IME"),
            2: ("GDI+ Window (Spotify.exe)", "GDI+ Hook Window Class"),
            3: ("The Marías - Back To Me", "Chrome_WidgetWin_1"),
        }
        with patch.object(media.win32gui, "EnumWindows", side_effect=lambda cb, extra: [cb(h, extra) for h in windows]), \
                patch.object(media.win32gui, "GetWindowText", side_effect=lambda h: windows[h][0]), \
                patch.object(media.win32gui, "GetClassName", side_effect=lambda h: windows[h][1]), \
                patch.object(media.win32process, "GetWindowThreadProcessId", return_value=(0, 42)), \
                patch.object(media, "process_path", return_value=r"C:\WindowsApps\Spotify.exe"):
            self.assertEqual(media.spotify_title(), "The Marías - Back To Me")


if __name__ == "__main__":
    unittest.main(verbosity=2)
