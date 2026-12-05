"""Check GitHub Releases for a newer Easel and install it.

A release carries:
    Easel-Update-<version>.zip          Easel's app folder (small in-place update)
    update.json                         {"version", "runtime", "zip", "sha256"} for that package
    Easel-Setup-<version>.exe           the full installer (new installs, or a changed runtime)
    Easel-Setup-<version>.exe.sha256    its SHA-256 checksum ("<hex>  <filename>")

In-place updates are applied by easel/update_helper.py running on Easel's own signed Python, so no
new executable has to be started (Windows Smart App Control blocks unknown, unsigned programs).
Nothing is installed unless its SHA-256 matches the published value.
"""
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import urllib.error
import urllib.request

from PySide6.QtCore import QObject, Signal

from . import APP_VERSION, UPDATE_REPO

USER_AGENT = f"Easel-Updater/{APP_VERSION}"
MAX_JSON = 4 << 20             # release details and update.json are a few KB
MAX_DOWNLOAD = 1 << 30         # the installer is about 40 MB; refuse to fill the disk


def _allowed(url):
    """Updates only come over HTTPS (plain HTTP only to this computer, for tests)."""
    from urllib.parse import urlsplit
    u = urlsplit(url or "")
    return u.scheme == "https" or (u.scheme == "http" and (u.hostname or "") in ("127.0.0.1", "localhost", "::1"))


class _SafeRedirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not _allowed(newurl):
            raise urllib.error.URLError("the update server redirected to an address that isn't secure")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


_opener = urllib.request.build_opener(_SafeRedirects)


def api_url():
    # EASEL_UPDATE_URL lets tests point the updater at a local server.
    return os.environ.get("EASEL_UPDATE_URL") or f"https://api.github.com/repos/{UPDATE_REPO}/releases/latest"


def current_version():
    return os.environ.get("EASEL_FAKE_VERSION") or APP_VERSION  # override is for testing only


def runtime_id(python_version, pyside_version, numpy_version, rev):
    return f"python{python_version}|pyside{pyside_version}|numpy{numpy_version}|rev{rev}"


def local_runtime_id():
    """Identifies the bundled runtime; an update package only fits an identical runtime."""
    import platform
    import numpy
    import PySide6
    rev = "1"
    try:
        with open(os.path.join(os.path.dirname(os.path.abspath(sys.executable)), "RUNTIME_REV")) as f:
            rev = f.read().strip() or "1"
    except OSError:
        pass
    return runtime_id(platform.python_version(), PySide6.__version__, numpy.__version__, rev)


def parse_version(text):
    """'v1.2.10' -> (1, 2, 10). Anything after the numbers (e.g. '-beta') is ignored."""
    m = re.match(r"\s*[vV]?(\d+(?:\.\d+)*)", text or "")
    if not m:
        return ()
    parts = [int(p) for p in m.group(1).split(".")]
    while len(parts) < 3:
        parts.append(0)
    return tuple(parts)


def is_newer(latest, current):
    a, b = parse_version(latest), parse_version(current)
    return bool(a) and a > b


class UpdateInfo:
    def __init__(self, version, notes, page_url, asset_name, asset_url, asset_size, checksum_url,
                 manifest_url=None, zip_url=None):
        self.version = version
        self.notes = notes or ""
        self.page_url = page_url
        self.asset_name = asset_name
        self.asset_url = asset_url
        self.asset_size = asset_size
        self.checksum_url = checksum_url
        self.manifest_url = manifest_url
        self.zip_url = zip_url


def _get(url, timeout=15):
    if not _allowed(url):
        raise ValueError("Updates are only downloaded over a secure (HTTPS) connection.")
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/vnd.github+json"})
    return _opener.open(req, timeout=timeout)


def _read_json(r):
    data = r.read(MAX_JSON + 1)
    if len(data) > MAX_JSON:
        raise ValueError("The update server sent an unexpectedly large reply.")
    return json.loads(data.decode("utf-8"))


def quick_url():
    """The latest release's update.json. Served from GitHub's download servers, which (unlike the API)
    have no limit of 60 requests an hour, so it can be read at every start."""
    if os.environ.get("EASEL_UPDATE_QUICK_URL"):
        return os.environ["EASEL_UPDATE_QUICK_URL"]
    if os.environ.get("EASEL_UPDATE_URL"):
        return None  # tests that fake the API only
    return f"https://github.com/{UPDATE_REPO}/releases/latest/download/update.json"


def latest_version_quick():
    """Version of the latest release, or None if it can't be determined this way."""
    url = quick_url()
    if not url:
        return None
    with _get(url) as r:
        return (_read_json(r).get("version") or "").strip() or None


def fetch_latest(url=None):
    """Return UpdateInfo for the latest published release (raises on network/format errors)."""
    with _get(url or api_url()) as r:
        data = _read_json(r)
    tag = data.get("tag_name") or ""
    assets = data.get("assets") or []
    exe = next((a for a in assets if re.fullmatch(r"Easel-Setup-.*\.exe", a.get("name", ""))), None)
    chk = None
    if exe:
        chk = next((a for a in assets if a.get("name") == exe["name"] + ".sha256"), None)
    manifest = next((a for a in assets if a.get("name") == "update.json"), None)
    package = next((a for a in assets if re.fullmatch(r"Easel-Update-.*\.zip", a.get("name", ""))), None)
    return UpdateInfo(
        version=tag.lstrip("vV"),
        notes=data.get("body") or "",
        page_url=data.get("html_url") or "",
        asset_name=exe["name"] if exe else None,
        asset_url=exe["browser_download_url"] if exe else None,
        asset_size=exe.get("size", 0) if exe else 0,
        checksum_url=chk["browser_download_url"] if chk else None,
        manifest_url=manifest["browser_download_url"] if manifest else None,
        zip_url=package["browser_download_url"] if package else None,
    )


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def fetch_checksum(url):
    with _get(url) as r:
        text = r.read(4096).decode("utf-8", "replace")
    m = re.search(r"\b([0-9a-fA-F]{64})\b", text)
    if not m:
        raise ValueError("The published checksum file is not in the expected format.")
    return m.group(1).lower()


def download(url, dest, progress=None, cancelled=lambda: False):
    """Stream url to dest. progress(done, total). Returns False if cancelled."""
    tmp = dest + ".part"
    with _get(url, timeout=30) as r, open(tmp, "wb") as f:
        total = int(r.headers.get("Content-Length") or 0)
        done = 0
        too_big = total > MAX_DOWNLOAD
        while not too_big:
            if cancelled():
                break
            chunk = r.read(256 * 1024)
            if not chunk:
                break
            f.write(chunk)
            done += len(chunk)
            too_big = done > MAX_DOWNLOAD
            if progress:
                progress(done, total)
    if too_big:
        os.remove(tmp)
        raise RuntimeError("The download is far bigger than an Easel update, so it was stopped.")
    if cancelled():
        os.remove(tmp)
        return False
    os.replace(tmp, dest)
    return True


def install_root():
    """Folder Easel is installed in (contains unins000.exe), or None when running from source."""
    root = os.path.dirname(os.path.dirname(os.path.abspath(sys.executable)))
    if os.path.basename(os.path.dirname(os.path.abspath(sys.executable))).lower() == "runtime" and \
            os.path.exists(os.path.join(root, "unins000.exe")):
        return root
    return None


def install_scope_flag(root):
    """Keep the existing install type: all users (Program Files) or just this user."""
    pf = [os.path.normcase(os.environ.get(k, "")) for k in ("ProgramFiles", "ProgramFiles(x86)", "ProgramW6432")]
    r = os.path.normcase(root or "")
    return "/ALLUSERS" if any(p and r.startswith(p) for p in pf) else "/CURRENTUSER"


BLOCKED_HINT = ("Windows blocked the downloaded installer. This happens when Smart App Control is on, "
                "because the installer isn't code-signed. Download it from the release page instead, or "
                "install it on a PC where it's allowed.")


def _detached():
    return (subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP) if sys.platform == "win32" else 0


def launch_installer(path, root):
    """Run the full installer quietly; it closes Easel, updates it and starts it again."""
    args = [path, "/SILENT", "/NORESTART", "/CLOSEAPPLICATIONS", install_scope_flag(root)]
    try:
        subprocess.Popen(args, close_fds=True, creationflags=_detached())
    except OSError as e:
        if getattr(e, "winerror", None) == 4551 or "Application Control" in str(e):
            raise RuntimeError(BLOCKED_HINT) from e
        raise


def launch_app_update(zip_path, sha256, root, version):
    """Start the installed update helper on Easel's own signed Python; it waits for Easel to exit."""
    exe = os.path.join(root, "runtime", "pythonw.exe")
    helper = os.path.join(root, "app", "easel", "update_helper.py")
    if not (os.path.exists(exe) and os.path.exists(helper)):
        raise RuntimeError("This installation has no update helper. Install the update from the release page.")
    args = [exe, "-E", "-s", helper, "--zip", zip_path, "--sha256", sha256, "--root", root,
            "--version", version, "--pid", str(os.getpid())]
    subprocess.Popen(args, cwd=tempfile.gettempdir(), close_fds=True, creationflags=_detached())


class UpdateChecker(QObject):
    """Runs network work on a background thread and reports back on the UI thread."""
    found = Signal(object)        # UpdateInfo (newer than this version)
    up_to_date = Signal(str)      # latest version
    failed = Signal(str)
    progress = Signal(int, int)   # bytes done, total
    downloaded = Signal(object)   # ("package" | "installer", verified path, sha256, version)
    download_failed = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._cancel = False

    def check(self, thorough=False):
        """`thorough` (a check you asked for): an "up to date" from the quick check is confirmed with the API,
        since GitHub's "latest" link can lag a few minutes behind a new release."""
        def work():
            try:
                # cheap, unlimited check first; the API (rate limited) only when there's something new
                try:
                    quick = latest_version_quick()
                except Exception:
                    quick = None
                if quick and not is_newer(quick, current_version()):
                    if not thorough:
                        self.up_to_date.emit(quick)
                        return
                    try:
                        info = fetch_latest()
                    except Exception:
                        self.up_to_date.emit(quick)     # no second opinion (rate limited, say): trust the first
                        return
                else:
                    info = fetch_latest()
            except Exception as e:
                self.failed.emit(_friendly(e))
                return
            if is_newer(info.version, current_version()):
                self.found.emit(info)
            else:
                self.up_to_date.emit(info.version or current_version())
        threading.Thread(target=work, daemon=True).start()

    def cancel(self):
        self._cancel = True

    def download(self, info):
        self._cancel = False

        def work():
            try:
                plan = self._package_plan(info)
                if plan:
                    self._fetch(info, *plan, kind="package", name=f"Easel-Update-{info.version}.zip")
                    return
                if not info.asset_url:
                    raise RuntimeError("This release has no installer attached.")
                if not info.checksum_url:
                    raise RuntimeError("This release has no checksum, so it can't be verified. "
                                       "Download it from the release page instead.")
                self._fetch(info, info.asset_url, fetch_checksum(info.checksum_url), kind="installer",
                            name=os.path.basename(info.asset_name))
            except Exception as e:
                self.download_failed.emit(_friendly(e))
        threading.Thread(target=work, daemon=True).start()

    @staticmethod
    def _package_plan(info):
        """(zip_url, sha256) of the in-place package when it fits this runtime, else None."""
        if not (info.manifest_url and info.zip_url):
            return None
        with _get(info.manifest_url) as r:
            m = _read_json(r)
        if m.get("runtime") != local_runtime_id() or not re.fullmatch(r"[0-9a-fA-F]{64}", m.get("sha256", "")):
            return None
        return info.zip_url, m["sha256"].lower()

    def _fetch(self, info, url, expected, kind, name):
        folder = os.path.join(tempfile.gettempdir(), "Easel-update")
        os.makedirs(folder, exist_ok=True)
        dest = os.path.join(folder, name)
        ok = download(url, dest, lambda d, t: self.progress.emit(d, t), lambda: self._cancel)
        if not ok:
            self.download_failed.emit("")
            return
        if sha256_file(dest) != expected:
            os.remove(dest)
            what = "update" if kind == "package" else "installer"
            raise RuntimeError(f"The downloaded {what} doesn't match its published checksum, "
                               f"so it was deleted and not {'installed' if kind == 'package' else 'run'}.")
        self.downloaded.emit((kind, dest, expected, info.version))


def _friendly(e):
    if isinstance(e, urllib.error.HTTPError) and e.code == 404:
        return "No published release was found."
    if isinstance(e, urllib.error.URLError):
        return "Couldn't reach GitHub. Check your internet connection."
    return str(e) or e.__class__.__name__
