"""Run the pinned UNMIXX network on vocal excerpts, keeping the two outputs aligned."""

import hashlib
import shutil
import sys
from tempfile import TemporaryDirectory
from pathlib import Path

from inference_device import device as inference_device
import numpy as np
import torch
import yaml
from scipy.signal import resample_poly

CHECKSUM = "edd8bd0782f85ebb8a6b26bec47808b3130d15c2ccd49c741d2ff5983cb6c359"


def load_network(root):
    print("Loading UNMIXX checkpoint",flush=True)
    checkpoint = root / "ckpt/best.ckpt"
    if hashlib.sha256(checkpoint.read_bytes()).hexdigest() != CHECKSUM:
        raise ValueError("UNMIXX 权重校验失败")
    config = yaml.safe_load((root / "ckpt/conf.yml").read_text(encoding="utf8"))
    # The upstream layers package imports the training stack. Stage only the
    # inference modules, replacing Asteroid's last-axis length match with F.pad.
    source = root / "look2hear/models"
    with TemporaryDirectory() as temp:
        package = Path(temp) / "unmixx_infer"
        package.mkdir()
        for file in (
            "base_model.py",
            "layers/activations.py",
            "layers/normalizations.py",
        ):
            shutil.copyfile(source / file, package / Path(file).name)
        code = (source / "unmixx_model.py").read_text(encoding="utf8")
        code = code.replace("from look2hear.models.layers import", "from . import")
        code = code.replace("from asteroid.utils.torch_utils import pad_x_to_y", "")
        code = code.replace(
            "pad_x_to_y(output, input)",
            "F.pad(output, (0, nsample - output.shape[-1]))",
        )
        (package / "network.py").write_text(code, encoding="utf8")
        sys.path.insert(0, temp)
        try:
            from unmixx_infer.network import UNMIXX
        finally:
            sys.path.remove(temp)
    model = UNMIXX(
        sample_rate=config["datamodule"]["data_config"]["sample_rate"],
        **config["audionet"]["audionet_config"],
    )
    state = torch.load(checkpoint, weights_only=True, map_location="cpu")
    model.load_state_dict(
        {
            k.removeprefix("audio_model."): v
            for k, v in state.get("state_dict", state).items()
        }
    )
    return model.eval().to(inference_device())


def align(pair, previous):
    if np.dot(pair[0] - pair[1], previous[0] - previous[1]) < 0:
        return pair[::-1]
    return pair


@torch.inference_mode()
def separate(data, root, report, *, network=None, on_window=None):
    model = network if network is not None else load_network(root / "unmixx")
    signal = resample_poly(data, 1, 2, axis=0)
    size = 24000 * 10
    overlap = 24000 * 2
    step = size - overlap
    count = max(1, (len(signal) - overlap + step - 1) // step)
    result = np.zeros((2, *signal.shape), dtype=np.float32)
    ramp = np.linspace(0, 1, overlap, dtype=np.float32)[None, :, None]
    for i in range(count):
        start = i * step
        block = signal[start : start + size]
        # The reference forward pass expects a single mono item. Align the
        # second channel to the first before matching adjacent windows.
        channels = []
        for channel in range(2):
            report("UNMIXX 齐唱分离", 2 * i + channel, 2 * count)
            x = torch.from_numpy(block[:, channel].copy()).to(inference_device())
            x = torch.nn.functional.pad(x, (0, max(0, 24000 - len(block))))
            pair = (
                model(x[None, None], istest=True)[0]
                .reshape(2, -1)[:, : len(block)]
                .cpu()
                .numpy()
            )
            channels.append(align(pair, channels[0]) if channel else pair)
        current = np.stack(channels, axis=-1)
        dest = result[:, start : start + len(block)]
        if i:
            old = dest[:, :overlap].mean(2)
            new = current[:, :overlap].mean(2)
            if np.dot(new[0] - new[1], old[0] - old[1]) < 0:
                current = current[::-1].copy()
        if on_window is not None:
            # Capture both complete outputs before overlap blending.
            left = start + (overlap // 2 if i else 0)
            right = start + len(block) - (overlap // 2 if i + 1 < count else 0)
            on_window(current, left, right)
        if i:
            current[:, :overlap] = (
                dest[:, :overlap] * (1 - ramp) + current[:, :overlap] * ramp
            )
        dest[:] = current
    return resample_poly(result, 2, 1, axis=1)[:, : len(data)]
