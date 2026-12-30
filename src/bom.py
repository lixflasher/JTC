"""Local BOM review. Never infer supplier codes from designators or descriptions."""
import csv
from decimal import Decimal
from io import StringIO
import re
from unicodedata import normalize

from model_source import CODE


HEADERS = {
    "code": {"lcsc", "lcscid", "lcscpart", "lcscpartnumber", "lcscpartno", "lcsccode",
             "立创编号", "立创料号", "立创商城编号",
             "立创商城料号", "嘉立创编号", "嘉立创料号", "立创编码", "立创商品编号"},
    "jlc": {"jlcpcbpart", "jlcpcbpartnumber", "jlcpcbpartno"},
    "refs": {"reference", "references", "ref", "refdes", "designator", "designators", "位号", "元件位号"},
    "mpn": {"mpn", "manufacturerpartnumber", "manufacturerpart", "manufacturerpartno",
            "型号", "元件型号", "制造商料号", "制造商型号", "厂家型号", "厂商型号", "原厂料号"},
    "dnp": {"dnp", "dnf", "donotfit", "donotpopulate", "donotplace", "不贴装", "不装配"},
    "value": {"value","partvalue","器件值","数值","标称值","参数值","阻值","容值","感值"},
    "mark": {"marking","partmarking","smdmarking","标码","丝印","器件标码","器件丝印"},
    "comment": {"comment"},
    "footprint": {"footprint","pcbfootprint","pcb封装","封装"},
    "package": {"package","封装规格"},
    "voltage": {"voltagerating","ratedvoltage","额定电压","耐压"},
    "tolerance": {"tolerance","precision","精度","容差","允许偏差"},
}

# Without an explicit marking column a possible marking stays a suggestion.
UNITS={"Ω":"R","F":"C","H":"L"}
POWER={"p":-12,"n":-9,"u":-6,"m":-3,"":0,"R":0,"k":3,"K":3,"M":6,"G":9}
METRIC={"0201":"0603","0402":"1005","0603":"1608","0805":"2012","1206":"3216",
        "1210":"3225","1812":"4532","2010":"5025","2512":"6332"}


E24=(100,110,120,130,150,160,180,200,220,240,270,300,330,360,390,430,470,510,560,620,680,750,820,910)
E96=tuple(round(100*10**(i/96)) for i in range(96))
MULTIPLIERS="ZYXABCDEFGH"


def _marking(value,kind):
    if kind not in ("R","C") or not isinstance(value,str) or not 1<=len(value)<=4:
        return None
    text=value.upper()
    if kind=="R" and text in ("0","000","0000"):
        return Decimal(0),"零欧跳线"
    if re.fullmatch(r"[1-9][0-9][0-7]",text) or (kind=="R" and re.fullmatch(r"[1-9][0-9]{2}[0-7]",text)):
        unit="Ω" if kind=="R" else "pF"
        return Decimal(text[:-1]).scaleb(int(text[-1])), f"{len(text)} 位码 · {text[:-1]} × 10^{text[-1]} {unit}"
    if kind=="R" and re.fullmatch(r"[0-9]{2}[XYZABCDEFGH]",text) and 1<=int(text[:2])<=96:
        # EIA-96, Vishay document 20116, p. 4. Index starts at 01.
        base=E96[int(text[:2])-1]
        exp=MULTIPLIERS.index(text[-1])-3
        return Decimal(base).scaleb(exp),f"EIA-96 · {text[:2]} → {base} × 10^{exp} Ω"
    if re.fullmatch(r"[0-9]*R[0-9]+",text) and (kind=="R" or len(text)==3):
        return Decimal(text.replace("R",".")),"R 表示小数点"
    return None


def _display(amount,kind):
    scales=((9,"GΩ"),(6,"MΩ"),(3,"kΩ"),(0,"Ω")) if kind=="R" else ((6,"µF"),(3,"nF"),(0,"pF"))
    for exp,unit in scales:
        if not exp or amount>=10**exp:
            return f"{amount.scaleb(-exp).normalize():f} {unit}"


def decode_marking(value,kind):
    """Common chip R/C markings. Do not infer series, tolerance or stock number."""
    result=_marking(value,kind)
    return _display(result[0],kind) if result else ""


def nominal(value, hint=""):
    if not isinstance(value,str) or len(value)>40:
        return ""
    text=re.sub(r"\s+","",value).replace("µ","u").replace("μ","u").replace("Ω","Ω")
    text=re.sub("ohms?$","Ω",text,flags=re.I)
    parsed=re.fullmatch(r"([0-9]+(?:\.[0-9]+)?)([pnumRkKMG]?)([0-9]*)([ΩFH]?)",text)
    if not parsed:
        return ""
    number,scale,fraction,unit=parsed.groups()
    if fraction:
        if not scale or "." in number:
            return ""
        number+="."+fraction
    kind=UNITS.get(unit,"R" if scale in ("R","K","k") else hint)
    if (not unit and not scale) or kind not in ("R","C","L") or (scale=="R" and kind!="R"):
        return ""
    if len(number)>22:
        return ""
    amount=Decimal(number).scaleb(POWER[scale])
    return kind+":"+format(amount.normalize(),"f")


def _equivalents(amount,kind):
    """Return exact codes only. Amount is in ohms or pF as on the component."""
    if not amount:
        return (["0","000","0000"] if kind=="R" else []),[]
    codes=[]
    for digits in ((2,3) if kind=="R" else (2,)):
        exp=amount.adjusted()+1-digits
        base=amount.scaleb(-exp)
        if 0<=exp<=7 and base==int(base):
            codes.append(f"{int(base)}{exp}")
    if not codes:
        decimal=format(amount.normalize(),"f").replace(".","R")
        text=decimal if "R" in decimal else decimal+"R0"
        if _marking(text,kind):
            codes.append(text)
    series=[]
    if kind=="R":
        exp=amount.adjusted()-2
        base=amount.scaleb(-exp)
        if base in E24:
            series.append("E24")
        if base in E96:
            series.append("E96")
            if -3<=exp<=7:
                codes.append(f"{E96.index(base)+1:02d}{MULTIPLIERS[exp+3]}")
    return codes,series


def lookup_marking(text):
    """Show alternatives locally, without selecting a BOM interpretation or part."""
    if not isinstance(text,str) or len(text)>40:
        return []
    text=text.strip()
    matches=[]
    for kind in ("R","C"):
        match=_marking(text,kind)
        if match:
            matches.append((kind,*match))
    # A capital trailing K can be a capacitor tolerance. Require an explicit unit.
    if not matches and not re.fullmatch(r"\d{3}K",text):
        key=nominal(text)
        if key.startswith(("R:","C:")):
            amount=Decimal(key[2:]).scaleb(12 if key[0]=="C" else 0)
            matches.append((key[0],amount,"按标称值换算"))
    result=[]
    for kind,amount,rule in matches:
        value=_display(amount,kind)
        codes,series=_equivalents(amount,kind)
        result.append(dict(value=value,nominal=nominal(value),rule=rule,codes=codes,series=series))
    return result


def package_size(value):
    """Compare familiar chip case codes; ignore custom names and ambiguous metric suffixes."""
    normalized=(value or "").upper().split(":")[-1].strip()
    normalized=re.sub(r"^(?:RES|CAP|IND)[_ -]|[_ -](?:RES|CAP|IND)$","",normalized)
    m=re.fullmatch(r"(?:[RCL][_ -]?)?([0-9]{4})(?:_([0-9]{4})METRIC)?",normalized)
    if m and m[1] in METRIC and (not m[2] or METRIC[m[1]]==m[2]):
        return m[1]
    return ""


def rating(text,key):
    if not isinstance(text,str) or len(text)>36:
        return ""
    text=re.sub(r"\s+","",normalize("NFKC",text))
    voltage=key=="voltage"
    m=re.fullmatch(r"([0-9]+(?:\.[0-9]+)?)[vV]" if voltage else r"(?:±|\+/-)?([0-9]+(?:\.[0-9]+)?)%",text)
    if not m or len(m[1])>20 or Decimal(m[1])<=0:
        return ""
    return format(Decimal(m[1]).normalize(),"f")+(" V" if voltage else "%")


def passive_comment(value,hint):
    """Only an entire value, case, optional voltage/tolerance tuple is meaningful."""
    if hint not in ("R","C") or len(value)>90:
        return None
    parts=[s.strip() for s in re.split("[,，]",value)]
    if (not 2<=len(parts)<=4 or not nominal(parts[0],hint).startswith(hint+":")
            or parts[1] not in METRIC):
        return None
    result={"value":parts[0],"package":parts[1]}
    for token in parts[2:]:
        key="voltage" if token.lower().endswith("v") else "tolerance"
        if key in result or not rating(token,key):
            return None
        result[key]=token
    return result


def references(text):
    """Expand explicit KiCad-style intervals before matching markings or owners."""
    text=normalize("NFKC",text).upper()
    text=re.sub(r"(?<=[0-9])\s*[-~–—−]\s*","-",text)
    for ref in re.split(r"[,;、\s]+",text):
        if not ref:
            continue
        if not re.match(r"[A-Z]+[0-9]+-",ref):
            yield ref,False
            continue
        match=re.fullmatch(r"([A-Z]{1,16})([0-9]{1,9})-\1([0-9]{1,9})",ref)
        if match:
            prefix,first,last=match.groups()
            padded=any(len(v)>1 and v.startswith("0") for v in (first,last))
            low,high=int(first),int(last)
            if low<=high and high-low<10000 and (not padded or len(first)==len(last)):
                for i in range(low,high+1):
                    yield prefix+str(i).zfill(len(first)),False
                continue
        yield ref,True


def add_specs(row,values,refs):
    types={ref[0] if re.fullmatch("[RCL][0-9]+",ref) else "" for ref in refs if ref}
    row["refTypes"].update(types-{""})
    hint=next(iter(types)) if len(types)==1 else ""
    row["refKind"]=hint if len(row["lines"])==1 or hint==row["refKind"] else ""
    value=values.get("value") or values.get("comment","")
    structured=(not values.get("value") and passive_comment(value,hint)) or {}
    check=nominal(structured.get("value",value),hint)
    label=decode_marking(value,hint)
    # An EIA-96 suffix can also look like a unit (01F, 01H).
    if label and check and not check.startswith(hint+":"):
        check=""
    mark=values.get("mark","")
    if mark:
        decoded=decode_marking(mark,hint)
        row["marks"][mark+" → "+(decoded or "未解读")]=None
        if decoded:
            target=nominal(decoded)
            if (check and check!=target) or (row["nominal"] and row["nominal"]!=target):
                row["issues"]["mark"]="标码与器件值或其他标码冲突 · "+mark+" → "+decoded
            if not check:
                check,value=target,decoded
    elif label and not check:
        row["options"][value]=label
    if check and row["nominal"] and check!=row["nominal"]:
        row["issues"]["value"]="同一料号对应多个器件值 · "+row["value"]+" / "+value
    elif check or not row["value"]:
        row["nominal"],row["value"]=check,value
    for package in (structured.get("package",""),values.get("footprint",""),values.get("package","")):
        size=package_size(package)
        if size and row["size"] and size!=row["size"]:
            row["issues"]["package"]="同一料号对应多个封装 · "+row["package"]+" / "+package
        elif size or not row["package"]:
            row["size"],row["package"]=size,package
    for key,title in (("voltage","额定电压"),("tolerance","精度")):
        for raw in (structured.get(key),values.get(key)):
            if not raw:
                continue
            actual=rating(raw,key)
            if not actual:
                row["unrated"][title+" "+raw]=None
            elif row[key] and row[key]!=actual:
                row["issues"][key]=title+"冲突 · "+row[key]+" / "+actual
            else:
                row[key]=actual


def bom_fields(columns):
    fields={}
    for i,name in enumerate(columns):
        key=re.sub(r"[\s.#_\-]+","",normalize("NFKC",name)).lower()
        key=re.sub(r"\((?:optional|选填|可选)\)$","",key)
        for field,names in HEADERS.items():
            if key in names:
                if field in fields:
                    raise ValueError(f"表头有重复含义的列，请只保留一列 · {name[:36]}")
                fields[field]=i
    if not ({"code","jlc"} & fields.keys() or ("refs" in fields and
            ("mpn" in fields or ("value" in fields and {"package","footprint"} & fields.keys())))):
        return {}
    return fields


def parse_bom(text):
    if not isinstance(text,str) or len(text)>64000 or "\x00" in text:
        raise ValueError("请提供 64000 字符以内的 CSV 或 Excel 复制文本")
    text=text.lstrip("\ufeff").strip("\r\n")
    header=text.split("\n",1)[0].split("\r",1)[0]
    delimiter=max(("\t",",",";"),key=header.count)
    reader=csv.reader(StringIO(text,newline=""),delimiter=delimiter,strict=True)
    try:
        columns=next(reader,[])
        fields=bom_fields(columns)
        if not fields:
            raise ValueError("缺少立创编号列。也可以提供位号和型号，或位号、器件值和封装，在本库查找候选。")
        entries=[]
        while True:
            line=reader.line_num+1
            cells=next(reader,None)
            if cells is None:
                break
            if not any(cell.strip() for cell in cells):
                continue
            if len(cells)!=len(columns):
                raise ValueError(f"第 {line} 行列数与表头不一致，请检查分隔符和引号")
            values={key:cells[index].strip() for key,index in fields.items()}
            entries.append((line,values))
    except csv.Error as exc:
        raise ValueError(f"第 {reader.line_num} 行 CSV 格式错误，请检查引号") from exc
    return review_rows(entries)


def review_rows(entries):
    """Share validation and deduplication across delimited files and Excel rows."""
    rows=[]
    parts={}
    owners={}
    disputed=set()
    position_count=0
    for line,values in entries:
        candidates={values.get(k,"").upper() for k in ("code","jlc")} - {""}
        raw=" / ".join(sorted(candidates))
        code=raw if CODE.fullmatch(raw) else ""
        dnp=values.get("dnp","").lower()
        skip=dnp in ("1","true","y","yes","dnp","dnf","是","不贴装","不装配")
        mpn=values.get("mpn","")
        if skip or not code or code not in parts:
            row=dict(code=code,lines=[],refs={},mpn="",issues={},skip=skip,missing=False,
                     refKind="",refTypes=set(),voltage="",tolerance="",unrated={},
                     value="",nominal="",package="",size="",marks={},options={})
            rows.append(row)
            if code and not skip:
                parts[code]=row
        else:
            row=parts[code]
        if len(parts)>100 or len(rows)>1000:
            raise ValueError("每批最多 100 个不同料号和 1000 条核对结果，请拆分 BOM")
        row["lines"].append(line)
        issues=row["issues"]
        if values.get("_problem"):
            issues["sheet"]=values["_problem"]
        refs=[]
        for ref,invalid in references(values.get("refs","")):
            position_count+=1
            if position_count>10000:
                raise ValueError("展开后超过 10000 个位号，请拆分 BOM")
            if invalid and not skip:
                issues["range"]="位号范围不明确或过长 · "+ref[:40]+"，请列出各位号"
            refs.append(ref)
        add_specs(row,values,refs)
        if not skip:
            if len(candidates)>1:
                issues["code"]="两列料号冲突 · "+raw[:64]
                disputed.update(candidates)
            elif not code:
                issues["code"]="无效立创编号 "+raw[:32] if raw else "缺少立创编号"
                row["missing"]=not raw
            if dnp not in ("","0","false","n","no","否"):
                issues["dnp"]="无法判断 DNP 标记"
            if mpn and row["mpn"] and mpn.casefold()!=row["mpn"].casefold():
                issues["mpn"]="同一料号对应多个型号 · "+row["mpn"]+" / "+mpn
        if mpn and not row["mpn"]:
            row["mpn"]=mpn
        for ref in refs:
            row["refs"][ref]=None
            if not skip:
                other=owners.setdefault(ref,row)
                if other is not row:
                    issues["refs"]=other["issues"]["refs"]="位号冲突 · "+ref
    if not rows:
        raise ValueError("BOM 中没有数据行")
    for row in rows:
        types=row.pop("refTypes")
        if not row["skip"] and len(types)>1:
            row["issues"]["types"]="同一项的位号类别冲突 · "+" / ".join(sorted(types))
        if not row["skip"] and row["code"] in disputed:
            row["issues"]["code"]="此料号在其他行的两列中有冲突"
        row["refs"]=", ".join(row["refs"])
        row["candidate"]=None
        marks,options=row.pop("marks"),row.pop("options")
        if options:
            if len(options)==1 and not row["nominal"] and not marks:
                raw,label=next(iter(options.items()))
                row["candidate"]=dict(raw=raw,label=label,nominal=nominal(label))
            else:
                marks["多种写法，未按标码核对 "+"、".join(options)]=None
        row["marking"]=" · ".join(marks)
        row["unrated"]="、".join(row["unrated"])
        row["missing"]=row["missing"] and len(row["issues"])==1 and not row["unrated"]
        row["issue"]=" · ".join(row.pop("issues").values())
    return rows
