"""Offline transcription in a separate process so playback remains responsive."""
import json
import os
from pathlib import Path
import subprocess
import sys

import numpy as np
import soundfile as sf
import soxr
from lyrics import unwanted

HERE = Path(__file__).resolve().parent
FFMPEG = HERE.parent / "tools/ffmpeg/ffmpeg.exe"


def extract(source, cache, device, rows=None):
    from faster_whisper import WhisperModel
    from opencc import OpenCC
    model = WhisperModel(str(HERE/"models/whisper-small"), device=device, compute_type="int8",
                         local_files_only=True, cpu_threads=4)
    # Subtract the cached backing track, including for songs prepared by the previous version.
    music = subprocess.check_output([str(FFMPEG), "-v","error","-nostdin","-protocol_whitelist",
        "file,pipe","-i",str(source),"-map","0:a:0","-ac","1","-ar","44100","-f","f32le","-"],
        creationflags=subprocess.CREATE_NO_WINDOW)
    original = np.frombuffer(music,"<f4")
    backing,rate = sf.read(cache/"backing.flac",dtype="float32",always_2d=True)
    backing = backing.mean(axis=1)
    n = min(len(original),len(backing))
    vocals = soxr.resample(original[:n]-backing[:n],rate,16000)
    vocals /= max(float(np.abs(vocals).max()),.001)
    with np.load(cache/"melody.npz") as melody:
        voiced = melody["times"][np.isfinite(melody["notes"])]
    if not len(voiced):
        return []
    if rows:
        return align(model, vocals, voiced, rows)
    # Skip long instrumental breaks and keep phrase boundaries away from model window edges.
    gaps = np.diff(voiced)
    ranges = []
    lo = 0
    while lo < len(voiced):
        hi = np.searchsorted(voiced,voiced[lo]+25)
        breaks = np.flatnonzero(gaps[lo:hi-1]>2.)
        if len(breaks):
            hi = lo+breaks[0]+1
        elif hi<len(voiced):
            first = np.searchsorted(voiced,voiced[lo]+13)
            if first < hi:
                hi = first+int(np.argmax(gaps[first:hi]))+1
        a = 0 if lo==0 else (voiced[lo-1]+voiced[lo])/2
        b = len(vocals)/16000 if hi==len(voiced) else (voiced[hi-1]+voiced[hi])/2
        if voiced[hi-1]-voiced[lo]>.45:
            ranges.append((max(a,voiced[lo]-.55),min(b,voiced[hi-1]+.5)))
        lo=hi
    convert = OpenCC("t2s").convert
    result = []
    def recognize(start,end):
        clip = vocals[round(start*16000):round(end*16000)]
        segments,_ = model.transcribe(clip,language="zh",beam_size=5,word_timestamps=True,
            condition_on_previous_text=False, temperature=0, no_speech_threshold=.65,
            repetition_penalty=1.12)
        groups = []
        for segment in segments:
            text = convert(segment.text).strip()
            if unwanted(text):
                continue
            words = [[round(start+w.start,3),round(start+w.end,3),convert(w.word)]
                     for w in segment.words or [] if w.word.strip()]
            if words:
                groups.append(words)
        return groups

    for start,end in ranges:
        groups = recognize(start,end)
        # Retry missing vocal spans with different window boundaries, without
        # overwriting valid words from the first pass.
        cursor = start
        for group in groups+[None]:
            limit = group[0][0] if group else end
            if limit-cursor>3 and np.count_nonzero((voiced>=cursor)&(voiced<limit))>80:
                middle=(cursor+limit)/2
                cuts=[cursor,middle,limit] if limit-cursor>10 else [cursor,limit]
                for a,b in zip(cuts,cuts[1:]):
                    result.extend(recognize(a,b))
            if group:
                result.append(group)
                cursor=group[-1][1]
        print(round(start,2),round(end,2),len(result),flush=True)
    return result


def align(model, vocals, voiced, rows):
    """Align individual Unicode characters against isolated vocals within each LRC line."""
    from faster_whisper.tokenizer import Tokenizer
    from faster_whisper.audio import pad_or_trim
    tok = Tokenizer(model.hf_tokenizer,True,task="transcribe",language="zh")
    timing = []
    for i,(start,text) in enumerate(rows):
        end = min(rows[i+1][0] if i+1<len(rows) else len(vocals)/16000, start+26)
        chars = [c for c in text if c.isalnum()]
        if not chars or end-start < .15 or len(chars)>100:
            timing.append([])
            continue
        region = voiced[(voiced>=start)&(voiced<end)]
        if len(region)>4:
            start = max(start,region[0]-.17)
            end = min(end,region[-1]+.14)
        features = model.feature_extractor(vocals[round(start*16000):round(end*16000)])
        encoded = model.encode(pad_or_trim(features))
        tokens = [tok.encode(c) for c in chars]
        edges = np.cumsum([0]+[len(t) for t in tokens])
        result = model.model.align(encoded,tok.sot_sequence,
            [sum(tokens,[])],features.shape[-1],median_filter_width=5)[0]
        path = np.array(result.alignments)
        jumps = path[np.r_[True,np.diff(path[:,0])>0],1]/model.tokens_per_second
        if len(jumps)<=edges[-1]:
            timing.append([])
            continue
        anchors = start+jumps[edges]
        anchors[0]=start
        anchors[-1]=end
        # Repair coincident token boundaries while preserving longer held notes.
        min_step = min(.09,(end-start)/len(chars)*.7)
        for k in range(1,len(chars)):
            anchors[k] = min(end-(len(chars)-k)*min_step,max(anchors[k],anchors[k-1]+min_step))
        timing.append(np.round(anchors,3).tolist())
    return timing


if __name__=="__main__":
    os.environ["HF_HUB_OFFLINE"]="1"
    rows=json.load(sys.stdin) if "--align" in sys.argv else None
    data = extract(Path(sys.argv[1]),Path(sys.argv[2]),sys.argv[3],rows)
    print("RESULT "+json.dumps(data,ensure_ascii=False))
