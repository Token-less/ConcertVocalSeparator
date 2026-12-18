import hashlib
import os
import shutil
import subprocess
import sys
from pathlib import Path
from uuid import uuid4

BASE = Path(__file__).resolve().parent
CONFIG = (
    Path(os.getenv("LOCALAPPDATA", Path.home() / ".config"))
    / "ConcertVocalSeparator/storage.txt"
)
DEFAULT = Path.home() / "ConcertVocalSeparator/Data"
MARK = ".concert-voice"
state = {"busy": False, "percent": 0, "error": "", "warning": ""}


def current():
    return (
        Path(
            os.getenv("DATA_DIR")
            or (CONFIG.read_text("utf8") if CONFIG.exists() else DEFAULT)
        )
        .expanduser()
        .resolve()
    )


def validate(value):
    path = Path(value.strip()).expanduser()
    if not path.is_absolute() or str(path).startswith("\\\\"):
        raise ValueError("请选择本机绝对路径")
    path = path.resolve()
    if path.parent == path or path.is_relative_to(
        BASE.parent if (BASE / "desktop.py").exists() else BASE
    ):
        raise ValueError("请选择程序目录之外的独立文件夹")
    if path.exists() and any(path.iterdir()) and not (path / MARK).is_file():
        raise ValueError("请新建一个空文件夹，避免混入其他文件")
    return path


def save(path):
    CONFIG.parent.mkdir(parents=True, exist_ok=True)
    temp = CONFIG.with_suffix("." + uuid4().hex)
    temp.write_text(str(path), encoding="utf8")
    temp.replace(CONFIG)


def init(value):
    if not CONFIG.exists():
        path = validate(value)
        path.mkdir(parents=True, exist_ok=True)
        (path / MARK).touch()
        save(path)


def tasks(path):
    for p in (path / "jobs").iterdir():
        if (
            len(p.name) == 32
            and all(c in "0123456789abcdef" for c in p.name)
            and not linked(p)
            and (p / MARK).is_file()
        ):
            yield p


def linked(p):
    return p.is_symlink() or getattr(p, "is_junction", lambda: False)()


def files(path):
    def walk(p):
        if linked(p):
            raise ValueError("数据目录含链接，无法安全迁移")
        if p.is_dir():
            for child in p.iterdir():
                yield from walk(child)
        elif p.is_file():
            yield p

    for task in tasks(path):
        yield from walk(task)
    for p in [path / "server.log", *path.glob("model-*.ready")]:
        if p.is_file():
            yield from walk(p)


def move(old, new, migrate):
    if old.is_relative_to(new) or new.is_relative_to(old):
        raise ValueError("新旧目录不能相同或互相包含")
    new.mkdir(parents=True, exist_ok=True)
    if migrate and any(new.iterdir()):
        raise ValueError("迁移目标必须是空文件夹")
    if linked(new / "jobs"):
        raise ValueError("任务目录不能是链接")
    created = []
    try:
        (new / MARK).touch()
        (new / "jobs").mkdir(exist_ok=True)
        items = list(files(old)) if migrate else []
        total = sum(p.stat().st_size for p in items)
        if total > shutil.disk_usage(new).free:
            raise ValueError("目标磁盘空间不足")
        done = 0
        for src in items:
            dst = new / src.relative_to(old)
            dst.parent.mkdir(parents=True, exist_ok=True)
            with src.open("rb") as inp, dst.open("xb") as out:
                created.append(dst)
                digest = hashlib.sha256()
                while block := inp.read(1024 * 1024):
                    out.write(block)
                    digest.update(block)
                    done += len(block)
                    state["percent"] = min(99, done * 100 // max(total, 1))
            with dst.open("rb") as check:
                if hashlib.file_digest(check, "sha256").digest() != digest.digest():
                    raise ValueError("数据校验失败")
        save(new)
    except Exception:
        if migrate:
            for p in reversed(created):
                p.unlink(missing_ok=True)
            for p in sorted(new.rglob("*"), reverse=True):
                if p.is_dir():
                    try:
                        p.rmdir()
                    except OSError:
                        pass
            (new / MARK).unlink(missing_ok=True)
        raise
    for src in items:
        try:
            src.unlink()
        except OSError:
            state["warning"] = "已切换，旧目录有文件被占用，请稍后手动检查"
    for parent in sorted(
        {p for src in items for p in src.parents if p.is_relative_to(old / "jobs")},
        reverse=True,
    ):
        try:
            parent.rmdir()
        except OSError:
            pass
    state["percent"] = 100


def browse(path):
    if os.name != "nt":
        raise ValueError("请直接输入路径")
    script = """
Add-Type -AssemblyName System.Windows.Forms
$f=New-Object System.Windows.Forms.FolderBrowserDialog
$f.SelectedPath=$env:CVS_FOLDER
if($f.ShowDialog() -eq 'OK'){[Console]::OutputEncoding=[Text.Encoding]::UTF8;[Console]::Write($f.SelectedPath)}
"""
    return subprocess.check_output(
        ["powershell.exe", "-NoProfile", "-STA", "-Command", script],
        env=dict(os.environ, CVS_FOLDER=str(path)),
        creationflags=subprocess.CREATE_NO_WINDOW,
    ).decode("utf-8-sig")


def reveal(path):
    if os.name == "nt":
        os.startfile(path)
    else:
        subprocess.Popen(
            ["open" if sys.platform == "darwin" else "xdg-open", str(path)]
        )
