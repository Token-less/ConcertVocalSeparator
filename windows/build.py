"""Build Windows x64 Setup from a prepared model cache."""

from pathlib import Path
import argparse
import hashlib
import os
import shutil
import subprocess
import sys
import tempfile
import zipfile
from urllib.request import urlretrieve

project = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(project))
from settings import NODE, ROOT
from unmixx_adapter import CHECKSUM

assets = {
    "runtime.exe": (
        "https://download.visualstudio.microsoft.com/download/pr/ced55bd0-7b56-4221-832d-ba87f2f40e8c/CC0FF0EB1DC3F5188AE6300FAEF32BF5BEEBA4BDD6E8E445A9184072096B713B/VC_redist.x64.exe",
        "cc0ff0eb1dc3f5188ae6300faef32bf5beeba4bdd6e8e445a9184072096b713b",
    ),
    "python.zip": (
        "https://api.nuget.org/v3-flatcontainer/python/3.12.10/python.3.12.10.nupkg",
        "0eb85c2dfccccf1b17352de4c397f69194035b7d37149eacc16f1147d93de3b8",
    ),
    "ffmpeg.zip": (
        "https://github.com/GyanD/codexffmpeg/releases/download/8.1/ffmpeg-8.1-essentials_build.zip",
        "8748283d821613d930b0e7be685aaa9df4ca6f0ad4d0c42fd02622b3623463c6",
    ),
    "mingit.zip": (
        "https://github.com/git-for-windows/git/releases/download/v2.53.0.windows.1/MinGit-2.53.0-64-bit.zip",
        "82b562c918ec87b2ef5316ed79bb199e3a25719bb871a0f10294acf21ebd08cd",
    ),
}


def runtime_exclusions(folder, names):
    # Keep runtime helpers like numpy.testing and Python's venv/scripts.
    skip = shutil.ignore_patterns("__pycache__", "*.pyc")(folder, names)
    here = Path(folder)
    if here.name == "tools":
        skip.add("Scripts")
    if here.name in {"scipy", "numpy", "torch"}:
        skip.add("tests")
    if here.name == "torch" and here.parent.name == "site-packages":
        skip.add("include")
    if "site-packages" in here.parts and any(x in here.parts for x in ("numpy", "scipy")):
        skip.add("tests")
    return skip


def check(file, digest):
    with file.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != digest:
            raise ValueError(file)


def bundle(cache, dest):
    for name, (url, digest) in assets.items():
        file = cache / name
        if not file.exists():
            urlretrieve(url, file)
        check(file, digest)
    python = cache / "tools/python.exe"
    if not python.exists():
        with zipfile.ZipFile(cache / "python.zip") as z:
            z.extractall(cache, [n for n in z.namelist() if n.startswith("tools/")])
    pip = [
        python,
        "-I",
        "-B",
        "-m",
        "pip",
        "install",
        "--no-compile",
        "--no-warn-script-location",
    ]
    subprocess.run(
        pip
        + [
            "torch==2.11.0",
            "torchaudio==2.11.0",
            "--index-url",
            "https://download.pytorch.org/whl/cpu",
        ],
        check=True,
    )
    subprocess.run(pip + ["-r", project / "requirements.txt"], check=True)
    subprocess.run([python, "-I", "-B", "-m", "pip", "check"], check=True)
    shutil.copytree(
        python.parent,
        dest / "python",
        ignore=runtime_exclusions,
    )
    with zipfile.ZipFile(cache / "mingit.zip") as z:
        z.extractall(dest / "git")
    with zipfile.ZipFile(cache / "ffmpeg.zip") as z:
        (dest / "ffmpeg").mkdir()
        for member in z.namelist():
            name = Path(member).name
            if name in ("ffmpeg.exe", "ffprobe.exe", "LICENSE", "README.txt"):
                with z.open(member) as src, (dest / "ffmpeg" / name).open("wb") as dst:
                    shutil.copyfileobj(src, dst)
    for file in (
        "app.ico LICENSE THIRD_PARTY_NOTICES.md Apache-2.0.txt phone.py phone.html voice_models.py requirements.txt runtime_manager.py runtime_download.py storage.py adapters.py audio_export.py inference_device.py install_runtime.py launch.py model_loader.py prepare_models.py server.py settings.py timeline.py unmixx_adapter.py worker.py windows/desktop.py"
    ).split():
        shutil.copy2(project / file, dest)
    shutil.copytree(project / "web/dist", dest / "web/dist")
    models = dest / ".venv"
    check(ROOT / "unmixx/ckpt/best.ckpt", CHECKSUM)
    from voice_models import FILES
    cam = ROOT / "voices/cam/cam.onnx"
    check(cam, FILES["cam"][0][2])
    (models / "voices/cam").mkdir(parents=True, exist_ok=True)
    shutil.copyfile(cam, models / "voices/cam/cam.onnx")
    for file in (
        "unmixx/ckpt/best.ckpt unmixx/ckpt/conf.yml unmixx/look2hear/models/base_model.py unmixx/look2hear/models/unmixx_model.py unmixx/look2hear/models/layers/activations.py unmixx/look2hear/models/layers/normalizations.py"
    ).split():
        (models / file).parent.mkdir(exist_ok=True, parents=True)
        shutil.copyfile(ROOT / file, models / file)
    for file in ("nodes.py", "model/mel_band_roformer.py", "model/mel_converter.py"):
        target = models / "ComfyUI/custom_nodes/ComfyUI-MelBandRoFormer-main" / file
        target.parent.mkdir(exist_ok=True, parents=True)
        shutil.copyfile(NODE / file, target)
    for repo in ("unmixx",):
        for notice in (ROOT / repo).glob("README*"):
            shutil.copyfile(notice, models / repo / notice.name)
    for notice in NODE.glob("README*"):
        shutil.copyfile(notice, target.parents[1] / notice.name)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--stage-only", action="store_true")
    parser.add_argument("cache", type=Path)
    parser.add_argument("--compiler", default="makensis.exe")
    args = parser.parse_args()
    os.chdir(project)
    cache = args.cache.resolve()
    cache.mkdir(parents=True, exist_ok=True)
    subprocess.run([str(project / "web/node_modules/.bin/tsc.cmd"), "-p", "web"], check=True)
    subprocess.run([str(project / "web/node_modules/.bin/vite.cmd"), "build", "web"], check=True)
    dest = Path(tempfile.mkdtemp(prefix="payload-", dir=cache))
    print(dest, flush=True)
    bundle(cache, dest)
    if args.stage_only:
        sys.exit(0)
    output = cache / "ConcertVocalSeparator-Setup-V1.0-x64.exe"
    subprocess.run(
        [
            args.compiler,
            "/V2",
            f"/DPAYLOAD={dest}",
            f"/DOUTPUT={output}",
            project / "windows/setup.nsi",
        ],
        check=True,
    )
    print(output)
