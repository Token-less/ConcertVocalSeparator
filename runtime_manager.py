import json
import re
import os
import subprocess
import sys
from pathlib import Path
from threading import Thread, Event, Lock
from collections import deque
from time import monotonic
from runtime_download import Cancelled, prepare_files, filename
from fastapi import HTTPException, Request
from typing import Literal
from pydantic import BaseModel
from install_runtime import (
    BACKENDS,
    RUNTIMES,
    ROOT,
    graphics,
    detect,
    packages,
    index,
    python_path,
)

cancelled = Event()
transition = Lock()
installer = None
picked_wheels = {}


def select_wheels(paths):
    import secrets

    picked_wheels.clear()
    for path in paths:
        if Path(path).suffix.lower() == ".whl":
            picked_wheels[secrets.token_hex(16)] = Path(path)
    return [{"token": key, "name": path.name} for key, path in picked_wheels.items()]


def guard():
    if cancelled.is_set():
        raise Cancelled()


def log(line):
    state["logs"] = (state.get("logs", []) + [line[:800]])[-100:]


CONFIG = RUNTIMES / "inference.json"
state = dict(busy=False, message="", error="")
base = dict(
    kind="cpu", python=sys.executable, device="cpu", version="", source="mirror"
)
active = base.copy()
if CONFIG.is_file():
    try:
        saved = json.loads(CONFIG.read_text("utf8"))
        if Path(saved["python"]).is_file():
            active.update(saved)
    except (ValueError, KeyError, OSError):
        pass


class Choice(BaseModel):
    kind: Literal["cpu", "cu128", "cu126", "rocm", "xpu", "external"]
    path: str = ""
    wheels: list[str] = []
    source: Literal["mirror", "official"] = "mirror"


class Rate:
    def __init__(self):
        self.samples = deque()

    def progress(self, **data):
        now = monotonic()
        done = data.get("done")
        if done is not None:
            if not done or (self.samples and self.samples[-1][1] > done):
                self.samples.clear()
            if not self.samples or now - self.samples[-1][0] >= 0.2:
                self.samples.append((now, done))
            while len(self.samples) > 1 and now - self.samples[0][0] > 4:
                self.samples.popleft()
            start, first = self.samples[0]
            data.update(
                speed=(done - first) / (now - start) if now - start >= 0.25 else 0,
                stamp=now,
            )
        state.update(**data)


rate = Rate()


def executable():
    return active["python"]


def environment():
    return dict(
        os.environ,
        INFERENCE_DEVICE=active["device"],
        PYTHONIOENCODING="utf-8",
        PYTHONNOUSERSITE="1",
        PYTHONDONTWRITEBYTECODE="1",
    )


def check(python, kind):
    guard()
    code = """
import json,torch,torchaudio,sys
import worker,adapters,unmixx_adapter,safetensors,einops,rotary_embedding_torch,yaml,scipy
from inference_device import probe,available
kind = %r
if kind=='external':
    kind=next((k for k in ('cuda','rocm','xpu') if available(k)), 'cpu')
probe(kind)
print(json.dumps([torch.__version__,kind,sys.prefix]))
""" % BACKENDS.get(kind, kind)
    with subprocess.Popen(
        [python, "-s", "-B", "-X", "utf8", "-c", code],
        cwd=ROOT,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf8",
        errors="replace",
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    ) as process:
        deadline = monotonic() + 120
        while True:
            try:
                stdout, stderr = process.communicate(timeout=0.3)
                break
            except subprocess.TimeoutExpired:
                if cancelled.is_set() or monotonic() >= deadline:
                    stop_process(process)
                    guard()
                    raise ValueError("环境验证超时")
        guard()
        if process.returncode:
            raise ValueError((stderr or stdout or "Python 启动失败")[-450:])
    version, device, prefix = json.loads(stdout.splitlines()[-1])
    return dict(
        kind=kind, python=str(python), prefix=prefix, version=version, device=device
    )


def candidates(detected):
    paths = [Path(active["python"]), ROOT / ".venv/Scripts/python.exe"]
    home = Path.home()
    for name in ("VIRTUAL_ENV", "CONDA_PREFIX"):
        if os.getenv(name):
            paths.append(
                Path(os.environ[name])
                / ("Scripts/python.exe" if name == "VIRTUAL_ENV" else "python.exe")
            )
    for folder in os.get_exec_path():
        if folder and "windowsapps" not in folder.lower():
            paths.append(Path(folder) / "python.exe")
    try:
        paths.extend(
            (home / "AppData/Local/Programs/Python").glob("Python*/python.exe")
        )
        paths.extend(
            Path(p) / "python.exe"
            for p in (home / ".conda/environments.txt").read_text("utf8").splitlines()
        )
    except (ValueError, OSError):
        pass
    found = []
    for exe in dict.fromkeys(paths):
        if not exe.is_absolute() or exe.drive.startswith("\\") or not exe.is_file():
            continue
        root = exe.parent.parent if exe.parent.name.lower() == "scripts" else exe.parent
        site = root / "Lib/site-packages"
        try:
            sites = [site]
            for pth in site.glob("*.pth"):
                for line in pth.read_text("utf8", errors="ignore").splitlines():
                    path = Path(line.strip())
                    if path.is_absolute() and not path.drive.startswith("\\"):
                        sites.append(path)
            for folder in sites:
                file = folder / "torch/version.py"
                if not file.is_file():
                    continue
                version = re.search(
                    r"__version__\s*=\s*['\"]([^'\"]+)", file.read_text("utf8")
                )
                tag = version[1] if version else ""
                gpu = re.search(r"\+(cu\d+|rocm|xpu)", tag)
                if gpu and (
                    gpu[1] == detected
                    or (detected == "cu126" and gpu[1].startswith("cu"))
                ):
                    found.append(dict(path=str(exe), version=tag))
                break
        except (OSError, ValueError):
            continue
    return sorted(found, key=lambda item: "+" + detected not in item["version"])


def install_group(command):
    global installer
    for mode in ("raw", "off"):
        guard()
        with subprocess.Popen(
            [*command, "--progress-bar", mode],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf8",
            errors="replace",
            env=dict(os.environ, PYTHONIOENCODING="utf-8"),
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        ) as process:
            with transition:
                installer = process
                if cancelled.is_set():
                    stop_process(process)
            for line in process.stdout:
                line = line.strip()
                match = re.fullmatch(r"Progress (\d+) of (\d+|None)", line)
                if match:
                    rate.progress(
                        done=int(match[1]),
                        total=int(match[2]) if match[2].isdigit() else 0,
                    )
                elif line:
                    state["logs"] = (state.get("logs", []) + [line[:800]])[-100:]
                    if line.startswith(
                        ("Downloading", "Using cached", "Installing collected")
                    ):
                        rate.progress(
                            done=0,
                            total=0,
                            message="正在安装依赖"
                            if line.startswith("Installing")
                            else "正在准备 " + line[:110],
                        )
        installer = None
        guard()
        if not process.returncode:
            return
        if mode == "off" or not any(
            "invalid choice" in l and "raw" in l for l in state["logs"]
        ):
            raise ValueError("安装失败，请查看下方日志或更换下载源。")


def stop_process(process):
    if process.poll() is not None:
        return
    if os.name == "nt":
        subprocess.run(
            [
                str(Path(os.environ["SystemRoot"]) / "System32/taskkill.exe"),
                "/PID",
                str(process.pid),
                "/T",
                "/F",
            ],
            capture_output=True,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
    if process.poll() is None:
        process.kill()


def prepare(choice):
    kind = choice.kind
    if kind == "cpu":
        return check(sys.executable, kind)
    if kind == "external":
        path = Path(choice.path.strip().strip('"'))
        if (
            not path.is_absolute()
            or str(path).startswith("\\\\")
            or not path.is_file()
            or path.name.lower() not in ("python.exe", "python", "python3")
        ):
            raise ValueError("请选择本机可信的 Python 解释器")
        result = check(path, kind)
        if result["device"] == "cpu":
            raise ValueError("此环境未检测到可用 GPU，请选择其他解释器或内置 CPU。")
        return result
    python = python_path(kind)
    if python.exists():
        try:
            return check(python, kind)
        except ValueError:
            if (
                python in (Path(sys.executable), Path(active["python"]))
                or (python.parents[1] / ".verified").exists()
            ):
                raise
    if os.name != "nt":
        raise ValueError("请使用已有 Python 环境")
    if kind == "rocm" and sys.version_info[:2] != (3, 12):
        raise ValueError("ROCm 需要 Python 3.12")
    state["message"] = "创建独立环境"
    if not python.exists():
        options = (
            ["--without-pip", "--system-site-packages"]
            if sys.prefix == sys.base_prefix
            else []
        )
        subprocess.run(
            [sys.executable, "-m", "venv", *options, python.parents[1]], check=True
        )
    guard()
    if any(key not in picked_wheels for key in choice.wheels):
        raise ValueError("请重新选择本地安装包")
    files = [picked_wheels[key] for key in choice.wheels]
    groups = prepare_files(kind, choice.source, files, guard, rate.progress, log)
    guard()
    state.update(speed=0, done=0, total=0)
    if sys.prefix != sys.base_prefix:
        groups.append(["-r", str(ROOT / "requirements.txt")])
    for group in groups:
        rate.progress(message="正在安装 " + kind, done=0, total=0)
        install_group(
            [
                python,
                "-u",
                "-m",
                "pip",
                "--isolated",
                "install",
                "--disable-pip-version-check",
                "--timeout",
                "90",
                "--retries",
                "1",
                "--index-url",
                index(choice.source),
                *group,
            ]
        )
    guard()
    state.update(message="验证设备计算能力", done=0, total=0)
    selected = check(python, kind)
    guard()
    for group in groups:
        for item in group:
            path = Path(item)
            if path not in files and path.is_relative_to(RUNTIMES / "downloads" / kind):
                try:
                    path.unlink(missing_ok=True)
                except OSError:
                    log("无法清理安装缓存：" + path.name)
    return selected


def cancel_install():
    with transition:
        if state.get("cancellable"):
            cancelled.set()
            state.update(cancellable=False, message="正在取消…")
            if installer is not None:
                stop_process(installer)


def routes(app, local, lock):
    def apply(choice):
        try:
            selected = prepare(choice)
            with transition:
                guard()
                state["cancellable"] = False
            selected["source"] = (
                choice.source
                if choice.kind not in ("external", "cpu")
                else active["source"]
            )
            if choice.kind not in ("cpu", "external"):
                (python_path(choice.kind).parents[1] / ".verified").touch()
            CONFIG.parent.mkdir(exist_ok=True)
            tmp = CONFIG.with_suffix(".tmp")
            tmp.write_text(json.dumps(selected), encoding="utf8")
            tmp.replace(CONFIG)
            active.update(selected)
            state["message"] = "已切换，新任务生效"
        except Exception as e:
            if cancelled.is_set() or isinstance(e, Cancelled):
                state.update(
                    message="已取消，原环境未改变。重新下载可继续未完成的文件。",
                    error="",
                    cancelled=True,
                )
            else:
                state.update(message="原环境未改变", error=str(e))
        finally:
            with transition:
                state.update(busy=False, cancellable=False, speed=0)
                lock.release()

    @app.get("/api/runtime")
    def status(request: Request):
        local(request)
        from importlib.metadata import version

        if "graphics" not in state:
            names = graphics()
            state.update(graphics=names.strip(), detected=detect(names))
        return {
            **active,
            **state,
            "speed": state.get("speed", 0)
            if monotonic() - state.get("stamp", 0) < 3
            else 0,
            "version": active["version"] or version("torch"),
            "requirements": {
                kind: [
                    filename(url)
                    for group in packages(kind, "official")
                    for url in group
                    if url.endswith(".whl")
                ]
                for kind in BACKENDS
                if kind != "cpu"
            },
            "installed": [
                k
                for k in BACKENDS
                if k != "cpu"
                and python_path(k).exists()
                and (python_path(k).parents[1] / ".verified").exists()
            ],
        }

    @app.get("/api/runtime/candidates")
    def discover(request: Request):
        local(request)
        return candidates(state.get("detected", "cpu"))

    @app.post("/api/runtime/cancel")
    def cancel(request: Request):
        local(request)
        if not request.headers.get("content-type", "").startswith("application/json"):
            raise HTTPException(403)
        cancel_install()
        return {"ok": True}

    @app.post("/api/runtime")
    def select(choice: Choice, request: Request):
        local(request)
        if not request.headers.get("content-type", "").startswith("application/json"):
            raise HTTPException(403)
        if not lock.acquire(False):
            raise HTTPException(409, "正在处理或下载，请稍后再试")
        rate.samples.clear()
        cancelled.clear()
        state.update(
            busy=True,
            cancellable=True,
            cancelled=False,
            provider="",
            speed=0,
            logs=[],
            done=0,
            total=0,
            message="检查环境与依赖",
            error="",
        )
        Thread(target=apply, args=(choice,), daemon=True).start()
        return {"started": True}
