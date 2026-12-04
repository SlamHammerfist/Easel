"""Updater tests against a local fake GitHub (no internet, never runs a real installer).

Usage: python tests/updater_test.py [output_dir]
"""
import hashlib
import http.server
import json
import os
import sys
import tempfile
import threading
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
OUT = sys.argv[1] if len(sys.argv) > 1 else tempfile.mkdtemp()
os.makedirs(OUT, exist_ok=True)
os.environ["EASEL_SETTINGS"] = os.path.join(OUT, "settings.ini")  # never touch real settings
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication, QMessageBox

results = []


def check(name, cond, detail=""):
    results.append((name, bool(cond), detail))
    print(("PASS " if cond else "FAIL ") + name + (f"  [{detail}]" if detail else ""))


PAYLOAD = os.urandom(3 * 1024 * 1024 + 123)  # stands in for the installer
ZIP = os.urandom(200_000)  # stands in for the update package
STATE = {"version": "9.9.9", "checksum": hashlib.sha256(PAYLOAD).hexdigest(), "with_checksum": True,
         "with_package": False, "runtime": None, "zip_sha": hashlib.sha256(ZIP).hexdigest(), "api_hits": 0}


class Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, body, ctype="application/octet-stream", code=200):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        base = f"http://127.0.0.1:{self.server.server_port}"
        v = STATE["version"]
        name = f"Easel-Setup-{v}.exe"
        if self.path == "/quick/update.json":
            self._send(json.dumps({"version": STATE.get("quick_version") or v}).encode(), "application/json")
        elif self.path == "/releases/latest":
            STATE["api_hits"] += 1
            assets = [{"name": name, "size": len(PAYLOAD), "browser_download_url": f"{base}/dl/{name}"}]
            if STATE["with_checksum"]:
                assets.append({"name": name + ".sha256", "size": 90, "browser_download_url": f"{base}/dl/{name}.sha256"})
            if STATE["with_package"]:
                assets.append({"name": "update.json", "size": 1, "browser_download_url": f"{base}/dl/update.json"})
                assets.append({"name": f"Easel-Update-{v}.zip", "size": len(ZIP),
                               "browser_download_url": f"{base}/dl/Easel-Update-{v}.zip"})
            body = json.dumps({"tag_name": f"v{v}", "body": "## What's new\n- Faster brushes",
                               "html_url": f"{base}/release", "assets": assets}).encode()
            self._send(body, "application/json")
        elif self.path == f"/dl/{name}":
            self._send(PAYLOAD)
        elif self.path == "/dl/update.json":
            self._send(json.dumps({"version": v, "runtime": STATE["runtime"], "zip": f"Easel-Update-{v}.zip",
                                   "sha256": STATE["zip_sha"]}).encode(), "application/json")
        elif self.path == f"/dl/Easel-Update-{v}.zip":
            self._send(ZIP)
        elif self.path == f"/dl/{name}.sha256":
            self._send(f"{STATE['checksum']}  {name}\n".encode(), "text/plain")
        else:
            self._send(b"not found", "text/plain", 404)


def wait_for(cond, timeout=20):
    end = time.time() + timeout
    while time.time() < end:
        QApplication.processEvents()
        if cond():
            return True
        time.sleep(0.02)
    return False


def main():
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_port}"
    os.environ["EASEL_UPDATE_URL"] = base + "/releases/latest"

    from easel import updater as U
    app = QApplication(sys.argv[:1])

    # ---- versions
    check("parse v1.2.10", U.parse_version("v1.2.10") == (1, 2, 10))
    check("1.10.0 newer than 1.9.9", U.is_newer("1.10.0", "1.9.9"))
    check("1.3 equals 1.3.0 (not newer)", not U.is_newer("1.3", "1.3.0"))
    check("older not newer", not U.is_newer("v1.2.1", "1.3.0"))
    check("garbage tag ignored", not U.is_newer("nightly", "1.3.0"))
    check("runtime id names python, Qt and NumPy", all(k in U.local_runtime_id() for k in ("python", "pyside", "numpy")))

    # ---- release info
    info = U.fetch_latest()
    check("reads release", info.version == "9.9.9" and info.asset_name == "Easel-Setup-9.9.9.exe"
          and info.checksum_url and "Faster brushes" in info.notes)
    check("Program Files install -> /ALLUSERS", U.install_scope_flag(r"C:\Program Files\Easel") == "/ALLUSERS")
    check("per-user install -> /CURRENTUSER",
          U.install_scope_flag(os.path.expandvars(r"%LOCALAPPDATA%\Programs\Easel")) == "/CURRENTUSER")
    check("running from source isn't treated as installed", U.install_root() is None)

    # ---- checker signals
    got = {}
    c = U.UpdateChecker()
    c.found.connect(lambda i: got.__setitem__("found", i))
    c.up_to_date.connect(lambda v: got.__setitem__("none", v))
    c.failed.connect(lambda m: got.__setitem__("failed", m))
    c.downloaded.connect(lambda r: (got.__setitem__("path", r[1]), got.__setitem__("kind", r[0])))
    c.download_failed.connect(lambda m: got.__setitem__("dlfail", m))
    prog = []
    c.progress.connect(lambda d, t: prog.append((d, t)))
    c.check()
    check("newer release found", wait_for(lambda: "found" in got) and got["found"].version == "9.9.9")
    os.environ["EASEL_FAKE_VERSION"] = "9.9.9"
    c.check()
    check("same version -> up to date", wait_for(lambda: "none" in got))
    del os.environ["EASEL_FAKE_VERSION"]

    def fresh_download():
        for k in ("path", "kind", "dlfail"):
            got.pop(k, None)
        c.download(U.fetch_latest())
        wait_for(lambda: "path" in got or "dlfail" in got)

    c.download(got["found"])
    wait_for(lambda: "path" in got or "dlfail" in got)
    path = got.get("path")
    check("download verified + saved", path and open(path, "rb").read() == PAYLOAD, got.get("dlfail", ""))
    check("progress reported", prog and prog[-1][0] == len(PAYLOAD), str(prog[-1] if prog else None))
    check("no package published -> full installer", got.get("kind") == "installer")

    STATE["with_package"] = True
    STATE["runtime"] = U.local_runtime_id()
    fresh_download()
    check("matching runtime -> small in-place package", got.get("kind") == "package"
          and open(got["path"], "rb").read() == ZIP, got.get("dlfail", ""))
    STATE["runtime"] = "python9|pyside9|numpy9|rev9"
    fresh_download()
    check("different runtime -> full installer", got.get("kind") == "installer")
    STATE["runtime"] = U.local_runtime_id()
    STATE["zip_sha"] = "f" * 64
    fresh_download()
    check("tampered package rejected", "path" not in got and "checksum" in got.get("dlfail", ""), got.get("dlfail", ""))
    STATE["zip_sha"] = hashlib.sha256(ZIP).hexdigest()
    STATE["with_package"] = False

    STATE["checksum"] = "0" * 64
    fresh_download()
    check("tampered installer rejected", "path" not in got and "checksum" in got.get("dlfail", ""), got.get("dlfail", ""))
    check("rejected file deleted", not os.path.exists(path))
    STATE["checksum"] = hashlib.sha256(PAYLOAD).hexdigest()

    STATE["with_checksum"] = False
    fresh_download()
    check("release without checksum refused", "no checksum" in got.get("dlfail", ""), got.get("dlfail", ""))
    STATE["with_checksum"] = True

    os.environ["EASEL_UPDATE_URL"] = "http://127.0.0.1:9/releases/latest"  # nothing listens here
    got.pop("failed", None)
    c.check()
    check("offline -> friendly message", wait_for(lambda: "failed" in got) and "internet" in got["failed"],
          got.get("failed", ""))
    os.environ["EASEL_UPDATE_URL"] = base + "/releases/latest"

    # ---- the in-app flow
    import easel.app as A
    from easel import dialogs as D
    from easel.document import Document
    shown = []

    def fake_exec(self, choice):
        shown.append(self)
        self.choice = choice
        return True

    win = A.MainWindow()
    win.show()
    check("checks for updates periodically (every 6 hours)", win._update_timer.isActive()
          and win._update_timer.interval() == 6 * 3600 * 1000)

    D.UpdateDialog.exec = lambda self: fake_exec(self, "skip")
    win.check_for_updates(manual=False)
    check("update dialog shown", wait_for(lambda: shown) and "9.9.9" in shown[0].findChildren(A.QLabel)[0].text())
    check("'Skip This Version' remembered", win.settings.value("skip_version", "") == "9.9.9")
    shown.clear()
    win.st_hint.setText("")
    win.check_for_updates(manual=False)
    wait_for(lambda: "available" in win.st_hint.text(), 10)
    check("skipped version not shown again automatically", not shown)
    win.check_for_updates(manual=True)
    check("manual check still offers skipped version", wait_for(lambda: shown))

    shown.clear()
    win.settings.setValue("skip_version", "")
    win.settings.setValue("auto_update", False)
    win._auto_update_check()
    time.sleep(1)
    QApplication.processEvents()
    check("automatic checks off -> no check", not shown)
    win.settings.setValue("auto_update", True)
    D.UpdateDialog.exec = lambda self: fake_exec(self, "later")
    win.settings.setValue("reminded_at", 0)
    win._auto_update_check()
    check("automatic check offers the update", wait_for(lambda: shown, 10))
    check("successful check is recorded", time.time() - float(win.settings.value("last_update_check")) < 30)
    shown.clear()
    win.st_hint.setText("")
    win._auto_update_check()
    wait_for(lambda: "available" in win.st_hint.text(), 10)
    check("'Remind Me Later' not popped up again within 12 hours", not shown)
    win.settings.setValue("reminded_at", time.time() - 13 * 3600)
    win._auto_update_check()
    check("...but offered again after 12 hours", wait_for(lambda: shown, 10))

    from easel.log import log_path
    text = open(log_path(), encoding="utf-8").read()
    check("check results are logged", "Update check: 9.9.9 available" in text)

    # download + install: unsaved work is handled, the right launcher is used, the window closes
    doc = Document(64, 64)
    win.add_document(doc)
    doc.add_layer()   # unsaved change
    launched = []
    A.launch_installer = lambda p, root: launched.append((p, U.install_scope_flag(root)))
    A.launch_app_update = lambda p, sha, root, ver: launched.append((p, "package", sha, ver))
    A.install_root = lambda: r"C:\Program Files\Easel"
    D.UpdateDialog.exec = lambda self: fake_exec(self, "install")

    QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.Cancel)
    QMessageBox.information = staticmethod(lambda *a, **k: QMessageBox.Ok)
    win.check_for_updates(manual=True)
    wait_for(lambda: False, 4)
    check("cancel at the save prompt postpones the update", not launched and win.isVisible())

    QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.Discard)
    win.check_for_updates(manual=True)
    check("installer launched after verified download", wait_for(lambda: launched, 30)
          and open(launched[0][0], "rb").read() == PAYLOAD)
    check("keeps the all-users install", launched and launched[0][1] == "/ALLUSERS")
    check("Easel closes for the update", wait_for(lambda: not win.isVisible(), 5))

    STATE["with_package"] = True
    launched.clear()
    win = A.MainWindow()
    win.show()
    win.check_for_updates(manual=True)
    check("in-place update helper launched", wait_for(lambda: launched, 30) and launched[0][1] == "package"
          and launched[0][2] == hashlib.sha256(ZIP).hexdigest() and launched[0][3] == "9.9.9")
    STATE["with_package"] = False

    # quick check: up to date costs no API request; the API is used only when there's an update
    os.environ["EASEL_UPDATE_QUICK_URL"] = base + "/quick/update.json"
    q = {}
    qc = U.UpdateChecker()
    qc.found.connect(lambda i: q.__setitem__("found", i))
    qc.up_to_date.connect(lambda v: q.__setitem__("none", v))
    qc.failed.connect(lambda m: q.__setitem__("failed", m))
    os.environ["EASEL_FAKE_VERSION"] = "9.9.9"
    STATE["api_hits"] = 0
    qc.check()
    check("up to date via the quick check, with no API request",
          wait_for(lambda: q) and "none" in q and STATE["api_hits"] == 0, f"{q}, api hits {STATE['api_hits']}")
    del os.environ["EASEL_FAKE_VERSION"]
    q.clear()
    qc.check()
    check("newer version -> one API request for the details", wait_for(lambda: q) and "found" in q
          and STATE["api_hits"] == 1, f"{list(q)}, api hits {STATE['api_hits']}")
    # just after a release, GitHub's "latest" link can still give the old version: a check you ask for asks the API
    os.environ["EASEL_FAKE_VERSION"] = "9.9.8"
    STATE["quick_version"] = "9.9.8"
    q.clear()
    qc.check()
    check("an automatic check trusts the quick check", wait_for(lambda: q) and "none" in q and STATE["api_hits"] == 1,
          f"{list(q)}, api hits {STATE['api_hits']}")
    q.clear()
    qc.check(thorough=True)
    check("a check you ask for confirms it with the API, and finds the new version",
          wait_for(lambda: q) and "found" in q and q["found"].version == STATE["version"] and STATE["api_hits"] == 2,
          f"{list(q)}, api hits {STATE['api_hits']}")
    STATE["version"], saved = "9.9.8", STATE["version"]
    q.clear()
    qc.check(thorough=True)
    check("and still says up to date when it is", wait_for(lambda: q) and "none" in q and STATE["api_hits"] == 3,
          f"{list(q)}, api hits {STATE['api_hits']}")
    STATE["version"] = saved
    STATE["quick_version"] = None
    del os.environ["EASEL_FAKE_VERSION"]
    STATE["api_hits"] = 1
    os.environ["EASEL_UPDATE_QUICK_URL"] = base + "/quick/missing.json"
    q.clear()
    qc.check()
    check("quick check unavailable -> falls back to the API", wait_for(lambda: q) and "found" in q
          and STATE["api_hits"] == 2, f"{list(q)}, api hits {STATE['api_hits']}")
    del os.environ["EASEL_UPDATE_QUICK_URL"]

    win._updating = True
    win.close()
    server.shutdown()
    fails = [r for r in results if not r[1]]
    print(f"\n{len(results) - len(fails)}/{len(results)} checks passed")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
