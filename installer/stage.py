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
    # Precompile: Program Files isn't writable for normal users, so Python couldn't cache .pyc files there.
    compileall.compile_dir(OUT, quiet=1, workers=0)
    total = sum(os.path.getsize(os.path.join(d, f)) for d, _, fs in os.walk(OUT) for f in fs)
    print(f"Staged {OUT}  ({total / 1024 / 1024:.0f} MB)")


if __name__ == "__main__":
    main()
