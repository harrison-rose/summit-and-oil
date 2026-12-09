"""Deleting from the review page: files and folders go to the Windows Recycle Bin, not straight off the disk,
so a mis-click can be restored (open the Recycle Bin, right-click, Restore)."""
from __future__ import annotations

from pathlib import Path

from send2trash import send2trash


def recycle(*paths: Path) -> int:
    """Send each existing file or folder to the Recycle Bin. Returns how many were sent."""
    sent = 0
    for p in paths:
        if p is not None and Path(p).exists():
            send2trash(str(Path(p).resolve()))
            sent += 1
    return sent
