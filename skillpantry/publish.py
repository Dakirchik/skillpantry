"""Preview local skills against each disk, then publish only approved files."""
from dataclasses import dataclass, field
import os
from pathlib import Path
import re
from . import relay
from .i18n import T
from .installer import skill_name, DEFAULT_EXCLUDE


def roots():
    home = Path.home()
    return list(dict.fromkeys([home/".agents/skills",home/".codex/skills",
        Path(os.getenv("CODEX_HOME") or home/".codex").expanduser()/"skills",
        home/".claude/skills",home/".cursor/skills",home/".gemini/skills"]))


def sha(path):
    return relay.digest(path.read_bytes()) if path.exists() else None


@dataclass
class Skill:
    name: str
    path: Path
    files: dict
    status: str = "new"
    excluded: list = field(default_factory=list)
    before: dict = field(default_factory=dict)
    details: list = field(default_factory=list)


def local_skills():
    items = {}
    warnings = []
    for root in roots():
        if not root.is_dir():
            continue
        for p in sorted(root.iterdir()):
            if p.name.startswith(".") or not (p/"SKILL.md").is_file():
                continue
            try:
                relay.checked(root,p.name+"/SKILL.md")
                name = skill_name(p/"SKILL.md") or p.name
                if not re.fullmatch("[a-z0-9][a-z0-9-]{0,63}",name) or not relay.safe(name):
                    raise ValueError(T("Invalid name","Проверьте имя скилла"))
                excluded = []
                def allowed(rel):
                    ok = not DEFAULT_EXCLUDE.intersection(rel.split("/"))
                    if not ok:
                        excluded.append(rel)
                    return ok
                files = {name+"/"+k:v for k,v in relay.Files(p,allowed).scan()}
                for base,dirs,entries in os.walk(p):
                    for entry in dirs.copy()+entries:
                        rel = (Path(base)/entry).relative_to(p).as_posix()
                        if not relay.safe(rel):
                            excluded.append(rel)
                            if entry in dirs:
                                dirs.remove(entry)
                if name+"/SKILL.md" not in files:
                    raise ValueError("SKILL.md")
                if name in items:
                    other = items[name]
                    if other.files!=files:
                        other.status = "duplicate"
                        warnings.append(T("Different local copies","Разные локальные версии")+" · "+str(other.path)+" · "+str(p))
                    continue
                items[name] = Skill(name,p,files,excluded=excluded)
            except (OSError,ValueError) as exc:
                warnings.append(str(p)+" · "+str(exc))
    return items,warnings


class Plan:
    def __init__(self,args,library):
        self.args = args
        self.root = library.resolve()
        self.items,self.warnings = local_skills()
        self.online,_ = relay.locations(args,self.root)
        self.offline = [p for p in [args.git or args.store,*args.mirror] if p and not p.expanduser().is_dir()]
        self.folders = [relay.checked(p,"DAKIR-Relay/v2/skills/"+args.channel) for p in self.online]
        self.indexes = [relay.load_index(relay.checked(p,"index.json")) for p in self.folders]
        for item in self.items.values():
            if item.status=="duplicate":
                continue
            for base in [self.root,*self.online,args.state.resolve()]:
                source = item.path.resolve()
                if source.is_relative_to(base) or base.is_relative_to(source):
                    raise ValueError(T("Overlapping folders","Папки пересекаются")+" · "+str(base))
            item.before = {k:sha(relay.checked(self.root,k)) for k in item.files}
            all_ok = True
            exists = False
            conflict = False
            for folder,index in zip(self.folders,self.indexes):
                target = relay.checked(folder,"files")
                current = {k:sha(relay.checked(target,k)) for k in item.files}
                item.before[target] = current
                dirty = [k for k,h in item.files.items() if current[k]!=h or index.get(k,[None])[0]!=h]
                exists |= any(current.values())
                conflict |= any(current[k] not in (None,item.before[k],item.files[k]) for k in dirty)
                all_ok &= not dirty
                item.details.append((str(target),len(dirty)))
            item.status = ("same" if all_ok else "review" if conflict else "changed" if exists else "new")

    def apply(self,names):
        chosen = [self.items[k] for k in names if self.items[k].status not in ("duplicate","same")]
        if not chosen:
            return 0
        self.args.apply = True
        online,_ = relay.locations(self.args,self.root)
        stale = T("Files or disks changed. Review again.","Файлы или диски изменились. Проверьте список заново.")
        if online!=self.online:
            raise ValueError(stale)
        keys = {k for item in chosen for k in item.files}
        if len({k.casefold() for k in keys})!=len(keys):
            raise ValueError(stale)
        for folder,index in zip(self.folders,self.indexes):
            if relay.load_index(relay.checked(folder,"index.json"))!=index:
                raise ValueError(stale)
        for item in chosen:
            for k,h in item.files.items():
                src = relay.checked(item.path,k.split("/",1)[1])
                if sha(src)!=h or sha(relay.checked(self.root,k))!=item.before[k]:
                    raise ValueError(stale)
                for folder in self.folders:
                    dest = relay.checked(folder,"files")
                    if sha(relay.checked(dest,k))!=item.before[dest][k]:
                        raise ValueError(stale)
        backup = self.args.state/"backups"/"skills"/relay.uuid.uuid4().hex
        for item in chosen:
            for k,h in item.files.items():
                if item.before[k]==h:
                    continue
                dst = relay.checked(self.root,k)
                data = relay.checked(item.path,k.split("/",1)[1]).read_bytes()
                if relay.digest(data)!=h or sha(dst)!=item.before[k]:
                    raise ValueError(stale)
                if dst.exists():
                    relay.atomic(relay.checked(backup,k),dst.read_bytes())
                relay.atomic(dst,data)
        source = relay.Files(self.root,keys.__contains__)
        def validate(online,scanned,indexes):
            if online!=self.online or indexes[1:]!=self.indexes:
                raise ValueError(stale)
            for item in chosen:
                for k,h in item.files.items():
                    if scanned[0].get(k)!=h:
                        raise ValueError(stale)
                    for i,folder in enumerate(self.folders,1):
                        if scanned[i].get(k)!=item.before[folder/"files"][k]:
                            raise ValueError(stale)
        return relay.exchange(self.args,source,"skills",publish=validate,prepared=online)
