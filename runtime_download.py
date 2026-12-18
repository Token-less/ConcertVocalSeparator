"""Download and resume Windows accelerator packages before invoking pip."""

import hashlib
import re
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor, wait
from urllib.parse import unquote, urlsplit
from urllib.request import Request, urlopen

from install_runtime import RUNTIMES, packages

# File digests published in the PyTorch wheel indexes.
SHA256 = {
    "torch-2.11.0+cu126-cp312-cp312-win_amd64.whl": "1b7d728ddcf84b12f64ca10ec5f6ce91dd9edcc5e62ed5f0a7260ca00f029e8b",
    "torch-2.11.0+cu126-cp313-cp313-win_amd64.whl": "12f7f1b73ba522576ea2050fbe2dc720a30cf681c73b8ea2d4f5480d66fad8f3",
    "torchaudio-2.11.0+cu126-cp312-cp312-win_amd64.whl": "ca5b7815c6952c79c65dce9a78eb96be8b73a8b291f82ca473812a910cdc9fbc",
    "torchaudio-2.11.0+cu126-cp313-cp313-win_amd64.whl": "bb5d55842b8b52ab7a67a6bd0ec23b56dfca4f163e8d2e053d6a24a8192f46c0",
    "torch-2.11.0+cu128-cp312-cp312-win_amd64.whl": "7c78215c3af4f62e63f2b2e360f1722fc719b0853c7ac22666483d9810613a4c",
    "torch-2.11.0+cu128-cp313-cp313-win_amd64.whl": "6f367e62fd81b75cdf23ca4b75ced834d2db2cf98d1588ac935bde345de9de23",
    "torchaudio-2.11.0+cu128-cp312-cp312-win_amd64.whl": "e0203d44b6dcf4c59f2ce38f997616e663b2a23a9e0b20ebb90ea0c787b5e86a",
    "torchaudio-2.11.0+cu128-cp313-cp313-win_amd64.whl": "d7a8f9c8d97e00658b3a867dd639847a1a06191fefe6cd96030cc955cf054cd0",
    "torchaudio-2.11.0+xpu-cp312-cp312-win_amd64.whl": "ac6ea14f0d1a9f0056eb24ca168e37f70b9787122a6aaaeac5e395db10fa13e8",
    "torchaudio-2.11.0+xpu-cp313-cp313-win_amd64.whl": "626efc539764e5a5145ace75d064700bafb4e33b77eca72d9800c0d9d64960e2",
}

MIRRORS = {
    "南京大学": "https://mirror.nju.edu.cn/pytorch/whl/",
    "上海交大": "https://mirrors.sjtug.sjtu.edu.cn/pytorch-wheels/",
    "教育网": "https://mirrors.cernet.edu.cn/pytorch/whl/",
    "阿里云": "https://mirrors.aliyun.com/pytorch-wheels/",
}


class Cancelled(Exception):
    pass


def filename(url):
    return unquote(urlsplit(url).path.split("/")[-1])


def sources(kind, source):
    official = packages(kind, "official")
    if source == "official":
        return {"官方源": official}
    if kind == "rocm":
        return {"ROCm 镜像": packages(kind, "mirror")}
    return {
        label: [
            [url.replace("https://download.pytorch.org/whl/", base) for url in group]
            for group in official
        ]
        for label, base in MIRRORS.items()
        if not (kind == "xpu" and label == "阿里云")
    }


def request(url, byte_range, timeout):
    req = Request(
        url,
        headers={
            "Range": "bytes=" + byte_range,
            "Accept-Encoding": "identity",
            "User-Agent": "pip/25.0.1",
        },
    )
    return urlopen(req, timeout=timeout)


def valid_header(data, name):
    return data.startswith(b"PK\x03\x04" if name.endswith(".whl") else b"\x1f\x8b")


def probe(url):
    start = time.monotonic()
    try:
        with request(url, "0-524287", 4) as response:
            if response.status != 206 or not response.headers.get(
                "Content-Range", ""
            ).startswith("bytes 0-"):
                return 0
            data = bytearray()
            while len(data) < 524288 and time.monotonic() - start < 3:
                chunk = response.read1(524288 - len(data))
                if not chunk:
                    break
                data.extend(chunk)
            if not valid_header(data, filename(url)):
                return 0
            return len(data) / max(0.001, time.monotonic() - start)
    except Exception:
        return 0


def verify(path, name, guard):
    with path.open("rb") as stream:
        if not valid_header(stream.read(4), name):
            raise ValueError("安装文件格式错误：" + name)
        if name in SHA256:
            stream.seek(0)
            digest = hashlib.sha256()
            while block := stream.read(4 * 1024 * 1024):
                guard()
                digest.update(block)
            if digest.hexdigest() != SHA256[name]:
                raise ValueError("SHA-256 校验失败：" + name)
    if name.endswith(".tar.gz"):
        import tarfile

        if not tarfile.is_tarfile(path):
            raise ValueError("安装文件不完整：" + name)
    if name.endswith(".whl") and not zipfile.is_zipfile(path):
        raise ValueError("安装文件不完整：" + name)


def transfer(url, part, guard, update):
    offset = part.stat().st_size if part.exists() else 0
    with request(url, f"{offset}-", 10) as response:
        guard()
        if response.status == 206:
            match = re.fullmatch(
                r"bytes (\d+)-(\d+)/(\d+)", response.headers.get("Content-Range", "")
            )
            if not match or int(match[1]) != offset:
                raise ValueError("下载源返回的续传位置不正确")
            total = int(match[3])
        elif response.status == 200:
            offset = 0
            total = int(response.headers.get("Content-Length", 0))
        else:
            raise OSError("下载响应异常")
        if total <= offset:
            raise ValueError("无法确认安装包大小")
        done = offset
        update(done=done, total=total)
        with part.open("ab" if offset else "wb") as out:
            while done < total:
                guard()
                chunk = (
                    response.read(4)
                    if done == 0
                    else response.read1(min(256 * 1024, total - done))
                )
                if not chunk:
                    raise ConnectionError("下载中断")
                if done == 0 and not valid_header(chunk, filename(url)):
                    raise ValueError("下载源未返回正确安装包")
                out.write(chunk)
                done += len(chunk)
                update(done=done, total=total)
    return total


def download(url, dest, guard, update, log):
    from http.client import HTTPException
    from urllib.error import HTTPError

    name = filename(url)
    part = dest.with_suffix(dest.suffix + ".part")
    for attempt in range(2):
        guard()
        try:
            update(message="正在下载 " + name, done=0, total=0)
            transfer(url, part, guard, update)
            break
        except HTTPError as exc:
            if exc.code == 416:
                if (
                    part.exists()
                    and exc.headers.get("Content-Range")
                    == f"bytes */{part.stat().st_size}"
                ):
                    break
                part.unlink(missing_ok=True)
            elif exc.code < 500:
                raise
            if attempt:
                raise
        except (OSError, HTTPException):
            if attempt:
                raise
        log("连接中断，正在从同一来源重试")
    guard()
    update(message="正在校验 " + name, done=0, total=0)
    try:
        verify(part, name, guard)
    except ValueError:
        part.unlink(missing_ok=True)
        raise
    part.replace(dest)


def prepare_files(kind, source, local, guard, update, log):
    choices = sources(kind, source)
    groups = next(iter(choices.values()))
    files = {filename(url): url for group in groups for url in group}
    cache = RUNTIMES / "downloads" / kind
    cache.mkdir(parents=True, exist_ok=True)
    ready = {}
    for path in local:
        name = unquote(path.name)
        if (
            name not in files
            or name in ready
            or not path.is_file()
            or not name.endswith(".whl")
        ):
            raise ValueError("请选择对应设备、版本和 Python 的安装包：" + path.name)
        update(message="正在校验 " + name)
        verify(path, name, guard)
        ready[name] = path
    for name in files:
        guard()
        dest = cache / name
        if name not in ready and dest.is_file():
            update(message="正在检查缓存 " + name)
            try:
                verify(dest, name, guard)
                ready[name] = dest
            except ValueError:
                dest.unlink()
    missing = [n for n in files if n not in ready]
    if missing:
        if len(choices) > 1:
            update(message="正在测试国内镜像速度")
            pool = ThreadPoolExecutor(max_workers=len(choices))
            try:
                jobs = {
                    label: pool.submit(
                        probe,
                        next(
                            url
                            for group in g
                            for url in group
                            if filename(url) == missing[0]
                        ),
                    )
                    for label, g in choices.items()
                }
                deadline = time.monotonic() + 5
                while time.monotonic() < deadline:
                    guard()
                    if not wait(jobs.values(), timeout=0.15).not_done:
                        break
                scores = {
                    label: j.result() if j.done() else 0 for label, j in jobs.items()
                }
            finally:
                pool.shutdown(wait=False, cancel_futures=True)
            guard()
            for label, speed in scores.items():
                log(
                    label + (" · %.2f MB/s" % (speed / 1e6) if speed else " · 无法连接")
                )
            label = max(scores, key=scores.get)
            if not scores[label]:
                raise ValueError("镜像测速失败，请重试或选择官方源")
        else:
            label = next(iter(choices))
        groups = choices[label]
        update(provider=label)
        log("本次下载来源：" + label)
        for group in groups:
            for url in group:
                name = filename(url)
                if name in ready:
                    continue
                # Unhashed partial files must stay with their original source.
                dest = cache / name
                if name not in SHA256:
                    dest = cache / label / name
                    dest.parent.mkdir(exist_ok=True)
                if not dest.exists():
                    download(url, dest, guard, update, log)
                else:
                    verify(dest, name, guard)
                ready[name] = dest
    return [[str(ready[filename(url)]) for url in group] for group in groups]
