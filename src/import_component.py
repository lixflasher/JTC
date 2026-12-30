"""Import a single LCSC model into a dedicated personal Capture / Allegro library."""
import argparse
from contextlib import contextmanager
from dataclasses import dataclass
from decimal import Decimal
import hashlib
import json
import msvcrt
import os
from pathlib import Path
import re
import shutil
import sys
import tempfile
from statistics import median
import xml.etree.ElementTree as ET

from capture_symbol import node
from cadence_env import BOARD_TEMPLATE, TCLSH, check_installation, require_pcb_tools, run_native, tool_environment
from model_source import ModelError, prepare, read_model
from failure_history import LibraryWriteError
from catalog import catalog_properties
from cis import PERSONAL, prepare_index, publish, validate_part
from probe_0603_pcb import build_commands, build, rectangular_outline
from orthogonal_pads import MAX_SHAPES

TOTAL = "JLC_Library.olb"
MARK = ".jlc-cadence166"


@dataclass(frozen=True)
class ReviewedModel:
    """Keep a rated BOM preview bound to both the raw model and its exact catalog data."""
    code: str
    digest: str
    properties: tuple
    notice: str

    @property
    def token(self):
        data=json.dumps([self.code,self.digest,self.properties,self.notice])
        return hashlib.sha256(data.encode("ascii")).hexdigest()


def add_properties(pkg,part,specs):
    view=pkg.find(".//NormalView")
    package=part["dataStr"]["head"]["c_para"].get("package") or ""
    if package.upper().startswith(("CONN-","USB-","HDR-")):
        node(view,"SymbolUserProp",name="JLC_GROUP",val="Connector")
    if package and len(package)<=255:
        specs.setdefault("Package",package)
    for key,value in specs.items():
        node(view,"SymbolUserProp",name=key,val=value)


def paste_review(part):
    shapes = part["packageDetail"]["dataStr"]["shape"]
    pads = [s.split("~") for s in shapes if s.startswith(("PAD~RECT~", "PAD~OVAL~","PAD~ELLIPSE~")) and s.split("~")[6]=="1"]
    polygons=[s.split("~") for s in shapes if s.startswith("PAD~POLYGON~")]
    custom=[f[8] for f in polygons if not rectangular_outline(f)]
    custom.extend(f[8] for f in pads if f[1]=="RECT" and Decimal(f[11])%90)
    if custom:
        return ("异形焊盘 "+"、".join(custom)+" 按原轮廓和开窗扩展生成，未自动分割锡膏。请按厂家图纸复核钢网及阻焊间距")
    if polygons:
        return "边缘误差在 0.011 mil 内的矩形轮廓按矩形生成，请核对焊盘和钢网"
    if len(pads) < 3:
        return ""
    areas = [Decimal(p[4]) * Decimal(p[5]) for p in pads]
    typical = median(areas)
    flagged = [p[8] for p, area in zip(pads, areas)
               if area >= 4 * typical and Decimal(p[17]) >= 0]
    if flagged:
        return "焊盘 " + "、".join(flagged) + " 面积较大，焊盘栈锡膏开口覆盖整块铜面，请复核钢网"
    return ""


@contextmanager
def exclusive(root,*,probe=False):
    marker=root/MARK
    try:
        if marker.is_symlink() or (marker.exists() and (not marker.is_file() or marker.stat().st_nlink!=1)):
            raise ValueError("库标记异常或指向其他位置，已停止写入")
        if not probe:
            root.mkdir(parents=True, exist_ok=True)
            if not marker.exists():
                if any(root.iterdir()):
                    raise ValueError("请选择空文件夹或本工具已经建立的专用库")
                marker.touch(exist_ok=False)
        handle=marker.open("r+b")
    except OSError as error:
        raise LibraryWriteError("无法写入目标库标记，请核对库目录、可用空间与写入权限。") from error
    with handle as f:
        try:
            msvcrt.locking(f.fileno(),msvcrt.LK_NBLCK,1)
        except OSError as error:
            raise LibraryWriteError("该库正在导入，请等另一批结束后再继续。") from error
        yield


def check_available(root):
    """Do not create the library or leave a lock while waiting for the network."""
    if (root/MARK).exists():
        with exclusive(root,probe=True):
            pass


def bridge(work, *args):
    check_installation(work)
    env=tool_environment(HOME=str(work),TMP=str(work),TEMP=str(work))
    cds=Path(env["CDSROOT"])
    if getattr(sys, "frozen", False):
        # Tk's private 8.6 startup files are incompatible with Cadence tclsh84.
        for key in ("TCL_LIBRARY", "TK_LIBRARY"):
            env.pop(key, None)
    status,_=run_native([cds/TCLSH,Path(__file__).with_name("library_bridge.tcl").resolve(),*args],
                        cwd=work,env=env,log=work/"capture.log",append=True)
    if status:
        raise RuntimeError(f"Capture 库转换失败，退出码 {status}，请查看 capture.log")


def filehash(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream,"sha256").hexdigest()


def asset_manifest(pkg):
    """Only trust a complete set of generated names and SHA-256 values from this package."""
    props={p.get("name"):p.get("val","") for p in pkg.findall(".//SymbolUserProp/Defn")}
    info=pkg.find("Defn")
    fp=info.get("pcbFootprint","")
    code=props.get("LCSC","")
    pads=props.get("JLC_PADSTACKS","").split()
    shapes=props.get("JLC_SHAPES","").split()
    if not re.fullmatch(r"C[1-9][0-9]{0,11}",code) or info.get("name")!="JLC_"+code:
        raise ValueError("库中器件名称与立创编号不一致")
    if (not re.fullmatch("JLC_[a-f0-9]{16}",fp) or not pads or len(set(pads))!=len(pads)
            or any(not re.fullmatch(r"jlc_[a-f0-9]{12}\.pad",name) for name in pads)):
        raise ValueError(f"{code} 的 PCB 文件清单异常，请核对库副本")
    if (len(shapes)>MAX_SHAPES or len(set(shapes))!=len(shapes)
            or any(not re.fullmatch(r"jsh_[a-f0-9]{16}",name) for name in shapes)):
        raise ValueError(f"{code} 的异形焊盘文件清单异常")
    try:
        hashes=json.loads(props.get("JLC_ASSET_HASHES","{}"))
    except (ValueError,RecursionError):
        hashes=None
    if (not isinstance(hashes,dict) or set(hashes)!={fp+".psm",fp+".dra",*pads,*shape_files(shapes)}
            or any(not isinstance(h,str) or not re.fullmatch("[0-9a-f]{64}",h) for h in hashes.values())):
        raise ValueError(f"{code} 的 PCB 校验清单缺失或损坏，请核对库副本")
    return hashes


def shape_files(shapes):
    return [name+ext for name in sorted(shapes) for ext in (".dra",".ssm")]


def known_assets(library):
    hashes={}
    for pkg in library.values():
        for name,digest in asset_manifest(pkg).items():
            if hashes.setdefault(name,digest)!=digest:
                raise ValueError(f"共享 PCB 文件 {name} 存在相互冲突的校验值")
    return hashes

def verify_assets(pcb, assets, hashes):
    for filename in assets:
        path = pcb / filename
        if not path.is_file():
            raise ValueError(f"库中缺少文件 {filename}")
        if path.is_symlink() or not path.stat().st_size or filehash(path) != hashes.get(filename):
            raise ValueError(f"库文件 {filename} 已改变，请核对个人库副本后重试")


def packages(path):
    parts=ET.parse(path).findall("Package")
    result={item.find("Defn").get("name"):item for item in parts}
    if not result or len(parts)!=len(result):
        raise ValueError("总库没有器件或存在重名器件，已停止写入")
    return result


def run(code, root, *, sample=None, before_commit=None, template=None, expected_source=None,
        progress=lambda message:None):
    code=code.strip().upper()
    if not re.fullmatch("C[1-9][0-9]{0,11}",code):
        raise ValueError("请输入一个立创 C 编号，例如 C25804")
    root=root.resolve()
    progress("检查目标库")
    check_installation(root)
    with exclusive(root):
        if root == PERSONAL:
            config=prepare_index(root)
        try:
            work=Path(tempfile.mkdtemp(prefix=code+"-",dir=root))
        except OSError as error:
            raise LibraryWriteError("无法在目标库中创建临时目录，请检查路径长度、可用空间和写入权限。") from error
        try:
            result, library = import_locked(code,root,work,sample,before_commit,template,expected_source,progress=progress)
            if root == PERSONAL:
                try:
                    progress("同步个人 CIS")
                    count = publish(root,library,work,bridge,config=config)
                    result += f"\n个人 CIS 共 {count} 个料号。按 Z 选件，已打开列表时切换分类刷新。"
                except Exception as error:
                    raise RuntimeError(f"器件已入库，CIS 同步失败，请重新导入该料号以重试。{error}") from error
        except Exception as error:
            raise RuntimeError(f"{error}\n诊断目录 {work}") from error
        try:
            shutil.rmtree(work)
        except OSError:
            result += f"\n导入结果已保存。临时目录清理未完成，稍后可单独清理 {work}"
        return result


def import_locked(code,root,work,sample,before_commit=None,template=None,expected_source=None,*,progress):
    target=root/TOTAL
    current=work/TOTAL
    name="JLC_"+code
    before={}
    baseline=None
    pcb=root/"pcb"
    pcb.mkdir(exist_ok=True)
    if pcb.resolve()!=pcb or target.is_symlink():
        raise ValueError("库内封装目录或总库指向其他位置，请检查专用库")
    known_hashes={}
    if target.exists():
        progress("读取原理图库")
        shutil.copyfile(target,current)
        baseline=filehash(current)
        bridge(work,"inspect",current,work/"before.xml")
        before=packages(work/"before.xml")
        known_hashes=known_assets(before)
        if name in before:
            if expected_source not in (None,"existing"):
                raise ModelError("STALE")
            if template:
                raise ValueError("该料号已由另一批次入库，请先刷新并检查")
            pkg=before[name]
            fp=pkg.find("Defn").get("pcbFootprint")
            prop={v.get("name"):v.get("val") for v in pkg.findall(".//SymbolUserProp/Defn")}
            progress("核对已有封装")
            verify_assets(pcb,asset_manifest(pkg),known_hashes)
            review = prop.get("JLC_PASTE_REVIEW") or ("请复核 57 号焊盘整面锡膏" if code=="C2040" else "")
            return " · ".join(filter(None, (f"已存在 {name}", fp, review, prop.get("JLC_SYMBOL_REVIEW")))), before
    if expected_source=="existing":
        raise ModelError("STALE")
    if template is None:
        pkg,catalog_notice,digests,existing=stage_model(code,work,pcb,known_hashes,sample,before_commit,
                                                        expected_source,progress=progress)
    else:
        if sample or before_commit is not None:
            raise ValueError("模板与在线模型不能同时提交")
        progress("核对模板与封装")
        pkg=template.materialize(code,before)
        digests=asset_manifest(pkg)
        existing=set(digests)
        verify_assets(pcb,existing,known_hashes)
        catalog_notice=""
    fp=pkg.find("Defn").get("pcbFootprint")
    view=pkg.find(".//NormalView")
    xml=ET.Element("Lib")
    ET.SubElement(xml,"Defn",name="JLC_Library")
    xml.append(pkg)
    ET.ElementTree(xml).write(work/"part.xml",encoding="utf-8",xml_declaration=True)
    progress("生成并回读原理图")
    bridge(work,"append" if baseline else "create",work/"part.xml",current,"inspect",current,work/"after.xml")
    after=packages(work/"after.xml")
    if name not in after:
        raise ValueError("Capture 回读时未找到新增的器件")
    specs={p.get("name"):p.get("val") for p in view.findall("SymbolUserProp/Defn") if p.get("val")}
    captured = {p.get("name"):p.get("val") for p in after[name].findall(".//SymbolUserProp/Defn")}
    value=after[name].find(".//NormalView/PartValue/Defn")
    if (any(captured.get(key)!=val for key,val in specs.items()) or value is None
            or value.get("name")!=view.find("PartValue/Defn").get("name")):
        raise ValueError("器件资料在 Capture 回读时不一致")
    def canonical(item):
        return ET.canonicalize(ET.tostring(item,encoding="unicode"),strip_text=True)
    if set(after)!=set(before)|{name} or any(canonical(v)!=canonical(after[k]) for k,v in before.items()):
        raise ValueError("总库追加核验失败")
    def pins(p):
        physical={v.get("position"):v.get("number") for v in p.findall(".//PhysicalPart/PinNumber/Defn")}
        return {(physical[v.get("position")],*(v.get(k) for k in ("name","type","hotptX","hotptY","startX","startY"))) for v in p.findall(".//SymbolPinScalar/Defn")}
    if pins(pkg)!=pins(after[name]) or after[name].find("Defn").get("pcbFootprint")!=fp:
        raise ValueError("Capture 回读的引脚或封装关联不一致")
    if view.find("Arc") is not None or view.find("Line") is not None:
        def curves(package):
            return sorted((elem.tag, sorted(elem.find("Defn").attrib.items()))
                          for elem in package.find(".//NormalView") if elem.tag in ("Arc","Line"))
        if curves(pkg)!=curves(after[name]):
            raise ValueError("Capture 回读的符号弧线、多边形或连接线与生成结果不一致")
    if asset_manifest(after[name])!=digests:
        raise ValueError("Capture 回读的 PCB 文件校验值不一致")
    if root==PERSONAL:
        validate_part(root,name,after[name])
    if before_commit is not None:
        before_commit(work/"source.json",fp,pcb,work,digests)
    progress("写入器件库")
    commit_library(work,pcb,target,current,digests,existing,baseline)
    return " · ".join(filter(None, (f"已导入 {name}", fp, captured.get("JLC_PASTE_REVIEW"),
                                    captured.get("JLC_SYMBOL_REVIEW"), catalog_notice))), after


def stage_model(code,work,pcb,known_hashes,sample,before_commit,expected_source=None,*,progress):
    progress("核对器件参数")
    raw=work/"source.json"
    snapshot=expected_source if isinstance(expected_source,ReviewedModel) else None
    if snapshot and (snapshot.code!=code or not sample):
        raise ModelError("STALE")
    part=read_model(code,raw,sample,expected_digest=snapshot.digest if snapshot else expected_source)
    shapes={}
    fp,stack_names,pkg=prepare(part,code,shapes=shapes)
    stack_files=sorted(x+".pad" for x in stack_names)
    if snapshot:
        specs,catalog_notice=dict(snapshot.properties),snapshot.notice
    else:
        specs,catalog_notice=catalog_properties(code,part["dataStr"]["head"]["c_para"].get("Manufacturer Part"))
    add_properties(pkg,part,specs)
    assets=[fp+".psm",fp+".dra",*stack_files,*shape_files(shapes)]
    existing = set(assets).intersection(known_hashes)
    if any((pcb/a).exists() for a in assets if a not in existing):
        raise ValueError("发现未登记的同名 PCB 文件，请核对诊断目录和个人库")
    verify_assets(pcb, existing, known_hashes)
    if len(existing) != len(assets):
        trial=shapes or any(r.startswith(("HOLE~","PAD~OVAL~","PAD~ELLIPSE~")) or
                            (r.startswith("PAD~") and r.split("~")[6]=="11")
                            for r in part["packageDetail"]["dataStr"]["shape"])
        if trial:
            require_pcb_tools(BOARD_TEMPLATE)
        progress("生成 PCB 封装"+(f" · {len(shapes)} 份异形轮廓" if shapes else ""))
        build(raw,work/"pcb",general=True)
        if trial:
            from check_pcb_placement import verify
            progress("试摆并回读 PCB")
            verify(raw,work/"pcb",work/"placement",read_geometry=before_commit is not None)
    digests = {a:known_hashes[a] if a in existing else filehash(work/"pcb"/a) for a in assets}
    view=pkg.find(".//NormalView")
    node(view,"SymbolUserProp",name="JLC_ASSET_HASHES",val=json.dumps(digests,sort_keys=True))
    warning = paste_review(part)
    if warning:
        node(view,"SymbolUserProp",name="JLC_PASTE_REVIEW",val=warning)
    node(view,"SymbolUserProp",name="JLC_PADSTACKS",val=" ".join(stack_files))
    if shapes:
        node(view,"SymbolUserProp",name="JLC_SHAPES",val=" ".join(sorted(shapes)))
    return pkg,catalog_notice,digests,existing


def commit_library(work,pcb,target,current,digests,existing,baseline):
    """Link only new assets, verify what will be published, and commit the OLB last."""
    added=[]
    try:
        if pcb.resolve()!=pcb or target.is_symlink():
            raise ValueError("专用库路径在转换期间发生变化，请检查后重试")
        for a in digests:
            if a in existing:
                continue
            try:
                os.link(work/"pcb"/a,pcb/a)
            except FileExistsError as error:
                raise ValueError(f"转换期间出现同名 PCB 文件 {a}，请先检查库目录") from error
            except OSError as error:
                raise LibraryWriteError("无法写入 PCB 文件。请检查可用空间、写入权限和硬链接支持，建议使用本地 NTFS 目录。") from error
            added.append(pcb/a)
        verify_assets(pcb,digests,digests)
        if baseline:
            shutil.copyfile(target,work/"previous.olb")
            if filehash(work/"previous.olb")!=baseline or filehash(target)!=baseline:
                raise ValueError("总库在转换期间已改变，请重试")
        try:
            if baseline:
                os.replace(current,target)
            else:
                os.link(current,target)
        except FileExistsError as error:
            raise ValueError("已出现同名总库，请刷新后重试") from error
        except PermissionError as error:
            raise LibraryWriteError("无法更新导入总库，请检查文件权限或关闭该库的编辑窗口后重试") from error
        except OSError as error:
            raise LibraryWriteError("无法发布总库，请检查可用空间、写入权限和硬链接支持。") from error
    except (Exception,KeyboardInterrupt) as error:
        # An interrupt may arrive after the OS has already committed the OLB.
        if not current.exists() or (target.is_file() and current.samefile(target)):
            raise
        leftovers=[]
        for path in added:
            try:
                if pcb.resolve()==pcb and not path.is_symlink() and path.samefile(work/"pcb"/path.name):
                    path.unlink()
            except FileNotFoundError:
                pass
            except OSError:
                leftovers.append(path.name)
        if leftovers:
            raise RuntimeError(f"{error}。回滚时仍有文件被占用，请核对 " + "、".join(leftovers)) from error
        raise
    if baseline:
        try:
            os.replace(work/"previous.olb",target.with_name("previous.olb"))
        except OSError as error:
            raise RuntimeError("器件已入库；上一版总库保存在诊断目录的 previous.olb") from error


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("code")
    cli.add_argument("library",type=Path)
    cli.add_argument("--sample",type=Path)
    args=cli.parse_args()
    print(run(args.code,args.library,sample=args.sample))
