"""Convert single-unit EasyEDA symbols to Capture Library XML."""
import math
import re
import xml.etree.ElementTree as ET
from probe_resistor import OUTLINE_FILL, node
from svg_arcs import arc_segments, closed_lines, coordinate as D


class PinMapError(ValueError):
    """The electrical pin numbers differ from the PCB pad numbers."""
    def __init__(self,numbers,pads):
        def ordered(values):
            return sorted(values,key=lambda s:(len(s),s))
        self.pcb_only=ordered(pads-numbers)
        details=[]
        for label,values in (("仅原理图有",ordered(numbers-pads)),("仅 PCB 有",self.pcb_only)):
            if values:
                names=[s if re.fullmatch("[A-Za-z0-9]{1,12}",s) else "?" for s in values[:12]]
                details.append(label+" "+"、".join(names)+(f" 等 {len(values)} 个" if len(values)>12 else ""))
        super().__init__("，".join(details)+"。未推测脚号映射")


def arc_lines(center,radii,start,end,sweep,xy,scale):
    """Approximate only symbol artwork when integer Capture ellipse rays would miss a junction."""
    cx,cy=center
    rx,ry=radii
    def angle(point):
        return math.atan2((point[1]-cy)/ry,(point[0]-cx)/rx)
    origin=angle(start)
    direction=1 if sweep else -1
    span=(direction*(angle(end)-origin))%math.tau
    radius=float(max(rx,ry)*scale)
    if not 0<radius<=10000 or span<=0:
        raise ValueError("符号弧线超出支持的尺寸")
    # Before Capture grid rounding, cap the chord sagitta at 0.2 units.
    step=2*math.acos(1-min(.2/radius,1))
    n=max(2,math.ceil(span/step))
    if n>256:
        raise ValueError("符号弧线分段数过多")
    offsets=[span*i/n for i in range(1,n)]
    # Include all crossed axis extrema (e.g. a capacitor plate touching a pin).
    for i in range(4):
        turn=(direction*(i*math.pi/2-origin))%math.tau
        if 0<turn<span:
            offsets.append(turn)
    points=[xy(*start)]
    for turn in sorted(offsets):
        a=origin+direction*turn
        point=xy(cx+rx*D(str(math.cos(a))),cy+ry*D(str(math.sin(a))))
        if point!=points[-1]:
            points.append(point)
    if points[-1]!=xy(*end):
        points.append(xy(*end))
    if len(set(points))!=len(points) or len(points)<3:
        raise ValueError("符号弧线取整后无法保持轮廓")
    return points


def symbol_arc(segment, xy, scale):
    """Return a native Capture arc when representable, otherwise a checked run of lines."""
    x, y, ex, ey, rx, ry, rotation, large, sweep = segment
    if min(rx,ry) <= 0 or (rx != ry and rotation % 90):
        raise ValueError("符号弧线要求正半径和轴对齐的椭圆")
    if rotation % 180:
        rx, ry = ry, rx
    # Solve for the centre in unit-circle coordinates before rounding to the grid.
    u, v = (x-ex)/(2*rx), (y-ey)/(2*ry)
    length2 = u*u + v*v
    if length2<=0 or (length2>1 and (length2.sqrt()-1)*max(rx,ry)*scale>D(".0001")):
        raise ValueError("符号弧线端点重合或超出椭圆直径")
    factor = (max(0,1-length2)/length2).sqrt()
    if large == sweep:
        factor = -factor
    center=((x+ex)/2 + rx*v*factor, (y+ey)/2 - ry*u*factor)
    cx, cy = xy(*center)
    a, b = round(rx*scale), round(ry*scale)
    start, end = xy(x,y), xy(ex,ey)
    if min(a,b)<=0 or start==end:
        raise ValueError("符号弧线取整后半径不足或端点重合")
    if any((px-cx)**2*b*b + (py-cy)**2*a*a != (a*b)**2 for px,py in (start,end)):
        if length2>1:
            raise ValueError("符号弧线端点与直径不符")
        return arc_lines(center,(rx,ry),(x,y),(ex,ey),sweep,xy,scale)
    if sweep:
        start, end = end, start
    return dict(x1=cx-a, y1=cy-b, x2=cx+a, y2=cy+b, startX=start[0], startY=start[1],
                endX=end[0], endY=end[1], lineStyle=0, lineWidth=0)


def join_coil(view):
    """Close only single-unit gaps in a row of half turns between two pin bodies."""
    arcs = view.findall("Arc/Defn")
    pins = view.findall("SymbolPinScalar/Defn")
    if len(pins)!=2 or not arcs or any(view.find(k) is not None for k in ("Line","Rect","Ellipse","CommentText")):
        return
    y = pins[0].get("startY")
    if (any(p.get("startY")!=y or p.get("hotptY")!=y for p in pins)
            or any(a.get("startY")!=y or a.get("endY")!=y or
                   {a.get("startX"),a.get("endX")}!={a.get("x1"),a.get("x2")} for a in arcs)):
        return
    left, right = sorted(int(p.get("startX")) for p in pins)
    turns = sorted((int(a.get("x1")), int(a.get("x2"))) for a in arcs)
    for x1,x2 in zip([left]+[end for _,end in turns], [start for start,_ in turns]+[right]):
        if x2-x1 not in (0,1):
            raise ValueError("线圈弧线重叠或间隙超过一个 Capture 坐标单位，请核对源符号")
        if x2>x1:
            node(view,"Line",x1=x1,y1=y,x2=x2,y2=y,lineStyle=0,lineWidth=0)


def draw_polarity(view,pins,xy,scale):
    """Capture has one visibility flag. Render an isolated +/- as two-pin artwork."""
    if len(pins)!=2 or any(view.find(tag) is not None for tag in ("Rect","Ellipse","CommentText","Arc")):
        return False
    labels=[p[3].split("~") for p in pins]
    if sorted(l[0] for l in labels)!=["0","1"]:
        return False
    i=next(i for i,l in enumerate(labels) if l[0]=="1")
    label=labels[i]
    if (len(label)<6 or label[4] not in ("+","-") or label[3]!="0" or label[5]!="start"
            or labels[1-i][4]!=pins[1-i][4].split("~")[4]):
        return False
    pin=view.findall("SymbolPinScalar/Defn")[i]
    bx,by=int(pin.get("startX")),int(pin.get("startY"))
    x,y=xy(label[1],label[2])
    if (int(pin.get("hotptY"))!=by or int(pin.get("hotptX"))>=bx
            or (x,y)!=(bx+3*scale,by+3*scale)):
        return False
    left,right,top,bottom=x,x+4*scale,y-4*scale,y
    bounds=view.find("SymbolBBox/Defn")
    if not (int(bounds.get("x1"))<left<right<int(bounds.get("x2")) and
            int(bounds.get("y1"))<top<bottom<int(bounds.get("y2"))):
        return False
    for segment in view.findall("Line/Defn"):
        x1,y1,x2,y2=(int(segment.get(k)) for k in ("x1","y1","x2","y2"))
        if not (max(x1,x2)<left or min(x1,x2)>right or max(y1,y2)<top or min(y1,y2)>bottom):
            return False
    node(view,"Line",x1=left,y1=y-2*scale,x2=right,y2=y-2*scale,lineStyle=0,lineWidth=0)
    if label[4]=="+":
        node(view,"Line",x1=x+2*scale,y1=top,x2=x+2*scale,y2=bottom,lineStyle=0,lineWidth=0)
    return True


def normalize_view(view):
    # Placed graphics use the body origin. Keep pin hot points on the 10-unit grid.
    bounds = view.find("SymbolBBox/Defn")
    for axis in ("x", "y"):
        low, high = axis+"1", axis+"2"
        offset = int(bounds.get(low)) // 10 * 10
        extent = (int(bounds.get(high)) - offset + 9) // 10 * 10
        bounds.set(low, "0")
        bounds.set(high, str(extent))
        for item in view:
            if item.tag not in ("Line", "Rect", "Ellipse", "Arc", "CommentText", "SymbolPinScalar"):
                continue
            attrs = item.find("Defn")
            for key in (low, high, "loc"+axis.upper(), "hotpt"+axis.upper(), "start"+axis.upper(), "end"+axis.upper()):
                if key in attrs.attrib:
                    attrs.set(key, str(int(attrs.get(key))-offset))
    if view.find("SymbolDisplayProp") is None:
        for name,y in (("Part Reference",-15), ("Value",int(bounds.get("y2"))+5)):
            prop = node(view,"SymbolDisplayProp",name=name,locX=0,locY=y,rotation=0,textJustification=0)
            node(prop,"PropFont",escapement=0,height=-9,italic=0,name="Arial",orientation=0,weight=400,width=4)
            node(prop,"PropColor",val=48)
            node(prop,"PropDispType",val=1)


def space_opposing_labels(view):
    """Reserve a clear gap on simple two-sided boxes, in 10-unit Capture grid steps."""
    rects = view.findall("Rect/Defn")
    visible = view.find("IsPinNamesVisible/Defn")
    if len(view.findall("SymbolPinScalar"))>6:
        return
    if len(rects)!=1 or visible is None or visible.get("val")!="1":
        return
    # Do not move edges on drawings with internal artwork or top/bottom pins.
    if any(view.find(tag) is not None for tag in ("Line","CommentText","Polygon","Arc")):
        return
    rect = rects[0]
    box = view.find("SymbolBBox/Defn")
    left, right = int(rect.get("x1")), int(rect.get("x2"))
    if right<=left or int(box.get("x2"))!=right:
        return
    if any(int(dot.get("x2"))>left+10 for dot in view.findall("Ellipse/Defn")):
        return
    labels = {left:{},right:{}}
    moving = []
    for pin in view.findall("SymbolPinScalar/Defn"):
        x, y = int(pin.get("startX")), int(pin.get("startY"))
        hot = int(pin.get("hotptX"))
        if (x not in labels or int(pin.get("hotptY"))!=y
                or (hot>=left if x==left else hot<=right)):
            return
        labels[x][y] = pin.get("name","")
        if x==right:
            moving.append(pin)
    required = right-left
    for y in labels[left].keys() & labels[right].keys():
        a,b = labels[left][y],labels[right][y]
        if a and b:
            # Allow 8 units per character, 5 at each edge and 30 between names.
            required = max(required,8*(len(a)+len(b))+40)
    if required<=right-left:
        return
    extra = ((required-(right-left)+9)//10)*10
    for obj in (rect,box):
        obj.set("x2",str(right+extra))
    for pin in moving:
        for key in ("hotptX","startX"):
            pin.set(key,str(int(pin.get(key))+extra))


def symbol_package(part, code, footprint):
    data = part["dataStr"]
    if any(obj.get(k) for obj in (part,data,data["head"]) for k in ("subparts","subParts","subPart","subpart")):
        raise ValueError("首版暂不支持多单元符号")
    params = data["head"]["c_para"]
    prefix = params["pre"].rstrip("?")
    pkg = ET.Element("Package")
    ET.SubElement(pkg,"Defn",name="JLC_"+code,refdesPrefix=prefix,alphabeticNumbering="2",
                  isHomogeneous="1",pcbFootprint=footprint,pcbLib="")
    unit=node(pkg,"LibPart")
    view=node(unit,"NormalView",suffix=".Normal")
    physical=node(unit,"PhysicalPart")
    records=data["shape"]
    pins=[r.split("^^") for r in records if r.startswith("P~")]
    if not pins:
        raise ValueError("符号缺少引脚")
    anchors=[tuple(map(D,p[1].split("~"))) for p in pins]
    x0,y0=anchors[0]
    scale=next((s for s in (1,2,4,5,10) if all((x-x0)*s%10==0 and (y-y0)*s%10==0 for x,y in anchors)),None)
    if not scale or len(set(anchors))!=len(anchors):
        raise ValueError("引脚位置重叠或无法整体对齐 Capture 格点")
    def xy(x,y):
        return round((D(x)-x0)*scale),round((D(y)-y0)*scale)
    for name,value in (("LCSC",code),("MPN",params.get("Manufacturer Part") or part["title"]),
                       ("Manufacturer",params.get("Manufacturer","")),("Value",params.get("Value") or part["title"])):
        node(view,"SymbolUserProp",name=name,val=value)
    node(view,"PartValue",name=params.get("Value") or part["title"])
    node(view,"Reference",name=prefix)
    box=[]
    segmented=False
    for record in records:
        f=record.split("~")
        if f[0]=="P":
            continue
        if f[0] in ("R","E"):
            x,y=map(D,f[1:3])
            if f[0]=="R":
                w,h=map(D,f[5:7])
                tag="Rect"
            else:
                rx,ry=map(D,f[3:5])
                x,y,w,h=x-rx,y-ry,2*rx,2*ry
                tag="Ellipse"
            a,b=xy(x,y); c,d=xy(x+w,y+h)
            box.extend([(a,b),(c,d)])
            if a==c or b==d:
                if (a,b)==(c,d) or tag!="Rect" or min(w,h)<=0:
                    raise ValueError("符号轮廓取整后尺寸不足")
                # Thin rectangles are used as the strokes of polarity marks.
                node(view,"Line",x1=a,y1=b,x2=c,y2=d,lineStyle=0,lineWidth=0)
                continue
            # Keep names legible regardless of the source library's background color.
            node(view,tag,x1=a,y1=b,x2=c,y2=d,fillStyle=OUTLINE_FILL,hatchStyle=0,lineStyle=0,lineWidth=0)
        elif f[0]=="A":
            if len(f)<7 or f[5]!="0" or f[6] not in ("none","transparent",""):
                raise ValueError("暂不支持填充或非实线符号弧线")
            for segment in arc_segments(f[1], "符号弧线"):
                arc = symbol_arc(segment, xy, scale)
                if isinstance(arc,list):
                    segmented=True
                    box.extend(arc)
                    for (x1,y1),(x2,y2) in zip(arc,arc[1:]):
                        node(view,"Line",x1=x1,y1=y1,x2=x2,y2=y2,lineStyle=0,lineWidth=0)
                    continue
                node(view, "Arc", **arc)
                box.extend([(arc["x1"],arc["y1"]), (arc["x2"],arc["y2"])])
        elif f[0] in ("PL","PG","PT") and len(f)>=6 and f[4]=="0":
            if f[0]=="PT":
                points = [xy(x,y) for x,y in closed_lines(f[1], "符号路径 PT")]
            else:
                coords = f[1].replace(",", " ").split()
                if len(coords)%2:
                    raise ValueError("符号线段坐标缺少配对值")
                vertices = list(zip(coords[::2],coords[1::2],strict=True))
                if f[0]=="PL" and f[5] not in ("none","transparent","") and (
                        not vertices or tuple(map(D,vertices[0])) != tuple(map(D,vertices[-1]))):
                    raise ValueError("填充折线 PL 未闭合，无法确定符号轮廓")
                points = [xy(x,y) for x,y in vertices]
            if f[0]!="PL" or f[5] not in ("none","transparent",""):
                # Capture 16.6 Line objects share the preview and round-trip path.
                # Close once, dropping only the fill, as for rectangles and ellipses.
                if points and points[-1]==points[0]:
                    points.pop()
                if len(set(points))<3:
                    raise ValueError("符号多边形取整后不足三个顶点")
                points.append(points[0])
                edges = list(zip(points,points[1:]))
                if any(a==b for a,b in edges) or not sum(x*v-y*u for (x,y),(u,v) in edges):
                    raise ValueError("符号多边形取整后存在零长度边或零面积")
            if len(points) < 2:
                raise ValueError("符号折线缺少端点")
            box.extend(points)
            for (x1,y1),(x2,y2) in zip(points,points[1:]):
                node(view,"Line",x1=x1,y1=y1,x2=x2,y2=y2,lineStyle=0,lineWidth=0)
        elif f[0]=="T" and f[4]=="0":
            x,y=xy(f[2],f[3])
            text=node(view,"CommentText",locX=x,locY=y,name=f[12],textJustification=1 if f[10]=="middle" else 0,
                      x1=x,x2=x+max(1,len(f[12]))*5*scale,y1=y,y2=y+10*scale)
            node(text,"TextFont",escapement=0,height=-10*scale,width=0,italic=0,name=f[6] or "Arial",orientation=0,weight=400)
        else:
            raise ValueError("尚未支持的符号图元 "+f[0])
    if segmented:
        node(view,"SymbolUserProp",name="JLC_SYMBOL_REVIEW",val="部分原理图弧线按格点分段，请核对轮廓与极性")
    if not box:
        raise ValueError("缺少符号轮廓")
    node(view,"SymbolBBox",x1=min(x for x,y in box),x2=max(x for x,y in box),y1=min(y for x,y in box),y2=max(y for x,y in box))
    numbers=set()
    name_visibility=set()
    for i,(pin,anchor) in enumerate(zip(pins,anchors)):
        header=pin[0].split("~"); label=pin[3].split("~"); number=pin[4].split("~")
        num=number[4]
        # EasyEDA P.configure.spicePin is simulation order. P.num is the package pin.
        if not num or num in numbers or header[1]!="show":
            raise ValueError("物理引脚编号为空、重复或引脚被隐藏")
        numbers.add(num)
        path=pin[2].split("~")[0]
        match=re.fullmatch(r"M\s*(-?[\d.]+)[ ,]+(-?[\d.]+)\s*([hv])\s*(-?[\d.]+)\s*",path)
        if not match:
            raise ValueError("尚未支持的引脚路径 "+num)
        dx=D(match[4]) if match[3]=="h" else 0
        dy=D(match[4]) if match[3]=="v" else 0
        start=tuple(map(D,match.groups()[:2]))
        end=start[0]+dx,start[1]+dy
        if anchor not in (start,end) or start==end:
            raise ValueError("引脚连接端与引脚线段不匹配 "+num)
        hx,hy=xy(*anchor); bx,by=xy(*(end if anchor==start else start))
        if (hx,hy)==(bx,by):
            raise ValueError("引脚线段取整后长度为零 "+num)
        kind={"":4,"0":4,"1":0,"2":2,"3":1,"4":7}[header[2]]
        if prefix in ("R","C","L"):
            kind=4
        p=node(view,"SymbolPinScalar",name=label[4],position=i,type=kind,visible=1,hotptX=hx,hotptY=hy,startX=bx,startY=by)
        node(p,"IsClock",val=pin[6].split("~")[0])
        node(p,"IsDot",val=pin[5].split("~")[0])
        node(p,"IsNumberVisible",val=number[0])
        node(physical,"PinNumber",number=num,position=i)
        name_visibility.add(label[0])
    if len(name_visibility)!=1:
        if not draw_polarity(view,pins,xy,scale):
            raise ValueError("暂不支持混合引脚名称可见性")
        name_visibility={"0"}
    node(view,"IsPinNamesVisible",val=name_visibility.pop())
    node(view,"IsPinNumbersVisible",val=int(any(p[4].startswith("1~") for p in pins)))
    pads={r.split("~")[8] for r in part["packageDetail"]["dataStr"]["shape"] if r.startswith("PAD~")}
    if numbers!=pads:
        raise PinMapError(numbers,pads)
    # Q is also used for ordinary transistors. Keep the reference prefix intact.
    if prefix=="Q" and sorted(p.get("name","").upper() for p in view.findall("SymbolPinScalar/Defn")) in (
            ["A1","A2","G"],["G","MT1","MT2"]):
        node(view,"SymbolUserProp",name="JLC_GROUP",val="Thyristor")
    if prefix == "L":
        join_coil(view)
    normalize_view(view)
    space_opposing_labels(view)
    return pkg
