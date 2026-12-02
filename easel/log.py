"""A small log file (update checks and errors), opened from Help > Open Log Folder."""
import os
import time

from PySide6.QtCore import QStandardPaths

LOG_LIMIT = 1024 * 1024


def data_dir():
    """Easel's own data folder. Follows EASEL_SETTINGS so tests stay isolated."""
    ini = os.environ.get("EASEL_SETTINGS")
    if ini:
        d = os.path.join(os.path.dirname(os.path.abspath(ini)), "easel-data")
    else:
        d = QStandardPaths.writableLocation(QStandardPaths.AppDataLocation)
    os.makedirs(d, exist_ok=True)
    return d


def log_dir():
    d = os.path.join(data_dir(), "logs")
    os.makedirs(d, exist_ok=True)
    return d


def log_path():
    return os.path.join(log_dir(), "easel.log")


def log(message):
    """Append a timestamped entry to the log (rotated at about 1 MB)."""
    try:
        path = log_path()
        if os.path.exists(path) and os.path.getsize(path) > LOG_LIMIT:
            os.replace(path, os.path.join(log_dir(), "easel.old.log"))
        with open(path, "a", encoding="utf-8") as f:
            f.write(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] {message.rstrip()}\n")
    except OSError:
        pass
