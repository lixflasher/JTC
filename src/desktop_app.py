"""Standalone local window for the 16.6 importer. No external web assets."""
import hmac
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import secrets
from catalog import domestic_url, resolve_item
import subprocess
import sys
import time
import webbrowser
from bom import lookup_marking, parse_bom
from xlsx_bom import MAX_FILE, parse_workbook
from model_source import ModelError

from cis import open_capture, prepare_index
from import_component import check_available
from model_preview import request_model
from workbench import (Workbench, WorkspaceUnavailable, PERSONAL, ROOT, check_installation, datasheet_url, download_pdf,
                       parse_codes)

UI = Path(__file__).parent/"ui"
ASSETS = {"/":("index.html","text/html"),"/app.js":("app.js","text/javascript"),
          "/jtc.ico":("jtc.ico","image/x-icon"),
          "/geometry.js":("geometry.js","text/javascript"),
          "/app.css":("app.css","text/css")}


for mime,names in (
    ("text/javascript","icons.js taxonomy.js gsap.min.js ScrambleTextPlugin.min.js rive.min.js motion.js scene.js lime.js lime/motion.js viewer.js raster.js review.js marking.js"),
    ("text/css","base.css scene.css refine.css studio.css viewer.css"),
    ("image/jpeg","still.jpg"), ("video/mp4","star.mp4"),
):
    for name in names.split():
        if (UI/name).is_file():
            ASSETS["/"+name]=(name,mime)
for folder_name in ("flower","lime"):
    for asset in (UI/folder_name).glob("*.webp"):
        if not asset.is_symlink():
            name = asset.relative_to(UI).as_posix()
            ASSETS["/"+name]=(name,"image/webp")


def folder(title,initial):
    import tkinter as tk
    from tkinter import filedialog
    root = tk.Tk()
    root.withdraw()
    root.attributes("-topmost",True)
    try:
        value = filedialog.askdirectory(title=title,initialdir=str(initial),parent=root)
        return Path(value) if value else None
    finally:
        root.destroy()


def dispatch(app,op,data):
    if op=="item":
        return resolve_item(data["id"])
    if op=="bom":
        return parse_bom(data["text"])
    if op=="marking":
        return lookup_marking(data["text"])
    if op=="model":
        return request_model(app,data)
    if op=="preferences":
        return app.preferences(data)
    if op=="state":
        return app.state()
    if op=="failures":
        return app.failures()
    if op=="health":
        return app.health()
    if op=="export":
        if app.busy or app.error or data.get("library")!=str(app.root):
            raise ValueError("请等待导入完成，刷新并核对源库")
        target=folder("选择项目库保存位置（自动新建子目录）",app.root.parent)
        if target is None:
            return {"cancelled":True}
        return app.export_project(data["library"],data.get("selected"),target)
    if op=="cadence":
        if app.busy:
            raise ValueError("请等待导入完成")
        # The browser cannot provide an executable path. Selection is always native.
        base=folder("选择 Cadence 16.6 安装目录（包含 tools）",ROOT)
        if base is None:
            return {"cancelled":True}
        app.use_cadence(base)
        return app.state()
    if op=="templates":
        code,=parse_codes(data["code"])
        return app.template_options(code)
    if op=="ping":
        return {}
    if op=="pause":
        app.pause(data.get("batchId"))
    elif op in ("start","retry","resume"):
        # Check once before any model fetch. run() still validates at the write boundary.
        try:
            check_installation(app.root)
            if app.root==PERSONAL:
                prepare_index(app.root)
        except (ValueError,OSError) as exc:
            return {"unavailable":str(exc)}
        try:
            if not app.error and not app.busy and app.root.resolve()==app.root:
                check_available(app.root)
            app.start(data["text"],retry=op=="retry",resume=op=="resume",checked=data.get("checked"),
                      batch_id=data.get("batchId") or "",displayed_root=(data.get("library") or "") if op=="start" else None)
        except ValueError as exc:
            return {"notStarted":str(exc)}
    elif op=="preview":
        codes = parse_codes(data["text"])
        if len(codes)!=1:
            raise ValueError("预览时请只输入一个料号")
        return app.preview(codes[0],with_specs=data.get("specs") is True,recheck=data.get("recheck"))
    elif op in ("choose","personal"):
        root = PERSONAL if op=="personal" else folder("选择专用器件库",app.root)
        if root:
            app.select(root)
    elif op=="refresh":
        with app.guard:
            if not app.busy:
                app.refresh()
    elif op=="cis":
        if app.root!=PERSONAL or app.busy or app.error:
            raise ValueError("请在导入完成后切回个人 CIS 库")
        check_installation(PERSONAL)
        open_capture()
    elif op=="folder":
        if app.selection_error:
            raise ValueError(app.selection_error)
        if not app.root.is_dir():
            raise ValueError("首次导入后会创建库目录")
        os.startfile(app.root)
    elif op=="guide":
        os.startfile(ROOT/"使用教程.html")
    elif op in ("pdf","product","save"):
        code, = parse_codes(data["code"])
        item = next((i for i in app.items if i["code"]==code),{})
        if not item and code in app.cards:
            props=app.cards[code]["props"]
            item={"product":props.get("LCSC URL"),"pdf":props.get("Datasheet")}
        if op=="save":
            target = folder("选择规格书保存目录",app.root.parent)
            return {"saved":download_pdf(code,item.get("pdf",""),target) if target else ""}
        dest = (domestic_url(code,item.get("product")) if op=="product"
                else datasheet_url(code,item.get("pdf","")))
        if not webbrowser.open(dest):
            raise ValueError("未找到可用的默认浏览器")
    else:
        raise ValueError("未知操作")
    return app.state()


class Handler(BaseHTTPRequestHandler):
    def log_message(self,*args):
        pass

    def reply(self,status,body,mime="application/json"):
        if not isinstance(body,bytes):
            body=json.dumps(body,ensure_ascii=False,allow_nan=False).encode()
        self.send_response(status)
        self.send_header("Content-Type",mime+"; charset=utf-8")
        self.send_header("Content-Length",str(len(body)))
        self.send_header("Cache-Control","no-store")
        self.send_header("X-Content-Type-Options","nosniff")
        self.send_header("Content-Security-Policy","default-src 'self'; script-src 'self' 'wasm-unsafe-eval'; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'; object-src 'none'; form-action 'none'; img-src 'self' data:")
        try:
            self.end_headers()
            self.wfile.write(body)
        except (ConnectionAbortedError, ConnectionResetError, BrokenPipeError):
            # The Edge window may close or reload while a preview is being prepared.
            return

    def do_GET(self):
        if self.headers.get("Host")!=self.server.host or self.path not in ASSETS:
            return self.reply(404,{})
        filename,mime=ASSETS[self.path]
        if mime!="video/mp4":
            return self.reply(200,(UI/filename).read_bytes(),mime)
        with (UI/filename).open("rb") as stream:
            size=os.fstat(stream.fileno()).st_size
            start,end=0,size-1
            match=re.fullmatch(r"bytes=([0-9]{1,18})-([0-9]{0,18})",self.headers.get("Range",""))
            if match:
                start=int(match[1])
                end=min(end,int(match[2] or end))
                if start>end:
                    self.send_response(416)
                    self.send_header("Content-Range",f"bytes */{size}")
                    self.end_headers()
                    return
            self.send_response(206 if match else 200)
            self.send_header("Content-Type",mime)
            self.send_header("Accept-Ranges","bytes")
            self.send_header("Content-Length",str(end-start+1))
            if match:
                self.send_header("Content-Range",f"bytes {start}-{end}/{size}")
            self.end_headers()
            stream.seek(start)
            try:
                while stream.tell()<=end:
                    chunk=stream.read(min(262144,end+1-stream.tell()))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
            except ConnectionError:
                pass

    def do_POST(self):
        server=self.server
        if (self.headers.get("Host")!=server.host or self.headers.get("Origin")!="http://"+server.host
                or not hmac.compare_digest(self.headers.get("X-Session","").encode(),server.token.encode())
                or not self.path.startswith("/api/")):
            return self.reply(403,{"error":"窗口授权失效，请重新启动工具"})
        server.last=time.monotonic()
        server.pending+=1
        try:
            length=int(self.headers.get("Content-Length","0"))
            workbook=self.path=="/api/xlsx"
            if not 0<length<=(MAX_FILE if workbook else 131072):
                raise ValueError("请求过大或为空")
            body=self.rfile.read(length)
            if workbook:
                sheet=self.headers.get("X-Sheet")
                if sheet is not None and not re.fullmatch("[0-9]{1,3}",sheet):
                    raise ValueError("工作表序号无效，请重选")
                result=parse_workbook(body,None if sheet is None else int(sheet))
            else:
                result=dispatch(server.app,self.path[5:],json.loads(body))
        except Exception as exc:
            self.reply(400,{"error":str(exc),"kind":exc.kind if isinstance(exc,ModelError) else "",
                            "pauseDownloads":isinstance(exc,ModelError) and exc.pause_downloads,
                            "diagram":exc.diagram if isinstance(exc,ModelError) else None})
        else:
            self.reply(200,result)
        finally:
            server.last=time.monotonic()
            server.pending-=1


def create_server(app):
    server=ThreadingHTTPServer(("127.0.0.1",0),Handler)
    server.host=f"127.0.0.1:{server.server_port}"
    server.token=secrets.token_urlsafe(32)
    server.app=app
    server.last=time.monotonic()
    server.pending=0
    server.timeout=1
    return server


def main():
    if getattr(sys, "frozen", False):
        # External tools must find their own DLLs, not the bundled Python runtime.
        import ctypes
        ctypes.windll.kernel32.SetDllDirectoryW(None)
    app=Workbench()
    try:
        with create_server(app) as server:
            url=f"http://{server.host}/#{server.token}"
            if "--test-server" in sys.argv:
                print(url,flush=True)
            else:
                edge=next((Path(os.environ[k])/"Microsoft/Edge/Application/msedge.exe"
                           for k in ("ProgramFiles(x86)","ProgramFiles","LOCALAPPDATA")
                           if k in os.environ and (Path(os.environ[k])/"Microsoft/Edge/Application/msedge.exe").exists()),None)
                if edge:
                    subprocess.Popen([edge,"--app="+url,"--window-size=1320,860","--no-first-run",
                                      "--disable-extensions","--no-default-browser-check","--disable-sync",
                                      "--disable-background-mode","--user-data-dir="+str(ROOT/"tmp"/"desktop-edge")])
                elif not webbrowser.open(url):
                    raise RuntimeError("未找到 Edge 或默认浏览器")
            while app.busy or server.pending or time.monotonic()-server.last<150:
                server.handle_request()
    finally:
        app.close()


def launch():
    try:
        main()
    except WorkspaceUnavailable as error:
        if "--test-server" in sys.argv:
            raise
        import ctypes
        ctypes.windll.user32.MessageBoxW(None,str(error),"JTC · 无法启动",0x10)
        return 1
    except Exception:
        if "--test-server" in sys.argv:
            raise
        import traceback
        try:
            log=ROOT/"tmp"/"desktop-error.log"
            if log.resolve()==log and (not log.exists() or log.stat().st_nlink==1):
                log.write_text(traceback.format_exc(),encoding="utf-8")
        except OSError:
            pass
        from desktop import Window,tk
        window=tk.Tk()
        Window(window)
        window.mainloop()
    return 0


if __name__=="__main__":
    sys.exit(launch())
