"""Windows runtime selection and installation."""

import argparse
import os
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parent
RUNTIMES = ROOT / ".runtime"
ACTIVE = RUNTIMES / "active.txt"
BACKENDS = {
    "cu128": "cuda",
    "cu126": "cuda",
    "rocm": "rocm",
    "xpu": "xpu",
    "cpu": "cpu",
}
AMD_URL = "https://repo.radeon.com/rocm/windows/rocm-rel-7.2.1/"


def detect(names):
    if "NVIDIA" in names:
        if re.search(r"RTX\s*50\d\d|BLACKWELL", names):
            return "cu128"
        return "cu126"
    if re.search(
        r"RADEON.*(?:RX\s*(?:9070|9060 XT|7900 XTX|7700\b)|PRO\s*[RW]?(?:9700|7900))",
        names,
    ):
        return "rocm"
    if re.search(r"INTEL.*\bARC\b", names):
        return "xpu"
    return "cpu"


def graphics():
    try:
        names = (
            subprocess.check_output(
                ["nvidia-smi", "--query-gpu=name", "--format=csv,noheader"],
                timeout=6,
                stderr=subprocess.DEVNULL,
            )
            .decode("ascii", errors="ignore")
            .upper()
        )
        if "NVIDIA" in names:
            return names
    except (OSError, subprocess.SubprocessError):
        pass
    try:
        return (
            subprocess.check_output(
                [
                    "powershell.exe",
                    "-NoProfile",
                    "-Command",
                    "Get-CimInstance Win32_VideoController | Select-Object -ExpandProperty Name",
                ],
                timeout=30,
            )
            .decode("ascii", errors="ignore")
            .upper()
        )
    except (OSError, subprocess.SubprocessError):
        return ""


def interpreter(backend):
    versions = ("3.12",) if backend == "rocm" else ("3.12", "3.13")
    for version in versions:
        try:
            if (
                subprocess.run(
                    [
                        "py",
                        "-" + version,
                        "-c",
                        "import struct;assert struct.calcsize('P')==8",
                    ],
                    capture_output=True,
                ).returncode
                == 0
            ):
                return ["py", "-" + version]
        except OSError:
            break
    raise RuntimeError(
        "需要 64 位 Python " + " / ".join(versions) + " 和 Python Launcher"
    )


def index(source):
    return (
        "https://pypi.tuna.tsinghua.edu.cn/simple"
        if source == "mirror"
        else "https://pypi.org/simple"
    )


def packages(backend, source="mirror", version=None):
    mirror = source == "mirror"
    if backend == "rocm" and mirror:
        return [
            [url.replace("repo.radeon.com", "radeon.geekery.cn") for url in group]
            for group in packages(backend, "official")
        ]
    if backend != "rocm":
        tag = version or f"cp{sys.version_info.major}{sys.version_info.minor}"
        root = "https://download.pytorch.org/whl/"
        if mirror:
            root = (
                "https://mirror.nju.edu.cn/pytorch/whl/"
                if backend in ("cpu", "xpu")
                else "https://mirrors.aliyun.com/pytorch-wheels/"
            )
        return [
            [
                f"{root}{backend}/{pkg}-2.11.0%2B{backend}-{tag}-{tag}-win_amd64.whl"
                for pkg in ("torch", "torchaudio")
            ]
        ]

    if backend == "rocm":
        sdk = [
            AMD_URL + "rocm_sdk_" + part + "-7.2.1-py3-none-win_amd64.whl"
            for part in ("core", "devel", "libraries_custom")
        ]
        wheels = [
            AMD_URL + name + "-2.9.1%2Brocm7.2.1-cp312-cp312-win_amd64.whl"
            for name in ("torch", "torchaudio")
        ]
        return [sdk + [AMD_URL + "rocm-7.2.1.tar.gz"], wheels]


def python_path(backend):
    if backend not in BACKENDS:
        raise ValueError("Unknown runtime")
    return RUNTIMES / backend / "Scripts" / "python.exe"


def install(backend, source="mirror"):
    python = python_path(backend)
    if not python.exists():
        subprocess.run(
            [*interpreter(backend), "-m", "venv", python.parents[1]], check=True
        )

    def run(*args):
        subprocess.run([python, "-B", "-X", "utf8", *args], check=True)

    tag = subprocess.check_output(
        [python, "-c", "import sys;print('cp%d%d'%sys.version_info[:2])"], text=True
    ).strip()
    args = ["-m", "pip", "--isolated", "install", "--index-url", index(source)]
    for group in packages(backend, source, tag):
        run(*args, *group)
    run(*args, "-r", "requirements.txt")
    run("-m", "pip", "check")
    run(
        "-c",
        "import torchaudio; from inference_device import probe; "
        + f"print(probe('{BACKENDS[backend]}'))",
    )
    return python


def main():
    os.chdir(ROOT)
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "backend", nargs="?", default="cpu", choices=["auto", *BACKENDS]
    )
    parser.add_argument("--start", action="store_true")
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--source", choices=["mirror", "official"], default="mirror")
    args = parser.parse_args()
    if args.start:
        python = (
            python_path(ACTIVE.read_text().strip())
            if ACTIVE.exists()
            else ROOT / ".venv/Scripts/python.exe"
        )
        return subprocess.call([python, "-B", "-X", "utf8", "launch.py"])
    names = graphics()
    backend = detect(names) if args.backend == "auto" else args.backend
    print(names, ">>>", backend, flush=True)
    if args.check:
        print(packages(backend))
        return 0
    if args.backend == "auto":
        print("auto / cu128 / cu126 / rocm (AMD) / xpu (Intel) / cpu")
        choice = input("选择环境，回车使用检测结果 > ").strip().lower()
        if choice and choice != "auto":
            if choice not in BACKENDS:
                raise ValueError("环境名称无效")
            backend = choice
    try:
        python = install(backend, args.source)
    except (RuntimeError, subprocess.CalledProcessError) as exc:
        if backend == "cpu":
            raise
        print(exc)
        if input("GPU 环境不可用，是否改装 CPU 环境？[y/N] ").strip().lower() != "y":
            return 1
        backend = "cpu"
        python = install(backend, args.source)
    os.environ["PACKAGE_SOURCE"] = args.source
    subprocess.run([python, "-B", "-X", "utf8", "prepare_models.py"], check=True)
    ACTIVE.write_text(backend, encoding="ascii")
    return 0


if __name__ == "__main__":
    sys.exit(main())
