"""Timeline rendering and selected-file export. All positions are tenths of a second."""

import hashlib
import re
from contextlib import ExitStack
from pathlib import Path
from typing import Literal
from uuid import uuid4

import numpy as np
import soundfile as sf
from fastapi import HTTPException
from pydantic import BaseModel, Field

RATE = 48000
TICK = RATE // 10


class Region(BaseModel):
    start: int = Field(ge=0)
    end: int = Field(gt=0)
    music: bool = False
    target: Literal["A", "B"] = "A"


class Edit(BaseModel):
    key: str
    run: str
    mel: str
    regions: list[Region]


class Item(BaseModel):
    key: str
    edit: str
    track: Literal["original", "vocals", "music", "A", "B", "remaining", "mix", "suppressed", "kept"]


def waveform(path):
    with sf.SoundFile(path) as src:
        width = max(480, (len(src) + 15999) // 16000)
        peaks = []
        for block in src.blocks(blocksize=width * 128, dtype="float32"):
            amplitude = np.max(np.abs(block), axis=1)
            peaks.extend(
                np.maximum.reduceat(amplitude, np.arange(0, len(block), width)).tolist()
            )
    return np.rint(np.array(peaks) * 255).astype(int).tolist()


def register(job, edit):
    runs = job["runs"]
    if edit.run not in runs or edit.mel not in runs:
        raise HTTPException(404, "分离结果已过期")
    folder, options = runs[edit.run]
    mel, first = runs[edit.mel]
    if first.model != "mel" or first.scope() != options.scope():
        raise HTTPException(400, "两级处理范围不一致")
    end = 0
    for region in edit.regions:
        if (
            region.start < end
            or region.end <= region.start
            or region.end > int(first.end * 10 + 0.5)
            or (
                first.ranges
                and not any(
                    a <= region.start and region.end <= b for a, b in first.ranges
                )
            )
        ):
            raise HTTPException(400, "时间区间无效")
        if not region.music and options.ranges and not any(
            a <= region.start and region.end <= b for a, b in options.ranges
        ):
            raise HTTPException(400, "该区间未执行人声分离")
        if region.target == "B" and not (folder / "B.wav").exists():
            raise HTTPException(400, "该模型仅有一路候选")
        end = region.end
    token = hashlib.sha256(edit.model_dump_json().encode()).hexdigest()[:24]
    job.setdefault("edits", {})[token] = (folder, mel, edit.regions)
    return token


def blend(original, processed, start, stop, total, offset):
    # Keep samples outside the marked region untouched. Fade entirely inside it.
    positions = np.arange(offset, offset + len(original))
    weight = np.ones(len(original), dtype=np.float32)
    if start:
        weight = np.minimum(weight, (positions - start) / 480)
    if stop < total:
        weight = np.minimum(weight, (stop - 1 - positions) / 480)
    return original + (processed - original) * weight[:, None]


def render(path, mel, folder, track, regions, update=None):
    base = mel / "input.wav"
    temp = path.with_name(uuid4().hex + ".wav")
    try:
        with ExitStack() as stack:
            original = stack.enter_context(sf.SoundFile(base))
            output = stack.enter_context(
                sf.SoundFile(temp, "w", RATE, 2, subtype="PCM_24")
            )
            paired = (folder / "B.wav").exists()
            music = stack.enter_context(sf.SoundFile(mel / "music.wav")) if paired and track=="mix" else None
            vocals = (
                stack.enter_context(sf.SoundFile(folder / "input.wav"))
                if track == "remaining"
                else None
            )
            isolated = track in ("suppressed", "kept")
            stems = {}
            for i, region in enumerate(regions):
                name = track if track in ("vocals", "music") else region.target
                if region.music and track == "mix":
                    name = "music"
                if track == "suppressed":
                    name = "B" if name == "A" else "A"
                if name not in stems:
                    location = mel if name in ("vocals", "music") else folder
                    stems[name] = stack.enter_context(
                        sf.SoundFile(location / (name + ".wav"))
                    )
                stem = stems[name]
                start = min(len(original), region.start * TICK)
                stop = (
                    len(original)
                    if region.end == (len(original) + TICK // 2) // TICK
                    else min(len(original), region.end * TICK)
                )
                if isolated and region.music:
                    continue
                if music is not None:
                    music.seek(start)
                fade_start = 0 if i and regions[i-1].end == region.start else start
                fade_end = len(original) if i+1 < len(regions) and regions[i+1].start == region.end else stop
                if isolated:
                    original.seek(start)
                    output.seek(start)
                while original.tell() < start:
                    output.write(
                        original.read(
                            min(RATE * 5, start - original.tell()), dtype="float32"
                        )
                    )
                    if update:
                        update(output.tell(), len(original))
                if vocals is not None:
                    vocals.seek(start)
                stem.seek(start)
                while original.tell() < stop:
                    pos = original.tell()
                    block = original.read(min(RATE * 5, stop - pos), dtype="float32")
                    part = stem.read(len(block), dtype="float32")
                    if paired and track == "mix" and name != "music":
                        part = part + music.read(len(block), dtype="float32")
                    elif not paired and track in ("remaining", "mix") and name != "music":
                        reference = (
                            vocals.read(len(block), dtype="float32")
                            if vocals is not None
                            else block
                        )
                        part = reference - part
                    output.write(part if isolated else blend(block, part, fade_start, fade_end, len(original), pos))
                    if update:
                        update(output.tell(), len(original))
            for block in original.blocks(blocksize=RATE * 5, dtype="float32"):
                output.write(np.zeros_like(block) if isolated else block)
                if update:
                    update(output.tell(), len(original))
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)


def resolve(job, item, video, ffmpeg, update=None):
    record = job.get("edits", {}).get(item.edit)
    if not record:
        raise HTTPException(404, "请重新选择处理结果")
    folder, mel, regions = record
    track = item.track
    role = track in ("suppressed", "kept")
    if role and (folder == mel or (track == "suppressed" and not (folder / "B.wav").exists())):
        raise HTTPException(400, "没有对应的人声分轨")
    path = folder / f"{item.edit}-{track}.wav"
    if track == "original":
        path = mel / "input.wav"
    elif track in ("A", "B"):
        path = folder / (track + ".wav")
    elif role:
        targets = {r.target for r in regions}
        if len(targets) == 1 and not any(r.music for r in regions):
            name = targets.pop()
            if track == "suppressed":
                name = "B" if name == "A" else "A"
            path = folder / (name + ".wav")
        elif not path.exists():
            render(path, mel, folder, track, regions, update)
    elif folder == mel and track in ("remaining", "mix"):
        raise HTTPException(400, "Missing vocal separation")
    elif not path.exists():
        render(path, mel, folder, track, regions, update)
    if not path.exists():
        raise HTTPException(404, "找不到音轨")
    if video:
        if not job["meta"]["video"]:
            raise HTTPException(400, "该文件无画面")
        dest = path.with_suffix(".mkv")
        if not dest.exists():
            tmp = folder / (uuid4().hex + ".mkv")
            try:
                ffmpeg(
                    "-i",
                    job["path"],
                    "-i",
                    path,
                    "-map",
                    "0:V:0",
                    "-map",
                    "1:a:0",
                    "-c:v",
                    "copy",
                    "-c:a",
                    "flac",
                    tmp,
                )
                tmp.replace(dest)
            finally:
                tmp.unlink(missing_ok=True)
        path = dest
    stem = (
        re.sub(r"[^\w. -]", "_", Path(job["meta"]["name"]).stem)[:90].strip(". ")
        or "音频"
    )
    suffix = {
        "music": "伴奏",
        "vocals": "人声",
        "mix": "处理后",
        "suppressed": "另一路人声",
        "kept": "保留人声",
        "remaining": "剩余人声",
        "original": "原声",
    }.get(track, track)
    return path, f"{stem}_{suffix}{path.suffix}"
