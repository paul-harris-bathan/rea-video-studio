"""Build the x64 Windows installer using the inbox .NET Framework compiler."""
from pathlib import Path
import hashlib
import os
import subprocess
import zipfile

root = Path(__file__).resolve().parents[1]
os.chdir(root)
dist = root / 'dist'
dist.mkdir(exist_ok=True)
archive = dist / 'app.zip'
engine = subprocess.check_output(['git','ls-files','-z','rea_video']).decode().strip('\0').split('\0')
assert 'rea_video/cli.py' in engine
with zipfile.ZipFile(archive,'w',zipfile.ZIP_DEFLATED) as z:
    for name in engine + ['studio.py','studio_download.py','studio.html','studio.ico','LICENSE','NOTICE','README.md']:
        z.write(name,name)
    z.write('installer/runtime.txt','runtime.txt')
exe = dist / 'ReaVideoStudio-Setup.exe'
compiler = Path(os.environ['WINDIR'])/'Microsoft.NET/Framework64/v4.0.30319/csc.exe'
subprocess.run([compiler,'/nologo','/optimize+','/platform:x64','/target:winexe',
    '/win32icon:studio.ico','/reference:System.IO.Compression.dll',
    '/reference:System.IO.Compression.FileSystem.dll','/resource:'+str(archive)+',app.zip',
    '/out:'+str(exe),root/'installer/Setup.cs'],check=True)
digest=hashlib.sha256(exe.read_bytes()).hexdigest()
exe.with_suffix('.exe.sha256').write_text(digest+'  '+exe.name+'\n',encoding='ascii')
print(exe,digest)
