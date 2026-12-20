"""Offline worker for synchronized backing, guide vocals and target pitch."""
import os
import sys
import tempfile
import subprocess
from pathlib import Path

import numpy as np
import soundfile as sf
from swift_f0 import SwiftF0

HERE = Path(__file__).resolve().parent
FFMPEG = HERE.parent / "tools" / "ffmpeg" / "ffmpeg.exe"


def pitch(audio, rate):
    result = SwiftF0(threads=2, spin=False).detect(audio, rate, fmin=65, fmax=1100)
    valid = (result.confidence >= .58) & (result.loudness_db > -52) & (result.pitch_hz > 0)
    notes = np.full(len(valid), np.nan, dtype=np.float32)
    notes[valid] = 69 + 12 * np.log2(result.pitch_hz[valid] / 440)
    return result.timestamps, notes


def decode(source, rate):
    proc = subprocess.run([str(FFMPEG), "-nostdin", "-v", "error", "-protocol_whitelist", "file,pipe",
                           "-i", str(source), "-map", "0:a:0", "-vn", "-ac", "2", "-ar", str(rate),
                           "-f", "f32le", "-"], capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW)
    if proc.returncode or not proc.stdout:
        raise ValueError("无法读取音轨，请检查文件是否损坏、加密，或视频是否含有声音。")
    return np.frombuffer(proc.stdout, "<f4").reshape(-1, 2).T.copy()


def separate(source, dest, cpu=False):
    import torch
    from demucs.hf import load_safetensors_model
    from demucs.apply import apply_model
    print("正在读取歌曲", flush=True)
    model = load_safetensors_model(HERE / "models" / "955717e8.safetensors").eval()
    rate = model.samplerate
    device = "cuda" if not cpu and torch.cuda.is_available() else "cpu"
    if device == "cpu":
        torch.set_num_threads(min(6, os.cpu_count() or 2))
    mix = torch.from_numpy(decode(source, rate))
    if mix.shape[1] < rate:
        raise ValueError("音频太短，至少需要 1 秒。")
    ref = mix.mean(0)
    mean, std = ref.mean(), ref.std()
    if not std > 1e-7:
        raise ValueError("歌曲中没有可辨认的声音。")
    def update(info):
        if info["state"] == "start":
            pct = min(99, round(info["segment_offset"] * 100 / mix.shape[1]))
            print(f"正在分离原唱和伴奏  ·  {pct}%  ·  {'显卡' if device == 'cuda' else 'CPU'}", flush=True)
    with torch.inference_mode():
        result = apply_model(model, ((mix-mean)/std)[None], device=device, shifts=0,
                             split=True, callback=update)
        vocals = result[0, model.sources.index("vocals")] * std + mean
        backing = (mix - vocals).T.contiguous().numpy()
        gain = .94 / max(.94, float(np.max(np.abs(backing))))
        backing *= gain
    dest.parent.mkdir(exist_ok=True, parents=True)
    with tempfile.TemporaryDirectory(dir=dest.parent) as temp:
        folder = Path(temp) / "song"
        folder.mkdir()
        guide = folder / "vocals.flac"
        sf.write(guide, vocals.T.numpy() * gain, rate, subtype="PCM_16")
        if dest.exists():
            # Upgrade previous caches without replacing their music, pitch or lyrics.
            if not (dest / guide.name).exists():
                os.replace(guide, dest / guide.name)
            return
        write_backing(folder, dest, backing, vocals, rate)


def write_backing(folder, dest, backing, vocals, rate):
    print("正在提取原唱音高", flush=True)
    times, notes = pitch(vocals.mean(0).numpy(), rate)
    if np.isfinite(notes).sum() < 10:
        raise ValueError("没有找到清晰的原唱，请选择带人声的歌曲。")
    sf.write(folder / "backing.flac", backing, rate, subtype="PCM_16")
    np.savez(folder / "melody.npz", times=times, notes=notes)
    if not dest.exists():
        folder.rename(dest)


if __name__ == "__main__":
    separate(Path(sys.argv[1]), Path(sys.argv[2]), "--cpu" in sys.argv)

