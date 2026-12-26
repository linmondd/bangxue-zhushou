"""Build a native archive (Windows/macOS .zip, Linux .tar.gz) with the current Python and PyInstaller."""
from pathlib import Path
import platform
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "build" / "desktop"
DEST = ROOT / "delivery"


def windows_arch():
    machine = platform.machine().lower()
    if machine in ("amd64", "x86_64", "x86-64"):
        return "x64"
    if machine in ("arm64", "aarch64"):
        return "arm64"
    return machine or "x64"


def archive_path():
    if sys.platform == "darwin":
        return DEST / f"Bangxue-macOS-{platform.machine()}.zip"
    if sys.platform == "win32":
        return DEST / f"Bangxue-Windows-{windows_arch()}.zip"
    return DEST / "Bangxue-Linux.tar.gz"


def _clean_previous(archive):
    DEST.mkdir(parents=True, exist_ok=True)
    if OUT.exists():
        shutil.rmtree(OUT)
    pattern = {".zip": "Bangxue-*.zip"}.get(archive.suffix, "Bangxue-Linux*.tar.gz")
    for old in DEST.glob(pattern):
        if old.is_file():
            old.unlink()


def main():
    name = "帮学助手"
    archive = archive_path()
    _clean_previous(archive)
    args = [sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean",
            "--name", name, "--windowed", "--onedir", "--paths", str(ROOT),
            "--collect-data", "bangxue", "--collect-all", "playwright",
            "--exclude-module", "mcp", "--osx-bundle-identifier", "com.linmondd.bangxue",
            "--distpath", str(OUT), "--workpath", str(OUT.parent / "pyinstaller"),
            "--specpath", str(OUT.parent)]
    subprocess.run([*args, str(ROOT / "packaging" / "desktop.py")], cwd=ROOT, check=True)
    if sys.platform == "darwin":
        app = OUT / (name + ".app")
        subprocess.run(["codesign", "--force", "--deep", "--sign", "-", str(app)], check=True)
        subprocess.run(["ditto", "-c", "-k", "--sequesterRsrc", "--keepParent",
                        str(app), str(archive)], check=True)
    elif sys.platform == "win32":
        shutil.make_archive(str(archive.with_suffix("")), "zip", OUT, name)
    else:
        shutil.make_archive(str(DEST / "Bangxue-Linux"), "gztar", OUT, name)
    return archive


if __name__ == "__main__":
    main()
