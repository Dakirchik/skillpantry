from pathlib import Path
import os, subprocess, json, shutil, uuid
import pytest
pytest.importorskip("cryptography")
from skillpantry.cli import main as pantry

@pytest.fixture(autouse=True)
def setup(tmp_path,monkeypatch):
    monkeypatch.setenv("DAKIR_RELAY_PASSWORD","temporarytest012345")
    monkeypatch.setenv("SKILLPANTRY_HOME",str(tmp_path/"pantry"))
    for name in "a b disk usb".split():
        (tmp_path/name).mkdir()

def test_skill(tmp_path,monkeypatch):
    p=tmp_path
    f=p/"a/.agents/skills/demo/SKILL.md"
    f.parent.mkdir(parents=True)
    f.write_text("---\nname: demo\ndescription: Check demo\n---\nTest")
    def sync(pc,*args):
        return pantry(["cloud","--library",str(p/pc),"--store",str(p/"disk"),"--apply","--state",str(p/"state"),*args])
    assert sync("a")==0
    (p/"project").mkdir()
    dest=p/"project/.agents/skills/demo/SKILL.md"
    for answer in ["n","y"]:
        monkeypatch.setattr("builtins.input",lambda _:answer)
        assert sync("b","--project",str(p/"project"))==0
        assert dest.exists()==(answer=="y")
    assert dest.read_bytes()==f.read_bytes()
