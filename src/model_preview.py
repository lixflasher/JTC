"""Read-only EasyEDA mesh preview. No Capture, PCB writes or external OBJ resources."""
from hashlib import sha256
import json
from math import isfinite
import os
from pathlib import Path
import re
import tempfile
from threading import BoundedSemaphore
from urllib.error import URLError
from urllib.request import Request, urlopen

from import_component import build_commands, read_model
from jtc_version import USER_AGENT

ROOT = Path(__file__).resolve().parents[1]
CACHE = ROOT / "outputs" / "model-preview"
MAX_BYTES = 8_000_000
MAX_FACES = 100_000
SLOTS = BoundedSemaphore(2)


def outline(part):
    nodes = []
    for shape in part["packageDetail"]["dataStr"]["shape"]:
        if shape.startswith("SVGNODE~"):
            attrs = json.loads(shape.split("~", 1)[1]).get("attrs", {})
            if attrs.get("c_etype") == "outline3D":
                nodes.append(attrs)
    if not nodes:
        raise ValueError("该料号暂无三维模型，可继续查看二维焊盘")
    if len(nodes) != 1:
        raise ValueError("该封装含多个三维模型，暂不支持组合显示")
    attrs = nodes[0]
    uid = attrs.get("uuid", "")
    if not re.fullmatch("[0-9a-fA-F]{32}", uid):
        raise ValueError("三维模型编号无效")
    dims = [float(attrs[k]) * .254 for k in ("c_width", "c_height")]
    if not all(0 < x < 5000 for x in dims):
        raise ValueError("源模型缺少有效的外形尺寸")
    return dict(uuid=uid, title=str(attrs.get("title", ""))[:120], outline=dims)


def parse_obj(raw):
    """EasyEDA uses one-based triangles and inline newmtl/Kd records."""
    vertices, faces, materials = [], [], {}
    defining = using = None
    low, high = [float("inf")]*3, [-float("inf")]*3
    if len(raw) > MAX_BYTES:
        raise ValueError("三维模型文件过大")
    for line in raw.decode("utf-8-sig").splitlines():
        if len(line) > 4096:
            raise ValueError("模型记录过长")
        fields = line.partition("#")[0].split()
        if not fields:
            continue
        op = fields[0]
        if op == "v":
            xyz = [float(x) for x in fields[1:4]]
            if len(vertices) >= 3*MAX_FACES or len(xyz) != 3 or not all(abs(v)<10000 for v in xyz):
                raise ValueError("模型顶点超出支持范围")
            vertices.extend(xyz)
            for axis, v in enumerate(xyz):
                low[axis] = min(low[axis], v)
                high[axis] = max(high[axis], v)
        elif op == "newmtl":
            defining = fields[1]
        elif op == "Kd":
            rgb = [float(c) for c in fields[1:4]]
            if len(rgb)!=3 or len(materials)>4096 or not all(isfinite(c) for c in rgb):
                raise ValueError("模型颜色无效")
            r,g,b = [round(max(0, min(1,c))*255) for c in rgb]
            materials[defining] = (r<<16) | (g<<8) | b
        elif op == "usemtl":
            using = fields[1]
        elif op == "f":
            if len(fields)!=4 or len(faces)>=4*MAX_FACES:
                raise ValueError("仅支持十万面以内的三角网格")
            indices = [int(f.split("/",1)[0])-1 for f in fields[1:]]
            if min(indices)<0 or max(indices)*3>=len(vertices):
                raise ValueError("三维模型的面索引无效")
            faces.extend((*indices, materials.get(using, 0x9baabd)))
    size = [b-a for a,b in zip(low,high)]
    if not faces or not all(.001 < x < 5000 for x in size):
        raise ValueError("没有可以显示的实体网格")
    return dict(vertices=vertices, faces=faces, size=size,
                center=[(a+b)/2 for a,b in zip(low, high)])


def verified(raw, meta):
    mesh = parse_obj(raw)
    # Standalone local mesh axes may be swapped by a quarter-turn in the footprint.
    dims = sorted(meta["outline"])
    if len(dims)!=2 or any(not 0 < ref < 5000 or abs(actual-ref)>max(.03, ref*.02)
                            for actual,ref in zip(sorted(mesh["size"][:2]),dims)):
        raise ValueError("三维网格与源轮廓尺寸不符，请核对二维封装")
    return dict(mesh, title=meta["title"], uuid=meta["uuid"])


def download(uid):
    req = Request("https://modules.easyeda.com/3dmodel/"+uid,
                  headers={"User-Agent":USER_AGENT})
    with urlopen(req, timeout=15) as response:
        return response.read(MAX_BYTES+1)


def atomic(path, body):
    path.parent.mkdir(exist_ok=True, parents=True)
    out = tempfile.NamedTemporaryFile(dir=path.parent,delete=False)
    tmp = Path(out.name)
    try:
        with out:
            out.write(body)
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def cached(receipt, code, fp):
    if receipt.stat().st_size>4096:
        raise ValueError("缓存索引过大")
    meta = json.loads(receipt.read_bytes())
    key = meta["sha256"]
    if (meta["code"]!=code or meta["fp"]!=fp or not re.fullmatch("[0-9a-f]{64}",key)
            or not re.fullmatch("[0-9a-fA-F]{32}",meta["uuid"])):
        raise ValueError("缓存索引不匹配")
    with (CACHE/(key+".obj")).open("rb") as source:
        raw = source.read(MAX_BYTES+1)
    if sha256(raw).hexdigest()!=key:
        raise ValueError("缓存校验失败")
    return dict(verified(raw,meta), cached=True)


def load(code, fp, sample=None, refresh=False):
    if not re.fullmatch(r"C[1-9][0-9]{0,11}",code) or not re.fullmatch("JLC_[a-f0-9]{16}",fp):
        raise ValueError("无效的料号或封装")
    receipt = CACHE / (code+"-"+fp+".json")
    if not refresh:
        try:
            return cached(receipt,code,fp)
        except (OSError,ValueError,IndexError,TypeError,KeyError,OverflowError):
            pass
    with tempfile.TemporaryDirectory(dir=ROOT/"tmp",prefix="mesh-") as td:
        part = read_model(code,Path(td)/"part.json", None if refresh else sample)
        if build_commands(part,general=True)[1]!=fp:
            raise ValueError("在线封装与本地指纹不同，请先核对封装")
        meta = outline(part)
    raw = download(meta["uuid"])
    mesh = verified(raw,meta)
    key = sha256(raw).hexdigest()
    obj = CACHE / (key+".obj")
    try:
        if not (obj.is_file() and obj.stat().st_size==len(raw) and obj.read_bytes()==raw):
            atomic(obj, raw)
        atomic(receipt,json.dumps(dict(meta,sha256=key,code=code,fp=fp)).encode())
    except OSError:
        return dict(mesh,cached=False,volatile=True)
    return dict(mesh,cached=False)


def request_model(app, data):
    code, fp = data["code"], data["fp"]
    if not SLOTS.acquire(blocking=False):
        raise ValueError("已有模型正在加载，请稍后重试")
    try:
        with app.guard:
            item = next((i for i in app.items if i["code"]==code), None)
            sample = None if item else app.samples.get(code)
            if (not item and not sample) or (item and item["fp"]!=fp):
                raise ValueError("请重新选择当前库或预览队列中的器件")
        return load(code, fp, sample, data.get("refresh") is True)
    except (URLError,TimeoutError,ConnectionError) as exc:
        raise ValueError("模型服务暂时无法连接，请检查网络后重试") from exc
    except (KeyError,IndexError,TypeError,OverflowError,UnicodeError,json.JSONDecodeError) as exc:
        raise ValueError("模型数据格式异常，可继续使用二维预览") from exc
    finally:
        SLOTS.release()
