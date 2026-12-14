"""Sync a private library first. Project installation is a separate decision."""
import json
import re
from pathlib import Path
from . import relay
from .config import home_dir
from .sync import plan_sync, apply_sync
from .targets import Layout
from .i18n import T


def register(sub):
    p = sub.add_parser("cloud", help=T("encrypted skill library across devices", "Зашифрованная библиотека скиллов между ПК"))
    relay.options(p)
    p.add_argument("--library", type=Path, help="Корень личной библиотеки")
    p.add_argument("--collect", action="store_true", help="Добавить личные скиллы Codex с этого ПК")
    p.add_argument("--project", type=Path, help="Предложить скиллы проекту")
    p.set_defaults(func=command)


def select(source, destination, answers, apply):
    chosen = []
    for item in plan_sync(source, destination):
        if item.status == "unchanged":
            continue
        version = relay.digest(json.dumps(item.source_hash, sort_keys=True).encode())
        if answers.get(item.name) == version:
            continue
        doc = (item.source/"SKILL.md").read_text(encoding="utf-8", errors="replace")
        desc = re.search(r"(?m)^description:\s*(.+)", doc)
        reason = desc.group(1).strip() if desc else "См. SKILL.md"
        print(f"\n{item.name} · {item.status} · {len(item.source_hash)} объектов")
        print("Назначение", "".join(c for c in reason if c.isprintable())[:240])
        print("Источник", item.source, "\nПапка", item.destination)
        for warning in item.warnings:
            print(warning)
        if not apply:
            continue
        change = "Заменить с резервной копией" if item.status == "conflict" else "Подключить"
        answer = input(f"{change} {item.name} в {destination.root.name}? "
                       "[д] да / [н] пропустить / [с] скрыть до обновления (н) ").strip().lower()
        if answer in {"д", "да", "y", "yes"}:
            chosen.append(item)
        elif answer in {"с", "s"}:
            answers[item.name] = version
    if chosen:
        print("Резервная папка", apply_sync(chosen, force=True))


def command(cat, a):
    library = (a.library or home_dir()/"library"/a.channel).resolve()
    layout = Layout("codex", "project", library)
    if a.watch and (a.project or a.collect):
        raise ValueError("Для фонового режима запускайте cloud без --project и --collect")
    if a.project and not a.project.is_dir():
        raise ValueError("Не найдена папка проекта")
    if not re.fullmatch("[a-zA-Z0-9_-]{1,48}", a.channel):
        raise ValueError("Проверьте имя канала")

    for folder in [a.git or a.store or Path.home()/"Yandex.Disk", *a.mirror]:
        if library.is_relative_to(folder.expanduser().resolve()):
            raise ValueError("Разместите личную библиотеку вне облака")

    def cycle(password):
        if a.collect:
            select(Layout("codex", "global", Path.home()), layout, {}, a.apply)
        root = layout.skills_dir("")
        if not root.exists() and a.apply:
            root.mkdir(parents=True, exist_ok=True)
        allowed = lambda n: "/" in n and bool(re.fullmatch("[a-z0-9][a-z0-9-]{0,63}", n.split("/")[0]))
        files = relay.Files(root, allowed)
        status = relay.exchange(a, files, "skills", password)
        if not status and a.project and root.exists() and any(root.glob("*/SKILL.md")):
            project = a.project.resolve()
            state = a.state/"decisions"/a.channel/(relay.digest(str(project).encode())+".json")
            answers = json.loads(state.read_bytes()) if state.exists() else {}
            select(layout, Layout("codex", "project", project), answers, a.apply)
            if a.apply:
                relay.atomic(state, json.dumps(answers).encode())
        return status
    return relay.run(a, cycle)
