"""Device exchange inside the product's regular terminal UI."""
import argparse
import subprocess
import io
import json
from functools import lru_cache
from contextlib import redirect_stdout, redirect_stderr
from pathlib import Path
from . import cloud, relay
from .i18n import T
from .tui import Item, select, ask_text, view, DIM, YELLOW, RED, GREEN

CONFIG = Path.home()/".dakir-relay"/"skillpantry.json"


def choose(t, title, choices, lines=(), *, start=None):
    help_text = {
        "add":T("Select a local folder, a network share or an external drive.","Укажите местную папку, сетевую папку или внешний диск."),
        "yandex":T("Use the Yandex Disk folder on this PC.","Использовать папку Яндекс Диска на этом ПК."),
        "git":T("Use a dedicated private clone. Exchange pulls and pushes commits.","Выберите отдельный приватный клон. При обмене Git получает и отправляет коммиты."),
        "no":T("Go back without writing.","Вернуться без записи."),
        "manual":T("Enter a folder path.","Введите путь к папке."),
        "auto":T("Match paths in your home folder.","Ищем существующие папки в вашем профиле."),
        "one":T("Choose a shared destination for the selected chats.","Выберите один проект для всех отмеченных чатов."),
        "db":T("Keep the text in the local archive only.","Сохранить текст только в местном архиве."),
        "global":T("Available in every project.","Будут доступны во всех проектах."),
        "project":T("Choose one project folder.","Укажите папку одного проекта."),
        "library":T("Save privately without activating skills.","Сохранить без подключения к проектам."),
        "all":T("Select every item for preview.","Включить всё в предварительный список."),
        "some":T("Use Space to mark individual items.","Отметьте нужные строки пробелом."),
        "files":T("Inspect paths without writing.","Посмотреть пути без записи."),
        "back":T("Return to the list and change the check marks.","Вернуться к списку и изменить отметки."),
    }
    def detail(it):
        desc = help_text.get(it.key,it.label)
        return [(desc,GREEN),("", ""),*lines]
    result = select(t, [Item(key, text) for key,text in choices], title=title,details=detail,start=start)
    return None if result.back or not result.keys else result.keys[0]


def show(t, title, lines):
    view(t, list(lines), title=title)


def existing_folder(path):
    if not path or not path.strip():
        return None
    p=Path(path.strip().strip('"')).expanduser()
    if not p.is_dir():
        raise ValueError(T("Folder not found","Папка не найдена")+" · "+str(p))
    return str(p.resolve())


def ask_path(t, label):
    return existing_folder(ask_text(t, label, title=T("Choose a folder","Выберите папку"), back_on_empty=True))


def browse_project_folder():
    try:
        import tkinter as tk
        from tkinter import filedialog
    except ImportError:
        return None

    try:
        window = tk.Tk()
        try:
            window.withdraw()
            return filedialog.askdirectory(
                parent=window, initialdir=str(Path.home()), mustexist=True,
                title=T("Choose a project folder", "Выберите папку проекта"),
            )
        finally:
            window.destroy()
    except tk.TclError:
        return None


def restore_folder(t, title, previous=None):
    notice = []
    last = None
    while True:
        options = [("browse", T("Browse for a folder", "Выбрать папку в Проводнике")),
                   ("manual", T("Enter a path", "Ввести путь вручную"))]
        if previous is not None:
            options.insert(0, ("previous", T("Use the selected folder", "Использовать выбранную папку") + " · " + str(previous)))
        choice = choose(t, title, options, notice, start=last)
        if choice == "previous":
            return previous
        if not choice:
            return None
        last = choice
        try:
            if choice == "manual":
                path = ask_path(t, T("Full folder path", "Полный путь к папке"))
            else:
                picked = browse_project_folder()
                path = existing_folder(picked)
                if picked is None:
                    notice = [(T("Folder picker unavailable. Enter the path manually.",
                                 "Диалог выбора недоступен. Введите путь вручную."), YELLOW)]
        except ValueError as exc:
            notice = [(str(exc), RED)]
            continue
        if path:
            return Path(path)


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
                   [(T("Disconnecting keeps all files.","При отключении все файлы сохранятся."),DIM)]+[(p,GREEN if Path(p).is_dir() else RED) for p in paths])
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



def pick_copy(t, cfg, previous=None):
    from . import restore as r
    heading = T("1/4 · Source","1/4 · Откуда восстановить")
    sources = r.discover([*folders(cfg), *r.drives()])
    if previous is not None and previous.path not in sources:
        sources.append(previous.path)

    def source_menu(paths, start=None):
        options = [Item(str(i),r.clean(p.name+" · "+str(p.parents[3]))) for i,p in enumerate(paths)]
        options.append(Item("manual",T("Enter a folder containing DAKIR-Relay","Указать папку с DAKIR-Relay")))
        def details(it):
            path = paths[int(it.key)] if it.key.isdigit() else None
            return [(r.clean(path) if path else T("Select the parent of DAKIR-Relay.",
                                                  "Укажите папку, где лежит DAKIR-Relay."),GREEN),
                    (T("One-way restore. Use only a trusted copy.",
                       "Копия на диске не изменится. Выберите доверенный источник."),YELLOW)]
        result = select(t, options, title=heading, details=details, start=start)
        return None if result.back or not result.keys else result.keys[0]

    start = str(sources.index(previous.path)) if previous is not None else None
    while True:
        key = source_menu(sources, start)
        if key is None:
            return None
        if key != "manual":
            return r.Copy(sources[int(key)])
        start = "manual"
        path = restore_folder(t, T("Folder containing DAKIR-Relay", "Папка с DAKIR-Relay"))
        if not path:
            continue
        found = r.discover([path], manual=True)
        if not found:
            show(t, heading, [(T("No matching copy. Check the folder and download status.",
                                 "Копия не найдена. Проверьте папку и загрузку файлов."), RED)])
            continue
        key = "0" if len(found) == 1 else source_menu(found)
        if key is not None:
            return r.Copy(found[int(key)])


def pick_items(t, items, details, mode=None, selected=()):
    if not items:
        raise ValueError(T("No items in this copy","В этой копии нет данных для восстановления"))
    while True:
        if mode is None:
            mode = choose(t, T("2/4 · What to restore", "2/4 · Что восстановить"),
                          [("some", T("Choose from list", "Выбрать из списка")),
                           ("all", T("Restore all", "Восстановить всё") + " · " + str(len(items)))])
        if mode is None:
            return None, selected
        if mode == "all":
            return mode, [item.key for item in items]
        result = select(t, items, multi=True, details=details, empty_means_cursor=False,
                        selected=selected, title=T("2/4 · Mark items", "2/4 · Отметьте нужное"))
        if not result.back:
            return mode, result.keys
        selected = result.marked
        mode = None


def confirm_plan(t, copy, lines, count):
    from .restore import clean
    preview = [(clean(copy.path),DIM), *lines]
    while True:
        action = choose(t,T("4/4 · Review","4/4 · Проверка"),
                        [("no",T("Back","Назад")),("list",T("Show full plan","Весь список и пути")),
                         ("yes",T("Restore","Восстановить")+" · "+str(count))],preview)
        if action!="list":
            return action=="yes"
        show(t,T("Preview · no writes","План · без записи"),preview)



def restore_here(t, context, cfg):
    from . import restore as r
    global_root = Path.home()
    copy = None
    step = "source"
    mode, chosen, destination = None, [], None
    project = None
    while True:
        if step == "source":
            previous = copy
            copy = pick_copy(t, cfg, previous)
            if copy is None:
                return
            if previous is None or copy.path != previous.path:
                mode, chosen, destination = None, [], None
                project = None
            names = sorted(name.split("/")[0] for name in copy.index
                           if cloud.re.fullmatch("[a-z0-9][a-z0-9-]{0,63}/SKILL.md", name))
            @lru_cache(maxsize=32)
            def description(key):
                doc = copy.read(key+"/SKILL.md").decode("utf8",errors="replace")
                desc = cloud.re.search(r"(?m)^description:\s*(.+)",doc)
                return r.clean(desc.group(1)) if desc else "SKILL.md"
            def detail(item):
                return [(item.key,GREEN),(description(item.key),""),(warning,YELLOW)]
            items = [Item(name, name) for name in names]
            step = "items"
        if step == "items":
            mode, chosen = pick_items(t, items, detail, mode, chosen)
            if mode is None:
                step = "source"
                continue
            step = "destination"
        library = relay.checked(home_dir(), "library/" + copy.path.name)
        key = choose(t, T("3/4 · Destination", "3/4 · Куда установить"),
                     [("global", T("Codex · all projects", "Codex · все проекты")),
                      ("project", T("Codex · one project", "Codex · один проект")),
                      ("library", T("Library only", "Только в библиотеку"))],
                     [(T("Global skills", "Общие скиллы") + " · " + str(global_root / ".agents/skills"), DIM),
                      (T("Library", "Библиотека") + " · " + str(library / ".agents/skills"), DIM),
                      (warning, YELLOW)], start=destination)
        if key is None:
            if mode == "all":
                mode = None
            step = "items"
            continue
        destination = key
        root = global_root
        if key == "project":
            root = restore_folder(t, T("Choose a project folder", "Выберите папку проекта"), previous=project)
            if root is None:
                continue
            project = root
        elif key == "library":
            root = library
        plan = r.Plan(copy, relay.checked(root,".agents/skills"), CONFIG.parent)
        for name in copy.index:
            if "/" in name and name.split("/",1)[0] in chosen:
                plan.add(name)
        if not plan.pending:
            show(t,title,[(T("All selected skills are up to date.","Выбранные скиллы уже установлены."),GREEN)])
            continue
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
            return



def device_choice(t,paths,last):
    items,notes = [],{}
    for heading,options in groups():
        items.append(Item("#"+heading,heading,header=True))
        for key,label,description in options:
            items.append(Item(key,label))
            notes[key] = description
    def details(it):
        result = [(it.label,GREEN),("", ""),(notes[it.key],""),("", "")]
        if it.key in ("remove","open","project"):
            return result
        result += [(T("Connected folders","Папки для обмена"),DIM)]
        result += [(path,GREEN) if Path(path).is_dir() else
                   (T("Offline · ","Недоступна · ")+path,RED) for path in paths]
        if not paths:
            result.append((T("Choose Drives and folders to connect storage.",
                             "Добавьте хранилище в «Диски и папки»."),DIM))
        return result + [("", ""),(warning,YELLOW)]
    result = select(t,items,title=title,crumbs=T("Transfer","Перенос"),details=details,
                    start=last or ("folders" if not paths else None))
    return None if result.back or not result.keys else result.keys[0]


def common_actions():
    return (T("Settings and help","Настройки и помощь"),[
        ("folders",T("Drives and folders","Диски и папки"),
         T("Connect Yandex Disk, a private Git clone or several USB drives. Disconnecting leaves copies intact.",
           "Добавьте Яндекс Диск, локальный клон приватного Git или несколько внешних дисков. Отключение сохранит копии.")),
        ("remove",T("Removal instructions","Как удалить программу"),
         T("See what is kept. To uninstall, use Updates and removal on the home screen.",
           "Здесь только инструкция. Для удаления откройте «Обновление и удаление» в главном меню."))])


def screen(t, context):
    cfg=json.loads(CONFIG.read_bytes()) if CONFIG.exists() else {}
    key = None
    while True:
        key = device_choice(t,folders(cfg),key)

        if not key:
            return
        try:
            if key=="remove":
                show(t,T("How to uninstall","Как удалить программу"),[(uninstall,""),("", ""), (str(CONFIG),DIM)])
            elif key=="send":
                send_here(t,cfg)
            elif key=="restore":
                restore_here(t,context,cfg)
            elif key=="folders":
                setup(t,cfg)
            else:
                action(t,context,key,cfg)
        except (ValueError,OSError,RuntimeError,InstallError,subprocess.SubprocessError) as exc:
            show(t,T("Could not complete the action","Не удалось выполнить действие"),[(str(exc),RED)])


from .sync import plan_sync, apply_sync
from .targets import Layout
from .config import home_dir
from .installer import InstallError

title=T("Skills across PCs","Скиллы между ПК")
warning=T("Anyone with access can read or edit these files. Review scripts before use.",
          "Файлы доступны всем, у кого есть доступ к папке. Проверьте скрипты перед подключением.")
def groups():
    return [
        (T("Transfer","Перенос между ПК"),[
            ("send",T("Save skills to drives","Сохранить скиллы на диски"),
             T("This PC → drives. New and changed skills are preselected. Use Space to exclude any, then review and confirm once.",
               "Этот ПК → диски. Найдём личные скиллы и отметим новые и изменённые. Пробел снимает отметку. Подтвердите весь список один раз.")),
            ("restore",T("Restore on this PC","Восстановить на этом ПК"),
             T("Drive → this PC. Choose skills for all Codex projects, one project or the library. Nothing is sent back.",
               "Диск → этот ПК. Установите скиллы во все проекты Codex, в один проект или только в библиотеку. На диск ничего не отправляется."))]),
        (T("Local library","Местная библиотека"),[
            ("project",T("Add skills to a project","Подключить скиллы к проекту"),
             T("Library → one project. Review each skill and choose whether to add it. No disk required.",
               "Библиотека → один проект. Выберите папку проекта и разрешите или пропустите каждый скилл. Диск не требуется.")),
            ("sync",T("Exchange library and disk copies","Обменять библиотеку с дисками"),
             T("Library ↔ drives. Preview changes in both directions. This does not scan installed skills.",
               "Библиотека ↔ диски. Обмен в обе стороны после просмотра изменений. Для новых установленных скиллов выберите «Сохранить скиллы на диски»."))]),
        common_actions()]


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

def send_here(t,cfg):
    from . import publish
    if not folders(cfg):
        setup(t,cfg)
        if not folders(cfg):
            return
    parser = argparse.ArgumentParser()
    relay.options(parser)
    args = parser.parse_args(storage_args(cfg))
    if not cloud.re.fullmatch("[a-zA-Z0-9_-]{1,48}",args.channel):
        raise ValueError(T("Check collection name","Проверьте имя набора"))
    library = relay.checked(home_dir(),"library/"+args.channel+"/.agents/skills")
    output = io.StringIO()
    with redirect_stdout(output):
        plan = publish.Plan(args,library)
    states = {
        "new":T("New","Новые"), "changed":T("Changed or missing copies","Изменены или есть не на всех дисках"),
        "review":T("Different disk version · review","На диске другая версия · проверьте"),
        "same":T("Up to date","Синхронизированы"),
        "duplicate":T("Different local versions","Разные версии на ПК"),
    }
    destinations = [(str(p),GREEN) for p in plan.online]+[
        (T("Offline · ","Недоступен · ")+str(p),RED) for p in plan.offline]
    if plan.warnings:
        show(t,T("Check these folders","Проверьте эти папки"),[(s, YELLOW) for s in plan.warnings])
    if not plan.items:
        show(t,title,[(T("No personal skills found","Личные скиллы не найдены"),YELLOW)]+[(str(p),DIM) for p in publish.roots()])
        return
    entries, defaults = [], []
    for state,label in states.items():
        group = [s for s in plan.items.values() if s.status==state]
        if group:
            entries.append(Item("#"+state,label+" · "+str(len(group)),header=True))
        for s in group:
            blocked = label if state in ("duplicate","same") else None
            entries.append(Item(s.name,s.name,disabled=blocked))
            if state in ("new","changed"):
                defaults.append(s.name)

    def details(row):
        s = plan.items[row.key]
        lines = [(s.name,GREEN),(str(s.path),DIM)]
        if s.status=="review":
            lines.append((T("Selecting replaces the different disk version with this PC's files. A backup is saved.",
                            "Если отметить, файлы с ПК заменят другую версию на диске. Старая версия сохранится в резервной копии."),YELLOW))
        lines += [(T("Files to copy","Скопировать файлов")+" · "+str(n)+" → "+str(p),"" if n else DIM) for p,n in s.details]
        lines += [(T("Excluded","Исключено")+" · "+s,DIM) for s in s.excluded]
        return lines + [(T("Space toggles a skill. Enter shows the plan.","Пробел меняет выбор. Enter покажет план."),YELLOW)]
    while True:
        picked = select(t,entries,title=T("1/2 · Skills on this PC","1/2 · Скиллы на этом ПК"),crumbs=title,
                        multi=True,selected=defaults,details=details,empty_means_cursor=False,allow_empty=True)
        if picked.back or not picked.keys:
            return
        defaults = picked.keys
        lines = [(T("From PC to all available drives","С этого ПК на все доступные диски"),GREEN),*destinations,
                 (T("Local library","Местная библиотека")+" · "+str(library),DIM),
                 (T("No encryption. No files are deleted.","Без шифрования. Файлы не удаляются."),YELLOW)]
        for k in defaults:
            s = plan.items[k]
            lines.append((k+" · "+states[s.status],YELLOW if s.status=="review" else ""))
        options = [("back",T("Change selection","Изменить выбор")),("files",T("Review files and paths","Список файлов и путей")),
                   ("yes",T("Save to drives","Сохранить на диски")+" · "+str(len(defaults)))]
        while True:
            key = choose(t,T("2/2 · Confirm","2/2 · Подтверждение"),options,lines)
            if key!="files":
                break
            show(t,title,lines+[(f,DIM) for k in defaults for f in plan.items[k].files])
        if key=="back":
            continue
        if key!="yes":
            return
        try:
            with redirect_stdout(output):
                plan.apply(defaults)
        except subprocess.SubprocessError as exc:
            raise RuntimeError(T("Git failed. Check the clone and connection.","Ошибка Git. Проверьте клон и подключение.")) from exc
        show(t,T("Saved","Сохранено"),[(T("Skills","Скиллов")+" · "+str(len(defaults)),GREEN),
              *destinations,*[(name,"") for name in defaults]])
        return
