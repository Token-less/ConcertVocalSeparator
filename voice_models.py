"""Run speaker encoders on saved, unblended separation windows."""
import hashlib
import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

from settings import ROOT
from prepare_models import fetch, progress

CAM = "https://github.com/k2-fsa/sherpa-onnx/releases/download/speaker-recongition-models/3dspeaker_speech_campplus_sv_zh_en_16k-common_advanced.onnx"
HF = "https://huggingface.co/microsoft/wavlm-base-plus-sv/resolve/main/"
FILES = {
    "cam": [
        ("cam.onnx", CAM, "53cab20ba8f2eb2f6e2d89ecc18e88ef3222169b61b4419cbc13666744a4574b"),
    ],
    "ecapa": [
        ("ecapa.py", "https://raw.githubusercontent.com/modelscope/3D-Speaker/main/speakerlab/models/ecapa_tdnn/ECAPA_TDNN.py", "dfdfa7616986e8df9d9f9f358e19c83cf0a5c99cd12038fc1cbfb160e9e0169b"),
        ("ecapa.ckpt", "https://www.modelscope.cn/models/iic/speech_ecapa-tdnn_sv_zh-cn_3dspeaker_16k/resolve/master/ecapa-tdnn.ckpt", "00a9e6338d0c5ecd43c2b0c3a78dfdd47d99bc0e8182317b860f9424af36d39e"),
    ],
    "wavlm": [
        ("config.json", HF+"config.json", "c6ac8c0ce55b18d4612677931036fe5ce78093e87361c552a173f00a0bb07514"),
        ("pytorch_model.bin", HF+"pytorch_model.bin", "e906bce2fa42fb497a1d1a9ecf81548adb7e03b12a5644e32d2f42f0d6500fad"),
    ],
}


def directory(name):
    return ROOT / "voices" / name


def ready(name):
    base = directory(name)
    return all((base / f).is_file() for f,_,_ in FILES[name]) and (
        name != "wavlm" or (base/"lib/transformers/__init__.py").is_file())


def install(name):
    base = directory(name)
    base.mkdir(parents=True, exist_ok=True)
    for file,url,digest in FILES[name]:
        fetch(base/file, url, digest)
    if name == "wavlm":
        from install_runtime import index
        progress("安装 WavLM 依赖")
        subprocess.run([sys.executable,"-m","pip","--isolated","install","--no-compile","--upgrade",
            "--target",base/"lib","transformers==5.4.0","numpy>=2.2,<2.4",
            "--index-url",index(os.getenv("PACKAGE_SOURCE","mirror"))],check=True)


def encoder(name):
    base = directory(name)
    for f,_,digest in FILES[name]:
        with (base/f).open("rb") as stream:
            if hashlib.file_digest(stream,"sha256").hexdigest()!=digest:
                raise ValueError("音色模型校验失败")
    if name=="cam":
        import sherpa_onnx as s
        model=s.SpeakerEmbeddingExtractor(s.SpeakerEmbeddingExtractorConfig(
            model=str(base/"cam.onnx"),num_threads=4))
        def camp(x):
            stream=model.create_stream()
            stream.accept_waveform(16000,x)
            stream.input_finished()
            return model.compute(stream)
        return camp
    if name=="wavlm":
        sys.path.insert(0,str(base/"lib"))
        os.environ["HF_HUB_OFFLINE"]="1"
    import torch
    torch.set_num_threads(4)
    if name=="ecapa":
        import torchaudio
        spec=importlib.util.spec_from_file_location("voice_ecapa",base/"ecapa.py")
        module=importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        model=module.ECAPA_TDNN(80,channels=[1024]*4+[3072])
        model.load_state_dict(torch.load(base/"ecapa.ckpt",map_location="cpu",weights_only=True))
        model.eval()
        @torch.inference_mode()
        def ecapa(x):
            y=torchaudio.compliance.kaldi.fbank(torch.tensor(x)[None],num_mel_bins=80,sample_frequency=16000,dither=0)
            return model((y-y.mean(0))[None]).flatten().tolist()
        return ecapa
    from transformers import WavLMForXVector
    model=WavLMForXVector.from_pretrained(base,local_files_only=True).eval()
    @torch.inference_mode()
    def wavlm(x):
        audio=torch.tensor((x-x.mean())/(x.var()+1e-7)**0.5)[None]
        return model(audio).embeddings.flatten().tolist()
    return wavlm


def profile(name, folders):
    encode=None
    for folder in folders:
        result=folder/f"profiles-{name}.json"
        if result.exists():
            continue
        if encode is None:
            encode=encoder(name)
        import numpy as np
        items=json.loads((folder/"windows.json").read_text())
        output=[]
        for i,item in enumerate(items):
            pair=np.load(folder/f"voice-{i}.npy",allow_pickle=False)
            levels=np.sqrt((pair**2).mean(1)).tolist()
            if pair.shape[1]<16000:
                pair=np.pad(pair,((0,0),(0,16000-pair.shape[1])))
            a,b=[encode(x) for x in pair]
            output.append(dict(item,a=a,b=b,levels=levels))
        temp=result.with_suffix(".tmp")
        temp.write_text(json.dumps(output,allow_nan=False))
        temp.replace(result)


if __name__=="__main__":
    name=sys.argv[1]
    if sys.argv[2]=="install":
        install(name)
        progress("检查音色模型")
        encoder(name)
    else:
        profile(name,[Path(p) for p in json.load(sys.stdin)])
