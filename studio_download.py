"""Download individual public videos using the installed yt-dlp and FFmpeg."""
import os
import sys
import json
import re
import shutil
import subprocess
import threading
import time
import uuid
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

root = Path(__file__).resolve().parent
installed = (root / "runtime.txt").is_file() and (root / "tools").is_dir()
if installed:
    os.environ["PATH"] = os.pathsep.join(map(str, (
        root/"tools", root/"env"/"Scripts", Path(os.environ["SystemRoot"])/"System32",
        os.environ["SystemRoot"])))
    for key in ("PYTHONPATH", "PYTHONHOME"):
        os.environ.pop(key, None)
output = (root.parent if installed else root) / "out"
folder = output / "downloads"
lock = threading.Lock()
status = {}
hidden = getattr(subprocess, "CREATE_NO_WINDOW", 0)

def normalize(link):
    u = urlsplit(link.strip())
    host = u.hostname
    if u.scheme not in ("https","http") or u.username or u.password or u.port:
        raise ValueError("Use a direct YouTube or Twitch video link.")
    path = u.path.rstrip("/")
    key = ""
    if host in ("youtu.be","www.youtu.be"):
        key = path[1:]
    if host in ("youtube.com","m.youtube.com","www.youtube.com","music.youtube.com"):
        if path == "/watch":
            key = parse_qs(u.query).get("v",[""])[0]
        elif re.fullmatch(r"/(shorts|embed|live)/[\w-]+",path):
            key = path.split("/")[-1]
    if re.fullmatch(r"[a-zA-Z0-9_-]{11}",key):
        return "https://www.youtube.com/watch?v="+key
    if host in ("www.twitch.tv","twitch.tv","m.twitch.tv"):
        if re.fullmatch(r"/videos/[0-9]+",path):
            return "https://www.twitch.tv"+path
        if re.fullmatch(r"/[A-Za-z0-9_]+/clip/[A-Za-z0-9_-]+",path):
            return "https://clips.twitch.tv/"+path.split("/")[-1]
    if host == "clips.twitch.tv" and re.fullmatch(r"/[A-Za-z0-9_-]+",path):
        return "https://clips.twitch.tv"+path
    raise ValueError("Paste a YouTube video, Short, Twitch clip or recorded broadcast link.")

settings = output / "download-location.json"

def destination():
    try:
        path = Path(json.loads(settings.read_text(encoding="utf8"))["path"])
    except FileNotFoundError:
        return folder
    if not path.is_absolute() or path.drive.startswith("\\"):
        raise ValueError("Choose a local download folder.")
    return path

def location(action):
    if not lock.acquire(False):
        raise ValueError("Wait for the current download or folder selection to finish.")
    try:
        current = destination()
        if action == "open":
            if current == folder:
                current.mkdir(parents=True,exist_ok=True)
            if not current.is_dir():
                raise ValueError("Folder unavailable. Choose a different location.")
            os.startfile(str(current),"explore")
        elif action in ("choose","reset"):
            selected = folder
            if action == "choose":
                # Keep the Windows dialog on its own UI thread in a short-lived process.
                picker = """import sys,json,tkinter as tk
from tkinter import filedialog
w=tk.Tk()
w.withdraw()
w.attributes('-topmost',True)
print(json.dumps(filedialog.askdirectory(parent=w,title='Choose where to save videos',initialdir=sys.argv[1],mustexist=True)))
w.destroy()"""
                result = subprocess.run([sys.executable,"-I","-c",picker,str(current if current.is_dir() else Path.home())],
                    capture_output=True,creationflags=hidden,check=True)
                chosen = json.loads(result.stdout)
                if not chosen:
                    return str(current)
                selected = Path(chosen).resolve()
                if selected.drive.startswith("\\") or not selected.is_dir() or (installed and selected.is_relative_to(root)):
                    raise ValueError("Choose a local folder outside the installed application.")
            selected.mkdir(parents=True,exist_ok=True)
            import tempfile
            with tempfile.TemporaryFile(dir=selected):
                pass
            output.mkdir(parents=True,exist_ok=True)
            tmp = settings.with_suffix(".tmp")
            tmp.write_text(json.dumps({"path":str(selected)}),encoding="utf8")
            tmp.replace(settings)
            status.clear()
        return str(destination())
    finally:
        lock.release()

def info(key):
    if not re.fullmatch("[0-9a-f]{32}",key):
        raise ValueError("Invalid download")
    try:
        item = json.loads((folder/key/"info.json").read_bytes())
        if item["id"] != key:
            raise ValueError("Incorrect download ID")
        return item
    except (OSError,KeyError,ValueError) as exc:
        raise ValueError("Download unavailable") from exc

def video(key):
    item = info(key)
    path = Path(item.get("file",folder/key/"video.mp4"))
    if not path.is_absolute() or path.drive.startswith("\\") or path.suffix.lower()!=".mp4" or path.is_symlink():
        raise ValueError("Invalid video path")
    return path

def listing():
    items = []
    for f in folder.glob("*/info.json"):
        try:
            if video(f.parent.name).is_file():
                item = info(f.parent.name)
                items.append({k:item[k] for k in ("id","name","time","size")})
        except (OSError,ValueError,KeyError,TypeError):
            pass
    return dict(current=status.copy(),location=str(destination()),default=destination()==folder,
                items=sorted(items,key=lambda x:x["time"],reverse=True))

def save_video(src,title,target):
    # Exclusive creation prevents a repeated title from replacing an existing video.
    stem = re.sub(r'[<>:"/\\|?*\x00-\x1f]',"_",title)[:104].strip(" .") or "Video"
    if Path(stem+".mp4").is_reserved():
        stem = "_"+stem
    for n in range(1,10001):
        path = target/(stem+("" if n==1 else " ("+str(n)+")")+".mp4")
        try:
            stream = path.open("xb")
        except FileExistsError:
            continue
        try:
            with stream,src.open("rb") as data:
                shutil.copyfileobj(data,stream,1024*1024)
        except Exception:
            path.unlink(missing_ok=True)
            raise
        src.unlink()
        return path
    raise ValueError("Too many matching filenames. Choose another folder.")

def start(link):
    url = normalize(link)
    if not lock.acquire(False):
        raise ValueError("A download is already running.")
    status.clear()
    status.update(busy=True,message="Checking video availability…")
    threading.Thread(target=run,args=(url,),daemon=True).start()

def run(url):
    key = uuid.uuid4().hex
    d = folder/key
    try:
        d.mkdir(parents=True)
        target = destination()
        if not target.is_dir():
            raise ValueError("Download folder unavailable. Choose a different folder.")
        private = Path(sys.executable).with_name("yt-dlp.exe")
        downloader = str(private) if private.is_file() else "yt-dlp"
        args = [downloader,"--ignore-config","--no-plugin-dirs","--no-playlist","--check-formats","--max-downloads","1",
                "--match-filters","!is_live & !is_upcoming","--no-wait-for-video",
                "--js-runtimes","node","--no-simulate","--newline","--progress",
                "--progress-template","download:PROGRESS %(progress._percent_str)s %(progress._speed_str)s",
                "--print","before_dl:TITLE %(title)j","--encoding","utf-8",
                "--socket-timeout","20","--retries","2","--fragment-retries","2",
                "-S","vcodec:h264,acodec:aac,res:1080","--merge-output-format","mp4",
                "--remux-video","mp4","-o","video.%(ext)s","--",url]
        title = "Video"
        error = "Unavailable. Use a public recording, not a live stream."
        environment = {k:v for k,v in os.environ.items() if not k.upper().endswith(("_KEY","_TOKEN","_SECRET","_PASSWORD"))}
        with subprocess.Popen(args,cwd=d,env=environment,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,
                              creationflags=hidden,text=True,encoding="utf8",errors="replace") as proc:
            for line in proc.stdout:
                if line.startswith("TITLE "):
                    title = json.loads(line[6:])
                    status.update(message="Starting download…")
                if line.startswith("PROGRESS "):
                    status.update(message="Downloading "+line[9:].strip())
                if line.startswith("ERROR:"):
                    error = line[6:].strip()[:240]
                    if "HTTP Error 403" in line:
                        error = "The video host declined this download (HTTP 403). Check the link is public. If you own the video, you can also import the original file."
        p = d/"video.mp4"
        if proc.returncode not in (0,101) or not p.is_file() or not p.stat().st_size:
            raise ValueError(error)
        check = subprocess.run(["ffprobe","-v","error","-select_streams","v:0",
            "-show_entries","stream=codec_type","-of","csv=p=0",str(p)],
            capture_output=True,creationflags=hidden)
        if b"video" not in check.stdout:
            raise ValueError("The download did not contain playable video.")
        p = save_video(p,title,target)
        item = dict(id=key,name=p.name,file=str(p),size=p.stat().st_size,time=time.time())
        (d/"info.json").write_text(json.dumps(item),encoding="utf8")
        status.update(message="Saved "+p.name,id=key,busy=False)
    except Exception as exc:
        status.update(message=str(exc),busy=False)
        if d.is_dir() and d.parent==folder and not (d/"info.json").exists():
            shutil.rmtree(d,ignore_errors=True)
    finally:
        lock.release()
