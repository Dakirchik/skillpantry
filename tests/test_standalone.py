import io
from skillpantry import device_menu as menu
from skillpantry.tui import Term,strip_ansi


def test_native_menu(tmp_path,monkeypatch):
    cfg=tmp_path/"settings.json"
    monkeypatch.setattr(menu,"CONFIG",cfg)
    monkeypatch.setattr(menu.Path,"home",lambda:tmp_path)
    disk=tmp_path/"disk"
    disk.mkdir()
    keys=["enter","enter",*str(disk),"enter","esc"]
    term=Term(keys=keys,out=io.StringIO(),size=(112,35))
    menu.screen(term,None)
    assert menu.folders(menu.json.loads(cfg.read_bytes()))==[str(disk.resolve())]
    assert "disk" in strip_ansi(term.out.getvalue())


def test_menu_from_home(tmp_path,monkeypatch):
    from skillpantry import app
    calls=[]
    monkeypatch.setattr(menu,"screen",lambda t,c:calls.append(1))
    term=Term(keys=["down"]*2+["enter","q"],out=io.StringIO(),size=(112,35))
    app.run(app.Catalog(),term)
    assert calls==[1]




def test_collect_then_link(tmp_path,monkeypatch):
    monkeypatch.setattr(menu,"CONFIG",tmp_path/"prefs"/"settings.json")
    monkeypatch.setattr(menu.Path,"home",lambda:tmp_path)
    monkeypatch.setenv("SKILLPANTRY_HOME",str(tmp_path/"library"))
    src=tmp_path/".codex/skills/demo/SKILL.md"
    src.parent.mkdir(parents=True)
    src.write_text("---\nname: demo\ndescription: Test\n---\nDemo",encoding="utf-8")
    project=tmp_path/"project"
    project.mkdir()
    for key in ["collect","project"]:
        keys=([*str(project),"enter"] if key=="project" else [])+["enter","down","enter","enter"]
        term=Term(keys=keys,out=io.StringIO(),size=(112,35))
        menu.action(term,None,key,{})
    assert (project/".agents/skills/demo/SKILL.md").read_bytes()==src.read_bytes()


def test_confirm_removal(monkeypatch):
    from skillpantry import maintenance as m
    calls=[]
    monkeypatch.setattr(m,"remove",lambda: calls.append(1))
    for keys,expected in [(["enter","esc"],False),(["down","enter"],True)]:
        term=Term(keys=["down","down","enter"]+keys,out=io.StringIO(),size=(112,35))
        assert m.menu(term) is expected
        assert bool(calls) is expected


def test_version_check(monkeypatch):
    from skillpantry import maintenance as m
    monkeypatch.setattr(m.urllib.request,"urlopen",lambda *a,**kw:io.BytesIO(b'{"tag_name":"v9.10.0"}'))
    assert m.latest()==("9.10.0",True)
