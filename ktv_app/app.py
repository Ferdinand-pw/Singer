"""练歌房 · 单窗口本地练唱"""
import os
import queue
import threading
import traceback
import tkinter as tk
from tkinter import font as tkfont
from tkinter import filedialog, messagebox, ttk
from pathlib import Path
from collections import deque

import numpy as np
import audio
import lyrics

BG, PANEL, FIELD, GRID = "#10151e", "#19212e", "#232e3e", "#2b3749"
WHITE, DIM, MINT, PINK = "#f0f5fa", "#a2b2c7", "#55e5bf", "#ff9a79"
FONT = "Microsoft YaHei UI"
PREF = audio.ROOT / "上次曲库.txt"


def clock(t):
    s = max(0, int(t))
    return f"{s//60:02d}:{s%60:02d}"


def label(parent, value, size=10, color=WHITE, bold=False, **opts):
    return tk.Label(parent, text=value, font=(FONT, size, "bold" if bold else "normal"),
                    bg=parent["bg"], fg=color, bd=0, **opts)


def button(parent, value, fn, primary=False, **opts):
    return tk.Button(parent, text=value, command=fn, font=(FONT, 11, "bold"),
                     bg=MINT if primary else FIELD, fg=BG if primary else WHITE,
                     disabledforeground="#65778b", activebackground="#87efd4" if primary else GRID,
                     activeforeground=BG if primary else MINT, bd=0, relief="flat",
                     highlightthickness=0, padx=14, pady=8, cursor="hand2", **opts)


def panel(parent, bg=PANEL):
    return tk.Frame(parent, bg=bg, bd=0)


class App:
    def __init__(self):
        self.root = r = tk.Tk()
        r.title("练歌房  ·  本地练唱")
        r.configure(bg=BG)
        r.geometry(f"{min(1200,r.winfo_screenwidth()-50)}x{min(780,r.winfo_screenheight()-95)}")
        r.minsize(950, 620)
        self.events = queue.Queue()
        self.cancel = threading.Event()
        self.songs = []
        self.filtered = []
        self.source = self.prepared = self.take = self.latest = None
        self.key = 0
        self.history = deque(maxlen=340)
        self.mode = "idle"
        self.generation = 0
        self.scans = 0
        self.center = 60
        self.close_after = False
        self.record_mode = False
        self.guide_level = tk.IntVar(r, value=0)
        self.last_guide_level = 100
        self.pending = None
        self.lyric_layout = None
        self.rows = []
        self.lyric_message = "选歌后显示同步歌词"
        self.closed = False
        self.build()
        self.inputs()
        self.state("idle", "导入音乐文件夹，支持 MP3、FLAC、WAV、M4A 等音频和常见视频")
        r.protocol("WM_DELETE_WINDOW", self.close)
        r.after(40, self.tick)
        try:
            last = Path(PREF.read_text(encoding="utf8"))
            if last.is_dir():
                self.load_folder(last)
        except OSError:
            pass

    def build(self):
        r = self.root
        head = panel(r, BG)
        head.pack(fill="x", padx=24, pady=(16,14))
        label(head,"♫",22,MINT,True).pack(side="left")
        label(head,"练歌房",18,WHITE,True).pack(side="left", padx=10)
        button(head, "我的录音  ↗", self.open_recordings).pack(side="right")
        self.memory = label(head,"练习模式不录音",10,DIM)
        self.memory.pack(side="right",padx=15)
        body = panel(r, BG)
        body.pack(fill="both",expand=True,padx=24,pady=(0,22))
        side = panel(body)
        side.pack(side="left",fill="y",padx=(0,18))
        self.importer = button(side,"＋  导入音乐文件夹",self.browse,True)
        self.importer.pack(fill="x",padx=15,pady=(16,6))
        self.files = button(side,"＋  导入文件",self.browse_files)
        self.files.pack(fill="x",padx=15,pady=(0,12))
        self.path = label(side,"尚未选择文件夹",9,DIM,anchor="w",width=26)
        self.path.pack(fill="x",padx=16)
        self.search = tk.StringVar()
        searchrow = panel(side,FIELD)
        searchrow.pack(fill="x",padx=15,pady=(14,10))
        label(searchrow,"搜索",9,DIM).pack(side="left",padx=9)
        self.entry = tk.Entry(searchrow, textvariable=self.search, width=18, font=(FONT,11),
                              bg=FIELD,fg=WHITE,insertbackground=MINT,bd=0,relief="flat")
        self.entry.pack(side="left",fill="x",expand=True,padx=(0,6),pady=7)
        self.search.trace_add("write", self.filter)
        self.count = label(side,"歌曲  0",9,DIM,anchor="w")
        self.count.pack(fill="x",padx=16,pady=6)
        songs = panel(side)
        songs.pack(fill="both",expand=True,padx=9,pady=(0,12))
        self.list = tk.Listbox(songs,bg=PANEL,fg=WHITE,selectbackground="#224840",
                               selectforeground=MINT, width=26, height=5, font=(FONT,11),
                               bd=0,highlightthickness=0,exportselection=False,
                               activestyle="none",disabledforeground=DIM,cursor="hand2")
        scroll = ttk.Scrollbar(songs,orient="vertical",command=self.list.yview)
        scroll.pack(side="right",fill="y")
        self.list.configure(yscrollcommand=scroll.set)
        self.list.pack(fill="both",expand=True)
        self.list.bind("<<ListboxSelect>>", self.select)
        main = panel(body, BG)
        main.pack(side="left",fill="both",expand=True)
        title = panel(main,BG)
        title.pack(fill="x",pady=(0,12))
        self.song = label(title,"选择一首歌",18,WHITE,True,anchor="w",width=1)
        self.song.pack(fill="x",expand=True)
        self.status = label(title,"",10,DIM,anchor="w",width=1)
        self.status.pack(fill="x",expand=True,pady=(5,0))
        controls = panel(main)
        controls.pack(side="bottom",fill="x",pady=(14,0))
        row = panel(controls)
        row.pack(fill="x",padx=16,pady=(14,8))
        self.practice = button(row,"练习",lambda:self.set_record_mode(False))
        self.practice.pack(side="left")
        self.record = button(row,"录音",lambda:self.set_record_mode(True))
        self.record.pack(side="left",padx=(2,15))
        self.minus = button(row,"−",lambda:self.transpose(-1))
        self.minus.pack(side="left")
        self.shift = label(row,"原调",12,WHITE,True,width=11)
        self.shift.pack(side="left")
        self.plus = button(row,"＋",lambda:self.transpose(1))
        self.plus.pack(side="left")
        label(row,"麦克风",10,DIM).pack(side="left",padx=(14,6))
        self.mic = ttk.Combobox(row,width=8,state="readonly",font=(FONT,10),postcommand=self.inputs)
        self.mic.pack(side="left",ipady=4,fill="x",expand=True)
        guide = panel(controls)
        guide.pack(fill="x",padx=16,pady=(0,5))
        self.guide_switch = button(guide,"原唱  关",self.toggle_guide,width=7)
        self.guide_switch.config(pady=5)
        self.guide_switch.pack(side="left")
        label(guide,"原唱音量",10,DIM).pack(side="left",padx=(15,8))
        self.guide_percent = label(guide,"0%",11,DIM,True,width=5,anchor="e")
        self.guide_percent.pack(side="right",padx=(8,0))
        self.guide_slider = tk.Scale(guide,variable=self.guide_level,from_=0,to=100,
                                    orient="horizontal",showvalue=False,resolution=1,
                                    bg=DIM,activebackground="#87efd4",troughcolor=GRID,
                                    bd=0,highlightthickness=0,sliderrelief="flat",
                                    width=14,sliderlength=18,cursor="hand2")
        self.guide_slider.pack(side="left",fill="x",expand=True)
        self.guide_level.trace_add("write",self.update_guide)
        bottom = panel(controls)
        bottom.pack(fill="x",padx=16,pady=(5,14))
        self.start = button(bottom,"开始练习",self.primary,True)
        self.restart = button(bottom,"↻  重唱",self.restart_take)
        self.stop = button(bottom,"结束",self.finish)
        self.save = button(bottom,"保存",self.save_take)
        for i,control in enumerate((self.start,self.restart,self.stop,self.save)):
            bottom.columnconfigure(i,weight=1,uniform="controls")
            control.grid(row=0,column=i,sticky="ew",padx=(0 if i==0 else 8,0))
        chart = panel(main)
        chart.pack(fill="both",expand=True)
        legend = panel(chart)
        legend.pack(fill="x",padx=16,pady=(13,8))
        label(legend,"━  目标音高",10,MINT,True).pack(side="left")
        label(legend,"━  我的声音",10,PINK,True).pack(side="left",padx=18)
        self.hint = label(legend,"建议戴耳机",11,DIM,True)
        self.hint.pack(side="right")
        words = panel(chart)
        words.pack(side="bottom",fill="x",padx=14,pady=(0,9))
        self.line = tk.Canvas(words,height=42,width=1,bg=PANEL,highlightthickness=0)
        self.word_font = tkfont.Font(family=FONT,size=18,weight="bold")
        self.line.pack(fill="x")
        self.upcoming = label(words,"",10,DIM,width=1)
        self.upcoming.pack(fill="x")
        foot = panel(chart)
        foot.pack(side="bottom",fill="x",padx=15,pady=(6,2))
        self.now = label(foot,"00:00",10)
        self.now.pack(side="left")
        self.end = label(foot,"00:00",10,DIM)
        self.end.pack(side="right")
        self.progress = tk.Canvas(foot,height=5,bg=GRID,highlightthickness=0,width=10)
        self.progress.pack(side="left",fill="x",expand=True,padx=12)
        self.plot = tk.Canvas(chart,bg="#121a26",highlightthickness=0,width=20,height=20)
        self.plot.pack(fill="both",expand=True,padx=14)
        self.plot.bind("<Configure>",lambda e:self.draw())
        self.line.bind("<Configure>",lambda e:self.draw())

    def toggle_guide(self):
        self.guide_level.set(0 if self.guide_level.get() else self.last_guide_level)

    def update_guide(self,*unused):
        value = self.guide_level.get()
        if value:
            self.last_guide_level = value
        self.guide_switch.config(text="原唱  开" if value else "原唱  关",
                                 bg=MINT if value else FIELD,fg=BG if value else WHITE)
        self.guide_percent.config(text=f"{value}%",fg=MINT if value else DIM)
        self.guide_slider.config(bg=MINT if value else DIM)
        if self.take is not None:
            self.take.guide_volume = value / 100

    def inputs(self):
        previous = self.mic.get()
        self.mics = audio.devices()
        names = [name for _,name in self.mics]
        self.mic["values"] = names
        self.mic.set(previous if previous in names else names[0] if names else "未检测到麦克风")

    def state(self, mode, status):
        self.mode = mode
        self.status.config(text=status,fg=PINK if mode in ("error","live") else DIM)
        live = mode in ("live","paused")
        ready = mode=="ready"
        locked = mode in ("live","render","saving")
        editable = mode in ("ready","prepare","paused")
        for widget in (self.entry,self.list,self.importer,self.files,self.practice,self.record):
            widget.config(state="disabled" if locked else "normal")
        self.mic.config(state="disabled" if locked or live else "readonly")
        for control,selected in ((self.practice,not self.record_mode),(self.record,self.record_mode)):
            color = PINK if control is self.record else MINT
            control.config(bg=color if selected else FIELD,fg=BG if selected else WHITE,
                           disabledforeground=BG if selected else DIM)
        can_save = (live and self.record_mode) or (not locked and self.pending is not None)
        for widget, enabled in ((self.minus,editable and self.key>-12),(self.plus,editable and self.key<12),
                                (self.start,ready or live),(self.restart,live or ready),
                                (self.stop,live),(self.save,can_save and mode not in ("prepare","scanning"))):
            widget.config(state="normal" if enabled else "disabled")
        first = "开始录音" if self.record_mode else "开始练习"
        self.start.config(bg=MINT if ready or live else FIELD,fg=BG if ready or live else DIM,
                          text={"render":"正在调音…","saving":"保存中…","live":"暂停",
                                "paused":"继续","prepare":"制作伴奏…"}.get(mode,first))
        shift = ("升" if self.key>0 else "降")+f" {abs(self.key)} 个半音" if self.key else "原调"
        self.shift.config(text=shift,fg=MINT if self.key else WHITE)
        if self.pending is not None:
            name=self.pending[1].stem
            self.memory.config(text=f"未保存的录音  ·  {name[:20]}",fg=PINK)
        elif self.record_mode:
            self.memory.config(text="录音模式  ·  仅点保存时写入文件",fg=PINK)
        else:
            self.memory.config(text="练习模式  ·  只测音高，不录音",fg=DIM)
        self.draw()

    def set_record_mode(self,enabled):
        if self.mode not in ("idle","scanning","ready","paused","prepare","error") or enabled==self.record_mode:
            return
        self.record_mode = enabled
        if self.mode=="paused":
            if enabled:
                self.take.arm()
            else:
                self.hold_recording()
        msg = self.status["text"]
        if self.mode=="paused":
            msg = "继续后从当前位置录音" if enabled else "继续后只练习，不录音"
        elif self.mode=="ready":
            msg = "录音先保留在内存中，点击保存才会写入文件" if enabled else "练习时只显示音高，不保存声音"
        self.state(self.mode,msg)

    def hold_recording(self):
        if self.take and self.take.armed:
            clip = self.take.detach()
            if clip is not None:
                self.pending = (clip,self.source,clip.changes[0][1],*self.prepared[1:])

    def stop_for_switch(self):
        if self.take is not None:
            self.take.stop()
            self.hold_recording()
            self.take=None

    def browse(self):
        folder = filedialog.askdirectory(title="选择老歌所在的文件夹")
        if folder:
            self.load_folder(Path(folder))

    def browse_files(self):
        patterns = tuple("*."+ext for ext in sorted(audio.MEDIA))
        paths = filedialog.askopenfilenames(title="选择一首或多首歌曲",
                                             filetypes=[("音乐和视频",patterns)])
        if not paths:
            return
        self.scans += 1
        self.reset()
        self.songs = [Path(p) for p in paths]
        self.path.config(text=f"已选择 {len(paths)} 个文件")
        self.search.set("")
        self.state("idle","点选左侧歌曲，自动去除原唱")
        if len(paths)==1:
            self.list.selection_set(0)
            self.select()

    def load_folder(self, folder):
        self.scans += 1
        self.reset()
        self.path.config(text=folder.name or str(folder))
        self.songs = []
        self.search.set("")
        self.state("scanning", "正在查找歌曲和视频…")
        self.task("songs", self.scans, lambda:(folder,audio.scan(folder)))

    def filter(self,*unused):
        query = self.search.get().casefold().strip()
        self.filtered = [s for s in self.songs if query in s.name.casefold()]
        self.list.delete(0,"end")
        for i,path in enumerate(self.filtered):
            self.list.insert("end",f"  {path.name}")
            if path == self.source:
                self.list.selection_set(i)
        self.count.config(text=f"歌曲  {len(self.filtered)}")

    def task(self,kind,number,work):
        def worker():
            try:
                result = work()
                self.events.put((kind,number,result))
            except Exception as exc:
                self.events.put(("error",number,(kind,str(exc),traceback.format_exc())))
        threading.Thread(target=worker,daemon=True).start()

    def reset(self):
        self.stop_for_switch()
        self.key = 0
        self.cancel.set()
        self.cancel = threading.Event()
        self.generation += 1
        self.prepared = self.source = self.take = None
        self.history.clear()
        self.rows = []
        self.lyric_message = "选歌后显示同步歌词"
        self.song.config(text="选择一首歌")
        self.hint.config(text="建议戴耳机",fg=DIM)
        self.end.config(text="00:00")
        self.center = 60

    def select(self,event=None):
        selected = self.list.curselection()
        if not selected or self.mode in ("live","render","saving"):
            return
        path = self.filtered[selected[0]]
        if self.source == path and self.mode != "error":
            return
        self.reset()
        self.source = path
        self.lyric_message = "正在准备歌曲…"
        self.key = 0
        self.song.config(text=f"{path.stem}   ·   {path.suffix[1:].upper()}")
        self.state("prepare","准备伴奏和目标音高，首次处理需要一点时间…")
        number, stop = self.generation,self.cancel
        def progress(msg):
            self.events.put(("progress",number,msg))
        def begin():
            if not stop.is_set():
                self.task("prepared", number, lambda:audio.prepare(path,progress,stop))
        self.root.after(250,begin)

    def transpose(self, delta):
        self.key = min(12,max(-12,self.key+delta))
        msg = self.status["text"]
        if self.mode=="paused":
            msg = "点「继续」从当前位置变调，点「重唱」从头开始"
        self.state(self.mode,msg)

    def primary(self):
        if self.mode=="live":
            self.take.paused=True
            self.state("paused","已暂停，可切歌、重新导入、调整调性或切换练习和录音")
        elif self.mode=="paused":
            if self.key!=self.take.key:
                self.render(True)
            else:
                self.resume()
        elif self.mode=="ready":
            self.start_take()

    def resume(self):
        self.take.paused=False
        self.state("live","正在录音  ·  结束后可手动保存" if self.record_mode else "正在练习  ·  仅实时显示音高")

    def start_take(self):
        if self.mode!="ready":
            return
        mic = self.mic.current()
        if mic < 0 or mic >= len(self.mics):
            messagebox.showwarning("没有麦克风","请连接麦克风，再从下拉框选择。")
            return
        self.mic_id = self.mics[mic][0]
        self.render(False)

    def render(self, resume):
        self.state("render","正在按所选调性调整伴奏…")
        backing,key = self.prepared[0],self.key
        self.task("retuned" if resume else "rendered",self.generation,lambda:audio.render_pair(backing,key))

    def restart_take(self):
        if self.mode=="ready":
            self.start_take()
        elif self.mode in ("live","paused"):
            old=self.take
            old.stop()
            self.take=None
            self.history.clear()
            if old.key==self.key:
                self.play(old.music,old.guide)
            else:
                self.render(False)

    def play(self, music, guide):
        self.history.clear()
        self.hint.config(text="准备跟唱",fg=DIM)
        self.take = audio.Take(music,recording=self.record_mode,key=self.key,guide=guide)
        self.take.guide_volume = self.guide_level.get() / 100
        try:
            self.take.start(self.mic_id)
        except Exception as exc:
            self.take.stop()
            self.take = None
            self.state("ready","设备打开失败，请选择其他麦克风并检查 Windows 麦克风权限")
            messagebox.showerror("无法开始练唱",f"请检查耳机、麦克风和系统权限。\n{exc}")
            return
        self.resume()

    def finish(self):
        if self.mode not in ("live","paused"):
            return
        self.stop_for_switch()
        self.hint.config(text="已结束",fg=DIM)
        msg = "已结束。可切歌、调整调性或重唱。"
        if self.pending:
            msg = "录音尚未保存。点「保存」保留，下一次结束录音会替换本段。"
        self.state("ready",msg)

    def save_take(self):
        if self.mode in ("live","paused") and self.record_mode:
            if self.take.recorded<=self.take.offset:
                self.status.config(text="还没有录到声音，请先开始演唱。")
                return
            self.finish()
        if not self.pending or self.mode not in ("ready","paused","idle","error"):
            return
        clip,source,key,times,notes = self.pending
        self.after_save = self.mode
        self.state("saving","正在保存人声、混音和练习记录…")
        self.task("saved",self.generation,lambda:clip.save(source,key,times,notes))

    def open_recordings(self):
        audio.RECORDINGS.mkdir(exist_ok=True)
        os.startfile(audio.RECORDINGS)

    def handle(self, kind, number, result):
        tag = result[0] if kind == "error" else kind
        if number != (self.scans if tag == "songs" else self.generation):
            return
        if kind == "error":
            tag,msg,trace = result
            if tag == "lyrics":
                self.lyric_message = "未能识别歌词，可将同名 .lrc 文件放在歌曲旁"
                self.draw()
                return
            try:
                (audio.ROOT/"运行错误.log").write_text(trace,encoding="utf8")
            except OSError:
                pass
            self.close_after = False
            if tag == "saved":
                self.state(self.after_save,"录音仍在内存中，可重新点击保存")
                messagebox.showerror("保存失败",msg+"\n请检查磁盘空间后重试。")
            else:
                if tag=="retuned":
                    self.key=self.take.key
                self.state("paused" if tag=="retuned" else ("ready" if self.prepared else "error"),msg[:85])
                if tag == "prepared":
                    self.list.selection_clear(0,"end")
                messagebox.showerror("处理未完成",msg[:550])
        elif kind == "songs":
            folder,self.songs = result
            self.filter()
            self.state("idle","点选左侧歌曲，自动去除原唱" if self.songs else "没有找到支持的音乐或视频文件，请选择其他文件夹")
            try:
                PREF.write_text(str(folder),encoding="utf8")
            except OSError:
                pass
        elif kind == "progress":
            self.status.config(text=result)
        elif kind == "prepared" and result:
            self.prepared = result
            path,stop = self.source,self.cancel
            self.lyric_message = "正在本地识别歌词，可先开始练唱…"
            preview=lambda rows:self.events.put(("lyric_preview",number,rows))
            self.task("lyrics",number,lambda:lyrics.resolve(path,result[0].parent,stop,preview))
            self.end.config(text=clock(result[1][-1]))
            self.center = float(np.nanmedian(result[2]))
            self.state("ready","伴奏已就绪。可先升降调，再开始练习或录音。")
        elif kind in ("lyrics","lyric_preview"):
            self.rows = result
            self.lyric_message = "暂无同步歌词，可将同名 .lrc 文件放在歌曲旁"
            self.draw()
        elif kind == "rendered":
            self.play(*result)
        elif kind == "retuned":
            music,guide = result
            self.take.retune(music,self.key,guide)
            self.resume()
        elif kind == "saved":
            self.latest,msg,summary = result
            self.pending=None
            self.hint.config(text=summary,fg=MINT)
            self.state(self.after_save,msg+"  ·  点击右上角「我的录音」查看")
            if self.close_after:
                self.destroy()

    def tick(self):
        try:
            while not self.closed and not self.events.empty():
                self.handle(*self.events.get_nowait())
            if not self.closed and self.mode == "live":
                if self.take.finished or not self.take.stream.active:
                    self.finish()
                elif not self.take.paused:
                    self.history.append(self.take.live_note())
                    self.draw()
        finally:
            if not self.closed:
                self.root.after(34,self.tick)

    def close(self):
        if self.mode == "saving":
            self.close_after = True
            return
        if self.pending or (self.take and self.take.armed and self.take.recorded>self.take.offset):
            if not messagebox.askyesno("录音未保存","退出会舍弃未保存的录音。确定退出吗？",default="no"):
                return
        if self.take:
            self.take.stop()
        self.destroy()

    def destroy(self):
        self.closed = True
        self.cancel.set()
        self.root.destroy()

    def run(self):
        self.root.mainloop()

    def draw_lyrics(self, now, active):
        done, focus = 0,-1
        if self.rows:
            if active:
                current,upcoming,done,focus = lyrics.frame(self.rows,now,self.prepared[1][-1])
                if not current:
                    current = "前奏" if now < self.rows[0][0] else ("间奏" if upcoming else "尾奏")
            else:
                first = [s for _,s in self.rows if s][:2]
                current, upcoming = (first+["",""])[:2]
        else:
            current, upcoming = self.lyric_message, ""
        canvas=self.line
        width = canvas.winfo_width()
        layout=(current,width)
        if self.lyric_layout!=layout:
            canvas.delete("all")
            self.lyric_layout=layout
            self.word_font.config(size=18)
            size=min(18,max(9,int(18*(width-28)/max(1,self.word_font.measure(current)))))
            self.word_font.config(size=size)
            widths=[self.word_font.measure(c) for c in current]
            x=(width-sum(widths))/2
            self.glyphs=[]
            for char,advance in zip(current,widths):
                ident=canvas.create_text(x+advance/2,20,text=char,font=self.word_font,fill="#b8f5e3")
                self.glyphs.append((ident,x,advance))
                x+=advance
            self.ink=None
        if self.ink!=(done,focus):
            self.ink=(done,focus)
            canvas.delete("marker")
            for i,(item,x,w) in enumerate(self.glyphs):
                color="#4d9b8a" if i<done else ("#43ffb7" if i==focus else "#b8f5e3")
                canvas.itemconfig(item,fill=color)
                if i==focus:
                    canvas.create_line(x+1,37,x+w-1,37,fill=color,width=3,tags="marker")
        if self.upcoming["text"]!=upcoming:
            self.upcoming.config(text=upcoming)

    def draw(self):
        canvas = self.plot
        w,h = canvas.winfo_width(),canvas.winfo_height()
        if w < 80 or h < 50:
            return
        canvas.delete("all")
        bar = self.progress
        bar.delete("all")
        active = self.take is not None
        now = self.take.recorded/audio.RATE if active else 0
        self.draw_lyrics(now,active)
        self.now.config(text=clock(now))
        if self.prepared is None:
            for i in range(1,7):
                canvas.create_line(0,h*i/7,w,h*i/7,fill="#1f2b3c")
            title = "正在制作伴奏" if self.mode=="prepare" else "音高跟唱"
            tip = "歌曲处理完成后会显示目标旋律" if self.mode=="prepare" else "选好歌曲后，绿色线条会显示原唱的音高"
            canvas.create_text(w/2,h/2-13,text=title,fill=WHITE,font=(FONT,16,"bold"))
            canvas.create_text(w/2,h/2+22,text=tip,fill=DIM,font=(FONT,10))
            return
        _,times,notes = self.prepared
        if active:
            bar.create_rectangle(0,0,bar.winfo_width()*now/max(.01,times[-1]),6,fill=MINT,outline="")
        else:
            now = max(0,float(times[np.flatnonzero(np.isfinite(notes))[0]])-1)
        start = now - 3
        left,right = np.searchsorted(times,[start,now+6])
        window = notes[left:right]
        visible = window[np.isfinite(window)]
        if len(visible)>10:
            center = float(np.median(visible))
            self.center += (center-self.center)*(.05 if active else 1.)
        mid = self.center+self.key
        def y(n):
            return h/2 - (n-mid)*(h-28)/32
        def x(t):
            return 46+(w-46)*(t-start)/9
        for n in range(round(mid)-16,round(mid)+17):
            if n%12 in (0,4,7):
                row = y(n)
                canvas.create_line(42,row,w,row,fill=GRID)
                canvas.create_text(21,row,text={0:"C",4:"E",7:"G"}[n%12]+str(n//12-1),
                                   fill=DIM,font=("Consolas",10))
        for second in range(int(start),int(now+6)+1):
            if second>=0:
                canvas.create_line(x(second),0,x(second),h,fill="#202c3a")
        def curve(points,color,width):
            coords = []
            prev = np.nan
            for t,n in points:
                if not np.isfinite(n) or abs(n-prev)>4:
                    if len(coords)>=4:
                        canvas.create_line(*coords,fill=color,width=width,capstyle="round",joinstyle="round")
                    coords = []
                if np.isfinite(n):
                    coords.extend([x(t),y(n)])
                prev = n
            if len(coords)>=4:
                canvas.create_line(*coords,fill=color,width=width,capstyle="round",joinstyle="round")
        curve(zip(times[left:right],window+self.key),MINT,5)
        pos = x(now)
        canvas.create_line(pos,0,pos,h,fill="#d4dfef",width=2,dash=(4,4))
        canvas.create_polygon(pos-6,0,pos+6,0,pos,9,fill=WHITE)
        if self.mode=="live" and self.history:
            curve(((t,n) for t,n in self.history if start<=t<=now),PINK,3)
            level = min(1.,np.sqrt(self.take.level)*1.6)
            canvas.create_rectangle(w-9,h-9,w-5,h-9-(h-18)*level,
                                    fill=PINK if self.take.level<.98 else "#ff5353",outline="")
            t,live = self.history[-1]
            i = min(len(times)-1,max(0,round(t/.016)))
            target = notes[i]+self.key
            if np.isfinite(live):
                py = min(h-7,max(7,y(live)))
                canvas.create_oval(x(t)-6,py-6,x(t)+6,py+6,fill=PINK,outline=WHITE)
            if not np.isfinite(target):
                self.hint.config(text="等下一句",fg=DIM)
            elif not np.isfinite(live):
                self.hint.config(text="轻声跟唱" if self.take.level>.005 else "等待人声",fg=DIM)
            else:
                diff = round(100*(live-target))
                good = abs(diff)<=45
                text = "音准合适" if good else ("偏高  ↓" if diff>0 else "偏低  ↑")
                self.hint.config(text=f"{text}   {diff:+d} 音分",fg=MINT if good else PINK)


if __name__ == "__main__":
    App().run()
