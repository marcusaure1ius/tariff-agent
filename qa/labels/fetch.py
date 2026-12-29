"""Optional local labelling models. Only weights, tokenizer and JSON configuration."""

import os
import shutil
from pathlib import Path

MODELS = {
    "Qwen3-1.7B-4bit": "3b1b1768f8f8cf8351c712464f906e86c2b8269e",
    "granite-4.0-h-1b-4bit": "a5a21e23f01a461f501dcd2b7a34c9efc6fba6a6",
}
ROOT = Path(".local/reference-models").absolute()


def fetch():
    os.environ.update(
        HF_HUB_DISABLE_IMPLICIT_TOKEN="1",
        HF_HUB_DISABLE_TELEMETRY="1",
        HF_HOME=str(ROOT / "cache"),
        HF_HUB_DISABLE_XET="1",
        HF_HUB_DOWNLOAD_TIMEOUT="60",
    )
    from huggingface_hub import snapshot_download

    for model, revision in MODELS.items():
        if shutil.disk_usage(".").free < 8_500_000_000:
            raise SystemExit("Not enough space for model cache")
        path = snapshot_download(
            "mlx-community/" + model,
            revision=revision,
            allow_patterns=[
                "*.safetensors",
                "*.json",
                "*.txt",
                "*.jinja",
                "tokenizer.model",
                "LICENSE*",
                "README.md",
            ],
            local_dir=ROOT / model,
            token=False,
            max_workers=2,
        )
        if not list(Path(path).glob("*.safetensors")):
            raise RuntimeError("Missing model weights")
        print(model, revision, "OK", flush=True)


if __name__ == "__main__":
    fetch()
