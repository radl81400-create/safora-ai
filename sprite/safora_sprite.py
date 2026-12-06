"""Safora sprite (Windows).

A little robot pops out of the Safora AI browser window, flies around your
desktop scanning for Blender and Unity, opens them if they aren't running,
then physically grabs each window by its title bar, carries it across the
screen and tosses it into place: Blender on the left, Unity on the right.

When Safora needs helpers, the sprite leaves its laptop open at the top of
the screen, climbs down your app windows ledge by ledge to its terminal,
opens it and types   Get access to sub agents//get now   to unlock up to
553 helper Saforas, then flies back to its laptop.
"""
import ctypes
import json
import math
import os
import subprocess
import threading
import time
import tkinter as tk
import urllib.request

import random

import psutil
import win32con
import win32gui
import win32process

HERE = os.path.dirname(os.path.abspath(__file__))
CFG = json.load(open(os.path.join(HERE, "..", "server", "config.json")))

ctypes.windll.shcore.SetProcessDpiAwareness(2)
SW = ctypes.windll.user32.GetSystemMetrics(0)
SH = ctypes.windll.user32.GetSystemMetrics(1)
W, H = 230, 200          # sprite window size
KEY = "#ff00ff"           # transparent colour
# hand-drawn palette
INK, BODY, PAPER = "#1f1a17", "#f4efe6", "#fffaf0"
HELMET, SUIT, VISOR, LID, BASE, PACK = "#f7f3ec", "#e6ddcd", "#16212e", "#3a3f4b", "#2a2e37", "#8c94a3"
HATCH, CHEEK, LEAF, ACCENT = "#b9ab95", "#ff9e8a", "#8fd18a", "#ff6b3d"
SCARF, FLAME_OUT, FLAME_IN = "#ff6b3d", "#ffb347", "#fff3b0"
GLOW = {"default": "#5ef2ff", "coding": "#7dff9b", "animating": "#ff9f43", "modeling": "#5ef2ff",
        "searching": "#ffe066", "building": "#c49bff", "thinking": "#c49bff"}
VISOR_LIT = {"coding": "#0d2a1c", "animating": "#2a1608", "modeling": "#082630", "searching": "#2a2508"}


# ---------- window helpers ----------
def windows():
    out = []

    def cb(hwnd, _):
        if win32gui.IsWindowVisible(hwnd) and win32gui.GetWindowText(hwnd):
            try:
                _, pid = win32process.GetWindowThreadProcessId(hwnd)
                exe = psutil.Process(pid).name().lower()
            except Exception:
                exe = ""
            out.append((hwnd, win32gui.GetWindowText(hwnd), exe))
    win32gui.EnumWindows(cb, None)
    return out


def find_app(exe_name):
    for hwnd, title, exe in windows():
        if exe == exe_name and "hub" not in title.lower():
            l, t, r, b = win32gui.GetWindowRect(hwnd)
            if r - l > 300:
                return hwnd
    return None


def find_title(word):
    for hwnd, title, _ in windows():
        if word.lower() in title.lower():
            return hwnd
    return None


def rect(hwnd):
    l, t, r, b = win32gui.GetWindowRect(hwnd)
    return l, t, r - l, b - t


def move(hwnd, x, y, w, h):
    win32gui.MoveWindow(hwnd, int(x), int(y), int(w), int(h), True)


def ease(k):
    return 0.5 - math.cos(math.pi * k) / 2


# ---------- typing into the terminal (real key presses) ----------
class _KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", ctypes.c_ushort), ("wScan", ctypes.c_ushort), ("dwFlags", ctypes.c_ulong),
                ("time", ctypes.c_ulong), ("dwExtraInfo", ctypes.POINTER(ctypes.c_ulong))]


class _INPUT(ctypes.Structure):
    class _U(ctypes.Union):
        _fields_ = [("ki", _KEYBDINPUT), ("pad", ctypes.c_byte * 32)]
    _anonymous_ = ("u",)
    _fields_ = [("type", ctypes.c_ulong), ("u", _U)]


def press_char(ch):
    """Types one character with a real Unicode key press."""
    KEYEVENTF_UNICODE, KEYUP = 0x0004, 0x0002
    for flags in (KEYEVENTF_UNICODE, KEYEVENTF_UNICODE | KEYUP):
        inp = _INPUT(type=1)
        inp.ki = _KEYBDINPUT(0, ord(ch), flags, 0, None)
        ctypes.windll.user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(inp))


def press_enter():
    for flags in (0, 0x0002):
        inp = _INPUT(type=1)
        inp.ki = _KEYBDINPUT(0x0D, 0, flags, 0, None)
        ctypes.windll.user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(inp))


def find_terminal(pid=None):
    """Safora's terminal: the window titled 'Safora AI terminal', else the
    console that started the server process."""
    hwnd = find_title("Safora AI terminal")
    if hwnd:
        return hwnd
    if pid:
        try:
            chain = {pid} | {p.pid for p in psutil.Process(pid).parents()}
        except Exception:
            chain = {pid}
        for h, title, exe in windows():
            _, wpid = win32process.GetWindowThreadProcessId(h)
            if wpid in chain:
                return h
    for h, title, exe in windows():
        if exe in ("windowsterminal.exe", "cmd.exe", "powershell.exe", "pwsh.exe") and "safora" in title.lower():
            return h
    return None


def bring_to_front(hwnd):
    win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
    ctypes.windll.user32.keybd_event(0x12, 0, 0, 0)       # tap Alt so Windows allows the focus change
    ctypes.windll.user32.keybd_event(0x12, 0, 2, 0)
    try:
        win32gui.SetForegroundWindow(hwnd)
    except Exception:
        pass


def ledges_between(y0, y1, x0, x1, skip=()):
    """Top edges of app windows Safora can climb down on, top to bottom."""
    out = []
    for h, title, exe in windows():
        if h in skip or win32gui.IsIconic(h) or title in ("Program Manager", "tk"):
            continue
        l, t, r, b = win32gui.GetWindowRect(h)
        if r - l < 220 or r - l >= SW - 4 and b - t >= SH - 4:
            continue
        if y0 + 60 < t < y1 - 40 and r > min(x0, x1) - 250 and l < max(x0, x1) + 250:
            out.append((t, l, r))
    out.sort()
    picked, last = [], y0
    for t, l, r in out:
        if t - last > 70:
            picked.append((t, l, r))
            last = t
    return picked[:5]


# ---------- the sprite ----------
class Safora:
    def __init__(self):
        self.root = tk.Tk()
        self.root.overrideredirect(True)
        self.root.attributes("-topmost", True)
        self.root.config(bg=KEY)
        self.root.attributes("-transparentcolor", KEY)
        self.c = tk.Canvas(self.root, width=W, height=H, bg=KEY, highlightthickness=0)
        self.c.pack()
        self.t = 0
        self.grab = False
        self.scan = False
        self.msg = ""
        self.facing = 1
        self.scale = 0.0
        self.laptop = False
        self.climb = False        # hand-over-hand climbing pose, jetpack off
        self.tapping = False      # typing on the terminal keyboard
        self.parked = None        # laptop left open at the top of the screen
        self.code_lines = []
        self.live = {}
        threading.Thread(target=self.poll, daemon=True).start()
        home = find_title("Safora AI")
        if home:
            x, y, w, h = rect(home)
            self.home = (x + w / 2 - W / 2, y + h / 2 - H / 2)
        else:
            self.home = (SW / 2 - W / 2, SH / 2 - H / 2)
        self.x, self.y = self.home
        self.story = self.run()
        self.root.after(16, self.tick)
        self.root.mainloop()

    # drawing
    # ---------- hand-drawn ink style ----------
    # Every outline is redrawn with tiny random wobble a few times a second
    # ("line boil"), like a pencil animation. Two ink passes per shape.
    def _rnd(self, key):
        return random.Random((self.t // 7) * 9973 + key)

    def sk_blob(self, cx, cy, rx, ry, fill, key, width=2.6, squash=0.0):
        for p in range(2):
            rnd = self._rnd(key * 13 + p)
            pts = []
            for i in range(16):
                a = 2 * math.pi * i / 16
                j = 1 + rnd.uniform(-0.045, 0.045)
                y_scale = ry * (1 + squash * (1 if math.sin(a) > 0 else -0.4))
                pts += [cx + math.cos(a) * rx * j + rnd.uniform(-.8, .8),
                        cy + math.sin(a) * y_scale * j + rnd.uniform(-.8, .8)]
            self.c.create_polygon(pts, smooth=True, fill=fill if p == 0 else "",
                                  outline=INK, width=width if p == 0 else 1.1)

    def sk_line(self, x0, y0, x1, y1, key, width=2.6, colour=None):
        for p in range(2):
            rnd = self._rnd(key * 17 + p)
            mx = (x0 + x1) / 2 + rnd.uniform(-1.6, 1.6)
            my = (y0 + y1) / 2 + rnd.uniform(-1.6, 1.6)
            self.c.create_line(x0 + rnd.uniform(-.7, .7), y0 + rnd.uniform(-.7, .7), mx, my,
                               x1 + rnd.uniform(-.7, .7), y1 + rnd.uniform(-.7, .7),
                               smooth=True, fill=colour or INK, width=width if p == 0 else 1,
                               capstyle="round")

    def hatch(self, cx, cy, r, key):
        """Pencil cross-hatching on the shadow side of the body."""
        rnd = self._rnd(key)
        for k in range(7):
            off = -r * .1 + k * r * .13
            x0, y0 = cx + off, cy + r * .95
            x1, y1 = cx + off + r * .45, cy + r * .35
            if (x0 - cx) ** 2 + (y0 - cy) ** 2 > (r * .96) ** 2:
                y0 = cy + math.sqrt(max(0, (r * .9) ** 2 - (x0 - cx) ** 2))
            if (x1 - cx) ** 2 + (y1 - cy) ** 2 > (r * .96) ** 2:
                continue
            self.c.create_line(x0, y0 + rnd.uniform(-1, 1), x1, y1 + rnd.uniform(-1, 1),
                               fill=HATCH, width=1)

    def sk_poly(self, pts, fill, key, width=2.6, jitter=1.0, smooth=True):
        """Any shape, inked twice with a slight wobble."""
        for p in range(2):
            rnd = self._rnd(key * 19 + p)
            q = []
            for i in range(0, len(pts), 2):
                q += [pts[i] + rnd.uniform(-jitter, jitter), pts[i + 1] + rnd.uniform(-jitter, jitter)]
            self.c.create_polygon(q, smooth=smooth, fill=fill if p == 0 else "",
                                  outline=INK, width=width if p == 0 else 1.1)

    def glow_colour(self):
        return GLOW.get(self.live.get("activity"), GLOW["default"])

    def draw(self):
        c, s, t = self.c, self.scale, self.t
        c.delete("all")
        if s < 0.05:
            return
        bob = math.sin(t * 0.12) * 4
        cx, cy = W / 2, 84 + bob          # helmet centre
        R = 27 * s                        # helmet radius
        glow = self.glow_colour()
        lean = 0 if self.laptop else self.facing * 4

        # --- scan beam ---
        if self.scan:
            sweep = math.sin(t * 0.12) * 0.9
            c.create_polygon(cx, cy, cx + math.cos(math.pi / 2 + sweep - .25) * 110,
                             cy + math.sin(math.pi / 2 + sweep - .25) * 110,
                             cx + math.cos(math.pi / 2 + sweep + .25) * 110,
                             cy + math.sin(math.pi / 2 + sweep + .25) * 110,
                             fill=glow, outline="", stipple="gray25")

        # --- scarf tail streaming behind (drawn first, sits behind body) ---
        tail_dir = -self.facing if not self.laptop else -1
        pts_top, pts_bot = [], []
        for i in range(7):
            k = i / 6
            x = cx + tail_dir * (8 + k * 62 * s)
            wave = math.sin(t * 0.25 - i * 0.9) * (3 + k * 9)
            y = cy + R * .78 + wave + k * 6
            half = (6 - k * 3.5) * s
            pts_top += [x, y - half]
            pts_bot = [x, y + half] + pts_bot
        self.sk_poly(pts_top + pts_bot, SCARF, 5, width=2.2)

        # --- jetpack flame (two-tone, flickers) ---
        fl = 0 if (self.climb or self.tapping) else 12 + (t % 5) * 3
        for side in (-1, 1):
            fx = cx + side * 9 * s
            fy = cy + R + 26 * s
            if fl:
                c.create_polygon(fx - 4, fy, fx + 4, fy, fx, fy + fl * s, fill=FLAME_OUT, outline="")
                c.create_polygon(fx - 2, fy, fx + 2, fy, fx, fy + fl * .55 * s, fill=FLAME_IN, outline="")
            self.sk_poly([fx - 5, fy - 10, fx + 5, fy - 10, fx + 5, fy + 1, fx - 5, fy + 1], PACK, 80 + side,
                         width=1.8, smooth=False)

        # --- body: little bean suit with a chest light ---
        bx, by = cx + lean * .3, cy + R + 12 * s
        self.sk_blob(bx, by, 17 * s, 15 * s, SUIT, 2)
        self.hatch(bx, by, 15 * s, 3)
        c.create_oval(bx - 4, by - 3, bx + 4, by + 5, fill=glow, outline=INK, width=1.5)

        # --- arms ---
        for side in (-1, 1):
            sx0, sy0 = bx + side * 14 * s, by - 6 * s
            if self.laptop:
                # reaching forward to the keyboard behind the lid; elbows bob as it types
                tap = math.sin(t * 0.9 + side * 1.7) * 2.5
                hx, hy = cx + side * 24 * s, cy + R * .62 + 2 + tap
            elif self.climb:
                # hand over hand: one mitten reaches up while the other pulls
                reach = math.sin(t * 0.35 + (side > 0) * math.pi)
                hx, hy = cx + side * (R + 4), cy - R * .6 - reach * 12
            elif self.tapping:
                tap = math.sin(t * 0.9 + side * 1.7) * 3
                hx, hy = cx + side * 16 * s, by + 18 + tap
            elif self.grab:
                hx, hy = cx + side * (R + 12), cy - 14
            else:
                hx, hy = cx + side * (R + 10), by + 4 + math.sin(t * .12 + side) * 3
            self.sk_line(sx0, sy0, hx, hy, 50 + side, width=3)
            if not self.laptop:
                self.sk_blob(hx, hy, 6 if not self.grab else 7, 6, SUIT, 64 + side, width=2.2)

        # --- helmet ---
        self.sk_blob(cx + lean, cy, R, R * .95, HELMET, 1)
        # shading crescent
        c.create_arc(cx + lean - R * .9, cy - R * .85, cx + lean + R * .9, cy + R * .9,
                     start=230, extent=110, style="arc", outline=HATCH, width=3)
        # ear pods
        for side in (-1, 1):
            self.sk_blob(cx + lean + side * R * .98, cy + 2, 4.5 * s, 8 * s, SCARF, 90 + side, width=1.8)
        # visor (tinted by the screen when working)
        vx = cx + lean * 1.4
        visor_fill = VISOR_LIT.get(self.live.get("activity"), VISOR) if self.laptop else VISOR
        self.sk_poly([vx - R * .72, cy - R * .32, vx - R * .3, cy - R * .52, vx + R * .3, cy - R * .52,
                      vx + R * .72, cy - R * .32, vx + R * .68, cy + R * .25, vx + R * .2, cy + R * .42,
                      vx - R * .2, cy + R * .42, vx - R * .68, cy + R * .25], visor_fill, 6, width=2.4)
        # glint
        c.create_line(vx - R * .5, cy - R * .25, vx - R * .3, cy - R * .38, fill="#ffffff", width=2, capstyle="round")
        c.create_line(vx - R * .55, cy - R * .08, vx - R * .5, cy - R * .14, fill="#ffffff", width=2, capstyle="round")

        # eyes: LED shapes that change with mood
        blink = (t % 160) < 5
        look = (0 if self.laptop else self.facing * 3)
        ey = cy - R * .02 + (3 if self.laptop else 0)    # looking down at the screen while working
        for side in (-1, 1):
            ex = vx + side * R * .3 + look
            if blink:
                c.create_line(ex - 5, ey, ex + 5, ey, fill=glow, width=3, capstyle="round")
            elif self.laptop or self.tapping:      # focused: flat determined bars
                c.create_line(ex - 6, ey - 1 - side * 1.5, ex + 6, ey - 1 + side * 1.5, fill=glow, width=4.5, capstyle="round")
                c.create_line(ex - 3, ey - side * 0.8, ex + 3, ey + side * 0.8, fill="#ffffff", width=1.5, capstyle="round")
            elif self.grab or self.msg in ("Yeet!", "Got you!"):   # excited ^ ^
                c.create_line(ex - 6, ey + 3, ex, ey - 4, ex + 6, ey + 3, fill=glow, width=3.5, capstyle="round")
            else:                  # tall glowing pills
                c.create_oval(ex - 4, ey - 8, ex + 4, ey + 6, fill=glow, outline="")
                c.create_oval(ex - 2, ey - 6, ex + 1, ey - 3, fill="#ffffff", outline="")

        # sprout antenna (Safora's signature)
        sway = math.sin(t * 0.1) * 6
        self.sk_line(cx + lean, cy - R * .92, cx + lean + sway, cy - R - 13 * s, 40, width=2.2)
        self.sk_blob(cx + lean + sway + 6, cy - R - 15 * s, 7 * s, 3.5 * s, LEAF, 41, width=1.8)

        # scarf wrap around the neck (in front)
        self.sk_poly([cx - 18 * s, cy + R * .7, cx + 18 * s, cy + R * .7, cx + 16 * s, cy + R * .7 + 9 * s,
                      cx - 16 * s, cy + R * .7 + 9 * s], SCARF, 7, width=2.2)

        if self.laptop:
            self.draw_laptop(cx, cy, R)
        if self.msg:
            w_ = len(self.msg) * 7 + 18
            self.sk_blob(cx, 13, w_ / 2, 10, PAPER, 70, width=1.8)
            c.create_text(cx, 13, text=self.msg, fill=INK, font=("Segoe Print", 9, "bold"))

    def draw_laptop(self, cx, cy, R, hands=True):
        """Laptop seen from the back: the screen faces Safora, its light
        spills onto the visor and Safora's hands type behind the lid."""
        c, t = self.c, self.t
        glow = self.glow_colour()
        # lid back (slight perspective, top wider than hinge)
        top, hinge = cy + R * .62, cy + R * .62 + 44
        lx0, lx1 = cx - 48, cx + 48
        # light spilling up from the screen onto Safora
        c.create_polygon(lx0 + 8, top + 2, lx1 - 8, top + 2, cx + 34, cy + R * .18, cx - 34, cy + R * .18,
                         fill=glow, outline="", stipple="gray12")
        self.sk_poly([lx0, top, lx1, top, lx1 - 6, hinge, lx0 + 6, hinge], LID, 500, width=2.6, smooth=False, jitter=.7)
        # bevel line + hatching on the lid
        self.sk_line(lx0 + 6, top + 5, lx1 - 6, top + 5, 501, width=1, colour="#6b7080")
        for k in range(5):
            x = lx0 + 58 + k * 7
            c.create_line(x, hinge - 4, x + 14, hinge - 18, fill="#2a2d35", width=1)
        # glowing sprout logo on the lid (pulses with the work)
        lx, ly = cx, (top + hinge) / 2
        pulse = 1 + math.sin(t * 0.15) * 0.12
        c.create_oval(lx - 12 * pulse, ly - 12 * pulse, lx + 12 * pulse, ly + 12 * pulse, fill=glow, outline="", stipple="gray25")
        self.sk_blob(lx, ly, 9, 9, LID, 510, width=1.6)
        c.create_text(lx, ly, text="S", fill=glow, font=("Segoe Print", 11, "bold"))
        # base edge peeking under the lid
        self.sk_poly([lx0 - 6, hinge, lx1 + 6, hinge, lx1 + 10, hinge + 7, lx0 - 10, hinge + 7], BASE, 520,
                     width=2.2, smooth=False, jitter=.6)
        # hands: mittens gripping over the top corners? No: typing behind the lid.
        # Show fingertips peeking over the lid edge, tapping one at a time.
        for side in ((-1, 1) if hands else ()):
            hx = cx + side * 24
            for f in range(4):
                fx = hx - 6 + f * 4
                press = ((t // 3) + f * 2 + (side > 0) * 3) % 8 == 0
                fy = top - (1 if press else 4)
                c.create_line(fx, top + 2, fx, fy, fill=INK, width=4, capstyle="round")
                c.create_line(fx, top + 1, fx, fy + .5, fill=SUIT, width=2, capstyle="round")
                if press:  # comic "tik" marks
                    self.sk_line(fx - 2, fy - 5, fx - 5, fy - 10, 600 + f + side * 10, width=1.4)
                    self.sk_line(fx + 2, fy - 5, fx + 5, fy - 10, 620 + f + side * 10, width=1.4)
        # floating symbols drift up from the screen to hint what it's doing
        act = self.live.get("activity", "coding")
        sym = {"coding": ["{ }", "</>", ";"], "animating": ["*", ">", "*"], "modeling": ["/\\", "[ ]", "<>"],
               "searching": ["?", "www", "?"]}.get(act, ["…"])
        for i in range(3):
            ph = ((t * 0.8) + i * 30) % 90
            if ph < 70:
                x = cx + (i - 1) * 42 + math.sin(ph * .1 + i) * 4
                y = top - 6 - ph * .9
                c.create_text(x, y, text=sym[i % len(sym)], fill=glow if ph < 50 else HATCH,
                              font=("Consolas", 9, "bold"))

    # ---------- leaving the laptop open at the top ----------
    def park_laptop(self):
        """Leaves the open laptop where it is, screen still glowing."""
        win = tk.Toplevel(self.root)
        win.overrideredirect(True)
        win.attributes("-topmost", True)
        win.config(bg=KEY)
        win.attributes("-transparentcolor", KEY)
        cv = tk.Canvas(win, width=W, height=H, bg=KEY, highlightthickness=0)
        cv.pack()
        win.geometry(f"{W}x{H}+{int(self.x)}+{int(self.y)}")
        self.parked = (win, cv)
        self.laptop = False

    def draw_parked(self):
        if not self.parked:
            return
        win, cv = self.parked
        own, self.c = self.c, cv
        try:
            cv.delete("all")
            self.draw_laptop(W / 2, 84, 27, hands=False)
            # sticky note on the lid
            self.sk_poly([W / 2 + 26, 104, W / 2 + 58, 104, W / 2 + 56, 124, W / 2 + 27, 125], "#ffe98a", 700,
                         width=1.6, smooth=False)
            cv.create_text(W / 2 + 42, 114, text="brb!", fill=INK, font=("Segoe Print", 8, "bold"))
        finally:
            self.c = own

    def pick_up_laptop(self):
        if self.parked:
            self.parked[0].destroy()
            self.parked = None
        self.laptop = True

    # ---------- climbing ----------
    FEET = 150      # from the sprite window's top to Safora's feet

    def walk_to(self, tx, frames=None):
        sx = self.x
        frames = frames or max(12, int(abs(tx - sx) / 6))
        self.facing = 1 if tx >= sx else -1
        base = self.y
        for i in range(1, frames + 1):
            self.x = sx + (tx - sx) * i / frames
            self.y = base - abs(math.sin(i * 0.5)) * 3      # little steps
            yield
        self.y = base

    def climb_down(self, ty):
        """Grabs the edge and climbs down hand over hand to ty."""
        self.climb = True
        sy = self.y
        frames = max(20, int(abs(ty - sy) / 5))
        for i in range(1, frames + 1):
            k = i / frames
            # moves in little pulls, not a smooth slide
            self.y = sy + (ty - sy) * (k - math.sin(k * math.pi * 2 * max(1, frames // 18)) * 0.012)
            yield
        self.climb = False
        for d in (6, -3, 0):                # land with a bounce
            self.y = ty + d
            yield
            yield

    def terminal_errand(self, errand):
        term = find_terminal(errand.get("pid"))
        if not term:
            self.msg = "Can't find my terminal!"
            yield from self.wait(90)
            return
        self.msg = "Need help! brb"
        yield from self.wait(40)
        was_working = self.laptop
        if self.laptop:
            self.park_laptop()
        if win32gui.IsIconic(term):
            win32gui.ShowWindow(term, win32con.SW_RESTORE)
            yield from self.wait(20)
        tl, tt, tr, tb = win32gui.GetWindowRect(term)
        target_x = (tl + tr) / 2 - W / 2
        self.msg = "Climbing down..."
        # hop off the top edge of the screen onto the first ledge, then down window by window
        for top, l, r in ledges_between(self.y + self.FEET, tt, self.x + W / 2, target_x + W / 2, skip=(term,)):
            edge_x = min(max(self.x + W / 2, l + 30), r - 30) - W / 2
            yield from self.walk_to(edge_x)
            yield from self.climb_down(top - self.FEET)
            # shimmy along this window's top toward the terminal
            yield from self.walk_to(min(max(target_x + W / 2, l + 30), r - 30) - W / 2)
            nxt = r - 10 - W / 2 if target_x > self.x else l + 10 - W / 2
            yield from self.walk_to(nxt, 18)
        yield from self.walk_to(target_x)
        yield from self.climb_down(tt - self.FEET + 4)
        # open it
        self.msg = "Opening terminal..."
        bring_to_front(term)
        yield from self.wait(25)
        # sit on the terminal's bottom edge and type, so you can watch the text appear
        tl, tt, tr, tb = win32gui.GetWindowRect(term)
        self.climb = True
        yield from self.fly(tl + 40, tb - self.FEET - 20, 30, arc=10)
        self.climb, self.tapping = False, True
        typed = ""
        bring_to_front(term)
        yield from self.wait(6)
        for ch in errand.get("phrase", "Get access to sub agents//get now"):
            press_char(ch)
            typed += ch
            self.msg = typed[-26:]
            yield from self.wait(5)
        yield from self.wait(15)
        press_enter()
        self.tapping = False
        self.msg = "Helpers unlocked!"
        yield from self.wait(70)
        # jetpack back up to the laptop
        if self.parked:
            win = self.parked[0]
            px, py = win.winfo_x(), win.winfo_y()
            self.msg = ""
            yield from self.fly(px, py, 70, arc=60)
            self.pick_up_laptop()
        self.laptop = was_working

    def poll(self):
        port = CFG.get("web_port", 8700)
        while True:
            try:
                raw = urllib.request.urlopen(f"http://127.0.0.1:{port}/api/live", timeout=2).read()
                self.live = json.loads(raw)
            except Exception:
                self.live = {}
            time.sleep(1)

    def goto(self, tx, ty, frames=40):
        if abs(self.x - tx) > 4 or abs(self.y - ty) > 4:
            yield from self.fly(tx, ty, frames)

    def work(self):
        """Stays on screen while Safora works. Coding -> flies to the top of the
        screen and codes on its own laptop. Thinking/building -> hovers top
        right. Idle -> naps in the bottom-right corner."""
        while True:
            live = self.live
            phase = live.get("phase", "idle")
            errand = live.get("errand") or {}
            if errand.get("kind") == "unlock_terminal" and errand.get("since") != getattr(self, "_done_errand", None):
                self._done_errand = errand.get("since")
                yield from self.terminal_errand(errand)
                continue
            if phase == "coding" or live.get("activity") == "searching":
                self.scan = False
                self.msg = {"animating": "Animating...", "modeling": "Modeling...",
                            "searching": "Searching the web..."}.get(live.get("activity"), "Coding...")
                if not self.laptop:
                    yield from self.goto(SW / 2 - W / 2, 0)
                    self.laptop = True
                self.code_lines = [l for l in (live.get("code") or "").splitlines() if l.strip()]
            elif phase in ("thinking", "building"):
                self.laptop = False
                self.scan = phase == "building"
                self.msg = "Thinking..." if phase == "thinking" else (live.get("label") or "Building...")[:28]
                yield from self.goto(SW - W - 20, 30)
            else:
                self.laptop = self.scan = False
                self.msg = "zzz" if self.t % 120 < 60 else "z"
                yield from self.goto(SW - W - 20, SH - H - 60, 60)
            yield

    def tick(self):
        self.t += 1
        try:
            next(self.story)
        except StopIteration:
            self.root.destroy()
            return
        self.draw()
        self.draw_parked()
        self.draw_helpers()
        self.root.geometry(f"{W}x{H}+{int(self.x)}+{int(self.y)}")
        self.root.after(16, self.tick)

    def draw_helpers(self):
        """Little badge: how many helper Saforas are out working."""
        h = self.live.get("helpers") or {}
        if self.scale > .5 and h.get("total"):
            x, y = W - 34, 46
            self.sk_blob(x, y, 22, 11, PAPER, 800, width=1.6)
            self.c.create_text(x, y, text=f"x{h['total']}", fill=INK, font=("Segoe Print", 9, "bold"))
        rep = self.live.get("last_report") or {}
        if rep and time.time() - rep.get("at", 0) < 5 and self.scale > .5:
            # a helper just reported in: little note pops up by Safora
            self.sk_blob(56, 44, 52, 11, "#eaffea", 810, width=1.6)
            self.c.create_text(56, 44, text=rep["text"][:22], fill=INK, font=("Segoe Print", 8, "bold"))

    # moves
    def wait(self, n):
        for _ in range(n):
            yield

    def fly(self, tx, ty, frames=50, carry=None, arc=40):
        sx, sy = self.x, self.y
        self.facing = 1 if tx >= sx else -1
        for i in range(1, frames + 1):
            k = ease(i / frames)
            self.x = sx + (tx - sx) * k
            self.y = sy + (ty - sy) * k - math.sin(math.pi * i / frames) * arc
            if carry:
                hwnd, ox, oy, w, h = carry
                move(hwnd, self.x + ox, self.y + oy, w, h)
            yield

    def grab_and_throw(self, hwnd, slot):
        sx, sy, sw, sh = slot
        win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
        yield from self.wait(10)
        x, y, w, h = rect(hwnd)
        # fly to the title bar
        self.msg = "Got you!"
        yield from self.fly(x + w / 2 - W / 2, y - H / 2 - 10, 45)
        self.grab = True
        yield from self.wait(12)
        # shrink to slot size while holding it, then carry and toss
        ox, oy = W / 2 - sw / 2, H / 2 + 10
        move(hwnd, self.x + ox, self.y + oy, sw, sh)
        target_x, target_y = sx - ox, sy - oy
        over = 60 if target_x > self.x else -60
        self.msg = "Yeet!"
        yield from self.fly(target_x + over, target_y, 55, carry=(hwnd, ox, oy, sw, sh), arc=90)
        yield from self.fly(target_x, target_y, 14, carry=(hwnd, ox, oy, sw, sh), arc=0)
        self.grab = False
        move(hwnd, sx, sy, sw, sh)
        self.msg = ""
        yield from self.fly(self.x, self.y - 60, 15, arc=0)

    def locate(self, exe, label, launch_cmd):
        hwnd = find_app(exe)
        if hwnd:
            return hwnd
        self.msg = f"Opening {label}..."
        if launch_cmd and os.path.exists(launch_cmd[0]):
            subprocess.Popen(launch_cmd)
        for i in range(60 * 120):        # up to ~2 min of scanning
            if i % 60 == 0:
                hwnd = find_app(exe)
                if hwnd:
                    yield from self.wait(60)
                    return hwnd
            if i % 90 == 0:
                yield from self.fly(SW * (0.2 + 0.6 * ((i // 90) % 2)), SH * 0.3, 60, arc=30)
            yield
        return None

    def run(self):
        # pop out of the browser
        for i in range(1, 21):
            self.scale = ease(i / 20) * 1.15
            yield
        for i in range(8):
            self.scale = 1.15 - i * 0.02
            yield
        self.msg = "Safora here!"
        yield from self.wait(40)
        yield from self.fly(self.x, self.y - 160, 30, arc=0)

        # scan the desktop
        self.scan = True
        self.msg = "Scanning..."
        yield from self.fly(SW * 0.15, SH * 0.25, 45)
        yield from self.fly(SW * 0.75, SH * 0.25, 60)
        yield from self.fly(SW * 0.45, SH * 0.15, 40)

        b_cmd = [CFG.get("blender_exe", "")]
        u_cmd = [CFG.get("unity_exe", ""), "-projectPath", CFG.get("unity_project", "")]
        blender = yield from self.locate("blender.exe", "Blender", b_cmd)
        unity = yield from self.locate("unity.exe", "Unity", u_cmd)
        self.scan = False

        top, half, height = 0, SW // 2, SH - 48
        if blender:
            yield from self.grab_and_throw(blender, (0, top, half, height))
        if unity:
            yield from self.grab_and_throw(unity, (half, top, SW - half, height))

        self.msg = "Ready to build!" if (blender and unity) else "Couldn't find everything"
        yield from self.wait(50)
        self.msg = ""
        yield from self.work()


if __name__ == "__main__":
    Safora()
