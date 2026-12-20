"""Split a trusted complete Windows package without recompressing the models or CUDA DLLs."""
from pathlib import Path
from contextlib import ExitStack
from copy import copy
from zipfile import ZipFile, ZIP_DEFLATED
import struct
import json
import hashlib
import sys

ROOT = Path(__file__).resolve().parents[1]
PREFIX = "练歌房/"
LIB = PREFIX+"runtime/Lib/site-packages/torch/lib/"
BIG = ("torch_cuda.dll","cublasLt64_12.dll","cudnn_engines_precompiled64_9.dll","cusparse64_12.dll")
APP = ("app.py","audio.py","lyrics.py","lyric_worker.py","separate.py","restore.py")
MSVC = "89f70d1a37bb64164cdb09d02dd82d6b1400e1310be2995b4ed5a9f23efe2222"


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f,"sha256").hexdigest()


def copy_compressed(src, dst, item):
    # Preserve the original local ZIP header, compressed stream and checksums.
    if item.flag_bits & 9 or item.file_size>=2**31:
        raise ValueError("Expected an unencrypted, non-streaming ZIP entry")
    src.fp.seek(item.header_offset)
    header=src.fp.read(30)
    if not header.startswith(b"PK\x03\x04"):
        raise ValueError(item.filename)
    remaining=sum(struct.unpack_from("<HH",header,26))+item.compress_size
    cloned=copy(item)
    cloned.header_offset=dst.start_dir
    dst.fp.seek(dst.start_dir)
    dst.fp.write(header)
    while remaining:
        block=src.fp.read(min(2**20,remaining))
        if not block:
            raise EOFError(item.filename)
        dst.fp.write(block)
        remaining-=len(block)
    dst.filelist.append(cloned)
    dst.NameToInfo[cloned.filename]=cloned
    dst.start_dir=dst.fp.tell()
    dst._didModify=True


def build(base, directory, msvc):
    if digest(msvc)!=MSVC:
        raise ValueError("Expected msvc-runtime 14.51.36231 cp312 win_amd64")
    directory.mkdir(parents=True,exist_ok=True)
    first,second=(directory/f"Singer-Windows-{n}.zip" for n in (1,2))
    if first.exists() or second.exists():
        raise FileExistsError("Choose a new release directory")
    files=["开始练唱.bat","使用说明.txt","THIRD_PARTY.md"]+["ktv_app/"+f for f in APP]
    files.extend("licenses/"+p.name for p in sorted((ROOT/"licenses").glob("*.txt")))
    with ExitStack() as stack:
        src=stack.enter_context(ZipFile(base/first.name if base.is_dir() else base))
        gpu=stack.enter_context(ZipFile(base/second.name)) if base.is_dir() else src
        if base.is_dir():
            manifest=json.loads(src.read(PREFIX+"ktv_app/parts.json"))
            if digest(base/second.name)!=manifest["sha256"]:
                raise ValueError("The input archives do not match")
        sizes={name:gpu.getinfo(LIB+name).file_size for name in BIG}
        with ZipFile(second,"x") as out:
            for name in BIG:
                copy_compressed(gpu,out,gpu.getinfo(LIB+name))
        check=digest(second)
        print("Part 2",second.stat().st_size,flush=True)
        with ZipFile(first,"x",ZIP_DEFLATED) as out:
            for item in src.infolist():
                name=item.filename
                if name in (PREFIX+"ktv_app/parts.json",PREFIX+"runtime/msvcp140.dll",
                            PREFIX+"runtime/msvcp140_1.dll",PREFIX+"runtime/LICENSE-msvc.txt"):
                    continue
                if name.startswith(PREFIX) and name[len(PREFIX):] in files:
                    continue
                if not name.startswith((PREFIX+"runtime/",PREFIX+"ktv_app/vendor/",PREFIX+"ktv_app/models/",PREFIX+"tools/ffmpeg/")):
                    raise ValueError("Unexpected file in base distribution: "+name)
                if name in {LIB+n for n in BIG}:
                    continue
                if Path(name).suffix.lower() in {".mp3",".wav",".lrc",".flac",".log",".pyc"}:
                    raise ValueError(name)
                copy_compressed(src,out,item)
            for name in files:
                out.write(ROOT/name,PREFIX+name)
            out.writestr(PREFIX+"ktv_app/parts.json",json.dumps(dict(files=sizes,sha256=check)))
            with ZipFile(msvc) as vc:
                for name in vc.namelist():
                    if name.endswith(("/data/msvcp140.dll","/data/msvcp140_1.dll")):
                        out.writestr(PREFIX+"runtime/"+Path(name).name,vc.read(name))
                    if name.endswith("/licenses/LICENSE"):
                        out.writestr(PREFIX+"runtime/LICENSE-msvc.txt",vc.read(name))
    print("Part 1",first.stat().st_size,flush=True)
    for path in (first,second):
        with ZipFile(path) as z:
            if len(z.namelist())!=len(set(z.namelist())) or path.stat().st_size>=2**31 or z.testzip() is not None:
                raise ValueError("Release verification failed: "+path.name)
            print("Verified",path.name,len(z.namelist()),flush=True)
    (directory/"SHA256SUMS.txt").write_text(f"{digest(first)}  {first.name}\n{check}  {second.name}\n",encoding="ascii")


if __name__=="__main__":
    build(*map(Path,sys.argv[1:]))
