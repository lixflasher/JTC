"""Read public LCSC specifications for the exact requested ordering code."""
import json
import math
from html.parser import HTMLParser
from http.client import HTTPException
import re
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener, urlopen


def domestic_url(code, stored=None):
    # Legacy OLBs keep their original properties. Resolve verified domestic IDs locally.
    if not isinstance(stored,str) or not stored.startswith("https://item.szlcsc.com/"):
        try:
            links=Path(__file__).resolve().parents[1]/"outputs/preview/product-links.json"
            stored=json.loads(links.read_text(encoding="utf-8")).get(code)
        except (OSError,ValueError,AttributeError,RecursionError):
            stored=None
    if isinstance(stored,str) and re.fullmatch(r"https://item\.szlcsc\.com/[1-9][0-9]*\.html",stored):
        return stored
    return f"https://so.szlcsc.com/global.html?k={code}"


def valid_lcsc_url(link):
    try:
        parts=urlsplit(link)
        return (parts.scheme=="https" and parts.username is None and parts.password is None
                and parts.port in (None,443) and (parts.hostname or "").endswith(".lcsc.com")
                and "\\" not in link)
    except (TypeError,ValueError):
        return False


def text(value):
    if type(value) not in (str,int,float) or (isinstance(value,float) and not math.isfinite(value)):
        return ""
    value=str(value).strip()
    if len(value)>255 or re.search(r"[\x00-\x1f\ud800-\udfff\ufffe\uffff]",value):
        return ""
    return value


class _ItemPage(HTMLParser):
    """Read only the canonical product and its labelled details, never related items."""
    def __init__(self):
        super().__init__()
        self.canonical=[]
        self.products=[]
        self.fields={}
        self.tag=self.label=self.content=""

    def handle_starttag(self,tag,attrs):
        fields=dict(attrs)
        if tag=="link" and fields.get("rel")=="canonical":
            self.canonical.append(fields.get("href"))
        elif tag=="dt" or (tag=="script" and fields.get("type")=="application/ld+json"):
            self.tag=tag
            self.content=""
        elif tag=="dd" and self.label:
            if self.label in ("商品编号","商品型号","商品封装"):
                self.fields.setdefault(self.label,[]).append(text(fields.get("title")))
            self.label=""

    def handle_data(self,data):
        if self.tag:
            self.content+=data

    def handle_endtag(self,tag):
        if self.tag!=tag:
            return
        self.tag=""
        if tag=="dt":
            self.label=self.content.strip()
        elif tag=="script":
            doc=json.loads(self.content)
            rows=doc.get("@graph",[doc]) if isinstance(doc,dict) else doc
            if isinstance(rows,list):
                self.products.extend(p for p in rows if isinstance(p,dict) and p.get("@type")=="Product")

    def product(self,url):
        item,=self.products
        code=text(item.get("sku"))
        model=text(item.get("mpn"))
        if (self.canonical!=[url] or item.get("url")!=url or not model
                or not re.fullmatch("C[1-9][0-9]{0,11}",code)
                or self.fields.get("商品编号")!=[code] or self.fields.get("商品型号")!=[model]):
            raise ValueError("Inconsistent product identity")
        brand=item.get("brand")
        maker=text(brand.get("name")) if isinstance(brand,dict) else text(brand)
        package=self.fields.get("商品封装",[])
        return dict(code=code,model=model,maker=maker,package=package[0] if len(package)==1 else "")


class _DirectPage(HTTPRedirectHandler):
    def redirect_request(self,*args):
        return None


def resolve_item(item_id):
    """Accept only a numeric page ID. Never forward pasted URLs, parameters or cookies."""
    if not isinstance(item_id,str) or not re.fullmatch("[1-9][0-9]{0,11}",item_id):
        raise ValueError("请使用立创商城商品详情页链接，或复制商品编号")
    url=f"https://item.szlcsc.com/{item_id}.html"
    request=Request(url,headers={"User-Agent":"Mozilla/5.0","Accept":"text/html"})
    fallback="请在国内商城复制“商品编号”一行，或直接输入 C 编号。"
    try:
        with build_opener(_DirectPage()).open(request,timeout=8) as response:
            raw=response.read(2_000_001)
        if len(raw)>2_000_000:
            raise ValueError("Oversized page")
        page=_ItemPage()
        page.feed(raw.decode("utf-8-sig"))
        page.close()
        return page.product(url)
    except HTTPError as exc:
        exc.close()
        reason={401:"商城要求登录",403:"商城拒绝访问",429:"商城访问频率受限"}.get(exc.code,"商城详情页不可用")
        raise ValueError(reason+"。"+fallback) from exc
    except (OSError,HTTPException) as exc:
        raise ValueError("未能读取商城详情页。"+fallback) from exc
    except (ValueError,RecursionError) as exc:
        raise ValueError("未能核对商品编号和型号。"+fallback) from exc


def product_card(code, expected=None):
    """Retrieve an exact catalog record. Only supplier metadata goes into a package."""
    if not re.fullmatch("C[1-9][0-9]{0,11}",code):
        raise ValueError("请先核对立创编号")
    props={"LCSC URL":domestic_url(code)}
    result=dict(code=code,model="",maker="",category="",props=props,notice="")
    request=Request(f"https://wmsc.lcsc.com/ftps/wm/product/detail?productCode={code}",
                    headers={"User-Agent":"Mozilla/5.0","Accept":"application/json"})
    try:
        with urlopen(request,timeout=8) as response:
            raw=response.read(2_000_001)
        detail=json.loads(raw) if len(raw)<=2_000_000 else {}
    except (URLError,OSError,ValueError,HTTPException,RecursionError):
        result["notice"]="商城资料暂时不可用，可从 LCSC URL 查看"
        return result
    item=detail.get("result") if isinstance(detail,dict) else None
    model=text(item.get("productModel")) if isinstance(item,dict) else ""
    if not model or item.get("productCode")!=code or (expected and model.casefold()!=text(expected).casefold()):
        result["notice"]="商城未返回匹配的规格，可从 LCSC URL 查看"
        return result
    result.update(model=model,maker=text(item.get("brandNameEn") or item.get("brandName")),
                  category=text(item.get("catalogName")))
    product_id=text(item.get("productId"))
    if re.fullmatch("[1-9][0-9]*",product_id):
        props["LCSC URL"]=f"https://item.szlcsc.com/{product_id}.html"
    pdf=text(item.get("pdfUrl"))
    if valid_lcsc_url(pdf):
        props["Datasheet"]=pdf
    if package:=text(item.get("encapStandard")):
        props["Package"]=package
    rows=item.get("paramVOList")
    ambiguous=set()
    for row in rows if isinstance(rows,list) else ():
        if not isinstance(row,dict):
            continue
        name=text(row.get("paramNameEn") or row.get("paramName"))
        value=text(row.get("paramValueEn") or row.get("paramValue"))
        if name and len(name)<=250 and value and value!="-":
            key="Spec "+name
            if key not in ambiguous and props.setdefault(key,value)!=value:
                ambiguous.add(key)
                del props[key]
    if "Datasheet" not in props:
        result["notice"]="商城暂无数据手册链接"
    return result


def catalog_properties(code, model):
    card=product_card(code,model)
    return card["props"],card["notice"]
