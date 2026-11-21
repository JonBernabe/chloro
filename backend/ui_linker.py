import socket

def set_chloro_ui_state(state_name):
    """Signals the Tkinter holographic HUD to shift visual profiles."""
    try:
        # Short timeout: Windows takes ~2s to refuse a closed port, which would stall every reply
        with socket.create_connection(("127.0.0.1", 18788), timeout=0.2) as client:  # Chloro's UI port
            client.sendall(state_name.encode('utf-8'))
    except OSError:
        # If the UI window isn't open, this prevents the backend from crashing
        pass