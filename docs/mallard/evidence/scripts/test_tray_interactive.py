"""Drive the real Windows tray menus and Win32 dialogs through Win32 automation.

This test does not mock the tray: it launches the release ``mallard-tray.exe``
against the live disposable backend, opens the native notification-area popup
(WM_TRAYICON), selects menu items with real keyboard input, inspects the real
MessageBox dialogs and verifies Cancel keeps the tray alive while OK exits it.
"""

from __future__ import annotations
import sys as _sys
_sys.stdout.reconfigure(encoding="utf-8", errors="replace")

import ctypes
import ctypes.wintypes as wt
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import requests
import urllib3

urllib3.disable_warnings()

REPO = Path(__file__).resolve().parents[4]
BASE = "https://127.0.0.1:8443"
TMP = Path(os.environ.get("MALLARD_BENCH_TMP", r"C:\Users\Conta\AppData\Local\Temp\mallard-107"))
SID = "6063880d-1ff5-4616-95ac-601fd7c190da"
TRAY_EXE = Path(os.environ.get("MALLARD_TRAY_EXE", str(REPO / "tray" / "target" / "release" / "mallard-tray.exe")))

user32 = ctypes.WinDLL("user32", use_last_error=True)
user32.FindWindowW.argtypes = [wt.LPCWSTR, wt.LPCWSTR]
user32.FindWindowW.restype = wt.HWND
user32.PostMessageW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
user32.PostMessageW.restype = wt.BOOL
user32.GetDlgItem.argtypes = [wt.HWND, ctypes.c_int]
user32.GetDlgItem.restype = wt.HWND
user32.GetWindowTextW.argtypes = [wt.HWND, wt.LPWSTR, ctypes.c_int]
user32.GetWindowTextLengthW.argtypes = [wt.HWND]
user32.GetClassNameW.argtypes = [wt.HWND, wt.LPWSTR, ctypes.c_int]
user32.IsWindow.argtypes = [wt.HWND]
user32.IsWindow.restype = wt.BOOL
user32.EnumChildWindows.argtypes = [wt.HWND, ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM), wt.LPARAM]
ENUM_PROC = ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
user32.keybd_event.argtypes = [wt.BYTE, wt.BYTE, wt.DWORD, ctypes.c_void_p]

WM_TRAYICON = 0x8000 + 1
WM_RBUTTONUP = 0x0205
WM_CLOSE = 0x0010
BM_CLICK = 0x00F5
VK_UP = 0x26
VK_RETURN = 0x0D
KEYEVENTF_KEYUP = 0x0002
MENU_UP_COUNTS = {"exit": 1, "refresh": 2, "alerts": 3, "status": 4}

RESULTS: list[tuple[str, bool, str]] = []


def check(name: str, cond: bool, extra: object = "") -> bool:
    ok = bool(cond)
    RESULTS.append((name, ok, str(extra) if extra != "" else ""))
    print(("PASS " if ok else "FAIL ") + name + (f" :: {extra}" if extra != "" else ""), flush=True)
    return ok


def window_text(hwnd: int) -> str:
    length = user32.GetWindowTextLengthW(hwnd)
    buffer = ctypes.create_unicode_buffer(length + 1)
    user32.GetWindowTextW(hwnd, buffer, length + 1)
    return buffer.value


def window_class(hwnd: int) -> str:
    buffer = ctypes.create_unicode_buffer(256)
    user32.GetClassNameW(hwnd, buffer, 256)
    return buffer.value


def wait_window(cls: str | None, title: str | None, timeout: float = 6.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        handle = user32.FindWindowW(cls, title)
        if handle:
            return handle
        time.sleep(0.1)
    return None


def wait_gone(hwnd: int, timeout: float = 6.0) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        if not user32.IsWindow(hwnd):
            return True
        time.sleep(0.1)
    return not bool(user32.IsWindow(hwnd))


def key(vk: int, delay: float = 0.06) -> None:
    user32.keybd_event(vk, 0, 0, None)
    time.sleep(0.03)
    user32.keybd_event(vk, 0, KEYEVENTF_KEYUP, None)
    time.sleep(delay)


def dialog_children_text(dlg: int) -> str:
    texts: list[str] = []

    def callback(hwnd, _lparam):
        cls = window_class(hwnd)
        text = window_text(hwnd)
        if text and cls.lower() in ("static", "button", "edit"):
            texts.append(text)
        return True

    user32.EnumChildWindows(dlg, ENUM_PROC(callback), 0)
    return "\n".join(texts)


def click_dialog_button(dlg: int, button_id: int) -> bool:
    button = user32.GetDlgItem(dlg, button_id)
    if not button:
        return False
    user32.PostMessageW(button, BM_CLICK, 0, 0)
    return True


def select_menu_item(hwnd: int, action: str) -> bool:
    # Open the real tray popup menu via the callback message Windows sends to
    # the notification-area owner.
    user32.PostMessageW(hwnd, WM_TRAYICON, 1, WM_RBUTTONUP)
    menu = wait_window("#32768", None, 3.0)
    if not menu:
        return False
    time.sleep(0.2)
    # The invisible automation session cannot steal global foreground from the
    # desktop's active window, so post the real menu key messages directly to
    # the popup menu window (the same WM_KEYDOWN/UP path the menu loop handles).
    def menu_key(vk: int) -> None:
        user32.PostMessageW(menu, 0x0100, vk, 0)  # WM_KEYDOWN
        time.sleep(0.03)
        user32.PostMessageW(menu, 0x0101, vk, 0)  # WM_KEYUP
        time.sleep(0.05)

    for _ in range(MENU_UP_COUNTS[action]):
        menu_key(VK_UP)
    menu_key(VK_RETURN)
    time.sleep(0.15)
    return True


def main() -> int:
    creds = json.loads((TMP / "crafty" / "app" / "config" / "default-creds.txt").read_text(encoding="utf-8"))
    session = requests.Session()
    session.verify = False
    login = session.post(BASE + "/api/v2/auth/login/", json={"username": "admin", "password": creds["password"]}, timeout=10)
    if login.status_code != 200:
        raise SystemExit("admin login failed")
    me = session.get(BASE + "/api/v2/users/@me/", timeout=10).json()["data"]
    uid = str(me["user_id"])
    # Ensure the disposable Paper server is running so Exit confirmation lists it
    # with real player fields.
    ov = session.get(BASE + f"/api/v3/mallard/servers/{SID}/overview?range=15m", timeout=10).json()["data"]
    if not ov["stats"]["running"]:
        session.post(BASE + f"/api/v3/mallard/servers/{SID}/actions/start_server/", timeout=10)
        deadline = time.time() + 50
        while time.time() < deadline:
            time.sleep(1)
            ov = session.get(BASE + f"/api/v3/mallard/servers/{SID}/overview?range=15m", timeout=10).json()["data"]
            if ov["stats"]["running"]:
                break
    # Create a temporary full-access admin API key for the tray only.
    existing = session.get(BASE + f"/api/v2/users/{uid}/key/", timeout=10).json().get("data", [])
    for item in existing:
        if item.get("name") == "mallard-tray-interactive-test":
            session.delete(BASE + f"/api/v2/users/{uid}/key/{item['id']}/", timeout=10)
    created = session.patch(
        BASE + f"/api/v2/users/{uid}/key/",
        json={"name": "mallard-tray-interactive-test", "full_access": True, "server_permissions_mask": "11111111", "crafty_permissions_mask": "111"},
        timeout=10,
    )
    if created.status_code != 200:
        check("temporary tray API key created", False, created.text[:120])
        return 1
    key_id = created.json()["data"]["id"]
    issued = session.get(BASE + f"/api/v2/users/{uid}/key/{key_id}/", timeout=10).json()["data"]
    token = issued if isinstance(issued, str) else ""

    temp_root = Path(tempfile.mkdtemp(prefix="mallard-tray-interactive-"))
    appdata = temp_root / "AppData" / "Roaming"
    (appdata / "Mallard").mkdir(parents=True)
    (appdata / "Mallard" / "tray.json").write_text(
        json.dumps(
            {
                "url": BASE,
                "api_token": token,
                "allow_invalid_certs": True,
                "poll_interval_seconds": 3,
            }
        ),
        encoding="utf-8",
    )
    env = os.environ.copy()
    env["APPDATA"] = str(appdata)
    env.pop("MALLARD_URL", None)
    env.pop("MALLARD_API_TOKEN", None)
    # Tray exe is GUI subsystem; redirect stdout/stderr.
    proc = subprocess.Popen(
        [str(TRAY_EXE)],
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        check("tray executable exists", TRAY_EXE.is_file(), str(TRAY_EXE))
        hwnd = wait_window("MallardTrayHostWindow", "Mallard Tray", 8.0)
        check("tray creates hidden host window", bool(hwnd), hwnd)
        if not hwnd:
            raise RuntimeError("tray window not found")
        # Wait for at least two polls so the snapshot and panel/game overview populate.
        time.sleep(6.5)

        # Duplicate instance: second launch shows the real single-instance dialog.
        second = subprocess.Popen([str(TRAY_EXE)], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        dup_dialog = wait_window("#32770", "Mallard Tray", 6.0)
        dup_text = dialog_children_text(dup_dialog) if dup_dialog else ""
        check("second tray instance is blocked by real single-instance dialog", bool(dup_dialog) and "already running" in dup_text.lower(), dup_text[:120])
        if dup_dialog:
            click_dialog_button(dup_dialog, 1)
            wait_gone(dup_dialog)
        try:
            second.wait(timeout=6)
        except Exception:
            second.kill()
        check("duplicate instance exits while the first stays alive", proc.poll() is None)

        # Menu: Server status...
        opened = select_menu_item(hwnd, "status")
        status_dlg = wait_window("#32770", "Mallard Tray — Server status", 6.0) if opened else None
        status_text = dialog_children_text(status_dlg) if status_dlg else ""
        check("tray menu opens real Server status dialog", bool(status_dlg) and BASE in status_text and "Survival" in status_text, status_text[:240])
        if status_dlg:
            click_dialog_button(status_dlg, 1)
            wait_gone(status_dlg)

        # Menu: Recent alerts...
        opened = select_menu_item(hwnd, "alerts")
        alerts_dlg = wait_window("#32770", "Mallard Tray — Recent alerts", 6.0) if opened else None
        alerts_text = dialog_children_text(alerts_dlg) if alerts_dlg else ""
        check("tray menu opens real Recent alerts dialog", bool(alerts_dlg) and ("Active alerts" in alerts_text or "Recent events" in alerts_text), alerts_text[:240])
        if alerts_dlg:
            click_dialog_button(alerts_dlg, 1)
            wait_gone(alerts_dlg)

        # Menu: Refresh now (no dialog; process remains responsive).
        opened = select_menu_item(hwnd, "refresh")
        time.sleep(0.8)
        check("tray menu Refresh now keeps the tray alive", opened and proc.poll() is None and bool(user32.IsWindow(hwnd)))

        # Menu: Exit -> real confirmation; Cancel keeps tray running, then OK exits.
        opened = select_menu_item(hwnd, "exit")
        exit_dlg = wait_window("#32770", "Exit Mallard Tray?", 6.0) if opened else None
        exit_text = dialog_children_text(exit_dlg) if exit_dlg else ""
        check("tray Exit opens real Windows confirmation dialog", bool(exit_dlg) and "Exit Mallard Tray?" in exit_text or "Exit Mallard Tray" in exit_text, exit_text[:260])
        check("Exit confirmation lists running server and player count", "Survival" in exit_text and "running" in exit_text and "players online" in exit_text, exit_text[:260])
        check("Exit confirmation states panel and game servers keep running", "keep running" in exit_text and "Closing a browser tab never stops Paper" in exit_text)
        if exit_dlg:
            click_dialog_button(exit_dlg, 2)  # Cancel
            wait_gone(exit_dlg)
        time.sleep(0.5)
        check("Cancel keeps the tray process and window alive", proc.poll() is None and bool(user32.IsWindow(hwnd)))
        opened = select_menu_item(hwnd, "exit")
        exit_dlg2 = wait_window("#32770", "Exit Mallard Tray?", 6.0) if opened else None
        check("second Exit request also shows confirmation", bool(exit_dlg2), exit_dlg2)
        if exit_dlg2:
            click_dialog_button(exit_dlg2, 1)  # OK
        try:
            code = proc.wait(timeout=8)
        except Exception:
            code = None
            proc.kill()
        check("confirming OK exits the tray cleanly", code == 0, code)
        # The panel keeps running after tray exit.
        still = session.get(BASE + "/api/v2/", timeout=5)
        check("backend stays online after tray exits", still.status_code == 200, still.status_code)
    finally:
        if proc.poll() is None:
            try:
                proc.terminate()
                proc.wait(timeout=5)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass
        try:
            session.delete(BASE + f"/api/v2/users/{uid}/key/{key_id}/", timeout=10)
        except Exception:
            pass
        shutil.rmtree(temp_root, ignore_errors=True)

    fails = [item for item in RESULTS if not item[1]]
    print(f"\nTOTAL {len(RESULTS)} PASS {len(RESULTS) - len(fails)} FAIL {len(fails)}")
    for name, _ok, extra in fails:
        print(f"FAILED: {name} :: {extra}")
    return 0 if not fails else 1


if __name__ == "__main__":
    raise SystemExit(main())
