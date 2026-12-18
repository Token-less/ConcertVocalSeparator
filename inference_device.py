"""One PyTorch device per worker. ROCm exposes the CUDA-compatible API."""

import os
import sys
from functools import lru_cache

import torch


def available(kind):
    if kind == "xpu":
        return hasattr(torch, "xpu") and torch.xpu.is_available()
    return bool(torch.version.hip) == (kind == "rocm") and torch.cuda.is_available()


def probe(kind):
    if kind != "cpu" and not available(kind):
        raise RuntimeError(f"{kind} unavailable in this torch build or driver")
    target = torch.device("cuda" if kind == "rocm" else kind)
    # Exercise real kernels, not only driver enumeration.
    x = torch.ones(32, 32, device=target)
    if (x @ x)[0, 0].item() != 32:
        raise RuntimeError("device verification failed")
    torch.fft.rfft(x).cpu()
    return target


@lru_cache(maxsize=1)
def device():
    requested = os.getenv("INFERENCE_DEVICE", "auto").lower()
    if requested not in ("auto", "cuda", "rocm", "xpu", "cpu"):
        raise ValueError("INFERENCE_DEVICE must be auto, cuda, rocm, xpu or cpu")
    choices = (
        ("rocm" if torch.version.hip else "cuda", "xpu")
        if requested == "auto"
        else (requested,)
    )
    for kind in choices:
        try:
            target = probe(kind)
        except Exception as exc:
            print(f"DEVICE_UNAVAILABLE {kind}: {exc}", file=sys.stderr, flush=True)
            continue
        print(f"DEVICE {kind}", file=sys.stderr, flush=True)
        return target
    print("DEVICE cpu (fallback)", file=sys.stderr, flush=True)
    return torch.device("cpu")


def release_cache():
    if device().type == "cuda":
        torch.cuda.empty_cache()
    elif device().type == "xpu":
        torch.xpu.empty_cache()
