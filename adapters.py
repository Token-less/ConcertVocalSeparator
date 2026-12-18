"""Stage-scoped separation models. Input and stems are 48 kHz stereo arrays."""

from abc import ABC, abstractmethod
from contextlib import contextmanager
from pathlib import Path
from typing import Callable

import numpy as np
import torch
from scipy.signal import resample_poly

from inference_device import device as inference_device, release_cache
from settings import NODE, ROOT, WEIGHT


class Adapter(ABC):
    def __init__(self, report: Callable):
        self.report = report
        self.network = None

    @abstractmethod
    def load(self):
        """Return only reusable model state, never an individual file's query."""

    @abstractmethod
    def separate(
        self, data: np.ndarray, options: dict, reference: Path
    ) -> dict[str, np.ndarray]:
        """Return vocals/music or A/B with exactly the input frame count."""

    def close(self):
        self.network = None


class MelBand(Adapter):
    def load(self):
        from model_loader import load_mel

        return load_mel(NODE, WEIGHT).to(inference_device())

    def separate(self, data, options, reference):
        vocals = mel(self.network, data, self.report)
        return {"vocals": vocals, "music": data - vocals}


class Unmixx(Adapter):
    def load(self):
        from unmixx_adapter import load_network

        return load_network(ROOT / "unmixx")

    def separate(self, data, options, reference):
        from unmixx_adapter import separate

        a, b = separate(data, ROOT, self.report, network=self.network, on_window=options.get("on_window"))
        return {"A": a, "B": b}


MODELS = {
    "mel": ("MelBand", MelBand),
    "unmixx": ("UNMIXX", Unmixx),
}


@contextmanager
def open_model(name, report):
    label, adapter = MODELS[name]
    instance = adapter(report)
    try:
        report("加载 " + label)
        instance.network = instance.load()
        print("MODEL_READY", name, flush=True)
        yield instance
    finally:
        instance.close()


def mel(model, data, report):
    audio = resample_poly(data, 147, 160, axis=0)
    for size in (352800, 176400, 88200):
        try:
            result = overlap(model, audio, size, report)
            return resample_poly(result, 160, 147, axis=0)[: len(data)]
        except torch.OutOfMemoryError:
            if size == 88200:
                raise
        release_cache()


def overlap(model, audio, size, report):
    hop = size // 2
    padded = np.pad(audio, ((hop, size), (0, 0)), mode="reflect")
    result = np.zeros_like(padded)
    window = np.hanning(size + 1)[:-1, None].astype("float32")
    starts = range(0, len(padded) - size + 1, hop)
    for i, start in enumerate(starts):
        report("分离人声与伴奏", i, len(starts))
        part = torch.from_numpy(padded[start : start + size].T.copy()).to(inference_device())
        result[start : start + size] += model(part[None])[0].cpu().numpy().T * window
    return result[hop : hop + len(audio)]
