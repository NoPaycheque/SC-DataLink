# Copyright 2026 PartialLaugh - https://github.com/NoPaycheque/SC-DataLink
# SPDX-License-Identifier: Apache-2.0   (see LICENSE and NOTICE)
"""Which browser opens the dashboard: Windows' default, or one picked in Settings ("browser").

SC DataLink runs as administrator (it needs that for the FPS counter). A browser started straight from it would
run as administrator too: unsafe, and it often can't hand the link to the browser window that's already open. So:
  * the default browser opens through explorer.exe (which always runs as you, not as admin);
  * a chosen browser starts with the desktop shell's own (non-admin) token - CreateProcessWithTokenW, the usual
    way to start something "as the user" from an elevated program. If that fails, the default browser is used.
Installed browsers come from where Windows lists them: HKCU/HKLM SOFTWARE\\Clients\\StartMenuInternet.
"""
from __future__ import annotations

import ctypes
import logging
import os
import re
import shutil
import subprocess
import webbrowser

from .osinfo import IS_WINDOWS

try:
    import ctypes.wintypes as wt
except (ImportError, ValueError):  # not Windows
    wt = None

try:
    import winreg
except ImportError:  # pragma: no cover (not Windows)
    winreg = None

log = logging.getLogger("scdatalink.browsers")

_REG_BASES = (r"SOFTWARE\Clients\StartMenuInternet", r"SOFTWARE\WOW6432Node\Clients\StartMenuInternet")


def _exe_from_command(cmd: str) -> str | None:
    """'"C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe" --single-argument %1' -> the exe path."""
    m = re.match(r'\s*"([^"]+\.exe)"', cmd or "", re.I) or re.match(r"\s*(\S+\.exe)", cmd or "", re.I)
    return m.group(1) if m else None


def installed() -> list[dict]:
    """[{name, path}] of the browsers Windows lists, without duplicates."""
    if winreg is None:
        return []
    found: dict[str, dict] = {}
    for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        for base in _REG_BASES:
            try:
                root = winreg.OpenKey(hive, base)
            except OSError:
                continue
            with root:
                i = 0
                while True:
                    try:
                        sub = winreg.EnumKey(root, i)
                    except OSError:
                        break
                    i += 1
                    try:
                        name = winreg.QueryValue(root, sub) or sub
                    except OSError:
                        name = sub
                    try:
                        path = _exe_from_command(winreg.QueryValue(root, sub + r"\shell\open\command"))
                    except OSError:
                        path = None
                    if path and os.path.isfile(path) and path.lower() not in found:
                        found[path.lower()] = {"name": name, "path": path}
    return sorted(found.values(), key=lambda b: b["name"].lower())


def is_admin() -> bool:
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except (AttributeError, OSError):
        return False


if IS_WINDOWS:   # Win32 structures for run_as_user (the types don't exist elsewhere)
    class _STARTUPINFO(ctypes.Structure):
        _fields_ = [("cb", wt.DWORD), ("lpReserved", wt.LPWSTR), ("lpDesktop", wt.LPWSTR), ("lpTitle", wt.LPWSTR),
                    ("dwX", wt.DWORD), ("dwY", wt.DWORD), ("dwXSize", wt.DWORD), ("dwYSize", wt.DWORD),
                    ("dwXCountChars", wt.DWORD), ("dwYCountChars", wt.DWORD), ("dwFillAttribute", wt.DWORD),
                    ("dwFlags", wt.DWORD), ("wShowWindow", wt.WORD), ("cbReserved2", wt.WORD),
                    ("lpReserved2", ctypes.c_void_p), ("hStdInput", wt.HANDLE), ("hStdOutput", wt.HANDLE),
                    ("hStdError", wt.HANDLE)]

    class _PROCESS_INFORMATION(ctypes.Structure):
        _fields_ = [("hProcess", wt.HANDLE), ("hThread", wt.HANDLE), ("dwProcessId", wt.DWORD),
                    ("dwThreadId", wt.DWORD)]


class UserProcess:
    """A program started by start_as_user: wait for it, or end it."""

    def __init__(self, handle):
        self._h = handle

    def wait(self, timeout: float) -> int:
        k32 = ctypes.windll.kernel32
        if k32.WaitForSingleObject(wt.HANDLE(self._h), int(timeout * 1000)) != 0:
            raise subprocess.TimeoutExpired("program", timeout)
        code = wt.DWORD()
        k32.GetExitCodeProcess(wt.HANDLE(self._h), ctypes.byref(code))
        k32.CloseHandle(wt.HANDLE(self._h))
        self._h = None
        return code.value

    def kill(self) -> None:
        if self._h:
            ctypes.windll.kernel32.TerminateProcess(wt.HANDLE(self._h), 1)


def start_as_user(command_line: str, cwd: str) -> UserProcess | None:
    """A program without a window, with the desktop shell's (non-admin) token, at low priority. None if it didn't start."""
    pi = _start_with_shell_token(command_line, cwd, 0x08000000 | 0x00004000)      # CREATE_NO_WINDOW | BELOW_NORMAL_PRIORITY
    return UserProcess(pi.hProcess) if pi else None


def run_as_user(command_line: str) -> bool:
    """Start a program with the desktop shell's (non-admin) token. True if it started."""
    pi = _start_with_shell_token(command_line)
    if pi:
        ctypes.windll.kernel32.CloseHandle(wt.HANDLE(pi.hProcess))
    return bool(pi)


def _start_with_shell_token(command_line: str, cwd: str | None = None, flags: int = 0):
    user32, k32, adv = ctypes.windll.user32, ctypes.windll.kernel32, ctypes.windll.advapi32
    k32.OpenProcess.restype = wt.HANDLE
    hwnd = user32.GetShellWindow()
    if not hwnd:
        return None
    pid = wt.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    proc = k32.OpenProcess(0x1000, False, pid.value)           # PROCESS_QUERY_LIMITED_INFORMATION
    if not proc:
        return None
    tok, dup = wt.HANDLE(), wt.HANDLE()
    try:
        if not adv.OpenProcessToken(wt.HANDLE(proc), 0x0002, ctypes.byref(tok)):   # TOKEN_DUPLICATE
            return None
        # TOKEN_QUERY | TOKEN_DUPLICATE | TOKEN_ASSIGN_PRIMARY | TOKEN_ADJUST_DEFAULT | TOKEN_ADJUST_SESSIONID
        if not adv.DuplicateTokenEx(tok, 0x0008 | 0x0002 | 0x0001 | 0x0080 | 0x0100, None, 2, 1, ctypes.byref(dup)):
            return None
        si, pi = _STARTUPINFO(), _PROCESS_INFORMATION()
        si.cb = ctypes.sizeof(si)
        buf = ctypes.create_unicode_buffer(command_line)
        if not adv.CreateProcessWithTokenW(dup, 0, None, buf, flags, None, cwd, ctypes.byref(si), ctypes.byref(pi)):
            return None
        k32.CloseHandle(wt.HANDLE(pi.hThread))
        return pi
    finally:
        for h in (dup, tok):
            if h:
                k32.CloseHandle(h)
        k32.CloseHandle(wt.HANDLE(proc))


def open_url(url: str, browser: str = ""):
    """Open url in the chosen browser (an exe path from installed()), or the default one when browser is empty
    or no longer installed. Always as the normal user, never as administrator."""
    if browser and os.path.isfile(browser):
        try:
            if is_admin():
                started = run_as_user(f'"{browser}" "{url}"')
            else:
                started = bool(subprocess.Popen([browser, url]))
            if started:
                return
        except OSError:
            pass
        log.warning("couldn't start %s - opening the default browser instead", browser)
    if is_admin():
        try:
            subprocess.Popen(["explorer.exe", url])  # explorer hands it to the regular, non-elevated shell
            return
        except OSError:
            pass
    webbrowser.open(url)
