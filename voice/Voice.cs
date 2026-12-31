// WoWWeType - local WeType / WoW chat companion. .NET Framework 4.8 x64
using System;
using System.IO;
using System.Runtime.InteropServices;
using System.Runtime.InteropServices.WindowsRuntime;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;
using System.Diagnostics;
using System.Linq;
using System.Collections.Generic;
using System.Drawing;
using System.Drawing.Imaging;
using System.Windows.Forms;
using Windows.Media.Ocr;
using Windows.Globalization;
using Windows.Graphics.Imaging;

class Voice : ApplicationContext {
 static string GamePath;
 const string Folder=@"\AppData\LocalLow\Tencent\WeType\voiceInput";
 static readonly string Root=AppDomain.CurrentDomain.BaseDirectory;
 static readonly Stopwatch clock=Stopwatch.StartNew();
 static long Now {get{return clock.ElapsedMilliseconds;}}
 [DllImport("user32")] static extern bool SetProcessDPIAware();
 [DllImport("user32")] static extern IntPtr GetForegroundWindow();
 [DllImport("user32")] static extern uint GetWindowThreadProcessId(IntPtr hwnd,out int pid);
 [DllImport("user32")] static extern uint GetClipboardSequenceNumber();
 [DllImport("user32")] static extern IntPtr GetClipboardOwner();
 [DllImport("user32")] static extern bool IsWindowVisible(IntPtr h);
 [DllImport("user32")] static extern short GetAsyncKeyState(int key);
 [DllImport("user32")] static extern bool GetWindowRect(IntPtr h,out Rect r);
 [DllImport("user32")] static extern IntPtr WindowFromPoint(Point p);
 [DllImport("user32")] static extern IntPtr GetAncestor(IntPtr h,uint flag);
 [DllImport("user32")] static extern bool ScreenToClient(IntPtr h,ref Point p);
 [DllImport("user32")] static extern bool PostMessage(IntPtr h,uint m,IntPtr wp,IntPtr lp);
 [DllImport("user32")] static extern uint SendInput(uint n,Input[] inputs,int size);
 [StructLayout(LayoutKind.Explicit,Size=40)]
 struct Input {
  [FieldOffset(0)] public uint kind;
  [FieldOffset(8)] public ushort vk;
  [FieldOffset(10)] public ushort scan;
  [FieldOffset(12)] public uint flags;
 }
 struct Rect {public int l,t,r,b;}
 delegate bool Each(IntPtr h,IntPtr d);
 [DllImport("user32")] static extern bool EnumWindows(Each action,IntPtr data);
 static int Pid(IntPtr h) { int p; GetWindowThreadProcessId(h,out p);return p; }
 static bool Down(int k){return GetAsyncKeyState(k)<0;}
 static bool IsGame(int pid){
  try{using(var p=Process.GetProcessById(pid))return p.ProcessName.Equals("Wow",StringComparison.OrdinalIgnoreCase)&&
    String.Equals(p.MainModule.FileName,GamePath,StringComparison.OrdinalIgnoreCase);}catch{return false;}
 }
 // Look for the copy control only; message content is never reconstructed with OCR.
 static Point LocateCopy(Bitmap img) {
  var data=img.LockBits(new Rectangle(0,0,img.Width,img.Height),ImageLockMode.ReadOnly,PixelFormat.Format32bppArgb);
  byte[] bytes=new byte[img.Height*img.Width*4];
  try{Marshal.Copy(data.Scan0,bytes,0,bytes.Length);}finally{img.UnlockBits(data);}
  var buffer=(Windows.Storage.Streams.IBuffer)typeof(WindowsRuntimeBufferExtensions).GetMethod("AsBuffer",new Type[]{typeof(byte[])}).Invoke(null,new object[]{bytes});
  var engine=OcrEngine.TryCreateFromLanguage(new Language("zh-Hans-CN"));
  if(engine==null)return Point.Empty;
  using(var bitmap=SoftwareBitmap.CreateCopyFromBuffer(buffer,BitmapPixelFormat.Bgra8,img.Width,img.Height,BitmapAlphaMode.Ignore)){
   var op=engine.RecognizeAsync(bitmap);
   var until=Now+1500;
   while(op.Status==Windows.Foundation.AsyncStatus.Started && Now<until)Thread.Sleep(5);
   if(op.Status!=Windows.Foundation.AsyncStatus.Completed)return Point.Empty;
   var result=op.GetResults();
   var matches=new List<Point>();
   foreach(var line in result.Lines) {
    string label=Regex.Replace(line.Text,@"\s","");
    if(label!="复制" && label!="复制文字" && label!="复制文本" && label!="点击复制" && label!="复制原文")continue;
    var first=line.Words.First().BoundingRect;
    var last=line.Words.Last().BoundingRect;
    matches.Add(new Point((int)(first.X+last.X+last.Width)/2,(int)(first.Y+first.Height/2)));
   }
   return matches.Count==1?matches[0]:Point.Empty;
  }
 }
 static Point Inspect(IntPtr h,Rectangle bounds){
  using(var img=new Bitmap(bounds.Width,bounds.Height)){
   using(var g=Graphics.FromImage(img))g.CopyFromScreen(bounds.Location,Point.Empty,bounds.Size);
   using(var scaled=new Bitmap(img,img.Width*2,img.Height*2)){
    var p=LocateCopy(scaled);
    return p.IsEmpty?p:new Point(p.X/2+bounds.X,p.Y/2+bounds.Y);
   }
  }
 }
 static Input K(ushort vk,ushort scan,uint flag){return new Input{kind=1,vk=vk,scan=scan,flags=flag};}
 static Input[] ReleaseSignal(){ return new[]{K(0xA3,0x1D,1),K(0xA3,0x1D,3)}; }
 static Input[] PasteKeys(){
   // This path only supplies text to the add-on's empty receiver.
   return new Input[]{K(0xA2,0x1d,0),K(0x56,0x2f,0),K(0x56,0x2f,2),K(0xA2,0x1d,2)};
 }
 static Input[] SubmitKeys(){return new[]{K(13,0x1c,0),K(13,0x1c,2)};}
 static bool NativeReady(long first,long now,long releasedAt,bool sameGame,bool blocked){
   return first>=releasedAt && releasedAt>=0 && now-first>=20 && now-first<390 &&
          now-releasedAt<1770 && sameGame && !blocked;
 }
 static bool SafeText(string t){
  return !String.IsNullOrWhiteSpace(t) && Encoding.UTF8.GetByteCount(t)<=254 &&
         Regex.IsMatch(t,@"[\u4e00-\u9fff]") && !Regex.IsMatch(t,@"(^\s*[/／]|[\p{C}|])");
 }

 static bool HasControls(){
  return Down(0x10)||Down(0x11)||Down(0x12)||Down(0x5b)||Down(0x5c)||Down(0x56)||Down(13)||Down(27);
 }
 static void Tests(){
  using(var img=new Bitmap(420,150)){
   using(var g=Graphics.FromImage(img))using(var font=new Font("Microsoft YaHei",28)){
    g.Clear(Color.White);
    g.DrawString("复制",font,Brushes.Black,130,52);
   }
   Point p=LocateCopy(img);Console.WriteLine("OCR copy location: "+p);
   if(p.X<110||p.X>240||p.Y<35||p.Y>120)throw new Exception("copy label");
  }
  if(!SafeText("重庆天气真好。")||SafeText(" /run 你好")||SafeText("你好\n再见")||SafeText("123")||
    SafeText("123|你好")||SafeText(new String('你',85))||!SafeText(new String('好',84))) throw new Exception("filter");
  if(ReleaseSignal().Length!=2 || ReleaseSignal().Any(k=>k.vk!=0xA3||k.scan!=0x1D) || Marshal.SizeOf(typeof(Input))!=40||PasteKeys().Any(k=>k.vk!=0x56&&k.vk!=0xA2))throw new Exception("keyboard");
  StateTests();
  Console.WriteLine("OK. No keyboard input or clipboard changes.");
 }

 [DllImport("user32")] static extern int GetClassName(IntPtr w,StringBuilder n,int size);
 [DllImport("user32")] static extern bool GetClientRect(IntPtr w,out Rect r);
 [DllImport("user32")] static extern bool ClientToScreen(IntPtr w,ref Point p);
 [DllImport("user32")] static extern bool IsIconic(IntPtr w);
 static string ClassName(IntPtr h){var n=new StringBuilder(128);GetClassName(h,n,n.Capacity);return n.ToString();}
 readonly HashSet<int> we=new HashSet<int>();
 readonly System.Windows.Forms.Timer timer=new System.Windows.Forms.Timer();
 readonly NotifyIcon tray=new NotifyIcon();
 FileSystemWatcher watcher;
 IntPtr game,lens;
 int gamePid;
 volatile bool paused;
 bool seen,previousAlt,sawReceiver;long waitUp=-1;
 long nextScan,refresh,down=-1,armed=-1,released=-1,lastSignal=-5000;
 uint seq;
 static void Log(string s){
  try{
   var file=Path.Combine(Root,"status.log");
   if(File.Exists(file)&&new FileInfo(file).Length>65536)File.WriteAllText(file,"");
   File.AppendAllText(file,DateTime.Now.ToString("MM-dd HH:mm:ss.fff")+" "+s+Environment.NewLine,Encoding.UTF8);
  }catch{}
 }
 void Status(string s){tray.Text="魔兽语音 · "+s; Log(s);}
 void Reset(){
  nativeFirst=-1;
  armed=released=down=waitUp=-1;seen=false;sawReceiver=false;pasted=false;lens=IntPtr.Zero;
 }
 static bool Match(bool validGame,bool alt,long sinceAlt,bool freshVoice){
  return validGame&&alt&&sinceAlt>=0&&sinceAlt<=3000&&freshVoice;
 }
 static bool Signal(bool sameGame,bool weTypeSession,bool releasedAlt,long elapsed,long cooldown){
  return sameGame&&weTypeSession&&releasedAlt&&elapsed>=260&&elapsed<=100000&&cooldown>=800;
 }
 static void StateTests(){
  SoundTests();
  if(!NativeReady(400,500,100,true,false)||NativeReady(-1,500,100,true,false)||
     NativeReady(400,500,100,false,false)||NativeReady(400,500,100,true,true)||
     NativeReady(250,650,100,true,false)||NativeReady(0,400,200,true,false)||
     NativeReady(400,401,100,true,false)||SubmitKeys().Length!=2||SubmitKeys().Any(k=>k.vk!=13))
       throw new Exception("native chat gates");
  if(!Match(true,true,250,true)||Match(true,false,250,true)||Match(false,true,250,true)||Match(true,true,250,false)||
     Match(true,true,3100,true)||!Signal(true,true,true,3300,2300)||Signal(false,true,true,3100,2300)||
     Signal(true,false,true,3300,2300)||Signal(true,true,false,5000,2800)||Signal(true,true,true,2500,100))
       throw new Exception("session gates");
 }
 void Refresh(){
  refresh=Now+3500;
  we.Clear();
  foreach(var name in new[]{"wetype_renderer","wetype_server","wetype_service","wetype_update"})
   foreach(var p in Process.GetProcessesByName(name))using(p){we.Add(p.Id);}
  if(gamePid!=0&&!IsGame(gamePid)){Reset();gamePid=0;game=IntPtr.Zero;}
 }
 IntPtr VoicePanel(){
  IntPtr found=IntPtr.Zero;
  EnumWindows(delegate(IntPtr h,IntPtr _){
   if(IsWindowVisible(h)&&we.Contains(Pid(h))&&ClassName(h)=="wetype.flutter.setting"){
    Rect r;if(GetWindowRect(h,out r)&&r.r-r.l>=220&&r.r-r.l<=1450&&r.b-r.t>=100&&r.b-r.t<=960){
       found=h;return false;}
   }return true;
  },IntPtr.Zero);return found;
 }
 bool Active(){
  return game!=IntPtr.Zero && GetForegroundWindow()==game && Pid(game)==gamePid&&!IsIconic(game);
 }
 long created=-100000;
 IntPtr createdWindow;
 void VoiceCreated(object sender,FileSystemEventArgs ev){
  if(!ev.Name.EndsWith(".opus",StringComparison.OrdinalIgnoreCase))return;
  createdWindow=GetForegroundWindow();
  long now=Now;
  Interlocked.Exchange(ref created,now);
  if(!paused&&Down(18)&&now-Interlocked.Read(ref voiceStart)>850){
    Interlocked.Exchange(ref voiceStart,now);
    audioWake.Set();
  }
 }
 // WeType mutes individual rendering sessions. Keep the device, mixer
 // levels, microphone, and unrelated applications entirely untouched.
 [ComImport,Guid("BCDE0395-E52F-467C-8E3D-C4579291692E")] class EndpointEnumerator {}
 [ComImport,Guid("A95664D2-9614-4F35-A746-DE8DB63617E6"),InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
 interface IEndpoints { void EnumAudioEndpoints(int flow,uint mask,out IDevices devices); }
 [ComImport,Guid("0BD7A1BE-7A1A-44DB-8397-CC5392387B5E"),InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
 interface IDevices { void GetCount(out uint n); void Item(uint index,out IEndpoint endpoint); }
 [ComImport,Guid("D666063F-1587-4E43-81F1-B948E807363F"),InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
 interface IEndpoint {
   void Activate(ref Guid iid,uint ctx,IntPtr args,[MarshalAs(UnmanagedType.IUnknown)]out object manager);
 }
 [ComImport,Guid("77AA99A0-1BD6-484F-8BC7-2C654C9A9B6F"),InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
 interface IManager {
   void GetAudioSessionControl();void GetSimpleAudioVolume();
   void GetSessionEnumerator(out ISessions list);
 }
 [ComImport,Guid("E2F5BB11-0570-40CA-ACDD-3AA01277DEE8"),InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
 interface ISessions {
   void GetCount(out int n);
   void GetSession(int index,[MarshalAs(UnmanagedType.IUnknown)]out object session);
 }
 [ComImport,Guid("BFB7FF88-7239-4FC9-8FA2-07C950BE9C6D"),InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
 interface ISession {
   void GetState(out int state);
   void GetDisplayName();void SetDisplayName();void GetIconPath();void SetIconPath();
   void GetGroupingParam();void SetGroupingParam();void RegisterAudioSessionNotification();
   void UnregisterAudioSessionNotification();void GetSessionIdentifier();
   void GetSessionInstanceIdentifier([MarshalAs(UnmanagedType.LPWStr)]out string id);
   void GetProcessId(out uint pid);
 }
 [ComImport,Guid("87CE5498-68D6-44E5-9215-6DA47EF883D8"),InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
 interface ISimpleVolume {
   void SetMasterVolume();void GetMasterVolume(out float volume);
   void SetMute([MarshalAs(UnmanagedType.Bool)]bool mute,ref Guid context);
   void GetMute([MarshalAs(UnmanagedType.Bool)]out bool mute);
 }
 static string AudioTarget(string file){
   if(String.Equals(file,GamePath,StringComparison.OrdinalIgnoreCase))return "魔兽";
   if(String.IsNullOrEmpty(file))return null;
   string name=Path.GetFileNameWithoutExtension(file);
   if(file.IndexOf(@"\duowan\yy\",StringComparison.OrdinalIgnoreCase)>=0||
      name.Equals("YY",StringComparison.OrdinalIgnoreCase)||
      name.Equals("YYAudioGo",StringComparison.OrdinalIgnoreCase)||
      name.Equals("YYAudioGo_x64",StringComparison.OrdinalIgnoreCase))return "YY";
   return null;
 }
 static void ReleaseCom(object o){if(o!=null)Marshal.ReleaseComObject(o);}
 class SoundSession {
   public string app;
   public ISimpleVolume volume;
   public long audible=-100000, mutedAt=-100000, restored=-100000;
   public float previous;
   public bool muted;
   public bool Observe(long now,long start,bool isMuted,float level){
     if(!isMuted){
       muted=false;previous=level;audible=level>0?now:-100000;return false;
     }
     if(!muted){muted=true;mutedAt=now;}
     // A mute can precede the .opus creation event by a few milliseconds.
     // Require a recent transition on this very session at unchanged volume.
     if(start<0||start<=restored+850||now<start||now-start>650||
        mutedAt<start-115||mutedAt>start+650||mutedAt-audible>310||
        previous<=0||Math.Abs(previous-level)>.0001f)return false;
     restored=start;return true;
   }
 }
 static void SoundTests(){
   var s=new SoundSession();
   if(s.Observe(0,-1,false,1)||!s.Observe(150,125,true,1)||s.Observe(210,125,true,1))
     throw new Exception("one restore per utterance");
   var y=new SoundSession();
   if(y.Observe(120,100,true,.6f)||y.Observe(1000,-1,false,.6f)||
      y.Observe(1100,-1,true,.6f)||y.Observe(1500,1490,true,.6f))
     throw new Exception("preserve muted playback");
   var a=new SoundSession();
   a.Observe(200,-1,false,.42f);
   if(a.Observe(300,250,true,.3f)||a.Observe(1200,250,true,.42f)||
      AudioTarget(@"C:\program files (x86)\duowan\yy\9\YYAudioGo_x64.exe")!="YY"||
      AudioTarget(@"C:\other\browser.exe")!=null)throw new Exception("audio scope");
   var b=new SoundSession();
   b.Observe(10,-1,false,.4f);b.Observe(130,-1,true,.4f);
   if(!b.Observe(180,175,true,.4f))throw new Exception("early mute");
 }
 static void ScanSessions(IEndpoints en,Dictionary<string,SoundSession> sessions){
   var live=new HashSet<string>();
   IDevices devices=null;
   try{
     en.EnumAudioEndpoints(0,1,out devices);
     uint count;devices.GetCount(out count);
     for(uint i=0;i<count;i++){
       IEndpoint device=null;object manager=null;ISessions list=null;
       try{
         devices.Item(i,out device);
         var iid=typeof(IManager).GUID;
         device.Activate(ref iid,23,IntPtr.Zero,out manager);
         ((IManager)manager).GetSessionEnumerator(out list);
         int n;list.GetCount(out n);
         for(int j=0;j<n;j++){
           object raw=null;
           try{
             list.GetSession(j,out raw);
             var control=(ISession)raw;
             uint pid;control.GetProcessId(out pid);if(pid==0)continue;
             int state;control.GetState(out state);if(state==2)continue;
             string id;control.GetSessionInstanceIdentifier(out id);
             if(sessions.ContainsKey(id)){live.Add(id);continue;}
             string app;
             using(var p=Process.GetProcessById((int)pid)){
               app=AudioTarget(p.MainModule.FileName);
             }
             if(app==null)continue;
             sessions[id]=new SoundSession{app=app,volume=(ISimpleVolume)raw};
             live.Add(id);
             raw=null; // ownership passes to the audio thread's session map
           }catch(Exception){/* session closed or inaccessible */}
           finally{ReleaseCom(raw);}
         }
       }catch(COMException){/* device removed */}
       finally{ReleaseCom(list);ReleaseCom(manager);ReleaseCom(device);}
     }
   }finally{ReleaseCom(devices);}
   foreach(var id in new List<string>(sessions.Keys)){
     if(live.Contains(id))continue;
     ReleaseCom(sessions[id].volume);sessions.Remove(id);
   }
 }
 readonly AutoResetEvent audioWake=new AutoResetEvent(false);
 long voiceStart=-100000;
 volatile bool quitting;
 void PlaybackLoop(){
   IEndpoints en=null;
   var sessions=new Dictionary<string,SoundSession>();
   long scan=0,manualUntil=0,fault=0;
   Guid context=new Guid("cc819127-c277-4c2b-b6cc-b09afc554bad");
   try{
     while(!quitting){
       try{
         if(paused){
           foreach(var s in sessions.Values)ReleaseCom(s.volume);
           sessions.Clear();scan=0;audioWake.WaitOne(300);continue;
         }
         long now=Now,start=Interlocked.Read(ref voiceStart);
         bool onset=start>=0&&now-start>=0&&now-start<=650&&Down(18);
         if(now>=scan&&!onset){
           if(en==null)en=(IEndpoints)new EndpointEnumerator();
           ScanSessions(en,sessions);scan=now+1500;
         }
         if(Down(0xad)||Down(0xae)||Down(0xaf))manualUntil=now+1200;
         foreach(var s in sessions.Values){
           try{
             bool mute;float level;
             s.volume.GetMute(out mute);s.volume.GetMasterVolume(out level);
             if(!s.Observe(Now,onset&&now>=manualUntil?start:-1,mute,level))continue;
             if(paused||quitting||!Down(18)||Now-start>650||start!=Interlocked.Read(ref voiceStart))continue;
             s.volume.SetMute(false,ref context);
             s.volume.GetMute(out mute);
             Log(s.app+(mute?"播放会话仍静音":"已恢复听写前的播放状态"));
           }catch(COMException){scan=0;}
         }
         audioWake.WaitOne(onset?14:125);
       }catch(Exception ex){
         if(Now>=fault){Log("播放会话检查 "+ex.GetType().Name);fault=Now+30000;}
         audioWake.WaitOne(1200);
       }
     }
   }finally{
     foreach(var s in sessions.Values)ReleaseCom(s.volume);
     ReleaseCom(en);
   }
 }

 long nativeFirst=-1;
 void Tick(){
  if(paused)return;
  long now=Now;
  if(now>=refresh)Refresh();
  var fg=GetForegroundWindow();
  if(game!=fg||gamePid==0){
    if(armed>=0)Status("切出游戏，已取消");
    Reset();previousAlt=false;
    if(fg==IntPtr.Zero)return;
    if(fg!=game){
      game=fg;gamePid=IsGame(Pid(fg))?Pid(fg):0;
    }
    if(gamePid==0){timer.Interval=90;return;}
    timer.Interval=15;
  }
  bool alt=Down(18);
  if(alt&&!previousAlt){
    // End only the old observation. Keep the new key edge and any fresh
    // file notification, even if the previous status has not arrived yet.
    if(released>=0)Log("新按键到达，结束上次状态监测");
    Reset();
    down=now;
    seq=GetClipboardSequenceNumber();
  }
  previousAlt=alt;
  if(Down(27)){if(armed>=0)Status("已取消");Reset();return;}
  if(armed<0){
    if(!alt||down<0)return;
    long born=Interlocked.Read(ref created);
    if(!Match(Active(),alt,now-down,createdWindow==game&&born>=down-110&&now-born<650))return;
    if(Interlocked.CompareExchange(ref created,-100000,born)!=born)return;
    armed=now;nextScan=now;Status("微信正在听写");
  }
  if(now-armed>100000){Reset();return;}
  if(!seen&&now>=nextScan){
    nextScan=now+40;
    lens=VoicePanel();seen=lens!=IntPtr.Zero;
  }
  if(released<0){
    if(alt)return;
    if(waitUp<0){waitUp=now;Log("Alt 松开 · 微信浮窗="+seen+" · 组合键="+HasControls()+" · 同一窗口="+Active());}
    if(HasControls()&&now-waitUp<180)return;
    if(HasControls()){Status("其他组合键仍按下，取消");Reset();return;}
    if(!Signal(Active(),seen && armed>=0,true,now-down,now-lastSignal)){
        Status(seen?"不是同一窗口或语音时长不符":"未确认微信浮窗，已取消");Reset();return;
    }
    if(!Active()||!IsGame(gamePid)) {Status("前台游戏窗口变化");Reset();return;}
    var keys=ReleaseSignal();
    if(SendInput(2,keys,40)!=2){Status("游戏未接收快捷键");Reset();return;}
    lastSignal=released=now;seq=GetClipboardSequenceNumber();
    Status("松键，等待微信提交");
    nextScan=now+35;
    return;
  }
  if(now-released>1790){Status(sawReceiver?"接收窗口已结束":"未获取游戏回执，结果未知");Reset();return;}
  if(!Active()||HasControls()){nativeFirst=-1;return;}
  if(now<nextScan)return;
  nextScan=now+55;
  int response=Marker();
  // Only a fresh ordered pair emitted by the same editor may request Enter.
  // Other markers, lost focus and all modifiers invalidate the first phase.
  if(response==5){
    if(nativeFirst<0)nativeFirst=now;
    nextScan=now+20;
    return;
  }
  if(response==6){
    if(NativeReady(nativeFirst,now,released,Active(),HasControls()) && IsGame(gamePid) &&
       Marker()==6 && NativeReady(nativeFirst,Now,released,Active(),HasControls())){
      Reset();
      Status(SendInput(2,SubmitKeys(),40)==2?"已向原生聊天框提交回车":"原生聊天框提交失败");
    }else if(nativeFirst<0||now-nativeFirst>=390)Reset();
    return;
  }
  nativeFirst=-1;
  if(response>=2){Status(response==2?"游戏已提交文字":response==3?"目标频道限制自动发送":"接收端未收到微信文字");Reset();return;}
  if(now-released<1050&&response==1){if(!sawReceiver){Log("游戏端已接入");sawReceiver=true;}
    nextScan=now+100;
    uint newSeq=GetClipboardSequenceNumber();
    if(newSeq!=seq&&!pasted){
        IntPtr owner=GetClipboardOwner();
        if(!we.Contains(Pid(owner))){Reset();return;}
        string text;
        try{text=Clipboard.GetText(TextDataFormat.UnicodeText);}catch{return;}
        if(!SafeText(text)||newSeq!=GetClipboardSequenceNumber()){Reset();return;}
        if(Active()&&!HasControls()&&Ready()&&newSeq==GetClipboardSequenceNumber()){
           var keys=PasteKeys();
           pasted=true; Status(SendInput(4,keys,40)==4?"微信已复制，已提交粘贴":"粘贴失败");
        }
        if(!pasted)Reset();return;
    }
    if(!pasted&&now-released>160&&now-released<840&&!looking&&IsWindowVisible(lens))Look();
  }
 }
 // Only paste if the add-on still advertises its short-lived receiving state.
 bool Ready(){return Marker()==1;}
 int Marker(){
   Rect rect;if(!GetClientRect(game,out rect))return 0;
   var mid=new Point(rect.r/2,rect.b/2);
   if(!ClientToScreen(game,ref mid))return 0;
   try{
    using(var img=new Bitmap(5,5)){
     using(var g=Graphics.FromImage(img))g.CopyFromScreen(mid.X-2,mid.Y-2,0,0,img.Size);
     int[] hits=new int[7];for(int x=0;x<5;x++)for(int y=0;y<5;y++){
        var c=img.GetPixel(x,y);
        if(Math.Abs(c.R-25)<10&&Math.Abs(c.G-226)<10&&Math.Abs(c.B-162)<10)if(++hits[1]>=9)return 1;
        if(Math.Abs(c.R-68)<9&&Math.Abs(c.G-158)<9&&Math.Abs(c.B-250)<9)if(++hits[2]>=9)return 2;
        if(Math.Abs(c.R-250)<9&&Math.Abs(c.G-141)<9&&Math.Abs(c.B-25)<9)if(++hits[3]>=9)return 3;
        if(Math.Abs(c.R-240)<9&&Math.Abs(c.G-51)<9&&Math.Abs(c.B-80)<9)if(++hits[4]>=9)return 4;
        if(Math.Abs(c.R-191)<8&&Math.Abs(c.G-43)<8&&Math.Abs(c.B-227)<8)if(++hits[5]>=16)return 5;
        if(Math.Abs(c.R-41)<8&&Math.Abs(c.G-205)<8&&Math.Abs(c.B-249)<8)if(++hits[6]>=16)return 6;
     }
    }
   }catch{}
   return 0;
 }
 bool looking,pasted;
 void Look(){
   var h=lens;var stamp=released;Rect r;
   if(!GetWindowRect(h,out r)||!we.Contains(Pid(h)))return;
   var bounds=Rectangle.FromLTRB(r.l,r.t,r.r,r.b);
   if(bounds.Width>1450||bounds.Height>960||bounds.Width<100||bounds.Height<50)return;
   looking=true;
   ThreadPool.QueueUserWorkItem(delegate{
     Point found=Point.Empty;
     try{found=Inspect(h,bounds);}catch{}
     try{ui.Post(delegate(object _){
       looking=false;
       if(pasted||paused||found.IsEmpty||released!=stamp||lens!=h||!Active()||!we.Contains(Pid(h))||
          Now-stamp>970||!Ready()||!IsWindowVisible(h)||GetClipboardSequenceNumber()!=seq)return;
       IntPtr target=WindowFromPoint(found);
       if(GetAncestor(target,2)!=h||!we.Contains(Pid(target)))return;
       Rect check;if(!GetWindowRect(h,out check)||check.l!=r.l||check.t!=r.t)return;
       Point p=found;if(!ScreenToClient(target,ref p))return;
       var pos=new IntPtr((p.Y<<16)|(p.X&65535));
       if(PostMessage(target,0x201,new IntPtr(1),pos))PostMessage(target,0x202,IntPtr.Zero,pos);
       nextScan=Now;Status("已请求微信复制");
     },null);}catch{}
   });
 }
 // Only the pause bit is shared. No transcript, hotkey or message API.
 readonly EventWaitHandle pauseFlag=new EventWaitHandle(false,EventResetMode.ManualReset,@"Local\GoldveinWeTypePaused");
 void SetPaused(bool value,ToolStripItem button){
   Reset();
   paused=value;
   Interlocked.Exchange(ref voiceStart,-100000);audioWake.Set();
   previousAlt=Down(18);
   Interlocked.Exchange(ref created,-100000);
   button.Text=paused?"继续":"暂停";
   timer.Interval=paused?150:15;
   Status(paused?"已暂停":"就绪");
 }
 static int Startup(string command){
   string target=Application.ExecutablePath;
   string link=Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.Startup),"魔兽语音快聊.lnk");
   dynamic shell=Activator.CreateInstance(Type.GetTypeFromProgID("WScript.Shell"));
   dynamic shortcut=shell.CreateShortcut(link);
   if(File.Exists(link)&&(!String.Equals(shortcut.TargetPath,target,StringComparison.OrdinalIgnoreCase)
       || !String.IsNullOrEmpty(shortcut.Arguments)))return 2;
   if(command=="--login-on"){
     shortcut.TargetPath=target;
     shortcut.WorkingDirectory=Root;
     shortcut.IconLocation=target+",0";
     shortcut.Description="登录 Windows 时启动魔兽语音快聊";
     shortcut.Save();
   }else if(command=="--login-off" && File.Exists(link))File.Delete(link);
   return 0;
 }
 SynchronizationContext ui;
 Voice(){
   ui=new WindowsFormsSynchronizationContext();
   var menu=new ContextMenuStrip();
   menu.Items.Add("魔兽语音快聊  ·  Alt + S").Enabled=false;
   var pause=menu.Items.Add("暂停");
   pause.Click+=delegate{if(paused)pauseFlag.Reset();else pauseFlag.Set();SetPaused(!paused,pause);};
   menu.Items.Add("退出",null,delegate{ExitThread();});
   tray.Icon=Icon.ExtractAssociatedIcon(Application.ExecutablePath);
   tray.ContextMenuStrip=menu;tray.Visible=true;
   tray.DoubleClick+=delegate{tray.ShowBalloonTip(2200,"魔兽语音快聊",tray.Text,ToolTipIcon.Info);};
   var path=Environment.GetFolderPath(Environment.SpecialFolder.UserProfile)+Folder;
   watcher=new FileSystemWatcher(path);
   watcher.IncludeSubdirectories=true;
   watcher.NotifyFilter=NotifyFilters.FileName|NotifyFilters.DirectoryName;
   watcher.Created+=VoiceCreated;watcher.Renamed+=VoiceCreated;
   watcher.Error+=delegate{Log("微信语音会话检测异常");};
   var worker=new Thread(PlaybackLoop){Name="WeType game playback",IsBackground=true};
   worker.SetApartmentState(ApartmentState.MTA);
   worker.Start();
   watcher.EnableRaisingEvents=true;
   timer.Interval=15;
   timer.Tick+=delegate{
     try{
       bool requested=pauseFlag.WaitOne(0);
       if(requested!=paused)SetPaused(requested,pause);
       Tick();
     }catch(Exception e){Reset();Log(e.GetType().Name);}
   };
   timer.Start();Status("v3.7.1 就绪 · 魔兽和 YY 播放保护");
 }
 protected override void ExitThreadCore(){quitting=true;audioWake.Set();timer.Stop();pauseFlag.Dispose();watcher.Dispose();tray.Visible=false;tray.Dispose();base.ExitThreadCore();}
 [STAThread]static void Main(string[] args){
   SetProcessDPIAware();
   if(args.Contains("--test")){Tests();foreach(var name in new[]{"wetype_renderer","wetype_server","wetype_service","wetype_update"})Console.WriteLine(name+" count "+Process.GetProcessesByName(name).Length);return;}
   try{
     if(args.Length==1&&(args[0]=="--login-on"||args[0]=="--login-off")){
       Environment.ExitCode=Startup(args[0]);return;
     }
     GamePath=File.ReadAllText(Path.Combine(Root,"game.txt"),Encoding.UTF8).Trim();
     if(!Path.IsPathRooted(GamePath)||!GamePath.EndsWith(@"\_forever_\Wow.exe",StringComparison.OrdinalIgnoreCase))
       throw new InvalidDataException();
   }catch(Exception e){Log("配置错误 "+e.GetType().Name);Environment.ExitCode=1;return;}
   if(args.Contains("--check-playback")){
     var sessions=new Dictionary<string,SoundSession>();
     ScanSessions((IEndpoints)new EndpointEnumerator(),sessions);
     foreach(var s in sessions.Values){
       bool muted;float level;s.volume.GetMute(out muted);s.volume.GetMasterVolume(out level);
       Console.WriteLine(s.app+" session: muted="+muted+" level="+level);
     }
     return;
   }
   bool owner;
   using(var mutex=new Mutex(true,@"Local\WoWWeTypeForever3",out owner)){
     if(!owner)return;
     Application.EnableVisualStyles();
     Application.SetCompatibleTextRenderingDefault(false);
     try{Application.Run(new Voice());}catch(Exception e){Log("启动失败 "+e.GetType().Name);}
   }
 }
}
