"""Read a visible, values-only BOM from an XLSX in memory, without Excel or extraction."""
from decimal import Decimal
from io import BytesIO
import re
import xml.etree.ElementTree as ET
from zipfile import BadZipFile, ZipFile, ZIP_DEFLATED, ZIP_STORED
from zlib import error as ZipDataError

from bom import bom_fields, review_rows

MAX_FILE=4*1024*1024
MAX_PART=8*1024*1024


def _xml(book,name):
    with book.open(name) as stream:
        data=stream.read(MAX_PART+1)
    if len(data)>MAX_PART or b"\0" in data or b"<!DOCTYPE" in data or b"<!ENTITY" in data:
        raise ValueError("Excel 表格过大或 XML 格式不受支持，请将需要的列另存为 CSV。")
    root=ET.fromstring(data.decode("utf-8-sig"))
    # Excel and third-party spreadsheet writers use different namespace versions.
    for node in root.iter():
        node.tag=node.tag.rsplit("}",1)[-1]
    return root


def _sheets(book):
    members=book.infolist()
    names={f.filename.casefold() for f in members}
    if (len(members)>512 or any(f.file_size>MAX_PART for f in members)
            or sum(f.file_size for f in members)>3*MAX_PART):
        raise ValueError("Excel 工作簿过大，请只保留 BOM 数据或另存为 CSV。")
    if (len(names)!=len(members) or any(n.endswith("vbaproject.bin") for n in names)
            or any(f.flag_bits&1 or f.compress_type not in (ZIP_STORED,ZIP_DEFLATED) for f in members)):
        raise ValueError("请提供无宏、未加密的标准 XLSX 文件。")
    rels={}
    for rel in _xml(book,"xl/_rels/workbook.xml.rels").findall("Relationship"):
        key=rel.get("Id")
        if not key or key in rels:
            raise ValueError("Excel 工作表编号存在重复或缺失。")
        rels[key]=rel
    sheets=[]
    for sheet in _xml(book,"xl/workbook.xml").findall("sheets/sheet"):
        if sheet.get("state","visible")!="visible":
            continue
        key=next((v for k,v in sheet.attrib.items() if k.endswith("}id")),None)
        rel=rels.get(key)
        if rel is None or rel.get("TargetMode","Internal")!="Internal":
            raise ValueError("Excel 工作表未指向文件内部，请另存为普通 XLSX。")
        if rel.get("Type","").endswith("/chartsheet"):
            continue
        target=rel.get("Target","").removeprefix("/xl/")
        name=sheet.get("name","").strip()
        if (not re.fullmatch(r"worksheets/[^/\\:]+\.xml",target) or not name
                or name.casefold() in {s[0].casefold() for s in sheets}):
            raise ValueError("Excel 工作表名称或路径异常。")
        sheets.append((name,"xl/"+target))
    if not sheets:
        raise ValueError("Excel 中没有可读取的可见工作表。")
    return sheets


def _string(node):
    # Only actual text runs count. Phonetic annotations can repeat the text.
    return "".join(t.text or "" for t in node.findall("t")+node.findall("r/t")).strip()


def _number_styles(book):
    if "xl/styles.xml" not in book.namelist():
        return {}
    root=_xml(book,"xl/styles.xml")
    formats={"9":"%","10":"%"}
    for style in root.findall("numFmts/numFmt"):
        fmt=style.get("formatCode","")
        if re.fullmatch(r"0(?:\.0+)?%",fmt):
            formats[style.get("numFmtId")]="%"
        elif re.fullmatch("0{2,12}",fmt):
            formats[style.get("numFmtId")]=fmt
    return {str(i):formats[xf.get("numFmtId")] for i,xf in enumerate(root.findall("cellXfs/xf"))
            if xf.get("numFmtId") in formats}


def _value(cell,strings,styles):
    kind=cell.get("t","n")
    if cell.find("f") is not None or kind not in ("inlineStr","s","n","b","str"):
        raise ValueError("含公式、错误值或特殊类型，请粘贴为值")
    if kind=="inlineStr":
        return _string(cell.find("is")) if cell.find("is") is not None else ""
    text=cell.findtext("v","").strip()
    if kind=="s":
        if not re.fullmatch("[0-9]{1,8}",text) or int(text)>=len(strings):
            raise ValueError("引用的 Excel 文本不存在")
        return strings[int(text)]
    fmt=styles.get(cell.get("s"))
    if kind=="n" and fmt:
        if fmt=="%" and re.fullmatch(r"[0-9]{1,8}(?:\.[0-9]{1,14})?",text):
            return format(Decimal(text).scaleb(2).normalize(),"f")+"%"
        if fmt.startswith("0") and text.isascii() and text.isdigit():
            return text.zfill(len(fmt))
    return text


def _rows(book,path):
    strings=[]
    if "xl/sharedStrings.xml" in book.namelist():
        strings=[_string(n) for n in _xml(book,"xl/sharedStrings.xml").findall("si")]
    styles=_number_styles(book)
    fields={}
    last=total=0
    for row in _xml(book,path).findall("sheetData/row"):
        ref=row.get("r","")
        if not re.fullmatch("[1-9][0-9]{0,6}",ref) or int(ref)<=last:
            raise ValueError("Excel 行号重复、乱序或缺失，请另存为 CSV。")
        last=int(ref)
        cells={}
        for cell in row.findall("c"):
            m=re.fullmatch(r"([A-Z]{1,3})([1-9][0-9]{0,6})",cell.get("r",""))
            if not m or m[2]!=ref or m[1] in cells:
                raise ValueError(f"Excel 第 {ref} 行存在异常或重复的单元格坐标。")
            cells[m[1]]=cell
        hidden=row.get("hidden") in ("1","true")
        if not fields:
            if hidden:
                continue
            cols=list(cells)
            headers=[_value(c,strings,styles) if c.get("t") in ("s","inlineStr","str")
                     and c.find("f") is None else "" for c in cells.values()]
            if sum(map(len,headers))>64000:
                raise ValueError("Excel 表头过长，请复制需要核对的列。")
            fields={key:cols[i] for key,i in bom_fields(headers).items()}
            if fields and any(c.find("f") is not None for c in cells.values()):
                raise ValueError(f"Excel 第 {ref} 行的表头含公式，请先粘贴为值。")
            continue
        values={}
        errors=[]
        for key,col in fields.items():
            if col in cells:
                try:
                    values[key]=_value(cells[col],strings,styles)
                except ValueError as exc:
                    errors.append(col+ref+" "+str(exc))
        if not errors and not any(values.values()):
            continue
        if hidden:
            errors.append(f"Excel 第 {ref} 行已隐藏，请先确认是否需要")
        if errors:
            values["_problem"]=" · ".join(errors)
        total+=sum(map(len,values.values()))
        if total>64000:
            raise ValueError("Excel 所选表的 BOM 字段超过 64000 字符，请拆分后重试。")
        yield last,values
    if not fields:
        raise ValueError("Excel 中未找到 BOM 表头。请选择含立创编号，或含位号与型号的工作表。")


def parse_workbook(data,sheet=None):
    if not data or len(data)>MAX_FILE:
        raise ValueError("请选择不超过 4 MB 的 XLSX 文件。")
    try:
        with ZipFile(BytesIO(data)) as book:
            sheets=_sheets(book)
            if sheet is None and len(sheets)>1:
                return {"sheets":[name for name,_ in sheets]}
            index=0 if sheet is None else sheet
            if type(index) is not int or not 0<=index<len(sheets):
                raise ValueError("请重新选择 Excel 工作表。")
            name,path=sheets[index]
            return dict(sheet=name,rows=review_rows(_rows(book,path)))
    except (BadZipFile,ZipDataError,UnicodeError,KeyError,ET.ParseError,EOFError,NotImplementedError) as exc:
        raise ValueError("无法读取 Excel 工作簿，请另存为无密码的 XLSX 或复制带表头的单元格。") from exc
