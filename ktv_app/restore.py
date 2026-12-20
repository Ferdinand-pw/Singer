"""Finish an offline installation from the companion release archive, then stay idle."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parents[1]
LIB = Path("runtime/Lib/site-packages/torch/lib")
PART = "Singer-Windows-2.zip"


def restore():
    manifest = json.loads((ROOT/"ktv_app/parts.json").read_text(encoding="utf-8"))
    required = manifest["files"]
    missing = []
    for name, size in required.items():
        path = ROOT/LIB/name
        if not path.is_file() or path.stat().st_size != size:
            missing.append(name)
    if not missing:
        return
    folders = (ROOT, ROOT.parent, ROOT.parent.parent)
    archive = next((d/PART for d in folders if (d/PART).is_file()),None)
    if archive is None:
        raise FileNotFoundError("请把 Singer-Windows-2.zip 原样放到「开始练唱.bat」旁边，再双击启动。")
    if shutil.disk_usage(ROOT).free < sum(required[n] for n in missing):
        raise OSError("磁盘剩余空间不足。请至少留出 3 GB 后重试。")
    print("第一次启动，正在核对第二个压缩包。全程离线，请稍候…", flush=True)
    with archive.open("rb") as data:
        if hashlib.file_digest(data,"sha256").hexdigest()!=manifest["sha256"]:
            raise ValueError("第二个压缩包不完整或版本不匹配。请使用同一次发布的两个文件。")
        data.seek(0)
        with zipfile.ZipFile(data) as z, tempfile.TemporaryDirectory(dir=ROOT/LIB) as tmp:
            for i,name in enumerate(missing,1):
                print(f"正在解压显卡运行库  {i}/{len(missing)}",flush=True)
                item = z.getinfo(f"练歌房/{LIB.as_posix()}/{name}")
                if item.file_size!=required[name]:
                    raise ValueError("运行库大小不匹配。")
                target = Path(tmp)/name
                with z.open(item) as src,target.open("xb") as dst:
                    shutil.copyfileobj(src,dst,2**20)
                os.replace(target,ROOT/LIB/name)
    print("离线组件已就绪，正在打开练歌房。",flush=True)


if __name__=="__main__":
    try:
        restore()
    except Exception as exc:
        print(f"无法完成解压。{exc}",file=sys.stderr)
        sys.exit(1)
