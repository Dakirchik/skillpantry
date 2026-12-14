import io
import json
from pathlib import Path
import pytest
from skillpantry import device_menu as menu, publish, relay
from skillpantry.tui import Term,strip_ansi
from types import SimpleNamespace


def setup(tmp_path,monkeypatch):
    state = tmp_path/"state"
    monkeypatch.setattr(menu,"CONFIG",state/"cfg.json")
    monkeypatch.setenv("SKILLPANTRY_HOME",str(tmp_path/"local"))
    monkeypatch.setattr(Path,"home",lambda:tmp_path)
    monkeypatch.delenv("CODEX_HOME",raising=False)
    disks = [tmp_path/"drive",tmp_path/"mirror"]
    for p in disks:
        p.mkdir()
    for folder,name in [(".agents","a"),(".codex","b"),(".claude","c")]:
        p=tmp_path/folder/"skills"/name
        p.mkdir(parents=True)
        (p/"SKILL.md").write_bytes(name.encode())
        (p/".env").write_bytes(b"excluded")
    return disks,dict(root=str(disks[0]),extra=[str(disks[1])])


def test_send_one_confirmation(tmp_path,monkeypatch):
    disks,cfg=setup(tmp_path,monkeypatch)
    def run(keys):
        t=Term(keys=keys,out=io.StringIO(),size=(121,29))
        menu.send_here(t,cfg)
        return strip_ansi(t.out.getvalue())
    text=run(["enter","esc"])
    assert "[x] a" in text and "[x] b" in text and "[x] c" in text
    assert not any(disks[0].iterdir()) and not (tmp_path/"local/library").exists()
    run(["space","enter","down","down","enter","enter"])
    for p in disks:
        files=p/"DAKIR-Relay/v2/skills/main/files"
        assert not (files/"a").exists()
        assert (files/"b/SKILL.md").read_bytes()==b"b"
        assert not (files/"b/.env").exists()
        assert (files/"c/SKILL.md").read_bytes()==b"c"
    (tmp_path/".codex/skills/b/SKILL.md").write_bytes(b"updated")
    text=run(["enter","down","down","enter","enter"])
    assert "[x] b" in text and "[-] c" in text
    for p in disks:
        assert (p/"DAKIR-Relay/v2/skills/main/files/b/SKILL.md").read_bytes()==b"updated"


def test_recheck_and_conflict(tmp_path,monkeypatch):
    disks,cfg=setup(tmp_path,monkeypatch)
    def build():
        return publish.Plan(SimpleNamespace(store=disks[0],mirror=disks[1:],git=None,
                  channel="main",state=tmp_path/"state",apply=False),tmp_path/"library")
    pending=build()
    pending.apply(["a","b"])
    assert build().items["a"].status=="same"
    other=disks[1]/"DAKIR-Relay/v2/skills/main/files/a/SKILL.md"
    other.write_bytes(b"remote edits")
    pending=build()
    assert pending.items["a"].status=="review"
    other.write_bytes(b"second edit")
    with pytest.raises(ValueError):
        pending.apply(["a"])
    assert other.read_bytes()==b"second edit"
    build().apply(["a"])
    assert other.read_bytes()==b"a"
    assert any(p.read_bytes()==b"second edit" for p in relay.extended(tmp_path/"state").rglob("SKILL.md"))


def test_nested_conflict(tmp_path,monkeypatch):
    disks,cfg=setup(tmp_path,monkeypatch)
    p=tmp_path/".codex/skills/a"
    p.mkdir()
    (p/"SKILL.md").write_bytes(b"different")
    items,issues=publish.local_skills()
    assert items["a"].status=="duplicate" and issues
