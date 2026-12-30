"""Publish selected Capture definitions and their exact PCB dependencies into a new folder."""
import csv
import ctypes
from datetime import datetime
import hashlib
import os
from pathlib import Path
import secrets
from shutil import copyfile
import tempfile
import unicodedata
import xml.etree.ElementTree as ET

import import_component as ic
from cis import canonical_symbol
from model_source import CODE


def revision(pkg):
    return hashlib.sha256(canonical_symbol(pkg).encode()).hexdigest()


def cell(value):
    value=(value or "").replace("\r"," ").replace("\n"," ").replace("\t"," ")
    first=next((c for c in unicodedata.normalize("NFKC",value)
                if not c.isspace() and unicodedata.category(c) not in ("Cf","Cc")),None)
    return "'"+value if first in ("=","@","+","-") else value


def check_destination(parent,root,scratch):
    if (not parent.is_absolute() or parent.drive.startswith("\\\\") or
            (os.name=="nt" and ctypes.windll.kernel32.GetDriveTypeW(parent.anchor)==4)):
        raise ValueError("请选择本机磁盘上的文件夹，避免通过共享目录外发库资料")
    if (not parent.is_dir() or parent.resolve()!=parent or parent.is_relative_to(root)
            or parent.is_relative_to(scratch) or
            any((p/ic.MARK).exists() for p in (parent,*parent.parents))):
        raise ValueError("请在所有 JTC 器件库和临时目录以外选择已有的本地文件夹")


def write_index(directory,library,parts):
    with (directory/"parts.csv").open("x",newline="",encoding="utf-8-sig") as stream:
        writer=csv.writer(stream,quoting=csv.QUOTE_ALL)
        writer.writerow(["立创编号","型号","器件值","封装","原理图符号","PCB Footprint","钢网复核","符号复核"])
        for name,pkg in parts.items():
            props={d.get("name"):d.get("val") for d in pkg.findall(".//SymbolUserProp/Defn")}
            writer.writerow(map(cell,[props["LCSC"],props.get("MPN"),props.get("Value"),props.get("Package"),
                                      name,pkg.find("Defn").get("pcbFootprint"),props.get("JLC_PASTE_REVIEW"),
                                      props.get("JLC_SYMBOL_REVIEW")]))
    (directory/"README.txt").write_text(
        f"JTC · Cadence 16.6 项目库，共 {len(parts)} 颗器件\n\n"
        f"在空白测试工程中，打开 Capture 的 Place Part，点 Add Library 添加 {library}。\n"
        "按 parts.csv 的原理图符号列选件。项目库不依赖个人 CIS 数据源。\n"
        "在 Allegro 中把本目录下的 pcb 追加到 psmpath 和 padpath，保留原有路径。\n"
        "先在测试板验证脚号、方向和尺寸，按厂家图纸核对极性、钢网、阻焊和钻孔。\n"
        "本目录只含所选库资料。器件属性可能包含厂商和料号，外发前请确认保密要求及授权。\n",
        encoding="utf-8-sig")


def export(root,parent,selected,scratch,read_library):
    if not isinstance(selected,dict) or not selected or any(
            not isinstance(k,str) or not CODE.fullmatch(k) for k in selected):
        raise ValueError("请勾选已入库的有效料号")
    check_destination(parent,root,scratch)
    ic.check_installation(parent)
    pcb=root/"pcb"
    if root.resolve()!=root or pcb.resolve()!=pcb or (root/ic.TOTAL).is_symlink():
        raise ValueError("源库路径异常，请检查目录后重试")
    with ic.exclusive(root,probe=True),tempfile.TemporaryDirectory(dir=scratch,prefix="selection-") as tmp:
        source_hash=ic.filehash(root/ic.TOTAL)
        source=read_library(root)
        parts={}
        for code,expected in selected.items():
            name="JLC_"+code
            if name not in source or revision(source[name])!=expected:
                raise ValueError(code+" 的器件信息已变化，请刷新后重新勾选")
            parts[name]=source[name]
        hashes=ic.known_assets(parts)
        ic.verify_assets(pcb,hashes,hashes)
        work=Path(tmp)
        stem="JTC_"+secrets.token_hex(5).upper()
        library=stem+".olb"
        doc=ET.Element("Lib")
        ET.SubElement(doc,"Defn",name=stem)
        doc.extend(parts.values())
        ET.ElementTree(doc).write(work/"parts.xml",encoding="utf-8",xml_declaration=True)
        ic.bridge(work,"create",work/"parts.xml",work/library,"inspect",work/library,work/"check.xml")
        checked=ic.packages(work/"check.xml")
        if parts.keys()!=checked.keys() or any(revision(checked["JLC_"+c])!=r for c,r in selected.items()):
            raise ValueError("导出库回读结果与勾选器件不符，已停止导出")
        digest=ic.filehash(work/library)
        # No logs, full library, raw models, settings or MDB ever reach the destination.
        target=parent/(datetime.now().strftime("%Y%m%d-")+stem)
        check_destination(parent,root,scratch)
        with tempfile.TemporaryDirectory(dir=parent,prefix=".jtc-project-") as stage:
            result=Path(stage)/"library"
            (result/"pcb").mkdir(parents=True)
            copyfile(work/library,result/library)
            for name in hashes:
                copyfile(pcb/name,result/"pcb"/name)
            write_index(result,library,parts)
            ic.verify_assets(result/"pcb",hashes,hashes)
            if digest!=ic.filehash(result/library) or source_hash!=ic.filehash(root/ic.TOTAL):
                raise ValueError("复制期间原理图库发生变化，请刷新后重试")
            sums={library:digest,**{"pcb/"+name:value for name,value in hashes.items()}}
            for name in ("parts.csv","README.txt"):
                sums[name]=ic.filehash(result/name)
            (result/"SHA256SUMS.txt").write_text("".join(f"{sums[f]}  {f}\n" for f in sorted(sums)),encoding="ascii")
            check_destination(parent,root,scratch)
            if target.exists() or target.is_symlink():
                raise ValueError("目标位置已变化或同名目录已存在，请重新选择")
            result.rename(target)  # Same-volume, no replacement on Windows.
    return dict(path=str(target),library=library,parts=len(parts),footprints=sum(k.endswith(".psm") for k in hashes))
