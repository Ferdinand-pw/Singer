"""Local music preparation, duplex recording and pitch analysis."""
import hashlib
import os
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

import numpy as np
import soundfile as sf

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE / "vendor"))
import sounddevice as sd
from separate import FFMPEG, pitch

CACHE = ROOT / "伴奏缓存"
RECORDINGS = ROOT / "我的录音"
RATE = 48000
HIDDEN = subprocess.CREATE_NO_WINDOW
MEDIA = frozenset("""
    mp3 mp2 mp1 mpa wav wave w64 rf64 flac ape alac m4a m4b m4r aac adts ac3 eac3
    ogg oga opus vorbis spx wma asf aif aiff aifc caf au snd amr awb 3ga
    mka mpc mp+ wv tta tak dts dtshd dsf dff m4p ra rm ram
    mp4 m4v mov mkv webm avi flv f4v mpg mpeg wmv ts m2ts mts vob 3gp 3g2 rmvb ogv
""".split())


def scan(folder):
    return sorted((p for p in Path(folder).rglob("*") if p.suffix[1:].lower() in MEDIA
                   and p.is_file() and RECORDINGS not in p.parents and CACHE not in p.parents),
                  key=lambda p: (p.name.casefold(),str(p.parent).casefold()))


def song_cache(path):
    with path.open("rb") as f:
        key = hashlib.file_digest(f, "sha256").hexdigest()[:24]
    return CACHE / key


def prepare(path, progress, cancel):
    dest = song_cache(path)
    if not (dest / "vocals.flac").exists():
        for cpu in (False, True):
            if cancel.is_set():
                return
            progress("正在加载分离模型" if not cpu else "显卡不可用，正在改用 CPU")
            args = [sys.executable, "-u", str(HERE / "separate.py"), str(path), str(dest)]
            errors = []
            with subprocess.Popen(args + (["--cpu"] if cpu else []), stdout=subprocess.PIPE,
                                  stderr=subprocess.STDOUT, encoding="utf-8", errors="replace",
                                  env=dict(os.environ, PYTHONUTF8="1"), creationflags=HIDDEN) as process:
                for line in process.stdout:
                    if cancel.is_set():
                        process.terminate()
                        return
                    if line.startswith("正在"):
                        progress(line.strip())
                    elif line.strip():
                        errors.append(line.strip())
                if process.wait() == 0 and (dest / "vocals.flac").exists():
                    break
            detail = "\n".join(errors[-12:])
            if cpu or not any(x in detail.lower() for x in ("cuda","cudnn","cublas","out of memory")):
                raise RuntimeError(errors[-1] if errors else "分离失败，请检查歌曲是否能正常播放。")
    with np.load(dest / "melody.npz") as data:
        return dest / "backing.flac", data["times"], data["notes"]


def render(backing, key):
    cmd = [str(FFMPEG), "-nostdin", "-v", "error", "-i", str(backing)]
    if key:
        cmd += ["-af", f"rubberband=pitch={2**(key/12):.10f}:tempo=1:channels=together"]
    cmd += ["-ac", "2", "-ar", str(RATE), "-f", "f32le", "-"]
    data = subprocess.run(cmd, capture_output=True, creationflags=HIDDEN)
    if data.returncode:
        raise RuntimeError(data.stderr.decode("utf-8", "replace")[-350:])
    arr = np.frombuffer(data.stdout, dtype="<f4").reshape(-1, 2)
    if not len(arr):
        raise ValueError("没有可播放的伴奏。")
    return arr


def fit_frames(track, frames):
    if len(track) >= frames:
        return track[:frames]
    return np.pad(track, ((0,frames-len(track)),(0,0)))


def render_pair(backing, key):
    """Render both stems at the same pitch and sample rate before opening playback."""
    with ThreadPoolExecutor(max_workers=1) as pool:
        guide = pool.submit(render, backing.with_name("vocals.flac"), key)
        music = render(backing, key)
        return music, fit_frames(guide.result(), len(music))


def devices():
    """Offer microphones compatible with the default output's PortAudio host."""
    info = sd.query_devices()
    m = sd.default.device[0]
    default_out = sd.default.device[1]
    host = info[default_out]["hostapi"] if default_out >= 0 else 0
    inputs = [i for i, d in enumerate(info) if d["hostapi"] == host and d["max_input_channels"]]
    inputs.sort(key=lambda i: i != m)
    return [(i, info[i]["name"]) for i in inputs]


def detect_live(signal):
    """Normalized autocorrelation over the latest ~65 ms, using the earliest strong peak."""
    x = signal[::4].astype(np.float64)
    if len(x) < 550:
        return np.nan
    x -= x.mean()
    if np.mean(x*x) < 0.002**2:
        return np.nan
    spec = np.fft.rfft(x, 2048)
    corr = np.fft.irfft(spec*spec.conjugate(), 2048)[:187]
    sums = np.r_[0., np.cumsum(x*x)]
    lags = np.arange(len(corr))
    scores = 2*corr / np.maximum(1e-10, sums[-1-lags]+sums[-1]-sums[lags])
    peaks = np.where((scores[1:-1] > scores[:-2]) & (scores[1:-1] >= scores[2:]))[0]+1
    peaks = peaks[(peaks >= 11) & (scores[peaks] > .65)]
    if not len(peaks):
        return np.nan
    k = peaks[scores[peaks] >= .91*scores[peaks].max()][0]
    a,b,c = scores[k-1:k+2]
    delay = k + .5*(a-c)/(a-2*b+c)
    return 69 + 12*np.log2((RATE/4)/delay/440)


class Take:
    """Playback and voice share a sample timeline. No mic monitoring or disk I/O in callback."""
    def __init__(self, backing, recording=False, key=0, guide=None):
        self.music = backing
        self.guide = guide
        self.guide_volume = 0.
        self._guide_level = 0.
        self.key = key
        self.pos = -RATE
        self.recorded = 0
        self.recent = np.zeros(3072, np.float32)
        self.voice = None
        self.armed = recording
        self.changes = []
        if recording:
            self.arm()
        self.delay = None
        self.paused = False
        self.finished = False
        self.dropouts = 0
        self.stream = None
        self.gain = .72
        self.level = 0.

    def arm(self):
        """Only allocate a full take when the singer explicitly selects recording."""
        self.armed = True
        self.offset = self.recorded
        self.voice = np.zeros(len(self.music)-self.offset, np.float32)
        self.changes = [(0,self.key)]
        self.recorded_music = self.music[self.offset:]

    def detach(self):
        """Called while paused or stopped. Keep only the selected recording interval."""
        if self.voice is None:
            return None
        n = self.recorded-self.offset
        self.armed = False
        clip = None
        if n>0:
            clip = Take(self.recorded_music[:n])
            clip.voice = self.voice[:n]
            clip.recorded = n
            clip.offset = self.offset
            clip.dropouts = self.dropouts
            clip.changes = list(self.changes)
        self.voice = self.recorded_music = None
        return clip

    def retune(self, music, key, guide=None):
        """Keep the original backing for the already recorded prefix."""
        music = fit_frames(music, len(self.music))
        self.guide = fit_frames(guide, len(music)) if guide is not None else None
        if self.armed:
            at = self.recorded-self.offset
            self.recorded_music = np.concatenate([self.recorded_music[:at],music[self.recorded:]])
            self.changes = [(p,k) for p,k in self.changes if p<at]+[(at,key)]
        self.music,self.key = music,key

    def start(self, mic):
        self.stream = sd.Stream(samplerate=RATE, blocksize=960, channels=(1,2),
                                device=(mic,sd.default.device[1]), dtype="float32",
                                latency="low", callback=self.callback)
        self.stream.start()

    def callback(self, inp, out, frames, timing, status):
        out.fill(0)
        if self.paused or self.finished:
            return
        if status:
            self.dropouts += 1
        if self.delay is None:
            delay = timing.outputBufferDacTime - timing.inputBufferAdcTime
            if not .002 < delay < .8:
                delay = sum(self.stream.latency) if self.stream else 0
            if delay <= 0:
                delay = 0
            self.delay = round(delay * RATE)
        n = len(self.music)
        p = self.pos
        lo, hi = max(0, -p), min(frames, n-p)
        if hi > lo:
            # The guide only enters the output buffer, never the backing used for export.
            block = out[lo:hi]
            np.multiply(self.music[p+lo:p+hi], self.gain, out=block)
            target = self.guide_volume
            if self.guide is not None and (target or self._guide_level):
                level = target
                if target != self._guide_level:
                    # Ramp over one audio block to avoid clicks when toggling mid-note.
                    level = np.linspace(self._guide_level,target,hi-lo,dtype=np.float32)[:,None]
                    self._guide_level = target
                block += self.guide[p+lo:p+hi] * (self.gain * level)
                np.clip(block,-1.,1.,out=block)
        start = p - self.delay
        lo, hi = max(0, -start), min(frames, n-start)
        if hi > lo:
            samples = inp[lo:hi,0]
            count = min(len(samples),len(self.recent))
            self.recent[:-count] = self.recent[count:]
            self.recent[-count:] = samples[-count:]
            if self.armed:
                self.voice[start+lo-self.offset:start+hi-self.offset] = samples
            self.recorded = start+hi
        self.level = float(np.max(np.abs(inp[:,0])))
        self.pos += frames
        if self.recorded >= n:
            self.finished = True
            raise sd.CallbackStop

    def stop(self):
        self.finished = True
        if self.stream:
            self.stream.close()
            self.stream = None

    def live_note(self):
        end = self.recorded
        return (end-1536)/RATE, detect_live(self.recent.copy())

    def save(self, source, key, times, notes):
        """Save dry voice first so an encoder failure cannot discard the recording."""
        n = self.recorded
        if not n or self.voice is None:
            raise ValueError("还没有开始录音。")
        RECORDINGS.mkdir(exist_ok=True, parents=True)
        shift = "多段变调" if len(self.changes)>1 else f"{key:+d}半音"
        name = datetime.now().strftime("%Y%m%d-%H%M%S") + " " + source.stem[:48] + " " + shift
        folder = RECORDINGS / name
        if folder.exists():
            folder = RECORDINGS / f"{name} {time.time_ns()%1000000}"
        folder.mkdir()
        vocal = self.voice[:n]
        raw = folder / "我的人声.wav"
        sf.write(raw, vocal, RATE, subtype="PCM_24")
        peak = float(np.max(np.abs(vocal)))
        boost = min(8., .8/max(.001, peak))
        mixed = .48*self.music[:n]+(.78*boost*vocal)[:,None]
        mixed /= max(1., float(np.max(np.abs(mixed)))/.97)
        with tempfile.TemporaryDirectory(dir=folder) as tmp:
            tmpwav = Path(tmp) / "mix.wav"
            sf.write(tmpwav, mixed, RATE)
            proc = subprocess.run([str(FFMPEG), "-v", "error", "-nostdin", "-i", str(tmpwav),
                                   "-b:a", "192k", str(folder / "演唱混音.mp3")],
                                  capture_output=True, creationflags=HIDDEN)
            if proc.returncode:
                tmpwav.rename(folder / "演唱混音.wav")
        message = "已保存混音和单独人声"
        summary = "录音已保存"
        if peak < .004:
            message = "已保存，但麦克风声音很小，请检查输入设备"
        try:
            vt, vn = pitch(vocal, RATE)
            positions,keys = zip(*(self.changes or [(0,key)]))
            shifts = np.asarray(keys)[np.searchsorted(positions,vt*RATE,side="right")-1]
            target = notes[np.minimum(np.searchsorted(times,vt+self.offset/RATE),len(notes)-1)] + shifts
            error = vn-target
            ok = np.isfinite(error)
            key_log = "，".join(f"{pos/RATE:.1f} 秒起 {k:+d} 半音" for pos,k in zip(positions,keys))
            lines = [f"歌曲　{source.stem}", f"变调　{key_log}", f"演唱时长　{n/RATE:.1f} 秒",
                     "仅比较原唱与麦克风都有稳定音高的部分，结果可能受分离效果、伴奏串音和设备延迟影响。",
                     "正数表示偏高，负数表示偏低，100 音分等于一个半音。"]
            if ok.sum() > 60:
                cents = error[ok]*100
                summary = f"音高偏差中位数 {np.median(cents):+.0f} 音分"
                lines += [f"可比较时长　{ok.sum()*.016:.1f} 秒",
                          f"音高偏差中位数　{np.median(cents):+.0f} 音分",
                          f"相差不超过半音的一半　{np.mean(np.abs(cents)<=50):.0%}"]
                spans = []
                for i in range(0,len(error),250):
                    segment = error[i:i+250]
                    if np.isfinite(segment).sum() >= 65:
                        spans.append((np.nanmedian(np.abs(segment)),vt[i],np.nanmedian(segment)))
                if spans:
                    lines.append("\n建议回听的片段（每段约 4 秒）")
                    for _, t, delta in sorted(spans, reverse=True)[:3]:
                        lines.append(f"{int(t)//60:02d}:{int(t)%60:02d} 起　偏差中位数 {delta*100:+.0f} 音分")
            else:
                lines.append("可比较的人声不足，请检查麦克风并使用耳机。")
            if self.dropouts:
                lines.append(f"音频设备报告 {self.dropouts} 次缓冲异常，请留意断音。")
            lines += ["\n供 AI 点评时参考的问题", "请结合单独人声和混音，从音准、节拍和换气三个方面点评。请标出值得重听的时间点，并给出下一次练习的具体方法。"]
            (folder / "练习记录.txt").write_text("\n".join(lines), encoding="utf-8-sig")
        except Exception:
            message += "。未能生成音高统计"
        return folder, message, summary

