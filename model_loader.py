import ast
import sys

from safetensors.torch import load_file

def load_mel(node, checkpoint):
    sys.path.insert(0, str(node))
    from model.mel_band_roformer import MelBandRoformer

    # Read the installed node's model settings without starting ComfyUI.
    tree = ast.parse((node / "nodes.py").read_text(encoding="utf-8-sig"))
    config = next(
        ast.literal_eval(item.value)
        for item in ast.walk(tree)
        if isinstance(item, ast.Assign)
        and getattr(item.targets[0], "id", "") == "model_config"
    )
    model = MelBandRoformer(**config).eval()
    model.load_state_dict(load_file(str(checkpoint)))
    return model
