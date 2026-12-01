"""Record the Aria window to MP4 while it starts up.

No ffmpeg CLI on this machine, so capture uses GDI BitBlt via ctypes and encodes
with PyAV (bundled FFmpeg libraries). DPI awareness is set to per-monitor v2 so
window rectangles come back in physical pixels.
"""

import ctypes
import ctypes.wintypes as wt
import os
import subprocess
import sys
import time
from pathlib import Path

import numpy as np
import av

USER32 = ctypes.windll.user32
GDI32 = ctypes.windll.gdi32
ROOT = Path(__file__).resolve().parents[1]

try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    USER32.SetProcessDPIAware()

SRCCOPY = 0x00CC0020


class RECT(ctypes.Structure):
    _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long),
                ("right", ctypes.c_long), ("bottom", ctypes.c_long)]


def find_window_for_pid(pid, timeout=20.0):
    """Return the largest visible top-level window owned by `pid`."""
    best = None
    deadline = time.time() + timeout
    EnumProc = ctypes.WINFUNCTYPE(ctypes.c_bool, wt.HWND, wt.LPARAM)

    while time.time() < deadline:
        found = []

        def cb(hwnd, _):
            wpid = wt.DWORD()
            USER32.GetWindowThreadProcessId(hwnd, ctypes.byref(wpid))
            if wpid.value != pid:
                return True
            if not USER32.IsWindowVisible(hwnd):
                return True
            r = RECT()
            USER32.GetWindowRect(hwnd, ctypes.byref(r))
            w, h = r.right - r.left, r.bottom - r.top
            if w > 200 and h > 150:
                found.append((w * h, hwnd, r))
            return True

        USER32.EnumWindows(EnumProc(cb), 0)
        if found:
            found.sort(reverse=True)
            _, hwnd, r = found[0]
            best = (hwnd, r)
            return best
        time.sleep(0.3)
    return best


PW_RENDERFULLCONTENT = 0x00000002


def grab(region, hwnd=None):
    x, y, w, h = region
    hdc_screen = USER32.GetDC(0)
    hdc_mem = GDI32.CreateCompatibleDC(hdc_screen)
    hbmp = GDI32.CreateCompatibleBitmap(hdc_screen, w, h)
    GDI32.SelectObject(hdc_mem, hbmp)
    ok = 0
    if hwnd is not None:
        ok = USER32.PrintWindow(hwnd, hdc_mem, PW_RENDERFULLCONTENT)
    if not ok:
        GDI32.BitBlt(hdc_mem, 0, 0, w, h, hdc_screen, x, y, SRCCOPY)

    class BITMAPINFOHEADER(ctypes.Structure):
        _fields_ = [("biSize", wt.DWORD), ("biWidth", ctypes.c_long),
                    ("biHeight", ctypes.c_long), ("biPlanes", wt.WORD),
                    ("biBitCount", wt.WORD), ("biCompression", wt.DWORD),
                    ("biSizeImage", wt.DWORD), ("biXPelsPerMeter", ctypes.c_long),
                    ("biYPelsPerMeter", ctypes.c_long), ("biClrUsed", wt.DWORD),
                    ("biClrImportant", wt.DWORD)]

    bi = BITMAPINFOHEADER()
    bi.biSize = ctypes.sizeof(BITMAPINFOHEADER)
    bi.biWidth = w
    bi.biHeight = -h
    bi.biPlanes = 1
    bi.biBitCount = 32
    bi.biCompression = 0

    buf = ctypes.create_string_buffer(w * h * 4)
    GDI32.GetDIBits(hdc_mem, hbmp, 0, h, buf, ctypes.byref(bi), 0)

    GDI32.DeleteObject(hbmp)
    GDI32.DeleteDC(hdc_mem)
    USER32.ReleaseDC(0, hdc_screen)

    arr = np.frombuffer(buf, dtype=np.uint8).reshape(h, w, 4)
    return arr[:, :, [2, 1, 0]].copy()


def main():
    theme = sys.argv[1] if len(sys.argv) > 1 else "light"
    seconds = float(sys.argv[2]) if len(sys.argv) > 2 else 34.0
    exe = ROOT / "app" / "dist" / "win-unpacked" / "Aria.exe"
    outdir = Path(os.environ.get("ARIA_RECORD_DIR", ROOT / "var" / "recordings"))
    outdir.mkdir(parents=True, exist_ok=True)
    out = outdir / f"aria-startup-{theme}.mp4"

    env = {k: v for k, v in os.environ.items() if k != "ELECTRON_RUN_AS_NODE"}
    proc = subprocess.Popen([exe, f"--theme={theme}"], env=env)

    win = find_window_for_pid(proc.pid, timeout=25.0)
    if not win:
        print("window not found"); proc.kill(); return 2
    hwnd, r = win
    region = (r.left, r.top, r.right - r.left, r.bottom - r.top)
    print("region", region)

    fps = 15
    container = av.open(str(out), mode="w")
    stream = container.add_stream("libx264", rate=fps)
    stream.width, stream.height = region[2], region[3]
    stream.pix_fmt = "yuv420p"
    stream.options = {"crf": "23", "preset": "veryfast"}

    t0 = time.time()
    frames = 0
    next_at = t0
    while time.time() - t0 < seconds:
        now = time.time()
        if now < next_at:
            time.sleep(max(0.0, next_at - now))
        next_at += 1.0 / fps
        img = grab(region, hwnd)
        frame = av.VideoFrame.from_ndarray(img, format="rgb24")
        for packet in stream.encode(frame):
            container.mux(packet)
        frames += 1

    for packet in stream.encode():
        container.mux(packet)
    container.close()
    try:
        proc.terminate()
    except Exception:
        pass
    print(f"frames {frames} -> {out} ({out.stat().st_size/1e6:.1f} MB)")


if __name__ == "__main__":
    sys.exit(main())

