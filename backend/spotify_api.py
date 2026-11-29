"""
Starts a chosen song or artist on Spotify through Spotify's Web API (needs Spotify Premium).
Setup once: put a free Spotify app's Client ID in .env as SPOTIFY_CLIENT_ID (README, "Spotify"),
then sign in with:  .venv\\Scripts\\python backend\\spotify_api.py
No password or client secret is stored, only Spotify's sign-in token, in a git-ignored file.
"""

import base64
import hashlib
import json
import os
import secrets
import time
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer

TOKEN_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "spotify_token.json")
LOGIN_PORT = 8888
# Spotify only accepts a loopback IP here, not "localhost"; the app's settings must list this exact address
REDIRECT_URI = f"http://127.0.0.1:{LOGIN_PORT}/callback"
SCOPES = "user-modify-playback-state user-read-playback-state"
TIMEOUT_SECONDS = 8


def client_id() -> str:
    return os.getenv("SPOTIFY_CLIENT_ID", "")


def connected() -> bool:
    return bool(client_id()) and os.path.exists(TOKEN_FILE)


def _token_request(form: dict) -> dict:
    request = urllib.request.Request(
        "https://accounts.spotify.com/api/token",
        data=urllib.parse.urlencode({**form, "client_id": client_id()}).encode(),
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )
    with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:
        return json.load(response)


def _save(token: dict, old: dict | None = None) -> dict:
    token["expires_at"] = time.time() + token.get("expires_in", 3600) - 60  # renew a minute early
    if old and "refresh_token" not in token:
        token["refresh_token"] = old["refresh_token"]  # Spotify doesn't always send a new one
    with open(TOKEN_FILE, "w", encoding="utf-8") as f:
        json.dump(token, f)
    return token


def _access_token() -> str:
    with open(TOKEN_FILE, encoding="utf-8") as f:
        token = json.load(f)
    if time.time() >= token["expires_at"]:
        token = _save(_token_request({"grant_type": "refresh_token", "refresh_token": token["refresh_token"]}), old=token)
    return token["access_token"]


def _api(method: str, path: str, body: dict | None = None, params: dict | None = None) -> dict:
    url = f"https://api.spotify.com/v1{path}" + (f"?{urllib.parse.urlencode(params)}" if params else "")
    request = urllib.request.Request(
        url, method=method, data=json.dumps(body).encode() if body is not None else None,
        headers={"Authorization": f"Bearer {_access_token()}", "Content-Type": "application/json"},
    )
    with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:
        raw = response.read()
    return json.loads(raw) if raw else {}  # starting playback answers with an empty body


def play(query: str) -> str | None:
    """
    Plays the artist when the query is an artist's name, otherwise the best-matching song.
    Returns what Chloro should say, or None when Spotify's API can't be reached, so the caller can open a search.
    """
    try:
        found = _api("GET", "/search", params={"q": query, "type": "artist,track", "limit": 1})
        artist = next(iter(found.get("artists", {}).get("items", [])), None)
        track = next(iter(found.get("tracks", {}).get("items", [])), None)
        if not (artist or track):
            return f"I couldn't find {query} on Spotify, Sir."

        devices = _api("GET", "/me/player/devices").get("devices", [])
        if not devices:
            return "Spotify isn't open on any of your devices, Sir. Open Spotify and ask again."
        device = next((d for d in devices if d.get("is_active")), devices[0])

        if artist and artist["name"].lower() == query.lower():
            _api("PUT", "/me/player/play", {"context_uri": artist["uri"]}, {"device_id": device["id"]})
            return f"Playing {artist['name']}, Sir."
        if track:
            _api("PUT", "/me/player/play", {"uris": [track["uri"]]}, {"device_id": device["id"]})
            return f"Playing {track['name']} by {track['artists'][0]['name']}, Sir."
        _api("PUT", "/me/player/play", {"context_uri": artist["uri"]}, {"device_id": device["id"]})
        return f"Playing {artist['name']}, Sir."
    except urllib.error.HTTPError as exc:
        # Sign-ins last about 6 months; after that, renewing the token fails at accounts.spotify.com
        if exc.code == 401 or "accounts.spotify.com" in (exc.url or ""):
            return "Chloro's Spotify sign-in has expired, Sir. Run the Spotify sign-in again."
        if exc.code == 403:
            return "Playing a chosen song needs Spotify Premium, Sir."
        if exc.code == 404:
            return "Spotify isn't open on any of your devices, Sir. Open Spotify and ask again."
        return None
    except (OSError, ValueError, KeyError):
        return None  # offline or a bad token file; the caller falls back to a search


def login():
    """One-time sign-in in the browser. Uses PKCE, so no client secret is needed or stored."""
    if not client_id():
        raise SystemExit("Add SPOTIFY_CLIENT_ID to the .env file first. The README's Spotify section shows how.")
    verifier = secrets.token_urlsafe(64)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    state = secrets.token_urlsafe(16)
    result = {}

    class Callback(BaseHTTPRequestHandler):
        def do_GET(self):
            if urllib.parse.urlsplit(self.path).path == "/callback":
                result.update({k: v[0] for k, v in urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query).items()})
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write("<h2>Chloro is connected to Spotify. You can close this tab.</h2>".encode())

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", LOGIN_PORT), Callback)
    webbrowser.open("https://accounts.spotify.com/authorize?" + urllib.parse.urlencode({
        "client_id": client_id(), "response_type": "code", "redirect_uri": REDIRECT_URI, "scope": SCOPES,
        "code_challenge_method": "S256", "code_challenge": challenge, "state": state,
    }))
    print("Sign in to Spotify in the browser window that just opened, then press Agree...")
    while "code" not in result and "error" not in result:
        server.handle_request()
    server.server_close()

    # The state check stops another site from finishing the sign-in with its own account
    if result.get("state") != state or "code" not in result:
        raise SystemExit(f"Spotify sign-in failed: {result.get('error', 'the reply did not match this sign-in')}")
    _save(_token_request({"grant_type": "authorization_code", "code": result["code"],
                          "redirect_uri": REDIRECT_URI, "code_verifier": verifier}))
    print("Connected. Say \"Chloro, play\" and a song or artist.")


if __name__ == "__main__":
    from dotenv import load_dotenv

    load_dotenv(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".env"))
    login()
