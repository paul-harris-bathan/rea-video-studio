"""Local browser interface for rea-video."""
import studio_download as downloads
import shutil
import json, mimetypes, os, re, subprocess, sys, threading, time, uuid, webbrowser
from pathlib import Path
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit, parse_qs, unquote

ROOT = Path(__file__).resolve().parent
DATA = downloads.output / "studio"
DATA.mkdir(parents=True, exist_ok=True)
URL = "http://127.0.0.1:8765"
AI = bool(os.getenv("GOOGLE_API_KEY") or os.getenv("GEMINI_API_KEY") or all(os.getenv("REA_VLM_"+k) for k in ("BASE_URL","API_KEY","MODEL")))
lock = threading.Lock()
active = None

def load(p):
    try:
        return json.loads(p.read_bytes())
    except (OSError, ValueError):
        return {}

def save(d, job):
    tmp = d / "temp.json"
    tmp.write_text(json.dumps(job), encoding="utf8")
    tmp.replace(d / "job.json")

def analyze(d, job, options, key=""):
    global active
    try:
        args = [sys.executable, "-X", "utf8", "-m", "rea_video", "decompose",
                str(d / job["file"]), "-o", str(d / "result"), "--lang", "en",
                "--vlm" if options.get("ai")==["1"] else "--no-vlm"]
        if options.get("audio") != ["1"]:
            args.extend(["--no-asr","--no-stems","--no-speakers"])
        if options.get("ocr") != ["1"]:
            args.append("--no-ocr")
        environment = {**os.environ,"PYTHONUNBUFFERED":"1","PYTHONUTF8":"1"}
        if key:
            environment["GEMINI_API_KEY"] = key
        with (d / "run.log").open("wb") as log:
            proc = subprocess.run(args, cwd=ROOT, stdout=log, stderr=subprocess.STDOUT,
                                  env=environment)
        if proc.returncode or not (d / "result/report.html").exists():
            raise RuntimeError((d/"run.log").read_text("utf8",errors="replace")[-500:] or "Analysis failed")
        job["state"] = "Complete"
    except Exception as exc:
        job.update(state="Failed", error=str(exc))
    finally:
        try:
            save(d, job)
        finally:
            active = None
            lock.release()

def history():
    jobs = []
    for path in DATA.glob("*/job.json"):
        job = load(path)
        if not job:
            continue
        if job["state"] == "Running":
            if job["id"] != active:
                job.update(state="Interrupted",error="Studio closed before this run finished. Select the video again.")
            else:
                job["progress"] = load(path.parent/"result/progress.json")
        jobs.append(job)
    return sorted(jobs,key=lambda j:j["time"],reverse=True)

class Handler(BaseHTTPRequestHandler):
    def log_message(self,*args):
        pass

    def end_headers(self):
        self.send_header("X-Content-Type-Options","nosniff")
        self.send_header("X-Frame-Options","DENY")
        self.send_header("Cross-Origin-Resource-Policy","same-origin")
        self.send_header("Cache-Control","no-store")
        self.send_header("Referrer-Policy","no-referrer")
        super().end_headers()

    def respond(self, obj, code=200):
        data = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type","application/json")
        self.send_header("Content-Length",str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_POST(self):
        global active
        url = urlsplit(self.path)
        if (url.path not in ("/analyze","/download","/stop","/folder/open","/folder/choose","/folder/reset") or self.headers.get("Origin") != URL or
            self.headers.get("Host") != URL[7:] or self.headers.get("X-Studio") != "1"):
            return self.send_error(403)
        opts = parse_qs(url.query)
        if url.path.startswith("/folder/"):
            try:
                return self.respond({"location":downloads.location(url.path.split("/")[-1])})
            except (ValueError,OSError,subprocess.SubprocessError) as exc:
                return self.respond({"error":str(exc) if isinstance(exc,ValueError) else "Could not access this folder. Choose a writable local folder."},400)
        if url.path == "/stop":
            if lock.locked() or downloads.lock.locked():
                return self.respond({"error":"Wait for active tasks to finish."},409)
            self.respond({"ok":True})
            threading.Thread(target=self.server.shutdown).start()
            return
        if url.path == "/download":
            try:
                length = int(self.headers.get("Content-Length","0"))
                if not 0 < length <= 4096:
                    raise ValueError("Paste a single video link.")
                downloads.start(self.rfile.read(length).decode())
                return self.respond({"ok":True})
            except ValueError as exc:
                return self.respond({"error":str(exc)},400)
        source = None
        if "saved" in opts:
            try:
                source = downloads.video(opts["saved"][0])
                if not source.is_file():
                    raise ValueError()
            except ValueError:
                return self.respond({"error":"Select an available download."},400)
        name = Path(opts.get("name",[""])[0]).name
        ext = Path(name).suffix.lower()
        size = self.headers.get("Content-Length","")
        if source:
            name, ext, size = downloads.info(opts["saved"][0])["name"], ".mp4", str(source.stat().st_size)
        if ext not in {".mp4",".mov",".m4v",".webm",".mkv",".avi"} or not size.isdigit() or not int(size):
            return self.respond({"error":"Choose a supported, nonempty video."},400)
        key = ""
        if opts.get("ai")==["1"] and not AI:
            key = self.headers.get("X-Gemini-Key","").strip()
            if not re.fullmatch(r"[A-Za-z0-9_-]{16,256}",key):
                return self.respond({"error":"Enter a valid Gemini API key for this analysis."},400)
        if not lock.acquire(False):
            return self.respond({"error":"Another analysis is running."},409)
        try:
            active = uuid.uuid4().hex
            d = DATA/active
            d.mkdir()
            job = dict(id=active,name=name,file="source"+ext,time=time.time(),state="Running",ai=opts.get("ai")==["1"])
            p = d/job["file"]
            if source:
                try:
                    os.link(source,p)
                except OSError:
                    shutil.copyfile(source,p)
            else:
                remaining = int(size)
                with p.open("xb") as f:
                    while remaining:
                        chunk = self.rfile.read(min(1024*1024,remaining))
                        if not chunk:
                            raise IOError("Upload interrupted")
                        f.write(chunk)
                        remaining -= len(chunk)
            # Reject text manifests and other non-video inputs before invoking media tools.
            with p.open("rb") as f:
                header = f.read(16)
            if not (header.startswith((b"\x1aE\xdf\xa3",b"RIFF")) or
                    header[4:8] in (b"ftyp", b"moov", b"mdat", b"wide", b"free", b"skip")):
                raise ValueError("Unrecognized video container. Use MP4, MOV, WebM, MKV or AVI.")
            save(d,job)
            threading.Thread(target=analyze,args=(d,job,opts,key),daemon=True).start()
        except Exception as exc:
            active = None
            lock.release()
            if "p" in locals():
                p.unlink(missing_ok=True)
            return self.respond({"error":str(exc)},400)
        self.respond(job)

    def do_GET(self):
        if (self.headers.get("Host") != URL[7:] or
            self.headers.get("Sec-Fetch-Site") in ("cross-site","same-site")):
            return self.send_error(403)
        url = urlsplit(self.path)
        path = unquote(url.path)
        if path == "/jobs":
            return self.respond(dict(jobs=history(), ai=AI, busy=lock.locked()))
        if path == "/downloads":
            return self.respond(downloads.listing())
        if path.startswith("/saved/"):
            try:
                p = downloads.video(path[7:])
                if not p.is_file():
                    return self.send_error(404)
            except ValueError:
                return self.send_error(404)
        elif path == "/":
            p = ROOT/"studio.html"
        else:
            m = re.fullmatch(r"/files/([a-f0-9]{32})/(source\.\w+|result/[\w./ -]+)",path)
            if not m:
                return self.send_error(404)
            base = DATA/m[1]
            p = (base/m[2]).resolve()
            if not p.is_relative_to(base) or not p.is_file():
                return self.send_error(404)
        size = p.stat().st_size
        start,end = 0,size-1
        r = re.fullmatch(r"bytes=(\d+)-(\d*)",self.headers.get("Range",""))
        if r:
            start = int(r[1])
            end = min(end,int(r[2] or end))
            if start>end:
                return self.send_error(416)
        with p.open("rb") as f:
            self.send_response(206 if r else 200)
            if path == "/":
                self.send_header("Content-Security-Policy","default-src 'self'; img-src 'self' data:; media-src 'self' blob:; style-src 'unsafe-inline'; script-src 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'; object-src 'none'")
            else:
                self.send_header("Content-Security-Policy","sandbox allow-scripts; default-src 'none'; img-src 'self' data: blob:; media-src 'self' blob: data:; style-src 'unsafe-inline'; script-src 'unsafe-inline'")
            if url.query=="download" and path.startswith("/saved/"):
                from urllib.parse import quote
                name = downloads.info(path[7:])["name"]
                self.send_header("Content-Disposition","attachment; filename*=UTF-8''"+quote(name,safe=""))
            elif url.query=="download":
                self.send_header("Content-Disposition",'attachment; filename="'+p.name+'"')
            if r:
                self.send_header("Content-Range",f"bytes {start}-{end}/{size}")
            self.send_header("Accept-Ranges","bytes")
            self.send_header("Content-Type",mimetypes.guess_type(p.name)[0] or "application/octet-stream")
            self.send_header("Content-Length",str(end-start+1))
            self.end_headers()
            f.seek(start)
            left = end-start+1
            try:
                while left:
                    data = f.read(min(left,1024*1024))
                    if not data: break
                    self.wfile.write(data)
                    left -= len(data)
            except ConnectionError:
                pass

if __name__ == "__main__":
    try:
        ThreadingHTTPServer.allow_reuse_address = False
        server = ThreadingHTTPServer(("127.0.0.1",8765),Handler)
    except OSError:
        import urllib.request
        with urllib.request.urlopen(URL+"/downloads",timeout=3) as response:
            if "items" in json.load(response):
                webbrowser.open(URL)
                sys.exit()
        raise
    with server:
        print("Rea Video Studio   "+URL+"\nKeep this window open. Press Ctrl+C to stop.")
        if "--no-browser" not in sys.argv:
            webbrowser.open(URL)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
