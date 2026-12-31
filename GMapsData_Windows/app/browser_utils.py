"""Deteksi otomatis browser Google Chrome / Microsoft Edge bawaan sistem.

Memungkinkan GMapsData.exe dan mode Python langsung memakai browser yang sudah
terpasang di Windows/macOS/Linux (0 MB download, tanpa membundel Chromium).
"""

from __future__ import annotations

import os
import platform
import shutil
from pathlib import Path
from typing import Optional


def find_system_browser() -> Optional[tuple[str, str, Path]]:
    """Kembalikan (channel, label, path) jika Google Chrome atau Microsoft Edge terpasang."""
    system = platform.system()

    if system == "Windows":
        local_app = os.environ.get("LOCALAPPDATA", "")
        prog_files = os.environ.get("PROGRAMFILES", r"C:\Program Files")
        prog_x86 = os.environ.get("PROGRAMFILES(X86)", r"C:\Program Files (x86)")

        candidates: list[tuple[str, str, Path]] = []
        for base in (prog_files, prog_x86, local_app):
            if base:
                candidates.append(
                    (
                        "chrome",
                        "Google Chrome",
                        Path(base) / "Google" / "Chrome" / "Application" / "chrome.exe",
                    )
                )
        for base in (prog_x86, prog_files, local_app):
            if base:
                candidates.append(
                    (
                        "msedge",
                        "Microsoft Edge",
                        Path(base) / "Microsoft" / "Edge" / "Application" / "msedge.exe",
                    )
                )

        for channel, label, path in candidates:
            if path.is_file():
                return channel, label, path
        return None

    if system == "Darwin":
        mac_candidates = [
            (
                "chrome",
                "Google Chrome",
                Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"),
            ),
            (
                "msedge",
                "Microsoft Edge",
                Path("/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge"),
            ),
        ]
        for channel, label, path in mac_candidates:
            if path.is_file():
                return channel, label, path
        return None

    for channel, label, bins in (
        ("chrome", "Google Chrome", ("google-chrome", "google-chrome-stable")),
        ("msedge", "Microsoft Edge", ("microsoft-edge", "microsoft-edge-stable")),
    ):
        for bin_name in bins:
            found = shutil.which(bin_name)
            if found:
                return channel, label, Path(found)
    return None
