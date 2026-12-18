import os
from pathlib import Path

BASE = Path(__file__).resolve().parent
if (BASE / ".env").exists():
    for line in (BASE / ".env").read_text(encoding="utf-8-sig").splitlines():
        if "=" in line and not line.startswith("#"):
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip())

ROOT = Path(os.getenv("MODEL_DIR", BASE / ".venv")).resolve()
COMFY = Path(os.getenv("COMFY_DIR", ROOT / "ComfyUI"))
NODE = Path(os.getenv("MEL_NODE", COMFY / "custom_nodes/ComfyUI-MelBandRoFormer-main"))
WEIGHT = Path(
    os.getenv(
        "MEL_WEIGHT", COMFY / "models/diffusion_models/MelBandRoformer_fp16.safetensors"
    )
)
import storage
DATA = storage.current()
if DATA.is_relative_to(BASE):
    raise ValueError("请把 DATA_DIR 设在项目目录之外")
STORE = DATA / "jobs"
if STORE.resolve().is_relative_to(BASE):
    raise ValueError("任务目录不能指向项目内部")
