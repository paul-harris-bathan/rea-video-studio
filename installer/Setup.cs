using System;
using System.IO;
using System.IO.Compression;
using System.Drawing;
using System.Diagnostics;
using System.Net;
using System.Reflection;
using System.Security.Cryptography;
using System.Threading.Tasks;
using System.Windows.Forms;
using Microsoft.Win32;
[assembly: AssemblyTitle("Rea Video Studio Setup")]
[assembly: AssemblyProduct("Rea Video Studio")]
[assembly: AssemblyVersion("1.0.0.0")]

class Setup : Form {
    const string NameText = "Rea Video Studio";
    const string RegistryKeyName = @"Software\Microsoft\Windows\CurrentVersion\Uninstall\ReaVideoStudio";
    static string home = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),"Programs","ReaVideoStudio");
    static string app { get { return Path.Combine(home,"app"); } }
    static string exe { get { return Path.Combine(home,"Studio.exe"); } }
    static string tools { get { return Path.Combine(app,"tools"); } }
    static string python { get { return Path.Combine(app,@"env\Scripts\python.exe"); } }
    static string cache { get { return Path.Combine(home,"setup-cache"); } }
    static bool test;
    static string Quote(string s) { return "\"" + s + "\""; }
    static string[] Shortcuts() {
        if(test) return new[]{Path.Combine(home,NameText+".lnk")};
        return new[]{Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.DesktopDirectory),NameText+".lnk"),
            Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.Programs),NameText+".lnk")};
    }
    static void Shortcut(bool remove) {
        dynamic shell=Activator.CreateInstance(Type.GetTypeFromProgID("WScript.Shell"));
        foreach(string target in Shortcuts()) {
            string path=target;
            dynamic link=shell.CreateShortcut(path);
            if(File.Exists(path) && !String.Equals(link.TargetPath,exe,StringComparison.OrdinalIgnoreCase)){
                path=Path.ChangeExtension(path,null)+" (installed).lnk";
                link=shell.CreateShortcut(path);
                if(File.Exists(path) && !String.Equals(link.TargetPath,exe,StringComparison.OrdinalIgnoreCase)) continue;
            }
            if(remove){ if(File.Exists(path)) File.Delete(path); continue; }
            link.TargetPath=exe; link.Arguments="/open"; link.WorkingDirectory=app;
            link.Description=NameText; link.IconLocation=exe+",0"; link.Save();
        }
    }
    static void Launch() {
        var start=new ProcessStartInfo(python,"-E -s -X utf8 studio.py");
        start.WorkingDirectory=app;
        start.UseShellExecute=true;
        start.WindowStyle=ProcessWindowStyle.Hidden;
        Process.Start(start);
    }
    static void Remove(){
        if(MessageBox.Show("Stop Studio first. Remove the app and its private runtime? Videos and reports in the out folder will be kept.",NameText,MessageBoxButtons.YesNo)!=DialogResult.Yes) return;
        if(!File.Exists(Path.Combine(home,"installed.txt"))) throw new Exception("Installation marker missing.");
        if(Directory.Exists(app)){
            if((File.GetAttributes(app)&FileAttributes.ReparsePoint)!=0) throw new Exception("Unexpected app folder link.");
            Directory.Delete(app,true);
        }
        Shortcut(true);
        Registry.CurrentUser.DeleteSubKeyTree(RegistryKeyName,false);
        File.Delete(Path.Combine(home,"installed.txt"));
        string temp = Path.GetTempPath();
        if(!String.Equals(Path.GetPathRoot(temp),Path.GetPathRoot(exe),StringComparison.OrdinalIgnoreCase)) temp=home;
        File.Move(exe,Path.Combine(temp,"ReaVideoStudio-removed-"+Guid.NewGuid().ToString("N")+".tmp"));
        MessageBox.Show("Studio removed. Your files are in "+Path.Combine(home,"out"),NameText);
    }
    [STAThread] static int Main(string[] args) {
        Application.EnableVisualStyles();
        ServicePointManager.SecurityProtocol=SecurityProtocolType.Tls12;
        try {
            if(args.Length==1 && args[0]=="/open") {
                if(!String.Equals(Path.GetFileName(Application.ExecutablePath),"Studio.exe",StringComparison.OrdinalIgnoreCase)) throw new Exception("Start Studio from its installed shortcut.");
                home=Path.GetDirectoryName(Application.ExecutablePath);
                if(!File.Exists(Path.Combine(home,"installed.txt"))) throw new Exception("Please run setup again.");
                Launch(); return 0;
            }
            if(args.Length==1 && args[0]=="/uninstall") { Remove(); return 0; }
            test=args.Length==1 && args[0]=="/test";
            if(test) home=Path.Combine(Environment.CurrentDirectory,"Test Installation");
            using(var mutex=new System.Threading.Mutex(false,@"Local\ReaVideoStudioSetup")){
                if(!mutex.WaitOne(0)) throw new Exception("Setup is already running.");
                if(test) { Install(delegate(string s){File.AppendAllText("setup-test.log",s+Environment.NewLine);}); return 0; }
                Application.Run(new Setup());
            }
            return 0;
        } catch(Exception ex){
            if(test) File.AppendAllText("setup-test.log",ex.ToString());
            else MessageBox.Show(ex.Message,NameText,MessageBoxButtons.OK,MessageBoxIcon.Error);
            return 1;
        }
    }
    Label status=new Label();
    Button button=new Button();
    ProgressBar progress=new ProgressBar();
    bool working=false;
    Setup(){
        Text=NameText+" Setup"; Icon=Icon.ExtractAssociatedIcon(Application.ExecutablePath);
        StartPosition=FormStartPosition.CenterScreen; FormBorderStyle=FormBorderStyle.FixedDialog;
        MaximizeBox=false; ClientSize=new Size(536,306); BackColor=Color.FromArgb(250,249,245);
        Font=new Font("Segoe UI",10);
        var logo=new PictureBox(){Image=Icon.ToBitmap(),SizeMode=PictureBoxSizeMode.Zoom};
        logo.SetBounds(28,26,42,42); Controls.Add(logo);
        var title=new Label(){Text=NameText,Font=new Font("Georgia",21)};
        title.SetBounds(84,28,425,46); Controls.Add(title);
        status.Text="Install Studio for this Windows account with desktop and Start menu shortcuts.\n\nSetup downloads about 350 MB of tools and packages. Allow 2 GB of disk space. No administrator access required.";
        status.SetBounds(30,84,475,111); Controls.Add(status);
        progress.SetBounds(32,202,470,6); progress.Visible=false; progress.Style=ProgressBarStyle.Marquee; Controls.Add(progress);
        button.Text="Install and open"; button.BackColor=Color.FromArgb(165,68,36);
        button.ForeColor=Color.White; button.FlatStyle=FlatStyle.Flat; button.SetBounds(322,230,182,48);
        Controls.Add(button); AcceptButton=button;
        FormClosing+=(o,e)=>{e.Cancel=working;};
        button.Click+=async delegate {
            working=true; button.Enabled=false; button.Text="Installing..."; progress.Visible=true;
            try {
                await Task.Run(()=>Install(s=>BeginInvoke(new Action(()=>status.Text=s))));
                Launch(); working=false; Close();
            } catch(Exception ex){
                working=false; progress.Visible=false; button.Enabled=true; button.Text="Retry";
                status.Text="Installation did not finish. Stop Studio if open and check your connection.";
                MessageBox.Show(ex.GetBaseException().Message,Text,MessageBoxButtons.OK,MessageBoxIcon.Error);
            }
        };
    }
    static string Hash(string file){
        using(var f=File.OpenRead(file)) using(var sha=SHA256.Create())
            return BitConverter.ToString(sha.ComputeHash(f)).Replace("-","").ToLowerInvariant();
    }
    static string Fetch(string name,string url,string digest){
        string file=Path.Combine(cache,name);
        if(File.Exists(file) && Hash(file)==digest) return file;
        using(var client=new WebClient()){
            client.Headers[HttpRequestHeader.UserAgent]="ReaVideoStudio-Setup/1.0";
            client.DownloadFile(url,file+".partial");
        }
        if(Hash(file+".partial")!=digest) throw new Exception("Integrity check failed for "+name+". Setup stopped.");
        File.Delete(file); File.Move(file+".partial",file);
        return file;
    }
    static void Extract(string archive,string name,string dest){
        using(var zip=ZipFile.OpenRead(archive)){
            foreach(var item in zip.Entries) if(item.Name==name) { item.ExtractToFile(dest,true); return; }
            throw new Exception("Missing "+name);
        }
    }
    static void Run(string file,string args){
        var p=new ProcessStartInfo(file,args);
        p.WorkingDirectory=app; p.UseShellExecute=false; p.CreateNoWindow=true; p.RedirectStandardError=true;
        p.EnvironmentVariables["PATH"]=tools+";"+Path.Combine(app,@"env\Scripts")+";"+Environment.SystemDirectory+";"+Environment.GetFolderPath(Environment.SpecialFolder.Windows);
        p.EnvironmentVariables.Remove("PYTHONHOME"); p.EnvironmentVariables.Remove("PYTHONPATH");
        using(var proc=Process.Start(p)){
            string error=proc.StandardError.ReadToEnd(); proc.WaitForExit();
            if(proc.ExitCode!=0) throw new Exception(Path.GetFileName(file)+" failed.\n"+error.Substring(Math.Max(0,error.Length-900)));
        }
    }
    static void Install(Action<string> report){
        if(!Environment.Is64BitOperatingSystem) throw new Exception("Windows x64 is required.");
        if(!test && Directory.Exists(app) && !File.Exists(Path.Combine(home,"studio-install.txt")))
            throw new Exception("The target folder contains an unrecognized installation. No files were changed.");
        Directory.CreateDirectory(home);
        File.WriteAllText(Path.Combine(home,"studio-install.txt"),"Rea Video Studio");
        Directory.CreateDirectory(tools); Directory.CreateDirectory(cache);
        report("1 of 5    Preparing Studio and checking the application files...");
        using(var resource=Assembly.GetExecutingAssembly().GetManifestResourceStream("app.zip"))
        using(var zip=new ZipArchive(resource,ZipArchiveMode.Read)){
            foreach(var entry in zip.Entries){
                if(entry.Name=="") continue;
                var dest=Path.GetFullPath(Path.Combine(app,entry.FullName));
                if(!dest.StartsWith(app+Path.DirectorySeparatorChar,StringComparison.OrdinalIgnoreCase)) throw new Exception("Invalid app path.");
                Directory.CreateDirectory(Path.GetDirectoryName(dest)); entry.ExtractToFile(dest,true);
            }
        }
        report("2 of 5    Downloading and verifying FFmpeg, Node.js and uv.\n\nThis is the largest download. Keep setup open.");
        Parallel.Invoke(
            ()=>{string zip=Fetch("ffmpeg.zip","https://github.com/GyanD/codexffmpeg/releases/download/9.1/ffmpeg-9.1-essentials_build.zip","b9bbbb3acece000cbeec994f856649354e52c773807841e78908374b24d658fd");
                foreach(string n in new[]{"ffmpeg.exe","ffprobe.exe"}) Extract(zip,n,Path.Combine(tools,n));},
            ()=>File.Copy(Fetch("node.exe","https://nodejs.org/dist/v24.14.0/win-x64/node.exe","63c259c81e5d472b5f11c8d506070130cb04a1ecf84b80377a34ed6ec9048088"),Path.Combine(tools,"node.exe"),true),
            ()=>Extract(Fetch("uv.zip","https://github.com/astral-sh/uv/releases/download/0.13.10/uv-x86_64-pc-windows-msvc.zip","297b3881fe1adfb922becc2c1613202abb41dc83ea5ff43d472aa087ca1f8683"),"uv.exe",Path.Combine(cache,"uv.exe"))
        );
        string uv=Path.Combine(cache,"uv.exe");
        report("3 of 5    Installing Studio's private Python runtime...");
        Run(uv,@"python install 3.12.16 --install-dir python --no-registry --no-bin --no-config");
        Run(uv,@"venv --allow-existing --python python\cpython-3.12.16-windows-x86_64-none\python.exe env --no-config");
        report("4 of 5    Installing verified analysis and downloader packages...");
        Run(uv,@"pip install --python env\Scripts\python.exe --no-config --no-deps --require-hashes --only-binary :all: -r runtime.txt");
        report("5 of 5    Testing Studio and creating shortcuts...");
        Run(python,"-E -s -X utf8 -c \"import cv2, onnxruntime, rapidocr_onnxruntime, sherpa_onnx, yt_dlp, rea_video.cli\"");
        foreach(string file in new[]{"ffmpeg.exe","ffprobe.exe","node.exe"}) Run(Path.Combine(tools,file),file=="node.exe"?"--version":"-version");
        Run(Path.Combine(app,@"env\Scripts\yt-dlp.exe"),"--version");
        File.Copy(Application.ExecutablePath,exe,true);
        File.WriteAllText(Path.Combine(home,"installed.txt"),"1.0.0");
        Shortcut(false);
        if(!test) using(var k=Registry.CurrentUser.CreateSubKey(RegistryKeyName)){
            k.SetValue("DisplayName",NameText); k.SetValue("DisplayVersion","1.0.0"); k.SetValue("DisplayIcon",exe);
            k.SetValue("InstallLocation",home); k.SetValue("UninstallString",Quote(exe)+" /uninstall");
        }
        foreach(var n in new[]{"uv.exe","uv.zip","ffmpeg.zip","node.exe"}) File.Delete(Path.Combine(cache,n));
        report("Ready");
    }
}
