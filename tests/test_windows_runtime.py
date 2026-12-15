import os
from pathlib import Path
import shutil
import subprocess
import sys

import pytest


@pytest.mark.skipif(sys.platform != "win32", reason="Windows installer")
def test_independent_commands(tmp_path):
    source = tmp_path/"source"
    root = Path(__file__).resolve().parents[1]
    shutil.copytree(root/"skillpantry", source/"skillpantry")
    for name in ("windows_runtime.py","pantryctl.ps1","LICENSE","NOTICE.txt"):
        shutil.copyfile(root/name, source/name)
    app = tmp_path/"Моя программа"
    data = tmp_path/"data"
    data.mkdir()
    (data/"config.toml").write_text('# keep\n')
    env = dict(os.environ, SKILLPANTRY_APPDIR=str(app), SKILLPANTRY_HOME=str(data),
               LOCALAPPDATA=str(tmp_path), USERPROFILE=str(tmp_path), PYTHONPATH=str(tmp_path),
               SKILLPANTRY_BINDIR=str(app/"bin"))
    (tmp_path/"skillpantry.py").write_text("raise Exception('wrong import')")
    def run(*args, ok=True):
        result = subprocess.run(args,cwd=tmp_path,env=env,stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT,timeout=60)
        assert (result.returncode == 0) == ok, result.stdout.decode("utf8","replace")
        return result.stdout
    def ctl(*args, **kw):
        return run("cmd.exe","/d","/c",str(app/"bin/pantryctl.cmd"),*args,**kw)
    install = ["powershell.exe","-NoProfile","-ExecutionPolicy","Bypass","-File",
               str(source/"pantryctl.ps1"),"install","-Yes","-NoPath","-Python",sys.executable]
    run(*install)
    ctl("update","-Yes","-NoPath")
    (source/"skillpantry/__init__.py").write_text("raise Exception('bad update')")
    run(*install,ok=False)
    source.rename(tmp_path/"gone")
    for name in ("pantry","skillpantry"):
        assert b"skillpantry " in run("cmd.exe","/d","/c",str(app/"bin"/(name+".cmd")),"--version")
    assert b"python.exe" in ctl("paths")
    ctl("status")
    ctl("update","-NoPath",ok=False)
    ctl("uninstall","-NoPath","-Yes")
    assert not (app/"venv").exists() and not (app/"bin").exists()
    assert (data/"config.toml").read_text() == '# keep\n'
