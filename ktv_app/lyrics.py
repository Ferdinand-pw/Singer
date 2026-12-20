"""Prefer local timed lyrics, then transcribe the isolated vocals in the background."""
import bisect
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

STAMP = re.compile(r"\[(\d{1,3}):([0-5]\d)(?:[.:](\d{1,3}))?\]")
HERE = Path(__file__).resolve().parent
MARK = re.compile(r"<(\d{1,3}):([0-5]\d)(?:[.:](\d{1,3}))?>")
CREDIT = re.compile(r"^(?:[【\[(（\s♪♫]*)(?:(?:字幕|歌[词詞]|翻[译譯]|听译|校对|制作|lrc|lyrics?|subtitles?)"
                    r"\s*(?:提供者?|制作|编辑|整理|翻译|来源|贡献|by|[:：]|来自)|"
                    r"(?:作词|填词|作曲|编曲|词曲|演唱|音乐制作人|歌手|词|曲|混音|录音|by)\s*[:：]|"
                    r"(?:字幕组|词曲提供|请关注|感谢观看|谢谢观看|感谢收看|请订阅|未经许可|未经授权|以下是简体中文歌曲))",re.I)


def unwanted(text):
    return bool(CREDIT.search(text.strip()) or re.search(r"(.{2,10})\1{6,}", text))


class Rows(list):
    def __init__(self, data=(), cues=None):
        super().__init__(data)
        self.cues = cues or {}


def seconds(m):
    return int(m[1])*60+int(m[2])+float("0."+(m[3] or "0"))


def parse(text):
    offset = re.search(r"\[offset:\s*([+-]?\d+)\]", text, re.I)
    shift = int(offset[1])/1000 if offset else 0
    rows, cues = {}, {}
    for line in text.splitlines():
        raw = STAMP.sub("",line)
        lyric = MARK.sub("",raw).strip()
        if unwanted(lyric):
            continue
        marks = list(MARK.finditer(raw))
        for m in STAMP.finditer(line):
            t = max(0,seconds(m)-shift)
            if not rows.get(t):
                rows[t] = lyric
                if marks:
                    count = sum(c.isalnum() for c in lyric)
                    aligned = [seconds(a)-shift for a in marks]
                    if len(aligned) in (count,count+1) and all(a<b for a,b in zip(aligned,aligned[1:])):
                        cues[t] = aligned
    return Rows(sorted(rows.items()), cues) if any(rows.values()) else Rows()


def read_lrc(path):
    try:
        raw = path.read_bytes()
        for encoding in ("utf-8-sig","utf-16","gb18030"):
            try:
                rows = parse(raw.decode(encoding))
                if rows:
                    return rows
            except UnicodeError:
                continue
    except OSError:
        pass
    return []


def embedded(source):
    import mutagen
    try:
        tags = mutagen.File(source).tags
        for key, value in tags.items():
            if key.startswith("SYLT") and value.format == 2:
                return Rows(sorted((ms/1000,word.strip()) for word,ms in value.text if word.strip() and not unwanted(word)))
            if "lyric" in key.lower() or key.startswith(("USLT","©lyr")):
                for text in value if isinstance(value,list) else [value]:
                    rows = parse(str(text))
                    if rows:
                        return rows
    except Exception:
        pass
    return []


def current(rows, t):
    if not rows:
        return "", ""
    i = bisect.bisect_right(rows,t,key=lambda r:r[0])-1
    next_line = next((line for _,line in rows[i+1:] if line),"")
    return (rows[i][1] if i>=0 else ""), next_line


def to_lines(groups):
    rows=[]
    for group in groups:
        phrase=""
        for start,end,word in group:
            if phrase and (start-last>.65 or len(phrase)>=18 or
                           (word.startswith(" ") and len(phrase)>=6 and start-begin>2.5)):
                rows.append((begin,last,phrase.strip()))
                phrase=""
            if not phrase:
                begin=start
            phrase+=word
            last=end
        if phrase.strip():
            rows.append((begin,last,phrase.strip()))
    output=[]
    for i,(start,end,text) in enumerate(rows):
        output.append((start,text))
        if i==len(rows)-1 or rows[i+1][0]-end>4:
            output.append((end+.65,""))
    return sorted(output)


def save_lrc(path,rows):
    lines=[]
    for t,text in rows:
        minutes,cs=divmod(round(t*100),6000)
        lines.append(f"[{minutes:02d}:{cs//100:02d}.{cs%100:02d}]{text}")
    with tempfile.NamedTemporaryFile(mode="w",encoding="utf8",dir=path.parent,delete=False) as f:
        f.write("\n".join(lines)+"\n")
    os.replace(f.name,path)


def worker(source,cache,stop,rows=None):
    env = dict(os.environ,PYTHONUTF8="1",HF_HUB_OFFLINE="1")
    torch_lib = Path(sys.executable).parent / "Lib/site-packages/torch/lib"
    env["PATH"] = str(torch_lib)+os.pathsep+env.get("PATH","")
    for device in ("cuda","cpu"):
        args = [sys.executable,"-u",str(HERE/"lyric_worker.py"),str(source),str(cache),device]
        payload = None
        if rows:
            args.append("--align")
            payload = json.dumps(rows)
        with subprocess.Popen(args,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,env=env,
                              encoding="utf8",errors="replace",creationflags=subprocess.CREATE_NO_WINDOW) as proc:
            while True:
                if stop.is_set():
                    if proc.poll() is None:
                        proc.terminate()
                    return []
                try:
                    output,_ = proc.communicate(payload,timeout=.35)
                    break
                except subprocess.TimeoutExpired:
                    payload = None
                    continue
            if not proc.returncode and "RESULT " in output:
                return json.loads(output.split("RESULT ")[-1])
    return []


def resolve(source,cache,stop,preview=None):
    known = read_lrc(source.with_suffix(".lrc")) or embedded(source)
    cached=cache/"lyrics.lrc"
    if not known and cached.exists():
        known = read_lrc(cached)
        # A credit hallucination in a previous automatic transcript can hide an entire verse.
        if any(unwanted(STAMP.sub("",s)) for s in cached.read_text(encoding="utf-8-sig").splitlines()):
            known = []
    if not known and not stop.is_set():
        generated = to_lines(worker(source,cache,stop))
        if generated:
            save_lrc(cached,generated)
        known = read_lrc(cached)
    if not known or stop.is_set():
        return Rows()
    rows = Rows(known,dict(getattr(known,"cues",{})))
    fingerprint = hashlib.sha256(json.dumps(rows).encode()).hexdigest()[:16]
    timing = cache/f"chars-v1-{fingerprint}.json"
    if all(not s or t in rows.cues for t,s in rows):
        return rows
    aligned = []
    if timing.exists():
        try:
            aligned = json.loads(timing.read_text(encoding="utf8"))
        except (OSError,ValueError):
            pass
    if not aligned:
        if preview:
            preview(Rows(rows,dict(rows.cues)))
        aligned = worker(source,cache,stop,rows)
        if aligned and not stop.is_set():
            timing.write_text(json.dumps(aligned),encoding="utf8")
    for (t,text),edges in zip(rows,aligned):
        if edges and len(edges)==1+sum(c.isalnum() for c in text):
            rows.cues.setdefault(t,edges)
    return rows


def frame(rows, now, duration):
    """Return the line, next line, number of sung characters and current character index."""
    text, following = current(rows,now)
    if not text:
        return text,following,0,-1
    index = bisect.bisect_right(rows,now,key=lambda row:row[0])-1
    start = rows[index][0]
    end = rows[index+1][0] if index+1<len(rows) else duration
    chars = [i for i,c in enumerate(text) if c.isalnum()]
    if not chars:
        return text,following,0,-1
    edges = getattr(rows,"cues",{}).get(start)
    if not edges:
        span = min(end-start,max(1,len(chars)*.75))
        edges = [start+span*i/len(chars) for i in range(len(chars)+1)]
    pos = bisect.bisect_right(edges,now)-1
    if pos<0:
        return text,following,0,-1
    if pos>=len(chars):
        return text,following,len(text),-1
    return text,following,chars[pos],chars[pos]

