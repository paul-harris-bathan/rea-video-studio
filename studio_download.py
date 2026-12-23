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

def video(key):
    if not re.fullmatch("[0-9a-f]{32}",key):
        raise ValueError("Invalid download")
    d = folder/key
    if not (d/"info.json").is_file():
        raise ValueError("Download unavailable")
    return d/"video.mp4"

def listing():
    items = []
    for f in folder.glob("*/info.json"):
        try:
            if f.with_name("video.mp4").is_file():
                items.append(json.loads(f.read_bytes()))
        except (OSError,ValueError):
            pass
    return dict(current=status.copy(), items=sorted(items,key=lambda x:x["time"],reverse=True))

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
        item = dict(id=key,name=title+".mp4",size=p.stat().st_size,time=time.time())
        (d/"info.json").write_text(json.dumps(item),encoding="utf8")
        status.update(message="Saved in out\\downloads",id=key,busy=False)
    except Exception as exc:
        status.update(message=str(exc),busy=False)
        if d.is_dir() and d.parent==folder and not (d/"info.json").exists():
            shutil.rmtree(d,ignore_errors=True)
    finally:
        lock.release()
