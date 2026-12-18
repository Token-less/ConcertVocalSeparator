import io
import json
import sys
import voice_models
import phone
import logging
import os
import shutil
import subprocess
import time
from pathlib import Path
from threading import Lock, Thread
from typing import Literal
from uuid import uuid4

import soundfile as sf
from fastapi import FastAPI, HTTPException, Query, Request

from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
import timeline
import storage
import runtime_manager as runtime
import settings
from fastapi.responses import JSONResponse
from urllib.parse import urlsplit
import audio_export

from settings import BASE, DATA, STORE

STORE.mkdir(parents=True, exist_ok=True)
if not os.getenv("DATA_DIR"):
    (DATA / storage.MARK).touch()
logging.basicConfig(filename=DATA / "server.log", encoding="utf8", level=logging.INFO)
app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
pending = {}

def offer(paths):
    files = []
    for raw in paths:
        path = Path(raw)
        key = uuid4().hex
        pending[key] = path
        files.append(dict(token=key, name=path.name))
    return files

jobs = {}
gpu = Lock()
limit = int(os.getenv("MAX_MB", "4096")) * 1024**2




class StorageGuard:
    def __init__(self, app):
        self.app = app
        self.active = 0

    async def __call__(self, scope, receive, send):
        path = scope.get("path", "")
        if not path.startswith("/api/") or path == "/api/storage":
            return await self.app(scope, receive, send)
        if storage.state["busy"]:
            return await JSONResponse({"detail": "正在迁移数据"}, 409)(scope, receive, send)
        self.active += 1
        app.state.transfers = self.active
        try:
            await self.app(scope, receive, send)
        finally:
            self.active -= 1
            app.state.transfers = self.active


app.add_middleware(StorageGuard)


def local(request):
    hosts = ("localhost", "127.0.0.1", "::1", "testserver")
    if (not request.client or request.client.host not in ("127.0.0.1", "::1", "testclient")
            or request.url.hostname not in hosts
            or urlsplit(request.headers.get("origin", str(request.url))).hostname not in hosts):
        raise HTTPException(403, "请在运行服务的电脑上设置存储")


runtime.routes(app,local,gpu)

@app.get("/api/storage")
def storage_info(request: Request):
    local(request)
    if storage.state["busy"]:
        return storage.state.copy()
    try:
        return dict(storage.state, path=str(DATA), free=shutil.disk_usage(DATA).free,
                    used=sum(p.stat().st_size for p in storage.files(DATA)),
                    fixed=bool(os.getenv("DATA_DIR")), windows=os.name == "nt")
    except (OSError, ValueError) as exc:
        raise HTTPException(409, str(exc))


def update_storage(action, path):
    global DATA, STORE
    handler = None
    try:
        if action == "clean":
            for task in list(storage.tasks(DATA)):
                shutil.rmtree(task)
                jobs.pop(task.name, None)
        else:
            target = storage.validate(path)
            handler = next((h for h in logging.root.handlers if isinstance(h, logging.FileHandler)
                            and Path(h.baseFilename) == DATA / "server.log"), None)
            if handler:
                logging.root.removeHandler(handler)
                handler.close()
            storage.move(DATA, target, action == "move")
            DATA = settings.DATA = target
            STORE = settings.STORE = target / "jobs"
            jobs.clear()
        storage.state["percent"] = 100
    except Exception as exc:
        storage.state["error"] = str(exc)
    finally:
        storage.state["busy"] = False
        if handler:
            logging.root.addHandler(logging.FileHandler(DATA / "server.log", encoding="utf8"))


class StorageAction(BaseModel):
    action: Literal["move", "switch", "clean", "open", "browse"]
    path: str = ""


@app.post("/api/storage")
async def set_storage(request: Request, body: StorageAction):
    from starlette.concurrency import run_in_threadpool
    local(request)
    if not request.headers.get("content-type", "").startswith("application/json"):
        raise HTTPException(403)
    if storage.state["busy"]:
        raise HTTPException(409, "正在迁移数据")
    if body.action == "browse":
        return {"path": await run_in_threadpool(storage.browse, DATA)}
    if body.action == "open":
        storage.reveal(DATA)
        return {}
    if os.getenv("DATA_DIR") and body.action != "clean":
        raise HTTPException(409, "请先取消 DATA_DIR 设置")
    if phone.session:
        raise HTTPException(409,"请先关闭手机导入")
    if gpu.locked() or getattr(app.state, "transfers", 0):
        raise HTTPException(409, "请等待上传、播放、导出或处理结束")
    storage.state.update(busy=True, percent=0, error="", warning="")
    Thread(target=update_storage, args=(body.action, body.path), daemon=False).start()
    return {"started": True}


VoiceName = Literal["cam","ecapa","wavlm"]
voice_state = dict(busy=False, message="", error="")


@app.get("/api/voices")
def voice_status():
    return {**voice_state,"ready":[n for n in voice_models.FILES if voice_models.ready(n)]}


@app.post("/api/voices/{name}/install")
def install_voice(name: VoiceName, request: Request):
    local(request)
    if not request.headers.get("content-type","").startswith("application/json"):
        raise HTTPException(403)
    if not gpu.acquire(False):
        raise HTTPException(409,"正在处理或下载，请稍后重试")
    voice_state.update(busy=True,message="连接下载源",error="")
    def task():
        try:
            with subprocess.Popen([sys.executable,"-B","-u",BASE/"voice_models.py",name,"install"],
                env=dict(os.environ,PYTHONIOENCODING="utf-8",PACKAGE_SOURCE=runtime.active["source"]),
                stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,encoding="utf8",errors="replace") as child:
                for line in child.stdout:
                    if line.startswith("STATUS "):
                        voice_state["message"]=json.loads(line[7:])
                    else:
                        logging.info("音色模型 %s",line.strip())
            if child.returncode:
                raise RuntimeError(name)
        except Exception:
            logging.exception("音色模型安装失败")
            voice_state["error"]="下载或加载失败，请检查网络与服务日志后重试"
        finally:
            voice_state.update(busy=False,message="")
            gpu.release()
    Thread(target=task,daemon=True).start()
    return voice_status()


@app.post("/api/voices/{name}/compare")
def compare_voices(name:VoiceName, runs:dict[str,str]):
    if not voice_models.ready(name):
        raise HTTPException(409,"请先下载音色匹配模型")
    if not gpu.acquire(False):
        raise HTTPException(409,"已有运行中的任务，请稍后重试")
    try:
        folders={}
        for key,run in runs.items():
            record=lookup(key)["runs"].get(run)
            if not record or not (record[0]/"windows.json").exists():
                raise HTTPException(400,"未找到完整分离窗口，请重新处理素材")
            folders[key]=record[0]
        file=f"profiles-{name}.json"
        if any(not (p/file).exists() for p in folders.values()):
            proc=subprocess.run([sys.executable,"-B",BASE/"voice_models.py",name,"compare"],
                input=json.dumps([str(p) for p in folders.values()]),capture_output=True,
                text=True,encoding="utf8",errors="replace",env=dict(os.environ,PYTHONIOENCODING="utf-8"))
            if proc.returncode:
                logging.error("音色匹配失败 %s",proc.stderr[-1600:])
                raise HTTPException(500,"音色匹配失败，请检查模型依赖或更换音色模型")
        return {key:json.loads((folder/file).read_text()) for key,folder in folders.items()}
    finally:
        gpu.release()


@app.post("/api/models/{name}/remove")
def remove_model(name: Literal["ecapa","wavlm"], request: Request):
    local(request)
    if not request.headers.get("content-type","").startswith("application/json"):
        raise HTTPException(403)
    if not gpu.acquire(False):
        raise HTTPException(409,"模型正在使用，请稍后重试")
    try:
        paths = [voice_models.directory(name)/file for file,_,_ in voice_models.FILES[name]]
        for path in paths:
            if path.parent.resolve() != path.parent or path.is_symlink():
                raise HTTPException(409,"模型路径异常")
        for path in paths:
            path.unlink(missing_ok=True)
        return {}
    except OSError as exc:
        raise HTTPException(409,"删除失败，请检查文件占用和权限") from exc
    finally:
        gpu.release()


class Options(BaseModel):
    model: Literal["mel", "unmixx"]
    start: float = Field(ge=0)
    end: float = Field(gt=0)
    useMel: bool = False
    ranges: list[tuple[int, int]] | None = None

    melRanges: list[tuple[int, int]] | None = None

    def scope(self):
        return self.start, self.end, self.melRanges if self.useMel and self.melRanges else self.ranges


def lookup(key):
    if key not in jobs:
        raise HTTPException(404, "任务已过期，请重新导入")
    return jobs[key]


def cleanup():
    try:
        folders = list(storage.tasks(DATA))
    except OSError:
        logging.exception("无法读取任务缓存")
        return
    for folder in folders:
        if folder.name in jobs:
            continue
        try:
            if storage.linked(folder / storage.MARK):
                continue
            entries = list(folder.iterdir())
            if not any(p.name.lower().startswith("source.") for p in entries):
                shutil.rmtree(folder)
                continue
            for item in entries:
                if item.name == storage.MARK or item.name.lower().startswith("source.") or storage.linked(item):
                    continue
                if item.is_dir():
                    shutil.rmtree(item)
                else:
                    item.unlink()
        except OSError:
            logging.exception("任务缓存清理失败 %s", folder.name)


def ffmpeg(*args):
    subprocess.run(
        ["ffmpeg", "-nostdin", "-loglevel", "error", "-y", *args], check=True
    )


@app.post("/api/phone/open")
def phone_open(request: Request, ip: str = ""):
    local(request)
    return phone.connect(ip,sys.modules[__name__])


@app.get("/api/phone/status")
def phone_status():
    receiver = phone.session
    if not receiver:
        raise HTTPException(409,"接收已关闭")
    return dict(status=receiver.status,items=receiver.items.copy(),expired=time.monotonic()>receiver.deadline)


@app.post("/api/phone/close")
def phone_close(request: Request):
    local(request)
    receiver = phone.session
    phone.close()
    return receiver.items.copy() if receiver else []


@app.get("/api/material/{key}")
def material(key:str):
    return lookup(key)["meta"]


@app.get("/api/video-preview")
def video_preview():
    return not (DATA / ".hide-video").exists()


@app.post("/api/video-preview")
def save_video_preview(enabled: bool):
    path = DATA / ".hide-video"
    if enabled:
        path.unlink(missing_ok=True)
    else:
        path.touch()
    return enabled


@app.post("/api/import/{token}")
def local_file(token: str):
    path = pending.pop(token, None)
    if not path or not path.is_file():
        raise HTTPException(404, "原文件不可用，请重新选择")
    return register_file(path, uuid4().hex, path.name)


def validate_media(name, size):
    if Path(name).suffix.lower() not in ".mp4 .mov .mkv .webm .avi .wav .mp3 .flac .m4a .aac .ogg".split():
        raise HTTPException(400, "请选择支持的音频或视频格式")
    if not size or size > limit:
        raise HTTPException(400, "文件为空或超过大小限制")


def register_file(path, key, name):
    stat = path.stat()
    validate_media(name, stat.st_size)
    ext = path.suffix.lower()
    folder = STORE / key
    folder.mkdir(exist_ok=True)
    (folder / ".concert-voice").touch()
    try:
        info = json.loads(
            subprocess.check_output(
                [
                    "ffprobe",
                    "-v",
                    "error",
                    "-protocol_whitelist",
                    "file",
                    "-format_whitelist",
                    "mov,matroska,avi,wav,mp3,flac,aac,ogg",
                    "-show_streams",
                    "-show_format",
                    "-of",
                    "json",
                    path,
                ],
                timeout=30,
            )
        )
        if info["format"]["format_name"].split(",")[0] not in (
            "mov",
            "matroska",
            "avi",
            "wav",
            "mp3",
            "flac",
            "aac",
            "ogg",
        ):
            raise ValueError()
        streams = info["streams"]
        audio = next(s for s in streams if s["codec_type"] == "audio")
        video = any(
            s["codec_type"] == "video" and not s["disposition"]["attached_pic"]
            for s in streams
        )
        ffmpeg(
            "-protocol_whitelist",
            "file",
            "-i",
            path,
            "-map",
            "0:a:0",
            "-ac",
            "2",
            "-ar",
            "48000",
            "-c:a",
            "pcm_s24le",
            folder / "full.wav",
        )
        duration = sf.info(folder / "full.wav").duration
        meta = dict(
            id=key,
            video=video,
            duration=duration,
            rate=audio["sample_rate"],
            exports=audio_export.profiles(audio, duration, ext),
            name=name,
            supportsRanges=True,
            roleTracks=True,
            sampleClips=True,
            musicRegions=True,
            peaks=timeline.waveform(folder / "full.wav"),
        )
        jobs[key] = dict(
            meta=meta, path=path, stamp=(stat.st_size, stat.st_mtime_ns), busy=False, status={"stage": "就绪"}, runs={}
        )
        return meta
    except Exception:
        logging.exception("导入失败")
        shutil.rmtree(folder, ignore_errors=True)
        raise HTTPException(400, "无法解码，请检查文件和音轨是否完整")


def clip(source, dest, start, end):
    with sf.SoundFile(source) as stream:
        stream.seek(round(start * 48000))
        data = stream.read(round((end - start) * 48000), dtype="float32")
    sf.write(dest, data, 48000, subtype="PCM_24")


def link_input(source, dest):
    # Completed inputs are read-only throughout the worker and renderer.
    try:
        dest.hardlink_to(source)
    except OSError:
        shutil.copyfile(source, dest)


class StageItem(Options):
    key: str


def process(job, folder, p, run, stage):
    def status(stage, done=0, total=1):
        job["status"] = dict(stage=stage, done=done, total=total, run=run)

    try:
        status("准备音轨")
        source = folder.parent
        if p.useMel:
            stem = job["mel"] / "vocals.wav"
            link_input(stem, folder / "input.wav")
            link_input(job["mel"] / "input.wav", folder / "original.wav")
        elif p.ranges:
            link_input(source / "full.wav", folder / "input.wav")
        else:
            clip(source / "full.wav", folder / "input.wav", p.start, p.end)
        (folder / "params.json").write_text(p.model_dump_json())
        child = stage.get("child")
        if child is None or child.poll() is not None:
            status("载入模型")
            child = subprocess.Popen(
                [runtime.executable(), "-B", "-u", BASE / "worker.py", "--stage"],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                env=runtime.environment(),
                encoding="utf8",
                errors="replace",
            )
            stage["child"] = child
        if stage["cancel"]:
            status("已取消")
            return
        with (folder / "run.log").open("w", encoding="utf8") as log:
            log.write(f"Worker PID {child.pid}, model {p.model}\n")
            child.stdin.write(json.dumps(str(folder)) + "\n")
            child.stdin.flush()
            code = 1
            for line in child.stdout:
                log.write(line)
                if line.startswith("PROGRESS "):
                    status(*json.loads(line[9:]))
                elif line.strip() in ("ITEM_OK", "ITEM_FAILED"):
                    code = int(line.strip() != "ITEM_OK")
                    break
        if stage["cancel"]:
            status("已取消")
        elif code:
            status("推理失败，请检查模型路径、显存和任务日志")
        else:
            job["runs"][run] = (folder, p)
            if p.model == "mel":
                job.update(mel=folder, span=p.scope(), mel_id=run)
            status("完成", 1, 1)
    except Exception:
        logging.exception("任务失败")
        status("已取消" if stage["cancel"] else "处理失败，请检查音轨或参考音频")


def run_stage(entries, stage):
    try:
        for index, (job, folder, p, run) in enumerate(entries):
            if stage["cancel"]:
                job["status"] = dict(stage="已取消", run=run)
            else:
                process(job, folder, p, run, stage)
            if index + 1 < len(entries):
                job["busy"] = False
    finally:
        child = stage.get("child")
        if child:
            try:
                child.stdin.close()
                child.wait(timeout=30)
            except (OSError, subprocess.TimeoutExpired):
                child.kill()
                child.wait()
            child.stdout.close()
        # Make the next stage eligible only after the previous CUDA process exits.
        for job, _, _, _ in entries:
            job.pop("stage", None)
            job["busy"] = False
        gpu.release()


def validate(job, p):
    if p.end > job["meta"]["duration"] + 0.001 or p.end - p.start < 0.1:
        raise HTTPException(400, "请选择至少 0.1 秒的有效片段")
    if p.ranges is not None:
        if not p.ranges or p.start != 0 or p.end != job["meta"]["duration"]:
            raise HTTPException(400, "请选择有效处理区间")
        last = 0
        for start_tick, end_tick in p.ranges:
            if not last <= start_tick < end_tick <= int(p.end * 10 + 0.5):
                raise HTTPException(400, "处理区间重叠或越界")
            last = end_tick
    if p.model == "mel":
        p.useMel = False
        if job.get("span") == p.scope():
            return {"cached": job["mel_id"]}
    elif p.useMel and p.melRanges and (
        not p.ranges or not set(p.ranges).issubset(p.melRanges)
    ):
        raise HTTPException(400, "人声分离区间必须来自已提取的片段")
    elif p.useMel and job.get("span") != p.scope():
        raise HTTPException(400, "片段已变化，请先重新提取人声")
    return None


def schedule(items):
    if not gpu.acquire(False):
        raise HTTPException(409, "已有分离任务正在运行")
    stage = {"cancel": False}
    entries = []
    responses = {}
    started = False
    try:
        for key, p in items:
            try:
                job = lookup(key)
                cached = validate(job, p)
                if cached:
                    responses[key] = cached
                    continue
                run = uuid4().hex
                folder = STORE / key / run
                folder.mkdir()
                entries.append((job, folder, p, run))
                responses[key] = {"run": run}
            except HTTPException as exc:
                responses[key] = {"error": exc.detail, "code": exc.status_code}
            except OSError:
                logging.exception("准备任务失败")
                responses[key] = {"error": "创建任务失败，请检查存储空间", "code": 500}
        if entries:
            for job, _, _, run in entries:
                job.update(
                    busy=True, stage=stage, status={"stage": "排队中", "run": run}
                )
            Thread(target=run_stage, args=(entries, stage), daemon=True).start()
            started = True
        return responses
    finally:
        if not started:
            for job, _, _, _ in entries:
                job.pop("stage", None)
                job["busy"] = False
            gpu.release()


@app.post("/api/stage")
def start_stage(items: list[StageItem]):
    if len({item.model for item in items}) != 1 or len(
        {item.key for item in items}
    ) != len(items):
        raise HTTPException(400, "每阶段只允许同一种模型，素材不能重复")
    return schedule([(item.key, item) for item in items])


@app.post("/api/{key}/run")
def start(key: str, p: Options):
    result = schedule([(key, p)])[key]
    if "error" in result:
        raise HTTPException(result["code"], result["error"])
    return result


@app.get("/api/{key}/status")
def status(key: str):
    job = lookup(key)
    return dict(job["status"], busy=job["busy"])


@app.post("/api/{key}/cancel")
def cancel(key: str):
    job = lookup(key)
    stage = job.get("stage")
    if not stage:
        return {}
    stage["cancel"] = True
    child = stage.get("child")
    if child and child.poll() is None:
        if os.name == "nt":
            subprocess.run(
                ["taskkill", "/PID", str(child.pid), "/T", "/F"], capture_output=True
            )
        else:
            child.kill()
    return {}


@app.get("/api/{key}/source")
def source(key: str, video: bool = False):
    job = lookup(key)
    return FileResponse(original(job) if video else STORE / key / "full.wav")


def original(job):
    try:
        st = job["path"].stat()
        if (st.st_size, st.st_mtime_ns) == job["stamp"]:
            return job["path"]
    except OSError:
        pass
    raise HTTPException(409, "原文件已移动或改变，请重新导入")


@app.post("/api/edit")
def edit(plan: timeline.Edit, prepare: str = Query("", max_length=64)):
    job = lookup(plan.key)
    token = timeline.register(job, plan)
    if prepare:
        track = "vocals" if plan.mel == plan.run else "mix"
        if plan.regions and all(r.music for r in plan.regions):
            track = "music"
        item = timeline.Item(key=plan.key, edit=token, track=track)
        progress = job.setdefault("mixing", {})
        progress[prepare] = 0

        def update(done, total):
            progress[prepare] = done * 100 // total

        try:
            timeline.resolve(job, item, False, ffmpeg, update)
        except Exception as exc:
            logging.getLogger(__name__).exception("音轨合成失败")
            raise HTTPException(500, "音轨合成失败，请检查剩余空间及任务日志") from exc
        finally:
            progress.pop(prepare, None)
    return {"token": token}


@app.get("/api/{key}/mixing/{request_id}")
def mixing(key: str, request_id: str):
    return {"percent": lookup(key).get("mixing", {}).get(request_id)}


@app.get("/api/render/{key}/{token}/{track}")
def preview(
    key: str, token: str, track: str, video: bool = False,
    download: bool = False, audio: audio_export.Format = "wav",
):
    item = timeline.Item(key=key, edit=token, track=track)
    job = lookup(key)
    if video:
        original(job)
    path, name = timeline.resolve(job, item, video, ffmpeg)
    if download and not video and audio != "wav":
        profile = job["meta"]["exports"][audio]
        path, name = audio_export.encode(path, name, profile, ffmpeg)
    return FileResponse(
        path,
        filename=name,
        content_disposition_type="attachment" if download else "inline",
    )


@app.get("/api/sample/{key}/{run}/{track}")
def sample_clip(key: str, run: str, track: Literal["A", "B"],
                start: int = Query(ge=0), ticks: int = Query(ge=1, le=30)):
    result = lookup(key)["runs"].get(run)
    if not result:
        raise HTTPException(404, "未找到分离结果")
    path = result[0] / (track + ".wav")
    if not path.exists():
        raise HTTPException(404, "未找到试听音轨")
    with sf.SoundFile(path) as src:
        offset = start * timeline.TICK
        if offset >= len(src):
            raise HTTPException(400, "试听位置超出音轨范围")
        src.seek(offset)
        data = src.read(ticks * timeline.TICK, dtype="float32")
    buffer = io.BytesIO()
    sf.write(buffer, data, timeline.RATE, format="WAV", subtype="PCM_16")
    return Response(buffer.getvalue(), media_type="audio/wav")


@app.get("/api/{key}/{run}/{track}")
def output(
    key: str,
    run: str,
    track: Literal[
        "input", "vocals", "music", "A", "B", "mix", "remaining", "original"
    ],
    target: Literal["A", "B"] = "A",
    video: bool = False,
):
    job = lookup(key)
    if run not in job["runs"]:
        raise HTTPException(404, "未找到结果")
    folder, p = job["runs"][run]
    path = folder / (track + ".wav")
    if track in ("mix", "remaining"):
        stem = folder / (target + ".wav")
        if not stem.exists():
            raise HTTPException(404, "未找到目标音轨")
        path = folder / f"{track}-{target}-selected.wav"
        if not path.exists():
            selected = sf.read(stem, dtype="float32")[0]
            if (folder / "B.wav").exists():
                data = selected
                if track == "mix" and p.useMel:
                    data = data + sf.read(job["mel"] / "music.wav", dtype="float32")[0]
            else:
                base = "original" if track == "mix" and p.useMel else "input"
                data = sf.read(folder / (base + ".wav"), dtype="float32")[0] - selected
            tmp = folder / (uuid4().hex + ".wav")
            sf.write(tmp, data / max(1, abs(data).max()), 48000, subtype="PCM_24")
            tmp.replace(path)
    if not path.exists():
        raise HTTPException(404, "未找到音轨")
    if video:
        if not job["meta"]["video"]:
            raise HTTPException(400, "原始素材没有画面")
        dest = path.with_suffix(".mkv")
        if not dest.exists():
            tmp = folder / (uuid4().hex + ".mkv")
            full = p.start == 0 and abs(p.end - job["meta"]["duration"]) < 0.01
            codec = (
                ["-c:v", "copy"]
                if full
                else ["-c:v", "libx264", "-preset", "fast", "-crf", "18"]
            )
            ffmpeg(
                "-ss",
                str(p.start),
                "-i",
                original(job),
                "-i",
                path,
                "-t",
                str(p.end - p.start),
                "-map",
                "0:V:0",
                "-map",
                "1:a:0",
                *codec,
                "-c:a",
                "flac",
                tmp,
            )
            tmp.replace(dest)
        path = dest
    return FileResponse(path, filename=path.name, content_disposition_type="inline")


if (BASE / "web/dist").is_dir():
    app.mount("/", StaticFiles(directory=BASE / "web/dist", html=True))
