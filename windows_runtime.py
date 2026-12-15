"""Install the Windows package offline and keep user data outside its venv."""
from pathlib import Path
import os
import hashlib
import json
import shutil
import stat
import subprocess
import sys
import tempfile
import venv

SOURCE = Path(__file__).resolve().parent
RECORD = "pantry-files.json"


def hashes(root):
    result = {}
    for p in (root, *root.rglob("*")):
        if p.lstat().st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT:
            raise ValueError(f"Unexpected link: {p}")
        if p.is_file() and p != root/RECORD:
            result[p.relative_to(root).as_posix()] = hashlib.sha256(p.read_bytes()).hexdigest()
    return result


def checked(root):
    actual = hashes(root)
    manifest = root/RECORD
    if not manifest.is_file():
        raise ValueError(f"Not a managed SkillPantry environment: {root}")
    expected = json.loads(manifest.read_bytes())
    if "pantryctl.ps1" not in expected or "Scripts/python.exe" not in expected:
        raise ValueError(f"Invalid record: {manifest}")
    return actual, expected


def remove(root):
    actual, expected = checked(root)
    for name, digest in actual.items():
        if expected.get(name) == digest:
            (root/name).unlink()
        else:
            print(f"Kept / Сохранено: {root/name}")
    (root/RECORD).unlink()
    for folder in sorted(root.rglob("*"), reverse=True):
        if folder.is_dir() and not any(folder.iterdir()):
            folder.rmdir()
    if not any(root.iterdir()):
        root.rmdir()


def install(root):
    root.parent.mkdir(parents=True, exist_ok=True)
    updating = root.exists()
    if updating:
        actual, expected = checked(root)
        for name, digest in actual.items():
            if expected.get(name) != digest:
                raise ValueError(f"Back up modified file before updating / Сохраните изменённый файл отдельно: {root/name}")
    with tempfile.TemporaryDirectory(dir=root.parent, prefix="pantry-") as work:
        stage, previous = Path(work)/"venv", Path(work)/"previous"
        venv.EnvBuilder(with_pip=False, symlinks=False).create(stage)
        package = stage/"Lib/site-packages/skillpantry"
        (package/"catalog").mkdir(parents=True)
        for pattern in ("*.py", "catalog/*.toml"):
            for p in (SOURCE/"skillpantry").glob(pattern):
                shutil.copyfile(p, package/p.relative_to(SOURCE/"skillpantry"))
        for name in ("pantryctl.ps1", "windows_runtime.py", "LICENSE", "NOTICE.txt"):
            shutil.copyfile(SOURCE/name, stage/name)
        def verify(folder):
            for flag in ("--version", "validate"):
                subprocess.run([folder/"Scripts/python.exe","-I","-B","-X","utf8","-m","skillpantry",flag],
                               check=True, stdout=subprocess.DEVNULL,
                               env=dict(os.environ, SKILLPANTRY_HOME=str(Path(work)/"data"),
                                        SKILLPANTRY_CATALOG=str(folder/"Lib/site-packages/skillpantry/catalog"),
                                        SKILLPANTRY_USER_CATALOG=str(Path(work)/"empty")))
        verify(stage)
        (stage/RECORD).write_text(json.dumps(hashes(stage)), encoding="utf8")
        if updating:
            root.rename(previous)
        try:
            stage.rename(root)
            verify(root)
        except Exception:
            if not stage.exists():
                root.rename(stage)
            if updating:
                previous.rename(root)
            raise


if __name__ == "__main__":
    action, directory = sys.argv[1:]
    {"install": install, "remove": remove}[action](Path(directory).absolute()/"venv")
