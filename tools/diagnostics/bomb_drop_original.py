#!/usr/bin/env python3
"""Where does the original drop a bomb when the key is pressed while running?

Usage: bomb_drop_original.py OUT_DIR DELAY_MS [DELAY_MS...]

For each delay: player 1 stands at the centre of cell (0,0) of the open test scheme
(testopen.sch, closing walls off: enclosement_depth=0 in the working copy's options.ini).
Right is held; DELAY_MS after the key went down, Space is tapped, and the game's own
screenshot key (Alt+C) is pressed at once ("press" shot: the sprite where it was at the
press). Right stays held for 1.4 s in all, so the player ends well clear of the blast;
1.3 s after the start a second shot shows the bomb on its own ("bomb" shot). After the
explosion Left is held until the player is back at (0,0). Results: OUT_DIR/results.csv
(delay asked, delay sent, bomb cell, bomb centre x) and the shots.

Keys go through the X test extension directly (no process per key), so the delay between
Right and Space is sent to within about a millisecond. Run it on a virtual X server, e.g.
    Xvfb :77 -screen 0 1024x768x24 &   DISPLAY=:77 bomb_drop_original.py out 100 150
It refuses a display whose focused window is not the game's, as drive_original.py does.
The working copy and Wine prefix are those of run-original.sh.
"""
import csv
import ctypes
import glob
import os
import subprocess
import sys
import time

from PIL import Image, ImageChops

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
RUN = os.path.join(ROOT, "work", "run")
ENV = dict(os.environ, WINEPREFIX=os.path.join(ROOT, "work", "wineprefix"),
           PATH="/usr/lib/i386-linux-gnu/wine:" + os.environ["PATH"])

ORIGIN_X, ORIGIN_Y, CELL_W, CELL_H = 20, 68, 40, 36  # the field (docs/reverse-engineering/maps.md)


class Keys:
    def __init__(self):
        self.x11 = ctypes.cdll.LoadLibrary("libX11.so.6")
        self.xtst = ctypes.cdll.LoadLibrary("libXtst.so.6")
        self.x11.XOpenDisplay.restype = ctypes.c_void_p
        self.x11.XStringToKeysym.restype = ctypes.c_ulong
        self.x11.XKeysymToKeycode.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
        self.xtst.XTestFakeKeyEvent.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_int, ctypes.c_ulong]
        self.x11.XFlush.argtypes = [ctypes.c_void_p]
        self.x11.XSync.argtypes = [ctypes.c_void_p, ctypes.c_int]
        self.dpy = self.x11.XOpenDisplay(None)
        if not self.dpy:
            sys.exit("cannot open the display")

    def code(self, name):
        return self.x11.XKeysymToKeycode(self.dpy, self.x11.XStringToKeysym(name.encode()))

    def send(self, name, down):
        self.xtst.XTestFakeKeyEvent(self.dpy, self.code(name), 1 if down else 0, 0)
        self.x11.XSync(self.dpy, 0)
        return time.perf_counter()


def game_has_focus():
    r = subprocess.run(["xdotool", "getwindowfocus", "getwindowname"], env=ENV, capture_output=True, text=True)
    name = r.stdout.strip()
    return r.returncode == 0 and ("Wine Desktop" in name or "Atomic Bomberman" in name)


def take_shot(keys, path):
    """Alt+C; waits for the game's scrNNNNN.bmp and saves it as path (PNG)."""
    keys.send("Alt_L", True)
    keys.send("c", True)
    keys.send("c", False)
    keys.send("Alt_L", False)
    for _ in range(100):
        done = [f for f in glob.glob(os.path.join(RUN, "scr*.bmp")) if os.path.getsize(f) > 300000]
        if done:
            time.sleep(0.05)
            Image.open(done[0]).convert("RGB").save(path)
            os.remove(done[0])
            return True
        time.sleep(0.02)
    return False


def until(t):
    while time.perf_counter() < t:
        pass


def bomb_in(shot, reference):
    """Centre x of what differs from the reference in row 0, cells 0-4 (the bomb)."""
    a = Image.open(shot).crop((ORIGIN_X, ORIGIN_Y, ORIGIN_X + 5 * CELL_W, ORIGIN_Y + CELL_H))
    b = Image.open(reference).crop((ORIGIN_X, ORIGIN_Y, ORIGIN_X + 5 * CELL_W, ORIGIN_Y + CELL_H))
    box = ImageChops.difference(a, b).convert("L").point(lambda v: 255 if v > 40 else 0).getbbox()
    if box is None:
        return None
    return ORIGIN_X + (box[0] + box[2]) / 2


def main():
    out, delays = sys.argv[1], [int(d) for d in sys.argv[2:]]
    os.makedirs(out, exist_ok=True)
    for f in glob.glob(os.path.join(RUN, "scr*.bmp")):
        os.remove(f)
    trace = open(os.path.join(out, "wine.log"), "w")
    game = subprocess.Popen(["wine", "bm95.exe"], cwd=RUN, env=dict(ENV, WINEDEBUG="-all"), stdout=trace, stderr=subprocess.STDOUT)
    keys = Keys()
    rows = []
    try:
        time.sleep(8)
        if not game_has_focus():
            print("ABORT: the game window does not have keyboard focus; no keys were sent.")
            return
        # Logos, Start Game, player 2 to the second key set (it stays idle), level screen, match.
        for k, pause in [("Return", 2), ("Return", 2), ("Return", 3), ("Return", 2), ("Down", 0.5), ("Right", 0.5),
                         ("Right", 0.5), ("Return", 2), ("Return", 4)]:
            keys.send(k, True)
            keys.send(k, False)
            time.sleep(pause)
        # Reference: the player out at cell 6, row 0 otherwise empty; then back to (0,0).
        keys.send("Right", True)
        time.sleep(1.4)
        keys.send("Right", False)
        time.sleep(0.3)
        take_shot(keys, os.path.join(out, "reference.png"))
        keys.send("Left", True)
        time.sleep(1.8)
        keys.send("Left", False)
        time.sleep(0.5)
        for n, delay in enumerate(delays):
            if not game_has_focus():
                print("ABORT: keyboard focus left the game window")
                break
            t0 = keys.send("Right", True)
            until(t0 + delay / 1000)
            tp = keys.send("space", True)
            take_shot(keys, os.path.join(out, "%02d-%03d-press.png" % (n, delay)))
            keys.send("space", False)
            until(t0 + 1.3)
            take_shot(keys, os.path.join(out, "%02d-%03d-bomb.png" % (n, delay)))
            until(t0 + 1.4)
            keys.send("Right", False)
            until(tp + 2.8)  # the explosion (2 s) and its flames (0.5 s) are over
            keys.send("Left", True)
            time.sleep(1.8)
            keys.send("Left", False)
            time.sleep(0.4)
            cx = bomb_in(os.path.join(out, "%02d-%03d-bomb.png" % (n, delay)), os.path.join(out, "reference.png"))
            cell = None if cx is None else int((cx - ORIGIN_X) // CELL_W)
            rows.append([delay, round((tp - t0) * 1000, 2), cell, cx])
            print("delay %3d ms (sent %.2f): bomb cell %s, centre x %s" % (delay, (tp - t0) * 1000, cell, cx), flush=True)
    finally:
        with open(os.path.join(out, "results.csv"), "a", newline="") as f:
            csv.writer(f).writerows(rows)
        quiet = dict(ENV, WINEDEBUG="-all")
        subprocess.run(["wine", "taskkill", "/IM", "bm95.exe"], env=quiet, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            game.wait(timeout=15)
        except subprocess.TimeoutExpired:
            subprocess.run(["wineserver", "-k"], env=quiet)
        trace.close()


if __name__ == "__main__":
    main()
