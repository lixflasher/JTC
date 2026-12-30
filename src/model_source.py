"""Shared, read-only model acquisition and preflight. No native Cadence dependencies."""
import json
import hashlib
import math
import os
import re
import tempfile
from http.client import HTTPException
from pathlib import Path
from time import monotonic
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from capture_symbol import PinMapError, symbol_package
from jtc_version import USER_AGENT
from probe_0603_pcb import SplitPads, ViaPads, build_commands, pad_geometry
from svg_arcs import coordinate

MAX_BYTES = 16_000_000
HOSTS = ("lceda.cn", "easyeda.com")
CODE = re.compile(r"C[1-9][0-9]{0,11}")
INVALID_XML = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]")
REASONS = {
    "NETWORK": "模型下载中断或超时，请检查网络后重试",
    "SERVICE": "模型服务未正常返回，请稍后重试",
    "TEMPORARY": "模型服务暂时不可用，请稍后重试",
    "ACCESS": "模型服务拒绝访问，请在浏览器检查登录或访问权限",
    "LIMIT": "模型服务限制了请求频率，请稍后重试",
    "NO_MODEL": "未取得此编号的在线模型，请在立创商城核对料号及是否提供符号和封装",
    "RESPONSE": "模型响应格式异常，无法安全读取，请保留料号反馈",
    "SIZE": "模型超过 16 MB 限制",
    "IDENTITY": "模型缺少可核对的立创料号，已停止转换",
    "MISMATCH": "模型中的料号与输入不一致，已阻止错件，请核对 C 编号",
    "CHANGED": "在线封装已变更，保留本地库，请人工核对",
    "STALE": "模型或库状态已变化，请刷新库并重新预检",
    "NO_PCB": "模型缺少 PCB 封装，请核对源器件",
    "NO_SYMBOL": "模型缺少原理图符号，请核对源器件",
    "PCB": "PCB 封装预检失败",
    "SPLIT": "同一脚号有多块焊盘，16.6 封装要求脚号唯一",
    "VIA": "封装内过孔需人工确认，未丢弃或改作机械孔",
    "SYMBOL": "原理图符号预检失败",
    "PINS": "原理图引脚与 PCB 焊盘编号不一致，请核对源模型",
}


class ModelError(ValueError):
    def __init__(self, kind, detail="", *, diagram=None, offline=False):
        self.kind = kind
        self.diagram = diagram
        self.pause_downloads = offline or kind in ("LIMIT","ACCESS")
        super().__init__(f"[{kind}] {REASONS[kind]}" + (f" · {detail}" if detail else ""))


def service_error(status, *, api):
    if status in (401, 403):
        return "ACCESS"
    if status == 429:
        return "LIMIT"
    if status == 404 and api:
        return "NO_MODEL"
    if status in (408, 500, 502, 503, 504):
        return "TEMPORARY"
    return "SERVICE"


def decode_model(code, data):
    if len(data) > MAX_BYTES:
        raise ModelError("SIZE")
    try:
        response = json.loads(data.decode("utf-8-sig"))
    except (ValueError, RecursionError) as exc:
        raise ModelError("RESPONSE") from exc
    if not isinstance(response, dict) or type(response.get("success")) is not bool:
        raise ModelError("RESPONSE")
    if not response["success"]:
        status = response.get("code")
        kind = service_error(int(status) if re.fullmatch(r"[0-9]{3}", str(status)) else None, api=True)
        raise ModelError(kind)
    part = response.get("result")
    if part is None or part == {}:
        raise ModelError("NO_MODEL")
    try:
        symbol = part["dataStr"]
        params = symbol["head"]["c_para"]
        number = params.get("Supplier Part")
        if not isinstance(number, str) or not number.strip():
            raise ModelError("IDENTITY")
        for key in ("lcsc", "szlcsc"):
            item = part.get(key)
            if isinstance(item, dict) and item.get("number") and str(item["number"]).strip().upper() != code:
                raise ModelError("MISMATCH")
        if number.strip().upper() != code:
            raise ModelError("MISMATCH")
        # Only normalize simple scalar attributes. A list of alternatives is ambiguous.
        for key in ("package","Value","Manufacturer","Manufacturer Part"):
            value=params.get(key)
            if value is None:
                params.pop(key,None)
                continue
            if type(value) is int or (type(value) is float and math.isfinite(value)):
                value=params[key]=str(value)
            if not isinstance(value,str) or len(value)>255 or INVALID_XML.search(value):
                raise ModelError("RESPONSE",f"模型属性 {key} 无效")
        title=part.get("title") or params.get("Manufacturer Part")
        if not isinstance(title,str) or not title.strip() or len(title)>255 or INVALID_XML.search(title):
            raise ModelError("RESPONSE","缺少有效的器件名称")
        part["title"]=title
        package = part.get("packageDetail") or {}
        pcb = package.get("dataStr") or {}
        for shape, missing in ((symbol, "NO_SYMBOL"), (pcb, "NO_PCB")):
            rows = shape.get("shape")
            if not rows:
                raise ModelError(missing)
            if (not isinstance(rows,list) or any(not isinstance(row,str) or INVALID_XML.search(row)
                                                 for row in rows)):
                raise ModelError("RESPONSE")
    except (KeyError, AttributeError, TypeError) as exc:
        raise ModelError("RESPONSE") from exc
    return part


class ModelSession:
    """One sequential workbench or CLI run. Never persist network decisions."""
    def __init__(self):
        self.retry_at=0
        self.last_host=""

    def order(self):
        self.last_host=""
        return HOSTS[::-1] if monotonic()<self.retry_at else HOSTS

    def verified(self,host,failures):
        self.last_host=host
        if host==HOSTS[0]:
            self.retry_at=0
        elif failures==["NETWORK"]:
            self.retry_at=monotonic()+60


def fetch(code,*,session=None):
    """One request per endpoint at most. A conflict, denial or limit ends the lookup."""
    if not CODE.fullmatch(code):
        raise ValueError("请输入有效立创 C 编号")
    failures = []
    for host in (session.order() if session else HOSTS):
        req = Request(f"https://{host}/api/products/{code}/components?version=6.4.19.5",
                      headers={"User-Agent":USER_AGENT, "Accept":"application/json"})
        try:
            with urlopen(req, timeout=10) as response:
                data = response.read(MAX_BYTES+1)
            part=decode_model(code,data)
            if session:
                session.verified(host,failures)
            return part,data
        except HTTPError as exc:
            exc.close()
            kind = service_error(exc.code, api=False)
            if kind in ("ACCESS", "LIMIT"):
                raise ModelError(kind) from exc
            if kind != "TEMPORARY" and exc.code != 404:
                raise ModelError("SERVICE") from exc
            failures.append("SERVICE")
        except (URLError, OSError, HTTPException):
            failures.append("NETWORK")
        except ModelError as exc:
            if exc.kind not in ("NO_MODEL", "TEMPORARY"):
                raise
            failures.append("SERVICE" if exc.kind=="TEMPORARY" else exc.kind)
    if all(k=="NETWORK" for k in failures):
        raise ModelError("NETWORK","两个模型来源均未连通",offline=True)
    # One unavailable host and one negative lookup are not conclusive.
    raise ModelError(next((k for k in failures if k != "NO_MODEL"), "NO_MODEL"))


def read_sample(code, sample, expected_digest=None):
    try:
        with Path(sample).open("rb") as stream:
            data = stream.read(MAX_BYTES+1)
    except OSError as exc:
        if expected_digest is not None:
            raise ModelError("STALE") from exc
        raise
    # Check the bytes being consumed, not just the path when the queue started.
    if expected_digest is not None and hashlib.sha256(data).hexdigest()!=expected_digest:
        raise ModelError("STALE")
    return decode_model(code,data),data


def read_model(code, raw, sample=None, *, expected_digest=None, session=None):
    if sample is not None:
        part,data=read_sample(code,sample,expected_digest)
    else:
        if expected_digest is not None:
            raise ModelError("STALE")
        part, data = fetch(code,session=session)
    with tempfile.NamedTemporaryFile(dir=raw.parent, delete=False) as tmp:
        name = Path(tmp.name)
    try:
        name.write_bytes(data)
        os.replace(name, raw)
    finally:
        name.unlink(missing_ok=True)
    return part


SOURCE_ERRORS=(ValueError,LookupError,TypeError,AttributeError,ArithmeticError)


def source_diagram(part,code,**highlights):
    """Only bounded, numeric source geometry. Never expose raw records or nets."""
    try:
        pads=pad_geometry(part,diagnostic=True)
        if not pads:
            return None
        vias=[]
        for record in part["packageDetail"]["dataStr"]["shape"]:
            if record.startswith("VIA~"):
                f=record.split("~")
                x,y,d=map(coordinate,f[1:4])
                if len(vias)>=512 or not 0<coordinate(f[5])<d:
                    return None
                vias.append([float(x),float(y),float(d)])
        return dict(code=code,pads=pads,vias=vias,**highlights)
    except SOURCE_ERRORS:
        return None


def prepare(part, code, *, shapes=None):
    """Use the same native input checks for preview, batch, CLI and publication."""
    stage = "PCB"
    try:
        _, fp, stacks = build_commands(part, general=True, shapes=shapes)
        stage = "SYMBOL"
        pkg = symbol_package(part, code, fp)
    except SplitPads as exc:
        raise ModelError("SPLIT",str(exc),diagram=source_diagram(part,code,repeated=exc.repeated)) from exc
    except ViaPads as exc:
        raise ModelError("VIA",str(exc),diagram=source_diagram(part,code)) from exc
    except PinMapError as exc:
        raise ModelError("PINS",str(exc),diagram=source_diagram(part,code,pcbOnly=exc.pcb_only)) from exc
    except ValueError as exc:
        detail=str(exc)[:140]
        diagram=None
        if stage=="PCB":
            diagram=source_diagram(part,code)
            if diagram:
                # A bad outline should not conceal a second, electrical problem.
                try:
                    symbol_package(part,code,"JLC_PENDING")
                except PinMapError as conflict:
                    diagram["pcbOnly"]=conflict.pcb_only
                    raise ModelError("PINS",str(conflict)+"。"+detail,diagram=diagram) from conflict
                except SOURCE_ERRORS:
                    pass
        raise ModelError(stage,detail,diagram=diagram) from exc
    except (LookupError, TypeError, AttributeError, ArithmeticError) as exc:
        raise ModelError(stage, "源图元字段不完整或数值无效，请保留料号反馈") from exc
    return fp, stacks, pkg
