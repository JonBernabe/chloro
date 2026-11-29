"""
test_media.py — Tests for the Spotify controls.
Spotify's window and the media keys are faked, so nothing plays or opens.
Run with: python -m unittest test_media
"""

import json
import os
import shutil
import socket
import tempfile
import threading
import unittest
import urllib.error
import urllib.parse
import urllib.request
from unittest.mock import patch

import media
import spotify_api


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
        # Not signed in to Spotify's API unless a test says so
        patcher = patch.object(media.spotify_api, "connected", return_value=False)
        self.connected = patcher.start()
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


class TestVolume(MediaCase):
    def test_up_and_down_move_ten_percent(self):
        for question in ("volume up", "turn it up", "louder please", "can you increase the volume"):
            with self.subTest(question=question):
                self.pressed.clear()
                self.assertEqual(self.ask(question), "Turning it up, Sir.")
                self.assertEqual(self.pressed, [media.VK_VOLUME_UP] * 5)
        for question in ("volume down", "turn the music down", "quieter", "lower the volume"):
            with self.subTest(question=question):
                self.pressed.clear()
                self.assertEqual(self.ask(question), "Turning it down, Sir.")
                self.assertEqual(self.pressed, [media.VK_VOLUME_DOWN] * 5)

    def test_set_an_exact_level(self):
        self.assertEqual(self.ask("set volume to 30"), "Volume set to 30 percent, Sir.")
        self.assertEqual(self.pressed, [media.VK_VOLUME_DOWN] * 50 + [media.VK_VOLUME_UP] * 15)
        self.pressed.clear()
        self.assertEqual(self.ask("volume 250 percent"), "Volume set to 100 percent, Sir.")
        self.assertEqual(self.pressed.count(media.VK_VOLUME_UP), 50)

    def test_mute_the_sound(self):
        self.assertEqual(self.ask("mute the sound"), "Muting the sound, Sir.")
        self.assertEqual(self.ask("unmute the pc"), "Unmuting the sound, Sir.")
        self.assertEqual(self.pressed, [media.VK_VOLUME_MUTE] * 2)

    def test_not_volume_requests(self):
        # Plain "mute" silences Chloro's voice in main.py; "turn up" alone isn't about sound
        for question in ("mute", "turn up the heat", "what is a volume in math", "play kings of leon"):
            with self.subTest(question=question):
                self.pressed.clear()
                self.ask(question)
                self.assertNotIn(media.VK_VOLUME_UP, self.pressed)
                self.assertNotIn(media.VK_VOLUME_MUTE, self.pressed)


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


class TestPlayWithSpotifyApi(MediaCase):
    def test_signed_in_plays_the_song_instead_of_searching(self):
        self.connected.return_value = True
        with patch.object(media.spotify_api, "play", return_value="Playing Use Somebody by Kings of Leon, Sir.") as play:
            self.assertEqual(self.ask("play use somebody"), "Playing Use Somebody by Kings of Leon, Sir.")
        play.assert_called_once_with("use somebody")
        self.assertEqual(self.opened, [])

    def test_api_unreachable_falls_back_to_a_search(self):
        self.connected.return_value = True
        with patch.object(media.spotify_api, "play", return_value=None):
            self.assertIn("opened a Spotify search", self.ask("play kings of leon"))
        self.assertEqual(self.opened, ["spotify:search:kings%20of%20leon"])


class TestSpotifyApi(unittest.TestCase):
    ARTIST = {"name": "Kings of Leon", "uri": "spotify:artist:kol"}
    TRACK = {"name": "Use Somebody", "uri": "spotify:track:us", "artists": [{"name": "Kings of Leon"}]}

    def setUp(self):
        self.calls = []
        self.devices = [{"id": "pc", "is_active": False}]
        self.found = {"artists": {"items": [self.ARTIST]}, "tracks": {"items": [self.TRACK]}}

        def fake_api(method, path, body=None, params=None):
            self.calls.append((method, path, body, params))
            return {"/search": self.found, "/me/player/devices": {"devices": self.devices}}.get(path, {})

        patcher = patch.object(spotify_api, "_api", side_effect=fake_api)
        self.api = patcher.start()
        self.addCleanup(patcher.stop)

    def played(self):
        return [(body, params) for method, path, body, params in self.calls if path == "/me/player/play"]

    def test_an_artist_name_plays_the_artist(self):
        self.assertEqual(spotify_api.play("kings of leon"), "Playing Kings of Leon, Sir.")
        self.assertEqual(self.played(), [({"context_uri": "spotify:artist:kol"}, {"device_id": "pc"})])

    def test_anything_else_plays_the_top_song(self):
        self.assertEqual(spotify_api.play("use somebody"), "Playing Use Somebody by Kings of Leon, Sir.")
        self.assertEqual(self.played(), [({"uris": ["spotify:track:us"]}, {"device_id": "pc"})])

    def test_prefers_the_device_already_playing(self):
        self.devices = [{"id": "phone", "is_active": False}, {"id": "pc", "is_active": True}]
        spotify_api.play("use somebody")
        self.assertEqual(self.played()[0][1], {"device_id": "pc"})

    def test_nothing_found_or_no_device(self):
        self.found = {"artists": {"items": []}, "tracks": {"items": []}}
        self.assertEqual(spotify_api.play("zzqx"), "I couldn't find zzqx on Spotify, Sir.")
        self.found = {"artists": {"items": [self.ARTIST]}, "tracks": {"items": [self.TRACK]}}
        self.devices = []
        self.assertIn("isn't open on any of your devices", spotify_api.play("use somebody"))
        self.assertEqual(self.played(), [])

    def test_spotify_errors_are_spoken_plainly(self):
        for code, expected in ((401, "sign-in has expired"), (403, "needs Spotify Premium"), (404, "isn't open")):
            with self.subTest(code=code):
                self.api.side_effect = urllib.error.HTTPError("url", code, "error", {}, None)
                self.assertIn(expected, spotify_api.play("use somebody"))

    def test_six_month_sign_in_expiry_says_so_instead_of_silently_searching(self):
        self.api.side_effect = urllib.error.HTTPError("https://accounts.spotify.com/api/token", 400, "invalid_grant", {}, None)
        self.assertIn("sign-in has expired", spotify_api.play("use somebody"))

    def test_offline_returns_none_so_chloro_searches_instead(self):
        self.api.side_effect = urllib.error.URLError("offline")
        self.assertIsNone(spotify_api.play("use somebody"))


class TestSpotifySignIn(unittest.TestCase):
    def setUp(self):
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder)
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        for name, value in (("TOKEN_FILE", os.path.join(folder, "token.json")), ("LOGIN_PORT", port)):
            patcher = patch.object(spotify_api, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        env = patch.dict(os.environ, {"SPOTIFY_CLIENT_ID": "test-client"})
        env.start()
        self.addCleanup(env.stop)

    def browser_returns(self, state=None):
        """Pretends to be the browser: Spotify redirects back to Chloro with a code."""
        def open_browser(url):
            sent_state = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)["state"][0]
            query = urllib.parse.urlencode({"code": "abc", "state": state or sent_state})
            threading.Timer(0.2, urllib.request.urlopen,
                            [f"http://127.0.0.1:{spotify_api.LOGIN_PORT}/callback?{query}"]).start()
        return patch.object(spotify_api.webbrowser, "open", side_effect=open_browser)

    def test_sign_in_saves_the_token(self):
        token = {"access_token": "a1", "refresh_token": "r1", "expires_in": 3600}
        with self.browser_returns(), patch.object(spotify_api, "_token_request", return_value=dict(token)) as exchange, \
                patch("builtins.print"):
            spotify_api.login()
        self.assertEqual(exchange.call_args[0][0]["code"], "abc")
        self.assertTrue(spotify_api.connected())
        self.assertEqual(spotify_api._access_token(), "a1")

    def test_a_reply_from_someone_else_is_refused(self):
        with self.browser_returns(state="forged"), patch.object(spotify_api, "_token_request") as exchange, \
                patch("builtins.print"), self.assertRaises(SystemExit):
            spotify_api.login()
        exchange.assert_not_called()
        self.assertFalse(spotify_api.connected())

    def test_expired_token_is_renewed_and_keeps_its_refresh_token(self):
        with open(spotify_api.TOKEN_FILE, "w") as f:
            json.dump({"access_token": "old", "refresh_token": "r1", "expires_at": 0}, f)
        with patch.object(spotify_api, "_token_request", return_value={"access_token": "new", "expires_in": 3600}):
            self.assertEqual(spotify_api._access_token(), "new")
        with open(spotify_api.TOKEN_FILE) as f:
            self.assertEqual(json.load(f)["refresh_token"], "r1")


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
