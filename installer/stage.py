"""Assemble dist/EaselApp: a signed Python runtime + only the libraries Easel needs + Easel's code.

Like Folio, Easel is started by the official, signed pythonw.exe rather than a freshly built .exe,
because Windows Smart App Control blocks unsigned executables it hasn't seen before.

Run with the project's venv:  .venv\\Scripts\\python installer\\stage.py
"""
import compileall
import fnmatch
import os
import shutil
import sys
import sysconfig

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "dist", "EaselApp")
BASE = sys.base_prefix                       # the installed CPython (signed by the PSF)
SITE = sysconfig.get_paths()["purelib"]      # the venv's site-packages

RUNTIME_FILES = ["python.exe", "pythonw.exe", "python3.dll", f"python{sys.version_info[0]}{sys.version_info[1]}.dll",
                 "vcruntime140.dll", "vcruntime140_1.dll", "LICENSE.txt"]
LIB_SKIP_DIRS = {"site-packages", "test", "tests", "idlelib", "tkinter", "turtledemo", "ensurepip",
                 "__pycache__", "lib2to3", "pydoc_data", "venv"}
DLLS_SKIP = ["_tkinter*", "tcl*", "tk*", "*_test*", "_testcapi*", "_testinternalcapi*", "_testmultiphase*",
             "_testbuffer*", "_testclinic*", "_testimportmultiple*", "_testlimitedcapi*", "_testsinglephase*",
             "_ctypes_test*", "xxlimited*", "xxsubtype*"]

PYSIDE_FILES = [
    "__init__.py", "_config.py", "_git_pyside_version.py", "pyside6.abi3.dll",
    "QtCore.pyd", "QtGui.pyd", "QtWidgets.pyd",
    "Qt6Core.dll", "Qt6Gui.dll", "Qt6Widgets.dll",
    "msvcp140.dll", "msvcp140_1.dll", "msvcp140_2.dll", "msvcp140_codecvt_ids.dll",
    "vcruntime140.dll", "vcruntime140_1.dll", "concrt140.dll",
]
PYSIDE_PLUGINS = {
    "platforms": ["qwindows.dll"],
    "styles": ["qmodernwindowsstyle.dll"],
    "imageformats": ["qgif.dll", "qico.dll", "qjpeg.dll", "qtiff.dll", "qwebp.dll", "qicns.dll", "qtga.dll",
                     "qwbmp.dll"],
}
APP_FILES = ["easel_main.py", "easel.ico", "LICENSE", "THIRD-PARTY-NOTICES.md"]
# Bump when the bundled runtime changes in a way the version numbers don't show. In-place update
# packages only install onto an identical runtime; otherwise the updater falls back to the full installer.
RUNTIME_REV = "1"


def copytree(src, dst, skip_dirs=(), skip_files=()):
    for dirpath, dirnames, filenames in os.walk(src):
        dirnames[:] = [d for d in dirnames if d not in skip_dirs]
        rel = os.path.relpath(dirpath, src)
        target = os.path.join(dst, rel)
        os.makedirs(target, exist_ok=True)
        for f in filenames:
            if any(fnmatch.fnmatch(f, pat) for pat in skip_files) or f.endswith((".pyc", ".pyi", ".lib")):
                continue
            shutil.copy2(os.path.join(dirpath, f), os.path.join(target, f))


def main():
    if os.path.exists(OUT):
        shutil.rmtree(OUT)
    rt = os.path.join(OUT, "runtime")
    os.makedirs(rt)
    # --- signed Python runtime
    for f in RUNTIME_FILES:
        if os.path.exists(os.path.join(BASE, f)):
            shutil.copy2(os.path.join(BASE, f), rt)
    copytree(os.path.join(BASE, "DLLs"), os.path.join(rt, "DLLs"), skip_files=DLLS_SKIP)
    copytree(os.path.join(BASE, "Lib"), os.path.join(rt, "Lib"), skip_dirs=LIB_SKIP_DIRS)
    sp = os.path.join(rt, "Lib", "site-packages")
    os.makedirs(sp)
    # --- PySide6 (only the modules Easel uses)
    src = os.path.join(SITE, "PySide6")
    dst = os.path.join(sp, "PySide6")
    os.makedirs(dst)
    for f in PYSIDE_FILES:
        if os.path.exists(os.path.join(src, f)):
            shutil.copy2(os.path.join(src, f), dst)
    for sub, files in PYSIDE_PLUGINS.items():
        os.makedirs(os.path.join(dst, "plugins", sub))
        for f in files:
            if os.path.exists(os.path.join(src, "plugins", sub, f)):
                shutil.copy2(os.path.join(src, "plugins", sub, f), os.path.join(dst, "plugins", sub))
    copytree(os.path.join(SITE, "shiboken6"), os.path.join(sp, "shiboken6"), skip_dirs={"__pycache__"})
    # --- NumPy (and its bundled OpenBLAS DLLs)
    for name in ("numpy", "numpy.libs"):
        if os.path.isdir(os.path.join(SITE, name)):
            copytree(os.path.join(SITE, name), os.path.join(sp, name), skip_dirs={"__pycache__", "tests", "f2py",
                                                                                 "_pyinstaller", "typing"})
    # --- Easel itself
    app = os.path.join(OUT, "app")
    copytree(os.path.join(ROOT, "easel"), os.path.join(app, "easel"), skip_dirs={"__pycache__"})
    for f in APP_FILES:
        if os.path.exists(os.path.join(ROOT, f)):
            shutil.copy2(os.path.join(ROOT, f), app)
    with open(os.path.join(rt, "RUNTIME_REV"), "w") as f:
        f.write(RUNTIME_REV)
    # Precompile: Program Files isn't writable for normal users, so Python couldn't cache .pyc files there.
    compileall.compile_dir(OUT, quiet=1, workers=0)
    total = sum(os.path.getsize(os.path.join(d, f)) for d, _, fs in os.walk(OUT) for f in fs)
    print(f"Staged {OUT}  ({total / 1024 / 1024:.0f} MB)")
    make_update_package(app)


def make_update_package(app):
    """Builds dist/Easel-Update-<v>.zip (the app folder) and dist/update.json describing it."""
    import hashlib
    import json
    import platform
    import re
    import zipfile
    import numpy
    import PySide6
    sys.path.insert(0, ROOT)
    from easel.updater import runtime_id
    version = re.search(r'APP_VERSION = "([^"]+)"',
                        open(os.path.join(ROOT, "easel", "__init__.py"), encoding="utf-8").read()).group(1)
    runtime = runtime_id(platform.python_version(), PySide6.__version__, numpy.__version__, RUNTIME_REV)
    dist = os.path.dirname(OUT)
    for old in os.listdir(dist):
        if old.startswith("Easel-Update-") and old.endswith(".zip"):
            os.remove(os.path.join(dist, old))
    zpath = os.path.join(dist, f"Easel-Update-{version}.zip")
    with zipfile.ZipFile(zpath, "w", zipfile.ZIP_DEFLATED) as z:
        for d, _, names in os.walk(app):
            for f in sorted(names):
                full = os.path.join(d, f)
                z.write(full, "app/" + os.path.relpath(full, app).replace(os.sep, "/"))
    h = hashlib.sha256()
    with open(zpath, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    with open(os.path.join(dist, "update.json"), "w", encoding="utf-8") as f:
        json.dump({"version": version, "runtime": runtime, "zip": os.path.basename(zpath),
                   "sha256": h.hexdigest()}, f, indent=2)
    print(f"Update package: {os.path.getsize(zpath) / 1024:.0f} KB for runtime {runtime}")


if __name__ == "__main__":
    main()
