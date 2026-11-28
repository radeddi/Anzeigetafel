#!/usr/bin/env python3
import time
import socket
import signal
import json
try:
    import screeninfo
except ImportError:
    screeninfo = None
import tkinter as tk
import tkinter.font as tkFont

from pathlib import Path
import os
from hall_screen import Kiosk, Receiver, display_id

# ------------------------------------------------------------------------
# 1) KONFIGURATION
# ------------------------------------------------------------------------
UDP_IP = os.environ.get("RADBALL_UDP_BIND", "")
UDP_PORT = int(os.environ.get("RADBALL_DISPLAY_PORT", "5005"))
DEFAULT_TIME = "0:00"
receiver = Receiver(display_id(UDP_PORT), os.environ.get("RADBALL_DISPLAY_NAME") or socket.gethostname(), UDP_PORT)
kiosk = Kiosk(receiver.id)
start_kiosk = os.environ.get("RADBALL_START_MODE") == "kiosk" and bool(kiosk.default)
allow_legacy = os.environ.get("RADBALL_LEGACY_DISCOVERY") == "1" and not start_kiosk
desired_url = kiosk.default if start_kiosk else ""

sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
sock.bind((UDP_IP, UDP_PORT))
sock.setblocking(False)  # Non-blocking Socket

sound_active = True
try:
    from pygame import mixer
    mixer.init()
    sound = mixer.Sound("bing.wav")
    schnaps_sound = mixer.Sound("schnaps.wav")
except Exception as e:
    print(f"Sound konnte nicht initialisiert werden: {e}")
    sound_active = False

time_str = DEFAULT_TIME
last_data_received = float("-inf")
last_discovery = float("-inf")
arrival_sample = []

# Merkt sich den zuletzt angezeigten Text (Teamnamen)
prev_team1_text = ""
prev_team2_text = ""

# Cache für bereits berechnete Fonts
TEAM_FONT_CACHE = {}  # dictionary: text -> tkFont.Font

def reconnect_socket():
    """Schickt einen Broadcast, damit der Sender weiß, dass wir Daten brauchen."""
    try:
        target = (os.environ.get("RADBALL_DISCOVERY_HOST", "255.255.255.255"),
                  int(os.environ.get("RADBALL_DISCOVERY_PORT", "5006")))
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as discovery:
            discovery.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
            discovery.sendto(json.dumps(receiver.beacon(time.monotonic())).encode(), target)
            if allow_legacy and time.monotonic() >= receiver.until:
                discovery.sendto(b"Hello, I need data", target)
    except Exception as e:
        print(f"Fehler beim Reconnect: {e}")

# ------------------------------------------------------------------------
# 2) FUNKTIONEN
# ------------------------------------------------------------------------

def split_team_name(name: str) -> str:
    """
    Sucht nach Slash oder Bindestrich und bricht dort (beim ersten Vorkommen)
    in eine zweite Zeile um.
    """
    slash_index = name.find("/")
    dash_index = name.find("-")
    if slash_index != -1:
        return name[:slash_index + 1] + "\n" + name[slash_index + 1:]
    elif dash_index != -1:
        return name[:dash_index + 1] + "\n" + name[dash_index + 1:]
    else:
        return name

def measure_text_width(text: str, font: tkFont.Font) -> int:
    """Misst die maximale Breite (in Pixel) der (ggf. mehrzeiligen) Zeichenkette."""
    lines = text.split("\n")
    widths = [font.measure(line) for line in lines]
    return max(widths) if widths else 0

def auto_shrink_font(text: str, max_width: int, base_font_size: int,
                     min_size: int = 10, font_family="times", weight="bold") -> tkFont.Font:
    """
    Verkleinert die Schriftgröße so lange, bis 'text' in 'max_width' Pixel passt.
    Nutzt TEAM_FONT_CACHE, damit wir nicht wiederholt berechnen.
    """
    if text in TEAM_FONT_CACHE:
        return TEAM_FONT_CACHE[text]
    size = abs(base_font_size)
    current_font = tkFont.Font(family=font_family, size=-size, weight=weight)
    while size >= min_size:
        w = measure_text_width(text, current_font)
        if w <= max_width:
            break
        size -= 1
        current_font.configure(size=-size)
    if len(TEAM_FONT_CACHE) >= 256:
        TEAM_FONT_CACHE.clear()
    TEAM_FONT_CACHE[text] = current_font
    return current_font

def update_display(data: bytes, address):
    """Bekommt neue Daten, aktualisiert Zeit, Teamnamen etc."""
    global time_str, last_data_received, arrival_sample, desired_url
    global prev_team1_text, prev_team2_text
    try:
        anzeige = json.loads(data)
    except (UnicodeError, ValueError, RecursionError):
        return
    if not isinstance(anzeige, dict) or not all(
        isinstance(anzeige.get(key), (str, int)) and len(str(anzeige[key])) <= 12
        for key in ("minutes", "seconds", "tore1", "tore2")
    ):
        return
    if not all(isinstance(anzeige.get(key), str) and len(anzeige[key]) <= 140 for key in ("team1", "team2")):
        return
    now = time.monotonic()
    overview = anzeige.get("overview")
    if anzeige.get("view") == "results":
        if not isinstance(overview, dict):
            return
        rows = overview.get("rows")
        if not isinstance(rows, list) or len(rows) > 4 or any(
            not isinstance(row, list) or len(row) != 3 or
            not all(isinstance(cell, str) and len(cell) <= 100 for cell in row) for row in rows
        ):
            return
        if not all(type(overview.get(key)) is int for key in ("page", "pages")):
            return
    if not receiver.accept(anzeige, address, now, allow_legacy):
        return
    desired_url = ""
    if anzeige.get("view") == "results":
        desired_url = kiosk.for_event(anzeige.get("event_id"))
        result_heading.config(text=f"Ergebnisübersicht   ·   {overview['page']}/{overview['pages']}")
        for index, labels in enumerate(result_rows):
            values = rows[index] if index < len(rows) else ("", "", "")
            for label, value in zip(labels, values):
                label.config(text=value)
        results.place(relx=0, rely=0, relwidth=1, relheight=1)
        results.lift()
    elif results.winfo_manager():
        results.place_forget()
    last_data_received = time.monotonic()
    if arrival_sample is not None:
        arrival_sample.append(last_data_received)
        if len(arrival_sample) == 101:
            gaps = sorted((b - a) * 1000 for a, b in zip(arrival_sample, arrival_sample[1:]))
            print(f"UDP-Empfang: 100 Paketabstände, Median {(gaps[49] + gaps[50]) / 2:.1f} ms, "
                  f"P95 {gaps[94]:.1f} ms, Maximum {gaps[-1]:.1f} ms", flush=True)
            arrival_sample = None
    current_time_str = f"{anzeige['minutes']}:{anzeige['seconds']}"
    zeit_anzeige.config(text=current_time_str)
    if anzeige.get("view") == "results":
        time_str = current_time_str
    elif current_time_str == DEFAULT_TIME and time_str != DEFAULT_TIME:
        print(current_time_str)
        print(time_str)
        print(DEFAULT_TIME)
        time_str = DEFAULT_TIME
        if sound_active:
            sound.play()
        else:
            root.bell()
        print("bing")
    elif anzeige.get("schnaps"):
        zeit_anzeige.config(text=f"{anzeige.get('schnapszahl', '')}!!!")
        if sound_active and not mixer.get_busy():
            schnaps_sound.play()
    else:
        time_str = current_time_str
    new_team1_text = split_team_name(anzeige.get('team1', ""))
    new_team2_text = split_team_name(anzeige.get('team2', ""))
    if new_team1_text != prev_team1_text:
        font_for_team1 = auto_shrink_font(
            text=new_team1_text,
            max_width=TEAM_LABEL_MAX_WIDTH,
            base_font_size=small,
            min_size=10
        )
        team1_anzeige.config(text=new_team1_text, font=font_for_team1)
        prev_team1_text = new_team1_text
    if new_team2_text != prev_team2_text:
        font_for_team2 = auto_shrink_font(
            text=new_team2_text,
            max_width=TEAM_LABEL_MAX_WIDTH,
            base_font_size=small,
            min_size=10
        )
        team2_anzeige.config(text=new_team2_text, font=font_for_team2)
        prev_team2_text = new_team2_text
    tore1_anzeige.config(text=anzeige.get('tore1', ""))
    tore2_anzeige.config(text=anzeige.get('tore2', ""))
    next_anzeige.config(text=anzeige.get('next', ""))

   # Zeile 3 (next_anzeige) nur dann reservieren, wenn Status == 2
    if anzeige.get("status") == 2:
        next_anzeige.grid()
        # alte Werte aus deinem GUI-Setup wiederherstellen
        root.grid_rowconfigure(3,
            weight=2,
            minsize=int(0.15 * screen_height)
        )
    else:
        next_anzeige.grid_remove()
        # Zeile 3 komplett einklappen
        root.grid_rowconfigure(3,
            weight=0,
            minsize=0
        )
    if overlay.state() != "withdrawn":
        overlay.withdraw()



def receive(_socket, _mask):
    """Tk ruft diesen Handler auf, sobald der UDP-Socket lesbar ist."""
    for _ in range(32):
        try:
            data, source = sock.recvfrom(8192)
        except BlockingIOError:
            return
        update_display(data, source[0])


def check_connection():
    global last_discovery, desired_url
    if stopping:
        close_app()
        return
    now = time.monotonic()
    if now >= receiver.until:
        desired_url = kiosk.default if start_kiosk else ""
    showing_browser = kiosk.show(desired_url)
    if showing_browser:
        if overlay.state() != "withdrawn":
            overlay.withdraw()
        if root.state() != "withdrawn":
            root.withdraw()
    else:
        if root.state() == "withdrawn":
            root.deiconify()
        if now - last_data_received > 1 and overlay.state() == "withdrawn":
            overlay.deiconify()
    if now - last_discovery >= 1:
        last_discovery = now
        reconnect_socket()
    root.after(100, check_connection)

# 3) GUI-AUFBAU
# ------------------------------------------------------------------------
root = tk.Tk()
try:
    monitors = screeninfo.get_monitors() if screeninfo else []
except Exception:
    monitors = []
monitor_x = monitor_y = 0
if not monitors:
    print("Keine Monitore gefunden, Standardwerte setzen ...")
    screen_width, screen_height = root.winfo_screenwidth(), root.winfo_screenheight()
else:
    try:
        monitor = monitors[1]
    except: 
        monitor = monitors[0]
    monitor_x, monitor_y = monitor.x, monitor.y
    screen_width = monitor.width
    screen_height = monitor.height
if len(monitors) <= 1:
    root.configure(bg='black', cursor='none')
    root.attributes("-fullscreen", True)
else:
    root.geometry(f"{screen_width}x{screen_height}{monitor_x:+d}{monitor_y:+d}")
    root.configure(bg='black', cursor='none')
    root.wm_overrideredirect(True)
small = int(-0.14 * screen_height)
smaller = int(-0.08 * screen_height)
big   = int(-0.24 * screen_height)
pad_x = int(0.03  * screen_height)
pad_y = int(0.111 * screen_height)
TEAM_LABEL_MAX_WIDTH = int(screen_width * 0.50)

# Hauptelemente
zeit_anzeige = tk.Label(
    root, 
    font=('times', big, 'bold'), 
    bg='black', 
    fg='white', 
    pady=pad_y
)
zeit_anzeige.grid(row=2, column=0, columnspan=4, sticky="nsew")
zeit_anzeige.config(text="")
team1_anzeige = tk.Label(
    root, 
    font=('times', small, 'bold'), 
    bg='black', 
    fg='white',
    padx=pad_x, 
    pady=int(1.3 * pad_y),
    anchor='center'
)
team1_anzeige.grid(row=0, column=0, columnspan=2, sticky="nsew")
team2_anzeige = tk.Label(
    root, 
    font=('times', small, 'bold'), 
    bg='black', 
    fg='white',
    padx=pad_x, 
    pady=int(1.3 * pad_y),
    anchor='center'
)
team2_anzeige.grid(row=0, column=2, columnspan=2, sticky="nsew")

# Tore-Labels
tore1_anzeige = tk.Label(
    root, 
    font=('times', big, 'bold'), 
    bg='black', 
    fg='white',
    pady=1.1*pad_y,
    anchor='center'
)
tore1_anzeige.grid(row=1, column=0, columnspan=2, sticky="nsew")
tore2_anzeige = tk.Label(
    root, 
    font=('times', big, 'bold'), 
    bg='black', 
    fg='white',
    pady=1.1*pad_y,
    anchor='center'
)
tore2_anzeige.grid(row=1, column=2, columnspan=2, sticky="nsew")
next_anzeige = tk.Label(
    root, 
    font=('times', smaller), 
    bg='black', 
    fg='grey', 
    pady=pad_y
)
next_anzeige.grid(row=3, column=0, columnspan=4, sticky="nsew")

# Grid-Konfiguration
root.grid_rowconfigure(0, weight=2, minsize=int(0.15 * screen_height))
root.grid_rowconfigure(1, weight=1, minsize=int(0.18 * screen_height))
root.grid_rowconfigure(2, weight=1, minsize=int(0.3  * screen_height))
root.grid_rowconfigure(3, weight=2, minsize=int(0.15 * screen_height))
for c in range(4):
    root.grid_columnconfigure(c, weight=1, minsize=0)

# ------------------------------------------------------------------------
# 4) OVERLAY: "NO DATA"
# ------------------------------------------------------------------------
overlay = tk.Toplevel(root)
overlay.title("Willkommen")
overlay.geometry(f"{screen_width}x{screen_height}{monitor_x:+d}{monitor_y:+d}")
overlay.configure(bg='black')
overlay.attributes("-topmost", True)
if len(monitors) <= 1:
    overlay.attributes("-fullscreen", True)
else:
    overlay.overrideredirect(True)
overlay_label = tk.Label(
    overlay, 
    text=os.environ.get("RADBALL_WELCOME", "Willkommen zum Radball"),
    wraplength=int(screen_width * .88),
    font=('times', int(-0.085 * screen_height), 'bold'),
    bg='black', 
    fg='#dbf6df'
)
results = tk.Frame(root, bg="#102c2a")
result_heading = tk.Label(results, bg="#102c2a", fg="#cee9d9",
                          font=("sans", -max(18, screen_height // 15), "bold"))
result_heading.grid(row=0, column=0, columnspan=3, sticky="nsew")
result_rows = []
for row in range(1, 5):
    labels = []
    for col in range(3):
        label = tk.Label(results, bg="#102c2a", fg="white", wraplength=int(screen_width * .38),
                         font=("sans", -max(16, screen_height // 18)))
        label.grid(row=row, column=col, sticky="nsew")
        labels.append(label)
    result_rows.append(labels)
    results.grid_rowconfigure(row, weight=1)
for column, weight in enumerate((4, 1, 4)):
    results.grid_columnconfigure(column, weight=weight)
image_path = os.environ.get("RADBALL_WELCOME_IMAGE")
if image_path and Path(image_path).is_file():
    try:
        badge = tk.PhotoImage(file=image_path)
        scale = max(1, (badge.width() + screen_width // 2 - 1) // max(1, screen_width // 2),
                    (badge.height() + screen_height // 3 - 1) // max(1, screen_height // 3))
        badge = badge.subsample(scale)
        overlay_label.configure(image=badge, compound="top")
    except tk.TclError:
        pass
overlay_label.pack(expand=True, fill=tk.BOTH)
manager_path = Path("/usr/share/radball/maintenance.py")
if manager_path.is_file():
    def open_maintenance():
        import subprocess
        subprocess.Popen(["/usr/bin/python3", str(manager_path)])
        close_app()
    tk.Button(overlay, text="Wartung", command=open_maintenance).pack(side="bottom")

# ------------------------------------------------------------------------
# 5) LOOP START
# ------------------------------------------------------------------------
def close_app(event=None):
    # Schließt Haupt- und Overlay-Fenster
    try:
        overlay.destroy()
    except:
        pass
    kiosk.show("")
    root.destroy()

# Bind ESC an unsere close_app-Funktion
root.bind("<Escape>", close_app)
overlay.bind("<Escape>", close_app)

stopping = False
def stop_signal(_signum, _frame):
    global stopping
    stopping = True

signal.signal(signal.SIGTERM, stop_signal)
root.protocol("WM_DELETE_WINDOW", close_app)
if hasattr(root.tk, "createfilehandler"):
    root.tk.createfilehandler(sock, tk.READABLE, receive)
else:
    def poll_display():
        receive(sock, None)
        root.after(16, poll_display)
    root.after(0, poll_display)
root.after(0, check_connection)



root.mainloop()
