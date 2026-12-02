"""Real in-place update: run the installed update helper against a temporary copy of the staged app.

Needs dist/EaselApp and dist/update.json (run installer/stage.py first). Never touches a real installation.
Usage: python tests/update_apply_test.py [output_dir]
"""
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.normpath(os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else tempfile.mkdtemp()))
os.makedirs(OUT, exist_ok=True)
results = []


def check(name, cond, detail=""):
    results.append((name, bool(cond), detail))
    print(("PASS " if cond else "FAIL ") + name + (f"  [{detail}]" if detail else ""))


def easel_pids(root):
    """pids of pythonw processes running from this root (via PowerShell)."""
    root = os.path.normpath(root)
    out = subprocess.run(["powershell", "-NoProfile", "-Command",
                          f"Get-Process pythonw -ErrorAction SilentlyContinue | Where-Object {{ $_.Path -like "
                          f"'{root}*' }} | ForEach-Object {{ $_.Id }}"], capture_output=True, text=True).stdout
    return [int(x) for x in out.split()]


def repackage(src_zip, version, path):
    """The staged update package with APP_VERSION changed, as a stand-in for a newer release."""
    with zipfile.ZipFile(src_zip) as zin, zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zout:
        for item in zin.infolist():
            data = zin.read(item)
            if item.filename == "app/easel/__init__.py":
                data = re.sub(rb'APP_VERSION = "[^"]+"', f'APP_VERSION = "{version}"'.encode(), data)
            elif item.filename.endswith(".pyc"):
                continue  # stale bytecode for the edited file would win otherwise
            zout.writestr(item, data)
    return hashlib.sha256(open(path, "rb").read()).hexdigest()


def version_in(inst):
    return re.search(r'APP_VERSION = "([^"]+)"',
                     open(os.path.join(inst, "app", "easel", "__init__.py"), encoding="utf-8").read()).group(1)


def main():
    staged = os.path.join(ROOT, "dist", "EaselApp")
    manifest = os.path.join(ROOT, "dist", "update.json")
    if not (os.path.isdir(staged) and os.path.exists(manifest)):
        print("run installer/stage.py first")
        return 1
    m = json.load(open(manifest))
    built_zip = os.path.join(ROOT, "dist", m["zip"])
    check("update.json matches its package", hashlib.sha256(open(built_zip, "rb").read()).hexdigest() == m["sha256"])
    with zipfile.ZipFile(built_zip) as z:
        names = z.namelist()
    check("package holds the app folder only", "app/easel_main.py" in names and "app/easel/update_helper.py" in names
          and not any(n.startswith("runtime/") for n in names))
    check("package is small", os.path.getsize(built_zip) < 3 * 1024 * 1024, f"{os.path.getsize(built_zip) // 1024} KB")

    inst = os.path.join(OUT, "EaselInstall")
    shutil.rmtree(inst, ignore_errors=True)
    shutil.copytree(staged, inst)
    open(os.path.join(inst, "unins000.exe"), "wb").close()  # marks it as an installation
    pyw = os.path.join(inst, "runtime", "pythonw.exe")
    env = dict(os.environ, EASEL_SETTINGS=os.path.join(OUT, "apply-settings.ini"),
               EASEL_UPDATE_URL="http://127.0.0.1:9/none")  # no real update checks from the test copy
    env.pop("EASEL_NO_RELAUNCH", None)

    # the installed app itself must see the runtime the package was built for
    r = subprocess.run([os.path.join(inst, "runtime", "python.exe"), "-E", "-s", "-c",
                        "import sys; sys.path.insert(0, r'%s'); from easel.updater import local_runtime_id; "
                        "print(local_runtime_id())" % os.path.join(inst, "app")],
                       capture_output=True, text=True, env=env)
    check("installed runtime matches update.json", r.stdout.strip() == m["runtime"], f"{r.stdout.strip()} vs {m['runtime']}")

    pkg = os.path.join(OUT, "Easel-Update-9.9.9.zip")
    sha = repackage(built_zip, "9.9.9", pkg)

    # 1) Easel running; the helper must wait for it, then swap the code and restart Easel
    subprocess.Popen([pyw, "-E", "-s", os.path.join(inst, "app", "easel_main.py")], env=env,
                     cwd=os.path.join(inst, "app"))
    time.sleep(5)
    pids = easel_pids(inst)
    check("installed copy running", pids, str(pids))
    helper = subprocess.Popen([pyw, "-E", "-s", os.path.join(inst, "app", "easel", "update_helper.py"),
                               "--zip", pkg, "--sha256", sha, "--root", inst, "--version", "9.9.9",
                               "--pid", str(pids[0] if pids else 0)], env=env, cwd=OUT)
    time.sleep(2)
    check("helper waits while Easel is open", helper.poll() is None and version_in(inst) != "9.9.9")
    for pid in pids:  # Easel closing itself for the update
        subprocess.run(["taskkill", "/PID", str(pid), "/F"], capture_output=True)
    helper.wait(60)
    check("helper finished OK", helper.returncode == 0, str(helper.returncode))
    check("app code replaced with new version", version_in(inst) == "9.9.9")
    check("runtime untouched", os.path.exists(pyw))
    check("no leftovers", not os.path.exists(os.path.join(inst, "app.old")) and
          not os.path.exists(os.path.join(inst, "app.new")))
    check("package deleted after success", not os.path.exists(pkg))
    time.sleep(5)
    new = easel_pids(inst)
    check("Easel restarted after update", new and not set(new) & set(pids), str(new))
    for pid in new:
        subprocess.run(["taskkill", "/PID", str(pid), "/F"], capture_output=True)
    time.sleep(1)

    # 2) a tampered package is refused and nothing changes
    pkg2 = os.path.join(OUT, "Easel-Update-9.9.10.zip")
    repackage(built_zip, "9.9.10", pkg2)
    # (the helper shows an error box on failure; run the apply step directly so the test isn't blocked)
    r = subprocess.run([pyw, "-E", "-s", "-c",
                        "import sys; sys.path.insert(0, r'%s'); import update_helper as h; "
                        "h.apply(r'%s', '%s', r'%s', '9.9.10')" % (os.path.join(inst, "app", "easel"), pkg2,
                                                                     "0" * 64, inst)],
                       env=dict(env, EASEL_NO_RELAUNCH="1"), capture_output=True, text=True)
    check("tampered package refused", r.returncode != 0 and "integrity" in r.stderr, r.stderr.strip()[-90:])
    check("nothing changed after refusal", version_in(inst) == "9.9.9")

    shutil.rmtree(inst, ignore_errors=True)
    fails = [x for x in results if not x[1]]
    print(f"\n{len(results) - len(fails)}/{len(results)} checks passed")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
