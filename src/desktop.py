"""桌面入口。选择独立库目录，输入一个立创料号。"""
from pathlib import Path
import re
import threading
import tkinter as tk
import webbrowser
from queue import Empty, Queue
from tkinter import ttk, filedialog
from cis import PERSONAL, open_capture
from import_component import check_installation, run
from workbench import SETTINGS, selected_library, save_json


class Window:
    def __init__(self, root):
        self.root=root
        self.events=Queue()
        self.working=False
        hint="在个人 CIS 的原理图页按 Z，展开 JLC_Personal_166 → JLC_Parts。"
        try:
            default=selected_library()
        except ValueError as exc:
            default=""
            hint=str(exc)
        root.title("嘉立创器件导入 · Cadence 16.6")
        root.columnconfigure(0,weight=1)
        main=ttk.Frame(root,padding=20)
        main.grid(sticky="nsew")
        main.columnconfigure(0,weight=1)
        ttk.Label(main,text="个人器件库").grid(row=0,column=0,sticky="w")
        self.lib=tk.StringVar(value=str(default))
        self.path_entry=ttk.Entry(main,textvariable=self.lib,width=62)
        self.path_entry.grid(row=1,column=0,sticky="ew",pady=(3,12))
        self.browse=ttk.Button(main,text="选择目录",command=self.choose)
        self.browse.grid(row=1,column=1,padx=(8,0),pady=(3,12))
        ttk.Label(main,text="立创 C 编号").grid(row=2,column=0,sticky="w")
        self.code=ttk.Entry(main)
        self.code.grid(row=3,column=0,sticky="ew",pady=4)
        self.code.bind("<Return>",lambda _:self.start())
        self.button=ttk.Button(main,text="导入器件",command=self.start)
        self.button.grid(row=3,column=1,padx=(8,0))
        self.manual=ttk.Button(main,text="查看此料号的数据手册",command=self.datasheet)
        self.manual.grid(row=4,column=0,sticky="w",pady=(6,0))
        self.capture=ttk.Button(main,text="打开个人 CIS",command=self.open_cis)
        self.capture.grid(row=4,column=1,padx=(8,0),pady=(6,0))
        self.status=tk.StringVar(value=hint)
        ttk.Label(main,textvariable=self.status,wraplength=540,justify="left").grid(row=5,column=0,columnspan=2,sticky="w",pady=(12,0))
        self.code.focus_set()
        root.protocol("WM_DELETE_WINDOW",self.close)

    def choose(self):
        selection=filedialog.askdirectory(parent=self.root)
        if selection:
            self.lib.set(selection)

    def open_cis(self):
        try:
            if self.working or Path(self.lib.get()).resolve()!=PERSONAL:
                raise ValueError("请在导入完成后选择个人 CIS 库")
            check_installation(PERSONAL)
            open_capture()
            self.status.set("选择 OrCAD Capture CIS，打开原理图页后按 Z。")
        except Exception as error:
            self.status.set(f"个人 CIS 启动失败 · {error}")

    def datasheet(self):
        code=self.code.get().strip().upper()
        if not re.fullmatch("C[1-9][0-9]{0,11}",code):
            self.status.set("请输入要查手册的立创 C 编号，例如 C5137636。")
            return
        webbrowser.open(f"https://www.lcsc.com/datasheet/{code}.pdf")

    def close(self):
        if self.working:
            self.status.set("正在生成并核验库文件，完成后可关闭。")
        else:
            self.root.destroy()

    def start(self):
        if self.working:
            return
        if not self.lib.get().strip():
            self.status.set("请选择独立库目录。")
            return
        code=self.code.get()
        library=Path(self.lib.get().strip())
        if not library.is_absolute():
            self.status.set("请用「选择目录」指定库的绝对路径。")
            return
        try:
            library=library.resolve()
        except (OSError,ValueError,RuntimeError):
            self.status.set("库路径无效，请重新选择。")
            return
        self.working=True
        for widget in (self.button,self.browse,self.path_entry,self.code,self.capture):
            widget.state(["disabled"])
        self.status.set("正在检查已有器件、获取模型并生成 Cadence 库…")
        def task():
            try:
                message=run(code,library)
            except Exception as error:
                message=str(error)
                if not message.startswith("器件已入库"):
                    message=f"导入失败 · {code.strip().upper()}\n{message}"
            else:
                try:
                    save_json(SETTINGS,{"library":str(library)})
                except OSError:
                    message+="（目录偏好保存失败）"
                if library != PERSONAL:
                    message+=f"\n原理图库：{library/'JLC_Library.olb'}\nPCB 封装和焊盘：{library/'pcb'}"
            self.events.put(message)
        threading.Thread(target=task,daemon=True).start()
        self.root.after(100,self.poll)

    def poll(self):
        try: message=self.events.get_nowait()
        except Empty:
            self.root.after(100,self.poll)
            return
        self.status.set(message)
        self.working=False
        for widget in (self.button,self.browse,self.path_entry,self.code,self.capture):
            widget.state(["!disabled"])
        self.code.focus_set()
        self.code.selection_range(0,"end")


if __name__=="__main__":
    root=tk.Tk()
    Window(root)
    root.mainloop()
