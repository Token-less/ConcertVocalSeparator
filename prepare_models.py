"""Fetch pinned third-party source and verify pretrained assets before use."""

import hashlib
import os
from pathlib import Path
import subprocess
from urllib.request import urlretrieve
from settings import ROOT, NODE, WEIGHT
import json


def progress(message):
    print("STATUS " + json.dumps(message), flush=True)


def checkout(folder, repo, revision):
    if folder.exists():
        return
    progress("获取模型代码")
    folder.parent.mkdir(parents=True, exist_ok=True)
    temp = folder.with_name(folder.name + ".partial")
    if not temp.exists():
        subprocess.run(["git", "init", temp], check=True)
    git = ["git", "-C", temp, "-c", "core.autocrlf=false"]
    subprocess.run(
        [*git, "fetch", "--depth=1", f"https://github.com/{repo}.git", revision],
        check=True,
    )
    subprocess.run([*git, "checkout", "--detach", "FETCH_HEAD"], check=True)
    temp.rename(folder)


def fetch(path, url, expected):
    path.parent.mkdir(parents=True, exist_ok=True)
    candidate = path
    if not path.exists():
        candidate = path.with_suffix(".partial")
        last = -1

        def report(count, size, total):
            nonlocal last
            done = count * size
            n = min(99, done * 100 // total) if total > 0 else done // 1048576
            if n != last:
                progress(f"下载 {path.name} · {n}" + ("%" if total > 0 else " MB"))
                last = n

        progress("连接下载源")
        urlretrieve(url, candidate, reporthook=report)
    progress("校验 " + path.name)
    with candidate.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != expected:
            raise ValueError(f"Checksum mismatch: {path.name}")
    if candidate != path:
        candidate.replace(path)
    print("Verified", path.name)


MEL_SHA = "6119aef379a6c7264e0b37db65ae1e6488b8ca4a00baf56d6d244737b8488226"
MEL_URLS = (
    "https://modelscope.cn/models/Kijai/MelBandRoFormer_comfy/resolve/master/MelBandRoformer_fp16.safetensors",
    "https://huggingface.co/Kijai/MelBandRoFormer_comfy/resolve/main/MelBandRoformer_fp16.safetensors",
)


def fetch_melband(source='mirror', notify=None):
    def update(label, done=None):
        if notify:
            notify(label, done, 456479072)
        else:
            print(label, "" if done is None else f"{done/456479072:.0%}", flush=True)

    from urllib.request import urlopen
    from tempfile import NamedTemporaryFile
    from http.client import HTTPException

    if WEIGHT.exists():
        update("正在校验已有 MelBand 文件")
        with WEIGHT.open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() == MEL_SHA:
                return
        raise ValueError(f"已有文件校验失败，请移走后重试：{WEIGHT}")
    WEIGHT.parent.mkdir(parents=True, exist_ok=True)
    for url in [MEL_URLS[1 if source=='official' else 0]]:
        update("正在连接官方源" if source == "official" else "正在连接魔搭镜像")
        tmp = None
        try:
            with urlopen(url, timeout=90) as response, NamedTemporaryFile(
                dir=WEIGHT.parent, delete=False, suffix=".partial"
            ) as output:
                tmp = Path(output.name)
                digest = hashlib.sha256()
                last = -1
                while chunk := response.read(1024 * 1024):
                    if output.tell() + len(chunk) > 456479072:
                        raise ValueError("文件大小异常")
                    digest.update(chunk)
                    output.write(chunk)
                    percent = output.tell() * 100 // 456479072
                    if percent != last:
                        update("正在下载 MelBand", output.tell())
                        last = percent
            update("正在校验 MelBand", tmp.stat().st_size)
            if digest.hexdigest() != MEL_SHA:
                raise ValueError("文件校验失败")
            tmp.replace(WEIGHT)
            print(" OK")
            return
        except (OSError, ValueError, HTTPException) as exc:
            raise RuntimeError(f"MelBand 下载失败：{exc}") from exc
        finally:
            if tmp:
                tmp.unlink(missing_ok=True)
    raise RuntimeError("MelBand 下载失败，请检查网络后重试")


def defaults():
    from unmixx_adapter import CHECKSUM

    revision = "8e750521b5942f4717656cac86a23cf0bd90dea5"
    checkout(ROOT / "unmixx", "jihoojung0106/unmixx", revision)
    fetch(
        ROOT / "unmixx/ckpt/best.ckpt",
        f"https://raw.githubusercontent.com/jihoojung0106/unmixx/{revision}/ckpt/best.ckpt",
        CHECKSUM,
    )
    checkout(
        NODE,
        "kijai/ComfyUI-MelBandRoFormer",
        "92c86854e6654f4aacc97484471af95c98ea16d4",
    )
    fetch_melband(os.getenv('PACKAGE_SOURCE','mirror'))
    from voice_models import install
    install("cam")


if __name__ == "__main__":
    defaults()
