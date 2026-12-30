"""Manual, source-labelled reuse of two-terminal passive geometry in a managed OLB."""
from copy import deepcopy
from dataclasses import dataclass
import hashlib
import re
import xml.etree.ElementTree as ET

from capture_symbol import node
from catalog import valid_lcsc_url
from bom import METRIC


KINDS = {
    "Chip Resistor - Surface Mount": ("R", "Spec Resistance", r"[0-9]+(?:\.[0-9]+)?[mMkK]?Ω"),
    "Ceramic Capacitors": ("C", "Spec Capacitance", r"[0-9]+(?:\.[0-9]+)?[pnuµμ]F"),
}


def digest(pkg):
    xml=ET.canonicalize(ET.tostring(pkg,encoding="unicode"),strip_text=True)
    return hashlib.sha256(xml.encode()).hexdigest()


def eligible_shape(prefix, item):
    """Only the simple non-polar outline, two passive terminals and plain SMD lands."""
    pins=[s for s in item["symbol"] if s[0]=="SymbolPinScalar"]
    pads=item["pads"]
    if (len(pins)!=2 or {s[6] for s in pins}!={"1","2"} or any(s[5]!=s[6] for s in pins)
            or len(pads)!=2 or any(len(p)!=6 for p in pads) or {p[5] for p in pads}!={"1","2"}):
        return False
    a,b=pads
    if a[2:5]!=b[2:5] or (a[0]==b[0])==(a[1]==b[1]):
        return False
    w,h=(a[3],a[2]) if a[4]%180 else (a[2],a[3])
    if abs(a[0]-b[0])<=w and abs(a[1]-b[1])<=h:
        return False
    art=[s for s in item["symbol"] if s[0]!="SymbolPinScalar"]
    if prefix=="R":
        return len(art)==1 and art[0][0]=="Rect"
    return (len(art)==4 and all(s[0]=="Line" and ((s[1]==s[3]) != (s[2]==s[4])) for s in art)
            and sum(s[1]==s[3] for s in art)==2)


@dataclass(frozen=True)
class Template:
    source: str
    source_digest: str
    fields: dict

    @property
    def token(self):
        data=(self.source_digest,sorted(self.fields.items()))
        return "template:"+hashlib.sha256(repr(data).encode()).hexdigest()

    def materialize(self, code, packages):
        donor=packages.get("JLC_"+self.source)
        if donor is None or self.fields["LCSC"]!=code or digest(donor)!=self.source_digest:
            raise ValueError("模板已变化，请重新匹配并核对封装")
        pkg=deepcopy(donor)
        pkg.find("Defn").set("name","JLC_"+code)
        view=pkg.find(".//NormalView")
        view.find("PartValue/Defn").set("name",self.fields["Value"])
        for prop in view.findall("SymbolUserProp"):
            if prop.find("Defn").get("name") not in ("JLC_PADSTACKS","JLC_ASSET_HASHES"):
                view.remove(prop)
        for key,value in self.fields.items():
            node(view,"SymbolUserProp",name=key,val=value)
        return pkg


def propose(code, card, pkg, item):
    kind=KINDS.get(card["category"])
    props=card["props"]
    size=props.get("Package")
    if (not kind or not card["model"] or not card["maker"] or card["code"]!=code
            or size not in METRIC or item["package"]!=size or not valid_lcsc_url(props.get("Datasheet",""))
            or item["code"]==code or item["review"] or item["symbolReview"] or item["template"]):
        return None
    prefix,metric,pattern=kind
    value=props.get(metric,"").replace(" ","")
    if (pkg.find("Defn").get("refdesPrefix")!=prefix or not item["specs"].get(metric[5:])
            or not re.fullmatch(pattern,value) or not eligible_shape(prefix,item)):
        return None
    if len(pkg.findall("LibPart"))!=1 or len(pkg.findall(".//NormalView"))!=1:
        return None
    view=pkg.find(".//NormalView")
    if (view.find("PartValue/Defn") is None or view.find("CommentText") is not None
            or any(p.get("type")!="4" for p in view.findall("SymbolPinScalar/Defn"))
            or any(e.get("val")=="1" for tag in ("IsClock","IsDot","IsNoConnect","IsGlobal")
                   for e in view.findall(".//"+tag+"/Defn"))):
        return None
    source=item["code"]
    fields={**props,"LCSC":code,"Value":value,"Manufacturer":card["maker"],"MPN":card["model"],
            "JLC_TEMPLATE_SOURCE":source,
            "JLC_PASTE_REVIEW":f"采用本库模板 {source}，请按新器件手册复核焊盘与钢网"}
    return Template(source,digest(pkg),fields)
