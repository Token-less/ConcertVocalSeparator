import json
from contextlib import ExitStack
import sys
from pathlib import Path

import numpy as np
import soundfile as sf
import torch
from adapters import open_model

from scipy.signal import resample_poly

# One worker owns one stage. Weight per-clip progress by selected samples only.
segment = None


def report(stage, done=0, total=1):
    if segment:
        index, count, offset, length, samples = segment
        stage = f"第 {index}/{count} 段 · {stage}"
        done = offset + length * done // total
        total = samples
    print("PROGRESS", json.dumps([stage, done, total]), flush=True)


def save_window(folder, features, pair, rate, start, end):
    mono = pair.mean(axis=2)
    audio = resample_poly(mono, 16000, rate, axis=1)
    np.save(folder / f"voice-{len(features)}.npy", audio, allow_pickle=False)
    features.append(dict(start=start, end=end))


@torch.inference_mode()
def run(folder, adapter, p):
    global segment
    features = []
    with ExitStack() as stack:
        source = stack.enter_context(sf.SoundFile(folder / "input.wav"))
        assert source.samplerate == 48000 and source.channels == 2
        tick = 4800
        last = (len(source) + tick // 2) // tick
        ranges = p.get("ranges") or [(0, last)]
        cuts = [(a * tick, len(source) if b == last else b * tick) for a, b in ranges]
        total = sum(b - a for a, b in cuts)
        offset = 0
        outputs = {}
        for index, (start, end) in enumerate(cuts, 1):
            segment = (
                (index, len(cuts), offset, end - start, total)
                if p.get("ranges")
                else None
            )
            source.seek(start)
            data = source.read(end - start, dtype="float32")
            report("读取选段")
            print(f"Selected frames [{start}, {end})", flush=True)
            def capture(pair, left, right):
                begin = start // tick + round(left / 2400)
                stop = min(ranges[index-1][1], start // tick + round(right / 2400))
                if stop > begin:
                    save_window(folder, features, pair, 24000, begin, stop)

            options = dict(p, on_window=capture) if p["model"] == "unmixx" else p
            stems = adapter.separate(data, options, folder / "ref.wav")
            for name, signal in stems.items():
                if name not in outputs:
                    outputs[name] = stack.enter_context(
                        sf.SoundFile(
                            folder / (name + ".wav"), "w", 48000, 2, subtype="FLOAT"
                        )
                    )
                if signal.shape != data.shape or not np.isfinite(signal).all():
                    raise ValueError("分离音轨长度或数值异常")
                outputs[name].seek(start)
                outputs[name].write(signal)
            offset += end - start
            report("选段完成", 1, 1)
        # Preserve timestamps in the isolated tracks without running the gaps through AI.
        for output in outputs.values():
            if output.tell() < len(source):
                output.seek(len(source) - 1)
                output.write(np.zeros((1, 2), dtype="float32"))
    if features:
        (folder / "windows.json").write_text(json.dumps(features, allow_nan=False))


def run_stage(folders, *, batch):
    global segment
    import traceback

    with ExitStack() as stack:
        adapter = None
        model_name = None
        for folder in folders:
            segment = None
            try:
                params = json.loads((folder / "params.json").read_text())
                if adapter is None:
                    model_name = params["model"]
                    adapter = stack.enter_context(open_model(model_name, report))
                if params["model"] != model_name:
                    raise ValueError("同一阶段不能混用不同模型")
                run(folder, adapter, params)
            except Exception:
                if not batch:
                    raise
                traceback.print_exc()
                print("ITEM_FAILED", flush=True)
            else:
                if batch:
                    print("ITEM_OK", flush=True)


if __name__ == "__main__":
    if sys.argv[1] == "--stage":
        run_stage((Path(json.loads(line)) for line in sys.stdin), batch=True)
    else:
        run_stage([Path(sys.argv[1])], batch=False)
