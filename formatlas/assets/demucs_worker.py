"""Run the bundled workflow with the separate Demucs Python environment."""

import argparse
import hashlib
import random
from fractions import Fraction
from pathlib import Path

import numpy as np
import soundfile as sf
import torch
from demucs.apply import apply_model
from demucs.htdemucs import HTDemucs
from demucs.states import load_model
from numpy._core.multiarray import scalar


def model_from_checkpoint(path: Path, expected_digest: str):
    allowed = [HTDemucs, Fraction, np.dtype, type(np.dtype("float64")), (scalar, "numpy.core.multiarray.scalar")]
    with path.open("rb") as checkpoint:
        if hashlib.file_digest(checkpoint, "sha256").hexdigest() != expected_digest:
            raise ValueError("Demucs model dosyası doğrulanamadı.")
        checkpoint.seek(0)
        with torch.serialization.safe_globals(allowed):
            package = torch.load(checkpoint, map_location="cpu", weights_only=True)
    return load_model(package).eval()


def mix_parts(waveform, options):
    ref = waveform.mean(0)
    center = ref.mean()
    scale = ref.std(unbiased=False)
    if scale < 1e-8:
        scale = waveform.std(unbiased=False)
    if scale < 1e-8:
        quiet = torch.zeros_like(waveform)
        if options.four:
            return {"vokal": quiet, "davul": quiet, "bas": quiet, "diger": waveform}
        return {"vokal": quiet, "eslik": waveform}

    model = model_from_checkpoint(options.model, options.sha256)
    normalized = (waveform - center) / scale
    with torch.inference_mode():
        estimated = apply_model(model, normalized[None], device="cpu", shifts=1, progress=True)[0] * scale
    parts = dict(zip(model.sources, estimated))
    voice = parts["vocals"]
    if not options.four:
        return {"vokal": voice, "eslik": waveform - voice}
    drums, bass = parts["drums"], parts["bass"]
    return {"vokal": voice, "davul": drums, "bas": bass, "diger": waveform - voice - drums - bass}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("source", type=Path)
    parser.add_argument("destination", type=Path)
    parser.add_argument("model", type=Path)
    parser.add_argument("sha256")
    parser.add_argument("format", choices=("wav", "flac"))
    parser.add_argument("--four", action="store_true")
    options = parser.parse_args()
    random.seed(0)
    torch.manual_seed(0)
    torch.set_num_interop_threads(1)
    samples, rate = sf.read(options.source, dtype="float32", always_2d=True)
    if rate != 44_100 or samples.shape[1] != 2 or not len(samples) or not np.isfinite(samples).all():
        raise ValueError("Ses örnekleri okunamadı.")
    parts = mix_parts(torch.from_numpy(samples.T.copy()), options)
    peak = max(float(part.abs().max()) for part in parts.values())
    damping = 0.999 / peak if peak > 0.999 else 1.0
    for name, part in parts.items():
        output = options.destination / f"{name}.{options.format}"
        sf.write(output, (part.T * damping).numpy(), rate, subtype="PCM_24")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
