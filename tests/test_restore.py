import json
from pathlib import Path
import pytest
from skillpantry import restore as r


def storage(root, files):
    path = root/"DAKIR-Relay/v2/skills/main"
    for name,data in files.items():
        dest = path/"files"/name
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(data)
    index = {name:r.relay.revision(r.relay.digest(data),None) for name,data in files.items()}
    (path/"index.json").write_text(json.dumps(index),encoding="utf8")
    return path


def test_discovery(tmp_path):
    a,b = tmp_path/"Yandex.Disk",tmp_path/"usb"
    paths = [storage(root,{"demo":b"x"}) for root in (a,b)]
    assert r.discover([a,a/"DAKIR-Relay",tmp_path/"offline",b])==paths
    copy = r.Copy(paths[0])
    (paths[0]/"files/demo").write_bytes(b"edited")
    with pytest.raises(ValueError):
        copy.read("demo")
    with pytest.raises(ValueError):
        copy.separate(paths[0]/"files")


from skillpantry import device_menu as menu
from skillpantry.tui import Term
import io


def test_restore_global(tmp_path,monkeypatch):
    disk=tmp_path/"Yandex.Disk"
    storage(disk,{"alpha/SKILL.md":b"new","beta/SKILL.md":b"skip","alpha/info":b"info"})
    old = tmp_path/".agents/skills/alpha/SKILL.md"
    old.parent.mkdir(parents=True)
    old.write_bytes(b"old")
    monkeypatch.setattr(Path,"home",lambda:tmp_path)
    monkeypatch.setattr(menu,"CONFIG",tmp_path/"prefs/config.json")
    monkeypatch.setattr(r,"drives",lambda:[disk])
    for end in [["enter"],["down","down","enter","enter"]]:
        term=Term(keys=["enter","enter","space","enter","enter"]+end,out=io.StringIO(),size=(89,32))
        menu.restore_here(term,None,{})
        if len(end)==1:
            assert old.read_bytes()==b"old" and not menu.CONFIG.parent.exists()
    assert old.read_bytes()==b"new" and (old.parent/"info").read_bytes()==b"info"
    assert not (old.parent.parent/"beta").exists()
    assert next(menu.CONFIG.parent.rglob("SKILL.md")).read_bytes()==b"old"


def test_recheck_before_replace(tmp_path):
    path=storage(tmp_path/"disk",{"alpha/SKILL.md":b"new"})
    dest=tmp_path/"project"
    plan=r.Plan(r.Copy(path),dest,tmp_path/"state")
    plan.add("alpha/SKILL.md")
    p=dest/"alpha/SKILL.md"
    p.parent.mkdir(parents=True)
    p.write_bytes(b"concurrent")
    with pytest.raises(ValueError):
        plan.apply()
    assert p.read_bytes()==b"concurrent"
