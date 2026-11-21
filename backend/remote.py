"""
Lets Chloro's phone script ask the PC over Wi-Fi: POST /ask {"text": "..."} -> {"reply": "..."}.
Off unless CHLORO_TOKEN is set in .env, and every request must carry that token.
"""

import hmac
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

PORT = 18790        # the HUD uses 18788
MAX_BODY = 4096     # a spoken request is a sentence, not a file


def start_remote(answer, token: str, port: int = PORT) -> HTTPServer:
    """Serves `answer(text) -> reply` on the local network in a background thread."""
    expected = f"Bearer {token}".encode()

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            if self.path != "/ask":
                return self._send(404, {"error": "not found"})
            # Anyone on the Wi-Fi can reach this port, and it can open and close apps on the PC
            if not hmac.compare_digest(self.headers.get("Authorization", "").encode(), expected):
                return self._send(401, {"error": "wrong token"})
            try:
                length = int(self.headers.get("Content-Length") or 0)
                if not 0 < length <= MAX_BODY:
                    raise ValueError
                text = str(json.loads(self.rfile.read(length))["text"]).strip()
            except (ValueError, KeyError, TypeError):
                return self._send(400, {"error": "send JSON like {\"text\": \"...\"}"})
            if not text:
                return self._send(400, {"error": "empty text"})
            self._send(200, {"reply": answer(text)})

        def _send(self, status: int, body: dict):
            data = json.dumps(body).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *args):
            pass  # keeps Chloro's console for Chloro's own output

    server = HTTPServer(("0.0.0.0", port), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server
