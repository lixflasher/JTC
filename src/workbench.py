"""Read-only Capture inspection, model previews and sequential import jobs."""
from concurrent.futures import ThreadPoolExecutor
from collections import Counter
import json
import math
import os
from pathlib import Path
import re
import secrets
import shutil
import tempfile
from threading import Lock
from time import monotonic
from urllib.request import Request, urlopen
from catalog import product_card, valid_lcsc_url
from part_templates import propose
from jtc_version import VERSION
import library_health as health
import project_export
from orthogonal_pads import validate as validate_outline
from probe_0603_pcb import pad_geometry

from capture_symbol import symbol_package
from bom import nominal,package_size,rating
from failure_history import FAILURES, LABELS, describe_failures, failure_kind, record
from model_source import ModelError, ModelSession, prepare, read_sample
from cis import PERSONAL
from import_component import (MARK, TOTAL, ReviewedModel, add_properties, asset_manifest, bridge, build_commands, check_installation, filehash,
                              packages, paste_review, read_model, run, verify_assets)

ROOT = Path(__file__).resolve().parents[1]
CACHE = ROOT/"outputs"/"preview"
SETTINGS = ROOT/"outputs"/"desktop-settings.json"
APPEARANCE = ROOT/"outputs"/"desktop-appearance.json"
OPTIONS = {"theme":("star","flower","lime"),"glass":("on","off"),
           "wall":("off","light","medium","high"),"play":(True,False)}
TMP = ROOT/"tmp"
PAUSE_BATCH = {"CAD_RUNTIME","CAD_TIMEOUT","LIBRARY_WRITE"}
RECOVERABLE = {"LIMIT","ACCESS","NETWORK","SERVICE","TEMPORARY","PCB_TOOLS"} | PAUSE_BATCH


def parse_codes(text):
    tokens = re.split(r"[,，;；、\s]+", text.lstrip("\ufeff").strip())
    codes = list(dict.fromkeys(s.upper() for s in tokens if s))
    bad = [c for c in codes if not re.fullmatch(r"C[1-9][0-9]{0,11}", c)]
    if bad:
        raise ValueError("无效料号 " + "、".join(c[:25] for c in bad[:3]) + "，请使用 C 开头的数字编号")
    if not 1 <= len(codes) <= 100:
        raise ValueError("请输入 1 至 100 个不同的立创 C 编号")
    return codes


def drawing(pkg):
    view = pkg.find(".//NormalView")
    # Capture positions join the two records. Names such as VOUT may repeat.
    physical = {}
    for pin in pkg.findall(".//PhysicalPart/PinNumber/Defn"):
        pos = pin.get("position")
        if pos:
            physical[pos] = "" if pos in physical else pin.get("number","")
    result = []
    for shape in view:
        if shape.tag not in ("Line","Rect","Ellipse","Arc","SymbolPinScalar"):
            continue
        d = shape.find("Defn")
        pin = shape.tag == "SymbolPinScalar"
        fields = ("hotptX","hotptY","startX","startY") if pin else ("x1","y1","x2","y2")
        if shape.tag=="Arc":
            fields += ("startX","startY","endX","endY")
        result.append([shape.tag, *(int(d.get(k)) for k in fields), d.get("name","")])
        if pin:
            result[-1].append(physical.get(d.get("position"),""))
    return result


def save_json(path, data):
    payload = json.dumps(data,ensure_ascii=False,allow_nan=False).encode("utf-8")
    path.parent.mkdir(exist_ok=True,parents=True)
    with tempfile.NamedTemporaryFile(dir=path.parent,delete=False) as f:
        tmp = Path(f.name)
    try:
        tmp.write_bytes(payload)
        os.replace(tmp,path)
    finally:
        tmp.unlink(missing_ok=True)


def cache_pads(part, fp):
    pads = pad_geometry(part)
    save_json(CACHE/(fp+".json"), {"footprint":fp,"pads":pads})
    return pads


def cached_pads(fp, symbol):
    """Treat preview files as optional. A bad cache must not break the library."""
    path = CACHE/(fp+".json")
    try:
        if path.stat().st_size > 2_000_000:
            return []
        data = json.loads(path.read_bytes())
        # Old releases wrote the raw list without a footprint tag.
        if isinstance(data,dict):
            if data.get("footprint")!=fp:
                return []
            data=data.get("pads")
        if not isinstance(data,list) or not data:
            return []
        pins=Counter(s[6] for s in symbol if s[0]=="SymbolPinScalar")
        numbers=[]
        for row in data:
            if not isinstance(row,list) or len(row) not in (6,7,9,10) or not isinstance(row[5],str):
                return []
            coords=[]
            if len(row)==10:
                coords=row[9]
                if (row[6:9]!=["POLYGON",0,0] or not isinstance(coords,list)
                        or len(coords)%2 or not 8<=len(coords)<=128):
                    return []
            if any(type(v) not in (float,int) or not math.isfinite(v) or abs(v)>10_000_000
                   for v in row[:5]+row[7:9]+coords):
                return []
            x,y,w,h,angle,num = row[:6]
            if min(w,h)<=0 or angle%90:
                return []
            if coords:
                xs,ys=coords[::2],coords[1::2]
                if angle%360 or max(abs(max(xs)-min(xs)-w),abs(max(ys)-min(ys)-h))>.001101:
                    return []
                validate_outline([(u-x,v-y) for u,v in zip(xs,ys)])
            if len(row)==7 and row[6]!=("ELLIPSE" if w==h else "OVAL"):
                return []
            if len(row)==9:
                kind,diameter,slot=row[6:]
                if kind=="HOLE":
                    if num or diameter!=w or diameter!=h or slot:
                        return []
                    continue
                if (kind not in ("OVAL","ELLIPSE","RECT") or not 0<diameter<min(w,h)
                        or (kind=="ELLIPSE" and w!=h)
                        or (slot and (w==h or not diameter<slot<max(w,h)))):
                    return []
            if not num:
                return []
            numbers.append(num)
        return data if pins and Counter(numbers)==pins else []
    except (OSError,ValueError,OverflowError,RecursionError):
        return []


def describe(pkg):
    header = pkg.find("Defn")
    props = {d.get("name"):d.get("val","") for d in pkg.findall(".//SymbolUserProp/Defn")}
    code = props.get("LCSC","")
    fp = header.get("pcbFootprint","")
    if not re.fullmatch(r"C[1-9][0-9]{0,11}",code) or not re.fullmatch(r"JLC_[a-f0-9]{16}",fp):
        raise ValueError("库内存在无法识别的料号或封装")
    symbol = drawing(pkg)
    pads = cached_pads(fp,symbol)
    prefix = header.get("refdesPrefix")
    group = {"C":"电容","R":"电阻","U":"集成电路","L":"电感","D":"二极管","Q":"晶体管",
             "LED":"发光器件","F":"电路保护","SW":"开关","K":"继电器","Y":"晶体与振荡器",
             "J":"连接器","P":"连接器","USB":"连接器","USBC":"连接器","CN":"连接器"}.get(prefix,"未分类")
    if props.get("Spec Category","").startswith("Connectors") or props.get("JLC_GROUP")=="Connector":
        group="连接器"
    elif props.get("JLC_GROUP")=="Thyristor":
        group="晶闸管"
    metric={"R":"Resistance","C":"Capacitance","L":"Inductance"}.get(prefix)
    actual=nominal(props.get("Value"),prefix)
    spec=nominal(props.get("Spec "+metric),prefix) if metric else ""
    return dict(code=code, group=group, value=props.get("Value"), model=props.get("MPN"),
                nominal=actual or spec, size=package_size(props.get("Package")),
                voltage=rating(props.get("Spec Voltage Rating"),"voltage"),
                tolerance=rating(props.get("Spec Tolerance"),"tolerance"),
                specConflict=bool(actual and spec and actual!=spec),
                maker=props.get("Manufacturer"), package=props.get("Package"), fp=fp,
                symbol=symbol, pads=pads, review=props.get("JLC_PASTE_REVIEW",""),
                symbolReview=props.get("JLC_SYMBOL_REVIEW",""),
                template=props.get("JLC_TEMPLATE_SOURCE",""),
                showPinNames=pkg.find(".//NormalView/IsPinNamesVisible/Defn[@val='1']") is not None,
                specs={k[5:]:v for k,v in props.items() if k.startswith("Spec ")},
                product=props.get("LCSC URL",""),pdf=props.get("Datasheet",""))


def read_library(root):
    if root.exists() and not root.is_dir():
        raise ValueError("所选库路径不是文件夹，请重新选择")
    if root.is_dir() and not (root/MARK).is_file() and any(root.iterdir()):
        raise ValueError("请选空目录或本工具的专用库")
    if (root/TOTAL).is_symlink() or (root/MARK).is_symlink():
        raise ValueError("总库或库标记指向其他位置，已停止读取")
    if not (root/TOTAL).exists():
        return {}
    with tempfile.TemporaryDirectory(dir=TMP, prefix="read-") as name:
        work = Path(name)
        shutil.copyfile(root/TOTAL, work/TOTAL)
        bridge(work, "inspect", work/TOTAL, work/"library.xml")
        return packages(work/"library.xml")


def inspect_library(root,library=None):
    if library is None:
        library=read_library(root)
    issues=health.asset_issues(root,library)
    return [dict(describe(pkg),assetIssue=issues.get(name,""),revision=project_export.revision(pkg))
            for name,pkg in library.items()]


def datasheet_url(code,url):
    return url if valid_lcsc_url(url) else f"https://www.lcsc.com/datasheet/{code}.pdf"


def download_pdf(code,url,folder):
    url = datasheet_url(code,url)
    dest = folder/(code+".pdf")
    if dest.exists():
        raise ValueError("同名文件已存在，请选择其他目录")
    with urlopen(Request(url,headers={"User-Agent":"Mozilla/5.0"}),timeout=25) as response:
        content = response.read(40_000_001)
        if not valid_lcsc_url(response.geturl()) or not content.startswith(b"%PDF-") or len(content)>40_000_000:
            raise ValueError("未取得有效 PDF，请打开商城详情页核对规格书")
    with dest.open("xb") as out:
        out.write(content)
    return str(dest)


def selected_library():
    """Both desktop entry points must distinguish first use from a broken selection."""
    try:
        if SETTINGS.is_symlink():
            raise ValueError("库设置指向其他文件")
        try:
            payload=SETTINGS.read_text(encoding="utf-8-sig")
        except FileNotFoundError:
            return PERSONAL
        saved=Path(json.loads(payload)["library"])
        if not saved.is_absolute():
            raise ValueError("请使用绝对路径")
        root=saved.resolve()
        if root!=PERSONAL and not root.is_dir():
            raise ValueError("上次选择的独立库已不可用")
        return root
    except (ValueError,OSError,KeyError,TypeError,RuntimeError) as exc:
        raise ValueError("上次保存的库路径无法读取，已暂停写入。请重新选择目录或切回个人 CIS。") from exc


class WorkspaceUnavailable(RuntimeError):
    """The startup directory is not usable, so no log or secondary UI is safe here."""


class Workbench:
    def __init__(self, root=None):
        try:
            if TMP.resolve()!=TMP.absolute():
                raise WorkspaceUnavailable("JTC 临时目录指向其他位置，请保留现有文件并在新目录完整解压。")
            TMP.mkdir(exist_ok=True)
            self.scratch=tempfile.TemporaryDirectory(dir=TMP,prefix="desk-")
        except OSError as error:
            raise WorkspaceUnavailable("JTC 无法创建临时目录。请完整解压到可写的本地目录，"
                                       r"例如 D:\JTC，保留原有器件库。请检查磁盘空间及 tmp 是否为文件。") from error
        self.selection_error = ""
        if root is None:
            try:
                root=selected_library()
            except ValueError as exc:
                root = PERSONAL
                self.selection_error=str(exc)
        self.root = root.resolve()
        self.guard = Lock()
        self.executor = ThreadPoolExecutor(max_workers=1)
        self.jobs = []
        self.step_started = 0
        self.busy = False
        self.batch_id = ""
        self.pause_requested = False
        self.items = []
        self.samples = {}
        self.model_session = ModelSession()
        self.sample_hashes = {}
        self.rated_sources = {}
        self.checked_sources = {}
        self.missing = set()
        self.cards = {}
        self.templates = {}
        self.refresh()

    def preferences(self, changes):
        with self.guard:
            try:
                saved=json.loads(APPEARANCE.read_text(encoding="utf-8"))
            except (OSError,ValueError,RecursionError):
                saved={}
            if not isinstance(saved,dict):
                saved={}
            if not isinstance(changes,dict):
                raise ValueError("外观设置无效")
            result={}
            for key,value in {**saved,**changes}.items():
                if key=="groups":
                    valid=value is None or (isinstance(value,list) and len(value)<=32 and
                        all(isinstance(k,str) and re.fullmatch("[a-z]{1,20}",k) for k in value))
                else:
                    valid=key in OPTIONS and type(value) is type(OPTIONS[key][0]) and value in OPTIONS[key]
                if valid:
                    result[key]=value
                elif key in changes:
                    raise ValueError("外观设置无效")
            if changes:
                save_json(APPEARANCE,result)
            return result

    def refresh(self):
        self.error = self.selection_error
        if self.error:
            self.items=[]
            return
        try:
            self.items = inspect_library(self.root)
        except Exception as exc:
            self.items = []
            self.error = str(exc)

    def _resumable(self):
        # PENDING may already have published the part. Never replay an uncertain write.
        return [j for j in self.jobs if j.get("deferred") or
                (j["status"]=="失败" and j.get("kind") in RECOVERABLE)]

    def pause(self,batch_id):
        with self.guard:
            if not batch_id or batch_id!=self.batch_id:
                raise ValueError("批次已变化，请刷新后确认当前进度")
            if self.busy and any(j["status"]=="等待" for j in self.jobs):
                self.pause_requested=True

    def state(self):
        with self.guard:
            jobs=[dict(j) for j in self.jobs]
            for job in jobs:
                if job["status"]=="导入中":
                    job["elapsed"]=max(0,int(monotonic()-self.step_started))
            return dict(version=VERSION,errorCodes=list(LABELS),library="" if self.selection_error else str(self.root),
                        cis=not self.selection_error and self.root==PERSONAL,items=self.items,
                        batchId=self.batch_id,pauseRequested=self.pause_requested,
                        canPause=self.busy and any(j["status"]=="等待" for j in self.jobs),
                        resumable=[] if self.busy or self.error else [j["code"] for j in self._resumable()],
                        error=self.error,busy=self.busy,jobs=jobs)

    def failures(self):
        return describe_failures(FAILURES)

    def export_project(self,displayed_root,selected,parent):
        with self.guard:
            if self.busy or self.error or self.selection_error or displayed_root!=str(self.root):
                raise ValueError("请等待当前操作结束，刷新并核对源库后再导出")
            return project_export.export(self.root,parent,selected,Path(self.scratch.name),read_library)

    def health(self):
        with self.guard:
            if self.busy:
                raise ValueError("请等待导入完成")
            if self.selection_error:
                return [health.check("fail","库目录",self.selection_error)]
            checks=[health.installation(self.root,check_installation)]
            checks.extend(health.cis_support(self.root))
            try:
                library=read_library(self.root)
                items=inspect_library(self.root,library)
            except Exception as exc:
                return checks+[health.check("fail","原理图库","读取失败，请检查目标目录与环境。"+str(exc)[:140])]
            checks.extend(health.inventory(items))
            with tempfile.TemporaryDirectory(dir=TMP,prefix="health-") as name:
                checks.append(health.personal_check(self.root,library,Path(name)))
            return checks

    def select(self, root):
        with self.guard:
            if self.busy:
                raise ValueError("请等待导入完成")
            root = root.resolve()
            check_installation(root)
            items = inspect_library(root)
            save_json(SETTINGS,{"library":str(root)})
            self.selection_error = self.error = ""
            self.root = root
            self.jobs = []
            self.batch_id = ""
            self.checked_sources.clear()
            self.samples.clear()
            self.model_session = ModelSession()
            self.sample_hashes.clear()
            self.rated_sources.clear()
            self.cards.clear()
            self.templates.clear()
            self.missing.clear()
            self.items = items

    def use_cadence(self,base):
        """Apply an explicitly picked installation to this process only."""
        with self.guard:
            if self.busy:
                raise ValueError("请等待导入完成")
            base=base.resolve()
            check_installation(self.root,location=base)
            os.environ["CDSROOT"]=str(base)
            self.refresh()

    def _new_lookup(self,code):
        self.samples.pop(code,None)
        self.sample_hashes.pop(code,None)
        self.rated_sources.pop(code,None)
        self.missing.discard(code)
        self.cards.pop(code,None)
        self.templates.pop(code,None)

    def template_options(self,code):
        with self.guard:
            if (self.busy or self.error or code not in self.missing
                    or any(i["code"]==code for i in self.items)):
                raise ValueError("仅可为当前库已确认缺少在线模型的新料号匹配模板，请先预检")
            card=product_card(code)
            self.cards[code]=card
            choices=self.templates[code]={}
            options=[]
            seen=set()
            pcb=self.root/"pcb"
            if card["model"] and pcb.is_dir() and pcb.resolve()==pcb:
                library=read_library(self.root)
                for _,pkg in sorted(library.items()):
                    item=describe(pkg)
                    if item["fp"] in seen:
                        continue
                    proposal=propose(code,card,pkg,item)
                    if not proposal:
                        continue
                    try:
                        hashes=asset_manifest(pkg)
                        verify_assets(pcb,hashes,hashes)
                    except (OSError,ValueError):
                        continue
                    seen.add(item["fp"])
                    choices[proposal.token]=proposal
                    preview=describe(proposal.materialize(code,library))
                    preview.update(sourceHash=proposal.token,preview=True)
                    options.append(preview)
            return dict(card=card,options=options)

    def preview(self,code,*,with_specs=False,recheck=None):
        with self.guard:
            if self.busy:
                raise ValueError("请等待导入完成")
            old = next((i for i in self.items if i["code"]==code),None)
            previous=self.rated_sources.get(code)
            if recheck is not None and (old or not with_specs or not previous or previous.token!=recheck):
                raise ModelError("STALE")
            if old and old.get("assetIssue"):
                raise ValueError(old["assetIssue"])
            if old and old["pads"]:
                return old
            raw = Path(self.scratch.name)/(code+".json")
            self._new_lookup(code)
            try:
                if recheck is None:
                    part=read_model(code,raw,session=self.model_session)
                else:
                    part,_=read_sample(code,raw,previous.digest)
                fp,_,pkg = prepare(part,code)
                if old and old["fp"]!=fp:
                    raise ModelError("CHANGED")
            except Exception as exc:
                if isinstance(exc,ModelError) and exc.kind=="NO_MODEL":
                    self.missing.add(code)
                record(FAILURES,code,"preview",exc)
                raise
            try:
                pads = cache_pads(part,fp)
            except OSError:
                pads = pad_geometry(part)
            if old:
                old["pads"] = pads
                return old
            digest=previous.digest if recheck is not None else filehash(raw)
            params=part["dataStr"]["head"]["c_para"]
            snapshot=None
            if with_specs:
                card=product_card(code,params.get("Manufacturer Part"))
                snapshot=ReviewedModel(code,digest,tuple(sorted(card["props"].items())),card["notice"])
                self.cards[code]=card
            add_properties(pkg,part,dict(snapshot.properties) if snapshot else {})
            item = describe(pkg)
            item["pads"] = pads
            if snapshot:
                model_size=package_size(params.get("package"))
                item["packageConflict"]=bool(model_size and item["size"] and model_size!=item["size"])
                self.rated_sources[code]=snapshot
            item["review"] = paste_review(part)
            item["preview"] = True
            if recheck is None:
                item["modelHost"]=self.model_session.last_host
            item["sourceHash"] = snapshot.token if snapshot else digest
            self.samples[code] = raw
            self.sample_hashes[code] = digest
            return item

    def _check_sources(self,codes,sources):
        known={i["code"]:i for i in self.items}
        for code in codes:
            sample=self.samples.get(code)
            if code in known:
                if known[code].get("assetIssue"):
                    raise ValueError(known[code]["assetIssue"])
                if sources[code]=="existing":
                    continue
            elif isinstance(sources[code],str) and sources[code] in self.templates.get(code,{}):
                continue
            elif sample and sample.is_file():
                snapshot=self.rated_sources.get(code)
                digest=self.sample_hashes.get(code)
                if sources[code]==(snapshot.token if snapshot else digest) and digest==filehash(sample):
                    continue
            raise ValueError(code+" 的预检内容已变化，请重新预检")

    def start(self,text,*,retry=False,checked=None,resume=False,batch_id=None,displayed_root=None):
        codes = parse_codes(text)
        with self.guard:
            if self.busy:
                raise ValueError("已有导入任务运行中")
            if self.error:
                raise ValueError("请先检查库目录并刷新 " + self.error)
            if (displayed_root is not None and displayed_root!=str(self.root)) or self.root.resolve()!=self.root:
                raise ValueError("目标库已变化，请刷新并核对当前目录后再导入")
            if resume or retry:
                if (resume or batch_id is not None) and (not batch_id or self.batch_id!=batch_id):
                    raise ValueError("批次已变化，请刷新后核对目标库和料号")
                if resume:
                    pending=self._resumable()
                    if codes!=[j["code"] for j in pending]:
                        raise ValueError("待继续的料号已变化，请刷新后核对")
                else:
                    pending = [j for j in self.jobs if j["code"] in codes and j["status"] in ("失败","待处理")]
                    if len(codes)!=1 or len(pending)!=1:
                        raise ValueError("请从当前批次选择一个失败或待处理的料号")
                if self.checked_sources and (resume or not any(i["code"]==codes[0] for i in self.items)):
                    self._check_sources(codes,self.checked_sources)
                for job in pending:
                    job.update(status="等待",message="",kind="",deferred=False,diagram=None)
            else:
                sources={}
                if checked is not None:
                    if not isinstance(checked,dict) or checked.get("library")!=str(self.root):
                        raise ValueError("目标库已变化，请重新预检")
                    sources=checked.get("sources")
                    if not isinstance(sources,dict) or set(sources)!=set(codes):
                        raise ValueError("提交料号与预检范围不一致")
                    self._check_sources(codes,sources)
                self.checked_sources=dict(sources)
                self.jobs = pending = [dict(code=c,status="等待",message="") for c in codes]
            self.batch_id=secrets.token_hex(12)
            self.busy = True
            return self.executor.submit(self._import,pending)

    def _import(self,pending):
        try:
            known = {i["code"] for i in self.items}
            pause_downloads = None
            paused_kind = ""
            for job in pending:
                code = job["code"]
                kind=""
                diagram=None
                with self.guard:
                    if self.pause_requested:
                        job.update(status="待处理",deferred=True,message="已按要求暂停，未尝试该料号。")
                        continue
                    if paused_kind:
                        job.update(status="待处理",deferred=True,kind=paused_kind,message=LABELS[paused_kind]+"。未尝试该料号。")
                        continue
                    job.update(status="导入中",message="检查料号")
                    self.step_started=monotonic()
                def report(step):
                    with self.guard:
                        job["message"]=step
                        self.step_started=monotonic()
                try:
                    if self.root.resolve()!=self.root:
                        raise ModelError("STALE")
                    sample = self.samples.get(code)
                    template = self.templates.get(code,{}).get(self.checked_sources.get(code)) if code not in known else None
                    if not sample and code not in known and not template:
                        if code in self.checked_sources:
                            raise ModelError("STALE")
                        if pause_downloads:
                            with self.guard:
                                job.update(status="待处理",deferred=True,message="本批暂停新下载，未尝试该料号。"+pause_downloads)
                            continue
                        self._new_lookup(code)
                        sample = Path(self.scratch.name)/(code+".json")
                        report("获取立创模型")
                        part = read_model(code,sample,session=self.model_session)
                        report("检查符号与封装")
                        fp,_,_ = prepare(part,code)
                        self.sample_hashes[code]=filehash(sample)
                        self.samples[code]=sample
                        try:
                            cache_pads(part,fp)
                        except OSError:
                            pass  # Optional preview cache never blocks publication.
                    if template:
                        message=run(code,self.root,template=template,progress=report)
                    else:
                        expected="existing" if code in known else self.rated_sources.get(code) or self.sample_hashes[code]
                        message=run(code,self.root,sample=sample,expected_source=expected,progress=report)
                    status = "已复用" if message.startswith("已存在") else "已导入"
                except Exception as exc:
                    record(FAILURES,code,"import",exc)
                    kind=failure_kind(exc)
                    if kind in PAUSE_BATCH:
                        paused_kind=kind
                    message = str(exc)
                    cause=exc if isinstance(exc,ModelError) else exc.__cause__
                    if isinstance(cause,ModelError):
                        diagram=cause.diagram
                        if kind=="STALE":
                            self._new_lookup(code)
                        if kind=="NO_MODEL":
                            self.missing.add(code)
                        if cause.pause_downloads:
                            pause_downloads = message
                    status = "待处理" if kind=="PENDING" else "失败"
                with self.guard:
                    job.update(status=status,message=message,kind=kind,diagram=diagram)
        finally:
            self.refresh()
            with self.guard:
                self.pause_requested = False
                self.busy = False

    def close(self):
        self.executor.shutdown(wait=True)
        self.scratch.cleanup()
