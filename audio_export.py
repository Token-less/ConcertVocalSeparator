"""Audio download profiles and estimates for the complete rendered timeline."""

from hashlib import sha256
from pathlib import Path
from typing import Literal
from uuid import uuid4

Format = Literal["original", "flac", "wav", "mp3", "aac"]
MP3_RATES = (32, 40, 48, 56, 64, 80, 96, 112, 128, 160, 192, 224, 256, 320)


def profiles(audio, duration, ext):
    codec = audio.get("codec_name", "")
    rate = min(48000, max(8000, int(audio["sample_rate"])))
    channels = min(2, int(audio.get("channels") or 2))
    kbps = round(int(audio.get("bit_rate") or 0) / 1000)
    bits = int(audio.get("bits_per_raw_sample") or audio.get("bits_per_sample") or 24)
    bits = 16 if bits <= 16 else 24

    def make(suffix, encoder, hz=48000, ch=2, depth=24, bitrate=0):
        args = ["-c:a", encoder, "-ar", str(hz), "-ac", str(ch)]
        size = duration * hz * ch * depth / 8
        low = high = size
        if bitrate:
            args += ["-b:a", f"{bitrate}k"]
            low = high = duration * bitrate * 125
        elif encoder in ("flac", "alac"):
            args += ["-sample_fmt", "s16" if depth == 16 else "s32"]
            low, high = size * 0.4, size * 0.95
        return dict(
            ext=suffix,
            args=args,
            low=round(low),
            high=round(high),
            detail=f"{encoder.replace('libmp3lame', 'mp3').upper() if bitrate else suffix.upper()} · {str(bitrate) + ' kbps' if bitrate else str(depth) + ' bit'}",
        )

    result = dict(
        wav=make("wav", "pcm_s24le"),
        flac=make("flac", "flac"),
        mp3=make("mp3", "libmp3lame", bitrate=320),
        aac=make("m4a", "aac", bitrate=256),
    )
    if codec.startswith("pcm_"):
        original = make("wav", f"pcm_s{bits}le", rate, channels, bits)
    elif codec in ("flac", "alac"):
        original = make(
            "flac" if codec == "flac" else "m4a", codec, rate, channels, bits
        )
    elif codec == "mp3":
        rate = min(
            (8000, 11025, 12000, 16000, 22050, 24000, 32000, 44100, 48000),
            key=lambda n: abs(n - rate),
        )
        rates = (
            MP3_RATES
            if rate >= 32000
            else (8, 16, 24, 32, 40, 48, 56, 64, 80, 96, 112, 128, 144, 160)
        )
        original = make(
            "mp3",
            "libmp3lame",
            rate,
            channels,
            bitrate=min(rates, key=lambda n: abs(n - (kbps or 192))),
        )
    elif codec == "aac":
        original = make(
            "aac" if ext == ".aac" else "m4a",
            "aac",
            rate,
            channels,
            bitrate=max(16, min(kbps or 192, rate * channels * 6 // 1000)),
        )
    elif codec == "opus":
        original = make(
            "ogg",
            "libopus",
            48000,
            channels,
            bitrate=max(12, min(kbps or 128, 256 * channels)),
        )
    elif codec == "vorbis" and rate >= 32000:
        original = make(
            "ogg",
            "libvorbis",
            rate,
            channels,
            bitrate=max(48 * channels, min(kbps or 80 * channels, 128 * channels)),
        )
    else:
        original = dict(result["flac"], detail="无法匹配，改用 FLAC")
    result["original"] = original
    return result


def encode(path: Path, name: str, profile, ffmpeg):
    tag = sha256(" ".join(profile["args"]).encode()).hexdigest()[:12]
    dest = path.with_name(f"{path.stem}-{tag}.{profile['ext']}")
    if not dest.exists():
        tmp = dest.with_name(uuid4().hex + dest.suffix)
        try:
            ffmpeg("-i", path, *profile["args"], tmp)
            tmp.replace(dest)
        finally:
            tmp.unlink(missing_ok=True)
    return dest, Path(name).with_suffix(dest.suffix).name
