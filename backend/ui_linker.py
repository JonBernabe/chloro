"""
The link between the backend and the HUD (frontend/app.py), on this PC only.
The backend sends the HUD JSON messages: {"state": ...}, {"who": ..., "text": ...} or {"quit": true}.
The HUD sends back whatever Sir types in its chat box, as plain text.
"""

import json
import socket
import threading

HUD_PORT = 18788    # the HUD listens here
INPUT_PORT = 18789  # the backend listens here for typing from the HUD
MAX_TYPED = 4096    # a typed message is a sentence, not a file


def _send(message: dict):
    try:
        # Short timeout: Windows takes ~2s to refuse a closed port, which would stall every reply
        with socket.create_connection(("127.0.0.1", HUD_PORT), timeout=0.2) as client:
            client.sendall(json.dumps(message).encode("utf-8"))
    except OSError:
        pass  # the HUD isn't open; Chloro carries on without it


def set_chloro_ui_state(state_name: str):
    """Switches the HUD orb between listening, thinking and answering."""
    _send({"state": state_name})


def show_chat(who: str, text: str):
    """Adds a line to the HUD's chat panel. `who` is "you" or "chloro"."""
    _send({"who": who, "text": text})


def close_hud():
    _send({"quit": True})


def listen_for_typing(on_text):
    """
    Calls on_text(text) for each message Sir types in the HUD.
    Binds to 127.0.0.1 only, so nothing else on the network can type into Chloro.
    Raises OSError if the port is taken, so the caller can report it.
    """
    server = socket.create_server(("127.0.0.1", INPUT_PORT))

    def serve():
        while True:
            try:
                conn, _ = server.accept()
            except OSError:
                return  # the listener was closed
            with conn:
                conn.settimeout(2)
                try:
                    text = conn.makefile("rb").read(MAX_TYPED).decode("utf-8", "replace").strip()
                except OSError:
                    continue
                if text:
                    on_text(text)

    threading.Thread(target=serve, daemon=True).start()
    return server
