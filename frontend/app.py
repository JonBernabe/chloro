import json
import math
import queue
import random
import socket
import threading
import tkinter as tk
from tkinter import ttk

# The backend's link to this window lives in backend/ui_linker.py; these ports must match it
HUD_PORT = 18788      # the backend sends states and chat lines here
INPUT_PORT = 18789    # this window sends what Sir types here
MAX_MESSAGE = 65536   # news headlines can be long

PANEL_HEIGHT = 260
PANEL_BG     = "#05110f"
PANEL_BORDER = "#00332a"
INPUT_BG     = "#0a1f1b"
TEXT_COLOR   = "#d6f5ef"
YOU_COLOR    = "#00ffcc"
CHLORO_COLOR = "#e0b0ff"
SYSTEM_COLOR = "#7a9a94"
MAX_CHAT_LINES = 400


class ChloroPremiumUI(tk.Tk):
    def __init__(self):
        super().__init__()

        # Strip standard window wrappers to make it an integrated desktop asset
        self.overrideredirect(True)
        self.attributes("-topmost", True)
        self.title("CHLORO_CORE_MATRIX_v2.5")

        self.size = 400
        height = self.size + PANEL_HEIGHT
        screen_w = self.winfo_screenwidth()
        screen_h = self.winfo_screenheight()
        self.geometry(f"{self.size}x{height}+{screen_w - self.size - 40}+{max(0, screen_h - height - 60)}")

        self.trans_color = "#010101"
        self.config(bg=self.trans_color)
        self.attributes("-transparentcolor", self.trans_color)

        self.canvas = tk.Canvas(self, width=self.size, height=self.size, bg=self.trans_color, bd=0, highlightthickness=0)
        self.canvas.pack()
        self.build_chat_panel()

        # ---- Dynamic State Engine Variables ----
        self.assistant_state = "listening" # Options: listening, thinking, answering
        self.angle_fast = 0.0
        self.angle_slow = 0.0
        self.pulse_val = 0.0
        self.voice_amplitude = 0.15  

        # Click-and-drag mouse bindings
        self.canvas.bind("<Button-1>", self.start_drag)
        self.canvas.bind("<B1-Motion>", self.drag_window)
        self.canvas.bind("<Button-3>", lambda e: self.destroy()) 

        # The listener thread drops backend messages here; the window picks them up on its own thread
        self.inbox = queue.Queue()
        self.start_backend_listener()
        self.check_inbox()

        self.render_hud_frame()

    def start_drag(self, event):
        self.x_offset = event.x
        self.y_offset = event.y

    def drag_window(self, event):
        x = self.winfo_x() + (event.x - self.x_offset)
        y = self.winfo_y() + (event.y - self.y_offset)
        self.geometry(f"+{x}+{y}")

    def update_state(self, new_state):
        """Updates the state securely and logs it to the terminal panel."""
        allowed_states = ["listening", "thinking", "answering"]
        if new_state in allowed_states:
            self.assistant_state = new_state
            # Plain text: an emoji crashes print when the output isn't a console
            print(f"[TERMINAL INDICATOR]: State mutated -> {new_state.upper()}")

    def build_chat_panel(self):
        """The conversation under the orb, with a box to type to Chloro."""
        panel = tk.Frame(self, bg=PANEL_BG, highlightthickness=1, highlightbackground=PANEL_BORDER)
        panel.pack(fill="both", expand=True, padx=12, pady=(0, 12))

        # Packed first so it keeps its place at the bottom when the chat fills up
        row = tk.Frame(panel, bg=PANEL_BG)
        row.pack(side="bottom", fill="x", padx=8, pady=8)
        self.entry = tk.Entry(row, bg=INPUT_BG, fg=TEXT_COLOR, insertbackground=TEXT_COLOR, relief="flat",
                              font=("Consolas", 10), highlightthickness=1,
                              highlightbackground=PANEL_BORDER, highlightcolor=YOU_COLOR)
        self.entry.pack(side="left", fill="x", expand=True, ipady=4)
        self.entry.bind("<Return>", self.send_typed)
        # Borderless windows don't always take keyboard focus on click by themselves
        self.entry.bind("<Button-1>", lambda e: self.entry.focus_force())
        tk.Button(row, text="Send", command=self.send_typed, bg=INPUT_BG, fg=YOU_COLOR, relief="flat",
                  activebackground=PANEL_BORDER, activeforeground=YOU_COLOR, font=("Consolas", 9, "bold"),
                  highlightthickness=1, highlightcolor=YOU_COLOR, padx=10).pack(side="right", padx=(6, 0))

        # The standard Windows scrollbar ignores colors and shows up bright gray; ttk's "clam" theme can be dark
        style = ttk.Style(self)
        style.theme_use("clam")
        style.configure("Chloro.Vertical.TScrollbar", background=PANEL_BORDER, troughcolor=PANEL_BG,
                        bordercolor=PANEL_BG, lightcolor=PANEL_BORDER, darkcolor=PANEL_BORDER, arrowcolor=YOU_COLOR)
        scrollbar = ttk.Scrollbar(panel, style="Chloro.Vertical.TScrollbar")
        scrollbar.pack(side="right", fill="y")
        self.chat = tk.Text(panel, bg=PANEL_BG, fg=TEXT_COLOR, wrap="word", bd=0, padx=10, pady=6, spacing1=6,
                            font=("Consolas", 9), state="disabled", cursor="arrow", highlightthickness=0,
                            yscrollcommand=scrollbar.set)
        self.chat.pack(side="left", fill="both", expand=True)
        scrollbar.configure(command=self.chat.yview)
        self.chat.tag_configure("you", foreground=YOU_COLOR, font=("Consolas", 9, "bold"))
        self.chat.tag_configure("chloro", foreground=CHLORO_COLOR, font=("Consolas", 9, "bold"))
        self.chat.tag_configure("system", foreground=SYSTEM_COLOR)

        self.add_chat("system", "Type below, or say \"Chloro\" and your request.")

    def add_chat(self, who, text):
        self.chat.configure(state="normal")
        if who in ("you", "chloro"):
            self.chat.insert("end", "YOU  " if who == "you" else "CHLORO  ", who)
            self.chat.insert("end", f"{text}\n")
        else:
            self.chat.insert("end", f"{text}\n", "system")
        # Old lines go, so a chat left open for days doesn't grow forever
        lines = int(self.chat.index("end-1c").split(".")[0])
        if lines > MAX_CHAT_LINES:
            self.chat.delete("1.0", f"{lines - MAX_CHAT_LINES}.0")
        self.chat.configure(state="disabled")
        self.chat.see("end")

    def send_typed(self, event=None):
        text = self.entry.get().strip()
        if not text:
            return
        try:
            with socket.create_connection(("127.0.0.1", INPUT_PORT), timeout=0.3) as backend:
                backend.sendall(text.encode("utf-8"))
        except OSError:
            # Left in the box, so nothing Sir typed is lost
            self.add_chat("system", "Chloro's backend isn't running, so that wasn't sent. Start it with chloro.bat.")
            return
        self.entry.delete(0, "end")  # the backend echoes it back as a YOU line once it's handled

    def handle_message(self, message):
        if message.get("quit"):
            self.destroy()
        elif "state" in message:
            self.update_state(str(message["state"]).lower())
        elif "text" in message:
            self.add_chat(str(message.get("who", "")), str(message["text"]))

    def check_inbox(self):
        """
        Handles backend messages on the window's own thread. Tk can't be touched from the listener thread:
        doing so crashed the listener whenever a message arrived before the window's main loop was running.
        """
        while not self.inbox.empty():
            message = self.inbox.get_nowait()
            self.handle_message(message)
            if message.get("quit"):
                return  # the window is gone
        self.after(30, self.check_inbox)

    def start_backend_listener(self):
        """Accepts the backend's JSON messages on HUD_PORT: states, chat lines and quit."""
        def listen_for_backend():
            server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                server.bind(("127.0.0.1", HUD_PORT))
                server.listen(5)
                while True:
                    conn, addr = server.accept()
                    with conn:
                        conn.settimeout(2)
                        try:
                            message = json.loads(conn.makefile("rb").read(MAX_MESSAGE))
                        except (OSError, ValueError):
                            continue
                    if isinstance(message, dict):
                        self.inbox.put(message)
            except Exception as e:
                print(f"[HUD] Listener socket error: {e}")

        threading.Thread(target=listen_for_backend, daemon=True).start()

    def render_hud_frame(self):
        """Advanced vector pipeline drawing multi-layered neon depth profiles with particle arrays."""
        self.canvas.delete("all")
        cx, cy = self.size / 2, self.size / 2

        self.pulse_val += 0.05
        pulse_glow = (math.sin(self.pulse_val) + 1.0) / 2.0 
        
        glitch_offset = 0
        if random.random() > 0.98:  
            glitch_offset = random.randint(-2, 2)

        # ---- State Engine Color Profiles ----
        if self.assistant_state == "listening":
            color_primary = "#00ffcc"    # Electric Cyan
            color_dark = "#00332a"       # Shadow Core Teal
            color_accent = "#80ffea"     # Highlight Core
            self.angle_slow += 0.012
            self.angle_fast -= 0.045
            
        elif self.assistant_state == "thinking":
            color_primary = "#0077ff"    # High-Energy Blue
            color_dark = "#001a33"       # Dark Void Blue
            color_accent = "#99ccff"     # Processing Ice Blue
            self.angle_slow += 0.04
            self.angle_fast -= 0.09
            
        elif self.assistant_state == "answering":
            color_primary = "#9400d3"    # JARVIS Purple / Neon Violet
            color_dark = "#2b003d"       # Deep Obsidian Purple
            color_accent = "#e0b0ff"     # Bright Orchid Highlight
            self.angle_slow += 0.02
            self.angle_fast -= 0.06
            
        else:
            color_primary = "#ff2a6d"    
            color_dark = "#330011"       
            color_accent = "#ff99bb"     
            self.angle_slow += 0.005
            self.angle_fast -= 0.01

        cx += glitch_offset

        # ─── LAYER 1: OUTER MEASUREMENT BOUNDS ───
        r_outer = 170
        self.canvas.create_oval(cx - r_outer, cy - r_outer, cx + r_outer, cy + r_outer, outline=color_dark, width=1)
        
        for angle in [0, math.pi/2, math.pi, 3*math.pi/2]:
            x_start = cx + (r_outer - 8) * math.cos(angle + self.angle_slow * 0.2)
            y_start = cy + (r_outer - 8) * math.sin(angle + self.angle_slow * 0.2)
            x_end = cx + (r_outer + 4) * math.cos(angle + self.angle_slow * 0.2)
            y_end = cy + (r_outer + 4) * math.sin(angle + self.angle_slow * 0.2)
            self.canvas.create_line(x_start, y_start, x_end, y_end, fill=color_primary, width=1)

        # Orbiting Satellite Telemetry Nodes
        for i in range(3):
            node_angle = self.angle_slow * 1.5 + (i * (2 * math.pi / 3))
            node_x = cx + r_outer * math.cos(node_angle)
            node_y = cy + r_outer * math.sin(node_angle)
            self.canvas.create_oval(node_x - 3, node_y - 3, node_x + 3, node_y + 3, fill=color_accent, outline=color_primary, width=1)

        # Dynamic Status Display Text
        display_status = f"SYS_MATRIX // {self.assistant_state.upper()}"
        self.canvas.create_text(cx, cy - r_outer - 14, text=display_status, fill=color_primary, font=("Consolas", 8, "bold"))
        
        hex_data = f"0x{int(abs(math.sin(self.angle_fast)*65535)):04X} // CHLORO_LINK_{INPUT_PORT}"
        self.canvas.create_text(cx, cy + r_outer + 14, text=hex_data, fill=color_dark, font=("Consolas", 7, "bold"))

        # ─── LAYER 2: INTERIOR STRUCTURE ARCS ───
        r_arcs = 140 + (pulse_glow * 3 if self.assistant_state == "listening" else 0)
        deg_slow = math.degrees(self.angle_slow)
        
        self.canvas.create_arc(cx - r_arcs, cy - r_arcs, cx + r_arcs, cy + r_arcs, start=deg_slow, extent=140, outline=color_dark, style="arc", width=5)
        self.canvas.create_arc(cx - r_arcs, cy - r_arcs, cx + r_arcs, cy + r_arcs, start=deg_slow + 10, extent=120, outline=color_primary, style="arc", width=2)
        self.canvas.create_arc(cx - r_arcs, cy - r_arcs, cx + r_arcs, cy + r_arcs, start=deg_slow + 200, extent=80, outline=color_primary, style="arc", width=2)

        # ─── LAYER 3: AUDIO VISUALIZATION CORE RING ───
        r_wave_base = 112
        wave_points = []
        num_frequencies = 16
        
        for i in range(num_frequencies):
            angle = i * (2 * math.pi / num_frequencies) + self.angle_fast * 0.5
            # Maximize frequency spikes specifically during active listening or answering
            wave_mod = (random.random() * self.voice_amplitude * 22) if self.assistant_state in ["listening", "answering"] else (math.sin(self.pulse_val * 3 + i) * 2)
            r_current = r_wave_base + wave_mod
            
            wx = cx + r_current * math.cos(angle)
            wy = cy + r_current * math.sin(angle)
            wave_points.append((wx, wy))
            
        for i in range(len(wave_points)):
            p1 = wave_points[i]
            p2 = wave_points[(i + 1) % len(wave_points)]
            self.canvas.create_line(p1[0], p1[1], p2[0], p2[1], fill=color_primary if self.assistant_state in ["listening", "answering"] else color_dark, width=1.5)

        self.canvas.create_oval(cx - 96, cy - 96, cx + 96, cy + 96, outline=color_dark, width=1, dash=(3, 9))

        # ─── LAYER 4: DETAILED CORE LATTICE GRID ───
        r_core = 74
        core_bg = "#010a0f" if self.assistant_state == "thinking" else "#000a08"
        self.canvas.create_oval(cx - r_core, cy - r_core, cx + r_core, cy + r_core, fill=core_bg, outline=color_primary, width=2)
        
        grid_lines = 6
        for i in range(1, grid_lines):
            offset = (i / grid_lines) * 2 * r_core - r_core
            chord = math.sqrt(max(0, r_core**2 - offset**2)) 
            self.canvas.create_line(cx - chord, cy + offset, cx + chord, cy + offset, fill=color_dark, width=1)
            self.canvas.create_line(cx + offset, cy - chord, cx + offset, cy + chord, fill=color_dark, width=1)

        # ─── LAYER 5: BIOLUMINESCENT ORB KINETICS ───
        r_glow = 28 + (pulse_glow * 2.5) + (self.voice_amplitude * 14)
        
        self.canvas.create_oval(cx - r_glow - 5, cy - r_glow - 5, cx + r_glow + 5, cy + r_glow + 5, fill="", outline=color_dark, width=1)
        self.canvas.create_oval(cx - r_glow, cy - r_glow, cx + r_glow, cy + r_glow, fill=color_primary, outline="")
        self.canvas.create_oval(cx - r_glow + 8, cy - r_glow + 8, cx + r_glow - 8, cy + r_glow - 8, fill=color_accent, outline="")

        self.after(16, self.render_hud_frame)

if __name__ == "__main__":
    app = ChloroPremiumUI()
    app.mainloop()