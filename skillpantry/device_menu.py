"""Device exchange inside the product's regular terminal UI."""
import argparse
import io
import json
from contextlib import redirect_stdout, redirect_stderr
from pathlib import Path
from . import cloud, relay
from .i18n import T
from .tui import Item, select, ask_text, view, DIM, YELLOW, RED, GREEN

CONFIG = Path.home()/".dakir-relay"/"skillpantry.json"


def choose(t, title, choices, lines=()):
    result = select(t, [Item(key, text) for key,text in choices], title=title,
                    details=lambda _:list(lines), right_enters=True)
    return None if result.back or not result.keys else result.keys[0]


def show(t, title, lines):
    view(t, list(lines), title=title)


def ask_path(t, label):
    path = ask_text(t, label, title=T("Choose a folder","Выберите папку"))
    if not path or not path.strip():
        return None
    p=Path(path.strip().strip('"')).expanduser()
    if not p.is_dir():
        raise ValueError(T("Folder not found","Папка не найдена")+" · "+str(p))
    return str(p.resolve())


def folders(config):
    return [p for p in [config.get("root"),*config.get("extra",[])] if p]


def setup(t, config):
    while True:
        paths=folders(config)
        choices=[("add",T("Add a drive or folder","Добавить диск или папку"))]
        disk=Path.home()/"Yandex.Disk"
        if disk.is_dir() and str(disk) not in paths:
            choices.insert(0,("yandex",T("Use Yandex Disk","Подключить Яндекс Диск")))
        if config.get("kind")!="2":
            choices.append(("git",T("Use a private Git clone","Подключить приватный Git-репозиторий")))
        for i,path in enumerate(paths):
            choices.append((str(i),T("Disconnect","Отключить")+" · "+path))
        key=choose(t,T("Storage folders","Папки для обмена"),choices,
                   [(T("Disconnecting keeps all files.","При отключении все файлы сохранятся."),DIM)])
        if not key:
            return
        if key.isdigit():
            if choose(t,paths[int(key)],[("no",T("Cancel","Отмена")),("yes",T("Disconnect folder","Отключить папку"))])!="yes":
                continue
            paths.pop(int(key))
            if key=="0":
                config["kind"]="1"
        else:
            path=str(disk) if key=="yandex" else ask_path(t,T("Local folder path","Путь к папке на этом ПК"))
            if not path or path in paths:
                continue
            if key=="git":
                if not (Path(path)/".git").exists():
                    raise ValueError(T("Select a dedicated Git clone","Выберите отдельную папку с локальной копией Git"))
                paths.insert(0,path)
                config["kind"]="2"
            else:
                paths.append(path)
        config.update(root=(paths or [""])[0],extra=paths[1:])
        relay.atomic(CONFIG,json.dumps(config,ensure_ascii=False,indent=2).encode())
        return


def storage_args(config):
    paths=folders(config)
    args=["--channel",config.get("channel","main"),"--state",str(CONFIG.parent)]
    if paths:
        args.extend(["--git" if config.get("kind")=="2" else "--store",paths[0]])
        for p in paths[1:]:
            args.extend(["--mirror",p])
    return args


def execute(context, args):
    parser=argparse.ArgumentParser()
    cloud.register(parser.add_subparsers())
    a=parser.parse_args(["cloud",*args])
    buf=io.StringIO()
    with redirect_stdout(buf),redirect_stderr(buf):
        code=cloud.command(context,a)
    return code, [("".join(c for c in line if c.isprintable()),"") for line in buf.getvalue().splitlines()]


def exchange(t, context, args, warning):
    code,lines=execute(context,args)
    show(t,T("Preview","Пробный запуск"),lines or [(T("No changes","Нет изменений"),DIM)])
    if code not in (0,1):
        return
    key=choose(t,T("Apply these changes?","Применить изменения?"),
               [("no",T("Cancel","Отмена")),("yes",T("Apply","Применить"))],
               [(warning,YELLOW)]+[(s,"") for s in args if Path(s).is_absolute()])
    if key=="yes":
        code,lines=execute(context,args+["--apply"])
        show(t,{0:T("Done","Готово"),1:T("Conflicts","Есть конфликты")}.get(code,T("Error","Ошибка")),lines)



def pick_copy(t, cfg):
    from . import restore as r
    heading = T("1/4 · Source","1/4 · Откуда восстановить")
    sources = r.discover([*folders(cfg), *r.drives()])
    def source_menu(paths):
        options = [Item(str(i),r.clean(p.name+" · "+str(p.parents[3]))) for i,p in enumerate(paths)]
        options.append(Item("manual",T("Enter a folder containing DAKIR-Relay","Указать папку с DAKIR-Relay")))
        def details(it):
            path = paths[int(it.key)] if it.key.isdigit() else None
            return [(r.clean(path) if path else T("Select the parent of DAKIR-Relay.",
                                                  "Укажите папку, где лежит DAKIR-Relay."),GREEN),
                    (T("One-way restore. Use only a trusted copy.",
                       "Копия на диске не изменится. Выберите доверенный источник."),YELLOW)]
        result = select(t,options,title=heading,details=details)
        return None if result.back or not result.keys else result.keys[0]
    key = source_menu(sources)
    if not key:
        return
    while key=="manual":
        path = ask_path(t,T("Folder containing DAKIR-Relay","Папка с DAKIR-Relay"))
        if not path:
            return
        sources = r.discover([path], manual=True)
        if not sources:
            raise ValueError(T("No matching copy. Check the folder and download status.",
                               "Копия не найдена. Проверьте папку и загрузку файлов."))
        key = "0" if len(sources)==1 else source_menu(sources)
        if not key:
            return
    return r.Copy(sources[int(key)])


def pick_items(t, items, details):
    if not items:
        raise ValueError(T("No items in this copy","В этой копии нет данных для восстановления"))
    key = choose(t,T("2/4 · What to restore","2/4 · Что восстановить"),
                 [("some",T("Choose from list","Выбрать из списка")),
                  ("all",T("Restore all","Восстановить всё")+" · "+str(len(items)))],
                 [(T("Next, review destinations before confirming.",
                     "Далее вы увидите пути и сможете отменить запись."),DIM)])
    if key=="all":
        return [i.key for i in items]
    if not key:
        return []
    result = select(t,items,multi=True,details=details,empty_means_cursor=False,
                    title=T("Space · mark   A · all   Enter · next","Пробел · отметить   A · все   Enter · далее"))
    return [] if result.back else result.keys


def confirm_plan(t, copy, lines, count):
    from .restore import clean
    preview = [(clean(copy.path),DIM), *lines]
    while True:
        action = choose(t,T("4/4 · Review","4/4 · Проверка"),
                        [("no",T("Cancel","Отмена")),("list",T("Show full plan","Весь список и пути")),
                         ("yes",T("Restore","Восстановить")+" · "+str(count))],preview)
        if action!="list":
            return action=="yes"
        show(t,T("Preview · no writes","План · без записи"),preview)



def restore_here(t, context, cfg):
    from . import restore as r
    copy = pick_copy(t, cfg)
    if not copy:
        return
    names = sorted(name.split("/")[0] for name in copy.index
                   if cloud.re.fullmatch("[a-z0-9][a-z0-9-]{0,63}/SKILL.md", name))
    from functools import lru_cache
    @lru_cache(maxsize=32)
    def description(key):
        doc = copy.read(key+"/SKILL.md").decode("utf8",errors="replace")
        desc = cloud.re.search(r"(?m)^description:\s*(.+)",doc)
        return r.clean(desc.group(1)) if desc else "SKILL.md"
    def detail(item):
        return [(item.key,GREEN),(description(item.key),""),(warning,YELLOW)]
    chosen = pick_items(t, [Item(name,name) for name in names],detail)
    if not chosen:
        return
    key = choose(t,T("3/4 · Destination","3/4 · Куда установить"),
                 [("global",T("Codex · all projects","Codex · все проекты")),
                  ("project",T("Codex · one project","Codex · один проект")),
                  ("library",T("Library only","Только в библиотеку"))],
                 [(str(Path.home()/".agents/skills"),DIM),(warning,YELLOW)])
    if not key:
        return
    root = Path.home()
    if key=="project":
        path = ask_path(t,T("Project folder","Папка проекта"))
        if not path:
            return
        root = Path(path)
    if key=="library":
        root = relay.checked(home_dir(),"library/"+copy.path.name)
    plan = r.Plan(copy, relay.checked(root,".agents/skills"), CONFIG.parent)
    for name in copy.index:
        if "/" in name and name.split("/",1)[0] in chosen:
            plan.add(name)
    if not plan.pending:
        show(t,title,[(T("All selected skills are up to date.","Выбранные скиллы уже установлены."),GREEN)])
        return
    old = sum(bool(v[0]) for v in plan.pending.values())
    lines = [("→ "+str(plan.root),GREEN),
             (T("New files","Новых файлов")+f" · {len(plan.pending)-old}   "+T("Replace","Заменить")+f" · {old}",""),
             (T("Skills may contain scripts. Trust the source before installing.",
                "Скиллы могут содержать скрипты. Проверьте источник."),YELLOW)]
    if old:
        lines.append((T("Backup","Резервная копия")+" · "+str(plan.backup),DIM))
    lines += [(r.clean(k),GREEN) for k in chosen]
    lines += [(("↻ " if v[0] else "+ ")+r.clean(k),DIM) for k,v in plan.pending.items()]
    if confirm_plan(t,copy,lines,len(chosen)):
        plan.apply()
        show(t,T("Done","Готово"),[(T("Files written","Записано файлов")+" · "+str(len(plan.pending)),GREEN),
                                     (str(plan.root),""),*([(str(plan.backup),DIM)] if old else [])])



def screen(t, context):
    cfg=json.loads(CONFIG.read_bytes()) if CONFIG.exists() else {}
    while True:
        paths=folders(cfg)
        summary=[(warning,YELLOW),("", "")]+[(path,GREEN if Path(path).is_dir() else RED) for path in paths]
        if not paths:
            summary.append((T("New PC? Choose Restore to find copies.","Новый ПК? Для поиска копий выберите «Восстановить на этом ПК»."),DIM))
        choices=list(actions)
        choices.insert(len(choices) if paths else 0,("folders",T("Drives and folders","Диски и папки")))
        choices.insert(1 if not paths else 0,("restore",T("Restore on this PC","Восстановить на этом ПК")))
        choices.append(("remove",T("How to uninstall","Как удалить программу")))
        key=choose(t,title,choices,summary)
        if not key:
            return
        try:
            if key=="remove":
                show(t,T("How to uninstall","Как удалить программу"),[(uninstall,""),("", ""), (str(CONFIG),DIM)])
            elif key=="restore":
                restore_here(t,context,cfg)
            elif key=="folders":
                setup(t,cfg)
            else:
                action(t,context,key,cfg)
        except (ValueError,OSError,RuntimeError,InstallError) as exc:
            show(t,T("Could not complete the action","Не удалось выполнить действие"),[(str(exc),RED)])


from .sync import plan_sync, apply_sync
from .targets import Layout
from .config import home_dir
from .installer import InstallError

title=T("Skills across PCs","Скиллы между ПК")
warning=T("Anyone with access can read or edit these files. Review scripts before use.",
          "Файлы доступны всем, у кого есть доступ к папке. Проверьте скрипты перед подключением.")
actions=[("collect",T("Choose skills on this PC","Выбрать скиллы с этого ПК")),
         ("sync",T("Sync the library","Синхронизировать библиотеку")),
         ("project",T("Add skills to a project","Подключить скиллы к проекту"))]
uninstall=T("Run pantryctl uninstall to remove the commands. Project skills and storage folders stay in place. Remove this settings file to reset sync.",
            "Выполните pantryctl uninstall для удаления команд. Скиллы в проектах и копии на дисках останутся. Для сброса настроек удалите файл ниже.")


def action(t,cat,key,cfg):
    if key=="sync":
        if not folders(cfg):
            setup(t,cfg)
        if folders(cfg):
            exchange(t,cat,storage_args(cfg),warning)
        return
    channel=cfg.get("channel","main")
    if not cloud.re.fullmatch("[a-zA-Z0-9_-]{1,48}",channel):
        raise ValueError("Invalid collection")
    library=Layout("codex","project",home_dir()/"library"/channel)
    if key=="project":
        root=ask_path(t,T("Project folder","Папка проекта"))
        if not root:
            return
        source,dest=library,Layout("codex","project",Path(root))
    else:
        source,dest=Layout("codex","global",Path.home()),library
    state=CONFIG.parent/"decisions"/channel/(relay.digest(str(dest.root.resolve()).encode())+".json")
    skipped=json.loads(state.read_bytes()) if state.exists() else {}
    pairs={}
    for item in plan_sync(source,dest):
        version=relay.digest(json.dumps(item.source_hash,sort_keys=True).encode())
        if item.status!="unchanged" and skipped.get(item.name)!=version:
            pairs[item.name]=(item,version)
    if not pairs:
        show(t,title,[(T("No new skills.","Новых скиллов нет."),DIM)])
        return
    result=select(t,[Item(name,name) for name in pairs],multi=True,
                  title=T("Select skills · Space to mark","Выберите скиллы · Пробел для отметки"),
                  details=lambda it:info(pairs[it.key][0]))
    if result.back:
        return
    chosen=[]
    for name in result.keys:
        item,version=pairs[name]
        verb=T("Replace with backup","Заменить с резервной копией") if item.status=="conflict" else T("Add","Подключить")
        answer=choose(t,name+" → "+dest.root.name,
                      [("no",T("Skip","Пропустить")),("yes",verb),("hide",T("Hide until updated","Скрыть до обновления"))],
                      info(item))
        if answer is None:
            return
        if answer=="yes":
            chosen.append(item)
        elif answer=="hide":
            skipped[name]=version
    if chosen:
        apply_sync(chosen,force=True)
    relay.atomic(state,json.dumps(skipped).encode())
    show(t,title,[(T("Added","Добавлено")+" · "+str(len(chosen)),GREEN),(str(dest.root),DIM)])


def info(item):
    doc=(item.source/"SKILL.md").read_text(encoding="utf-8",errors="replace")
    desc=cloud.re.search(r"(?m)^description:\s*(.+)",doc)
    return [(item.name,GREEN),("".join(c for c in desc.group(1) if c.isprintable()) if desc else "SKILL.md",""),
            (str(item.source),DIM),("→ "+str(item.destination),""), (warning,YELLOW)]+[(s,YELLOW) for s in item.warnings]
