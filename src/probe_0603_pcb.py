"""Stage A: build the qualification footprints with the installed Allegro 16.6 tools."""
import argparse
from collections import Counter
import json
import hashlib
from pathlib import Path
import re
import shutil

from cadence_env import DRA_TEMPLATE, PCB_BUILD, pcb_environment, require_pcb_tools, run_native
from orthogonal_pads import custom_stack, square_outline
from svg_arcs import arc_segments, assembly_segments, closed_lines, coordinate as D, filled_circle, silk_strokes


SAMPLES = {"C25804": ("JLC_R0603_PROBE",2,"R"), "C6186": ("JLC_SOT223_PROBE",4,"U"),
           "C2040": ("JLC_RP2040_PROBE",57,"U")}


def rectangular_outline(fields):
    """Only admit closed outlines following all four edges within 0.011 mil."""
    coords = list(map(D, fields[10].split()))
    points = list(zip(coords[::2], coords[1::2], strict=True))
    if len(points)<5 or points[0]!=points[-1] or D(fields[11])%180:
        return False
    x,y,w,h = map(D,fields[2:6])
    eps=D("0.0011")
    if min(w,h)<100*eps:
        return False
    area=perimeter=D(0)
    for (a,b),(c,d) in zip(points,points[1:]):
        on_x=any(max(abs(a-e),abs(c-e))<=eps for e in (x-w/2,x+w/2))
        on_y=any(max(abs(b-e),abs(d-e))<=eps for e in (y-h/2,y+h/2))
        if not (on_x or on_y) or abs(a-x)>w/2+eps or abs(b-y)>h/2+eps:
            return False
        area+=a*d-b*c
        perimeter+=abs(a-c)+abs(b-d)
    return abs(abs(area)/2-w*h)<eps*(w+h) and abs(perimeter-2*(w+h))<8*eps


def board_size(f):
    """Pad dimensions are local, but outline and drill endpoints are in PCB axes."""
    w,h=D(f[4]),D(f[5])
    angle=D(f[11])
    if angle%90:
        raise ValueError(f"焊盘 {f[8]} 的角度不是 90° 的整数倍")
    return (h,w) if angle%180 else (w,h)


def pad_geometry(part, *, diagnostic=False):
    """Source top view only. A diagnostic drawing cannot become a padstack or cache entry."""
    result=[]
    vertices=0
    for record in part["packageDetail"]["dataStr"]["shape"]:
        f=record.split("~")
        if f[0]=="PAD":
            if f[6]=="1":
                f=square_outline(f)
            pad=[*(float(D(f[i])) for i in (2,3,4,5,11)), f[8]]
            if diagnostic and (f[6] not in ("1","11") or min(pad[2:4])<=0 or pad[4]%90
                               or (f[6]=="1" and (D(f[9]) or D(f[13] or "0") or f[14].strip()))
                               or not re.fullmatch("[A-Za-z0-9]{1,12}",f[8])):
                raise ValueError("原始焊盘超出只读预览范围")
            if f[6]=="11":
                if diagnostic:
                    drilled_stack(f,{},[])  # Same centred hole, slot and plating checks as compilation.
                pad.extend([f[1],2*float(D(f[9])),float(D(f[13] or "0"))])
            elif f[1] in ("OVAL","ELLIPSE"):
                if diagnostic and f[1]=="ELLIPSE" and pad[2]!=pad[3]:
                    raise ValueError("无法预览椭圆")
                pad.append(f[1])
            elif f[1]=="POLYGON":
                if diagnostic or not rectangular_outline(f):
                    ends=f[10].split()
                    vertices+=len(ends)//2
                    if diagnostic and (len(ends)<8 or len(ends)%2 or vertices>4096):
                        raise ValueError("异形轮廓点数超出只读预览范围")
                    coords=list(map(float,map(D,ends)))
                    pad[4]=0
                    if coords[:2]==coords[-2:]:
                        pad.extend(["POLYGON",0,0,coords[:-2]])
                    elif diagnostic:
                        pad.extend(["POLYLINE",0,0,coords])
                    else:
                        raise ValueError("异形轮廓未闭合")
            elif diagnostic and f[1]!="RECT":
                raise ValueError("无法预览该焊盘形状")
            result.append(pad)
        elif f[0]=="HOLE":
            x,y,r=(float(D(v)) for v in f[1:4])
            if r<=0:
                raise ValueError("孔径无效")
            result.append([x,y,2*r,2*r,0,"","HOLE",2*r,0])
        if diagnostic and len(result)>512:
            raise ValueError("焊盘数量超出只读预览范围")
    return result


class SplitPads(ValueError):
    """Allegro 16.6 footprints need a unique number for every electrical pin."""
    def __init__(self,counts):
        self.repeated={n:k for n,k in counts.items() if k>1}
        labels=[f"{n} 脚对应 {k} 块焊盘" for n,k in self.repeated.items()]
        super().__init__("、".join(labels[:3])+"。请按厂家图纸核对分区和连接，未合并或改号")


class ViaPads(ValueError):
    """Package vias cannot be substituted by mechanical holes."""


def centered_axis(f,vector,dx,dy,tolerance):
    x1,y1,x2,y2=map(D,vector.replace(","," ").split())
    return max(abs((x1+x2)/2-D(f[2])),abs((y1+y2)/2-D(f[3])),
               abs(abs(x2-x1)-dx),abs(abs(y2-y1)-dy))<=D(tolerance)


def drilled_stack(f,stacks,commands):
    mechanical=f[0]=="HOLE"
    slot=""
    if mechanical:
        w=h=diameter=2*D(f[3])*10
        shape,plating,delta="CIRCLE","NON_PLATED",D(0)
    else:
        w,h=(v*10 for v in board_size(f))
        diameter,delta=D(f[9])*20,D(f[18])*10
        length=D(f[13] or "0")*10
        if f[15]!="Y" or min(w,h)<=diameter or D(f[17] or "0")!=0:
            raise ValueError("暂不支持该通孔孔径、角度或镀层")
        plating="PLATED"
        if f[1] in ("OVAL","RECT") and length:
            sx,sy=(length,diameter) if w>h else (diameter,length)
            if (w==h or not diameter<length<max(w,h)
                    or not centered_axis(f,f[14],(sx-diameter)/10,(sy-diameter)/10,".002")):
                raise ValueError("暂不支持偏心或倾斜槽孔")
            slot=f" ?holeType 'OVAL_SLOT ?slotSize {sx:f}:{sy:f}"
        elif length or f[14].strip():
            raise ValueError(f"焊盘 {f[8]} 的孔类型或槽孔数据无效")
        if f[1]=="OVAL":
            if not slot or f[10].strip():
                oval_figure(f)
            shape="OBLONG_X" if w>h else "OBLONG_Y"
        elif f[1]=="RECT" and w!=h:
            outline=f.copy()
            outline[4],outline[5],outline[11]=str(w/10),str(h/10),"0"
            points=f[10].replace(","," ").split()
            if len(points)==8:
                points+=points[:2]
            outline[10]=" ".join(points)
            if not rectangular_outline(outline):
                raise ValueError(f"焊盘 {f[8]} 的通孔矩形轮廓与宽高不符")
            shape="RECTANGLE"
        elif w==h and f[1] in ("ELLIPSE","RECT"):
            shape="CIRCLE" if f[1]=="ELLIPSE" else "SQUARE"
        else:
            raise ValueError("暂不支持该通孔焊盘形状")
    if diameter<=0 or delta<0:
        raise ValueError("孔径或阻焊扩展无效")
    key=(shape,plating,w,h,diameter,slot,delta)
    if key not in stacks:
        name="jlc_"+hashlib.sha256(str(key).encode()).hexdigest()[:12]
        stacks[key]=name
        # 16.6 gives drillDiameter precedence, silently turning a slot into a circle.
        size=slot or f" ?drillDiameter {diameter:f}"
        drill=f"(make_axlPadStackDrill{size} ?plating '{plating})"
        pads=[]
        for layer in ("TOP","DEFAULT INTERNAL","BOTTOM","SOLDERMASK_TOP","SOLDERMASK_BOTTOM"):
            mask=layer.startswith("SOLDERMASK")
            if mechanical and not mask:
                continue
            add=2*delta if mask else 0
            pads.append(f"""make_axlPadStackPad(?layer "{layer}" ?type 'REGULAR ?figure '{shape} ?figureSize {w+add:f}:{h+add:f})""")
        commands.extend([f'axlDBCreatePadStack("{name}" {drill} list({" ".join(pads)}) t)',
                         f'axlPadstackToDisk("{name}" "{name}")'])
    return stacks[key]


def silk_arcs(path):
    """Yield absolute circular segments, preserving SVG large-arc and sweep flags."""
    for x, y, ex, ey, rx, ry, _, large, sweep in arc_segments(path, "顶层丝印圆弧"):
        if rx != ry or rx <= 0:
            raise ValueError("顶层丝印圆弧要求两个半径相等且为正数")
        # Semi-circles with independently rounded endpoints can miss by a
        # fraction of the database grid. Keep both endpoints, only on silk.
        half_chord = ((ex-x)**2 + (ey-y)**2).sqrt()/2
        if not half_chord or half_chord-rx > D("0.00001"):
            raise ValueError("顶层丝印圆弧端点重合或弦长超过直径")
        # Axis rotation has no effect when both radii are equal.
        yield x, y, ex, ey, max(rx,half_chord), large, sweep


def oval_figure(f):
    """Check the source stroke's centre and endpoints against its declared size."""
    w,h=board_size(f)
    if min(w,h) <= 0 or w == h:
        raise ValueError(f"焊盘 {f[8]} 长圆尺寸无效")
    ends = f[10].replace(",", " ").split()
    if len(ends) != 4:
        raise ValueError(f"长圆焊盘 {f[8]} 缺少中心线端点")
    # Same rounding tolerance as rectangular_outline, in 10 mil units.
    if not centered_axis(f,f[10],max(0,w-h),max(0,h-w),".0011"):
        raise ValueError(f"长圆焊盘 {f[8]} 中心线与宽高不一致")
    return "OBLONG_X" if D(f[4]) > D(f[5]) else "OBLONG_Y"


def build_commands(part, *, general=False, shapes=None):
    if shapes is None:
        shapes={}
    params = part["dataStr"]["head"]["c_para"]
    pcb = part["packageDetail"]["dataStr"]
    if general:
        footprint = "JLC_PENDING"
        counts=Counter(r.split("~",9)[8] for r in pcb["shape"] if r.startswith("PAD~"))
        if not all(re.fullmatch("[A-Za-z0-9]{1,12}",n) for n in counts):
            raise ValueError("无效的焊盘编号")
        pin_count=sum(counts.values())
        if len(counts)!=pin_count:
            raise SplitPads(counts)
        vias=sum(r.startswith("VIA~") for r in pcb["shape"])
        if vias:
            raise ViaPads(f"源封装含 {vias} 个过孔。请按厂家图纸核对接地、散热与塞孔工艺")
        prefix = params["pre"].rstrip("?")
        if not re.fullmatch("[A-Za-z]{1,6}", prefix) or not pin_count:
            raise ValueError("无有效位号前缀或焊盘")
    else:
        footprint, pin_count, prefix = SAMPLES[params["Supplier Part"]]
    ox, oy = (D(str(pcb["head"][axis])) for axis in ("x", "y"))
    reach = D(0)

    def point(x, y):
        nonlocal reach
        px,py = (D(x)-ox)*10,(oy-D(y))*10
        reach = max(reach, abs(px), abs(py))
        return f"{px:f}:{py:f}"

    def arc_command(layer, width, segment):
        x,y,ex,ey,radius,large,sweep = segment
        start = f"axlPathStart(list({point(x,y)}))"
        arc = f"axlPathArcRadius({start} {width:f} {point(ex,ey)} {'t' if sweep else 'nil'} {'t' if large else 'nil'} {radius*10:f})"
        return f'axlDBCreatePath({arc} "PACKAGE GEOMETRY/{layer}")'

    def polygon(path):
        contour=closed_lines(path,"封装轮廓",preserve_end=True)
        return "list(" + " ".join(point(x,y) for x,y in contour) + ")"

    commands = ['axlDBChangeDesignUnits("mils" 3)',
                'axlDBChangeDesignExtents(list(-500:-500 500:500))']
    stacks = {}
    pins = set()
    paste = []
    for record in pcb["shape"]:
        f = record.split("~")
        if f[0]=="HOLE" and general:
            name=drilled_stack(f,stacks,commands)
            commands.append(f'axlDBCreatePin("{name}" {point(f[1],f[2])} nil 0)')
        elif f[0]=="PAD" and general and f[6]=="11":
            pins.add(f[8])
            name=drilled_stack(f,stacks,commands)
            angle=D(0) if D(f[11])%180 else D(f[11])  # drill and copper already use board axes
            commands.append(f'axlDBCreatePin("{name}" {point(f[2],f[3])} (make_axlPinText ?number "{f[8]}" ?offset 0:0 ?text "1") {angle:f})')
        elif f[0] == "PAD":
            if not re.fullmatch(r"[A-Za-z0-9]{1,12}",f[8]):
                raise ValueError("无效的贴片焊盘编号")
            if f[8] in pins:
                raise ValueError(f"焊盘编号 {f[8]} 重复，请核对脚号对应关系")
            pins.add(f[8])
            if general:
                f=square_outline(f)
            if general and f[1]=="POLYGON":
                if not rectangular_outline(f):
                    name=custom_stack(f,stacks,commands,shapes)
                    commands.append(f'axlDBCreatePin("{name}" {point(f[2],f[3])} (make_axlPinText ?number "{f[8]}" ?offset 0:0 ?text "1") 0)')
                    continue
                f[1]="RECT"
            if f[6]!="1" or D(f[9]) or D(f[13] or "0") or f[14].strip():
                raise ValueError("暂不支持该焊盘形状或层 "+f[1])
            w, h, paste_delta, mask_delta = (D(f[i])*10 for i in (4, 5, 17, 18))
            figure_name=None
            if general and f[1]=="OVAL":
                figure_name=oval_figure(f)
            elif general and f[1]=="ELLIPSE" and w==h:
                figure_name="CIRCLE"
            elif f[1]!="RECT":
                raise ValueError("暂不支持该焊盘形状或层 "+f[1])
            if min(w,h) <= 0 or min(w,h) + 2*mask_delta <= 0:
                raise ValueError(f"焊盘 {f[8]} 铜面或阻焊开口尺寸无效")
            dims = w,h,paste_delta,mask_delta
            size = (figure_name,*dims) if figure_name else dims
            if size not in stacks:
                key = ",".join(format(x.normalize(),'f') for x in dims).encode()
                if figure_name:
                    key = figure_name.encode() + b"," + key
                name = "jlc_"+hashlib.sha256(key).hexdigest()[:12]
                stacks[size] = name
                layers = [("TOP",D(0)),("SOLDERMASK_TOP",mask_delta)]
                if min(w,h) + 2*paste_delta > 0:
                    layers.append(("PASTEMASK_TOP",paste_delta))
                pads = []
                for layer,delta in layers:
                    width,height = w+2*delta,h+2*delta
                    kind = figure_name or ("SQUARE" if width==height else "RECTANGLE")
                    figure = f"'{kind} ?figureSize {width:f}:{height:f}"
                    pads.append(f'make_axlPadStackPad(?layer "{layer}" ?type \'REGULAR ?figure {figure})')
                commands += [f'axlDBCreatePadStack("{name}" nil list({" ".join(pads)}) t)',
                             f'axlPadstackToDisk("{name}" "{name}")']
            angle = D(f[11])
            if angle % 90:
                raise ValueError(f"焊盘 {f[8]} 的角度不是 90° 的整数倍")
            commands.append(f'axlDBCreatePin("{stacks[size]}" {point(f[2],f[3])} (make_axlPinText ?number "{f[8]}" ?offset 0:0 ?text "1") {angle:f})')
        elif f[0] == "SOLIDREGION" and f[1] == "3" and f[4]=="solid":
            if "A" in f[3] or "a" in f[3]:
                x,y,r=filled_circle(f[3])
                circle=f"axlPathStartCircle(list({point(x,y)} {10*r:f}) 0.0)"
                commands.append(f'axlDBCreateShape({circle} t "PACKAGE GEOMETRY/SILKSCREEN_TOP")')
                continue
            contour = closed_lines(f[3], "顶层丝印实心区")
            points = " ".join(point(x,y) for x,y in contour)
            commands.append(f'axlDBCreateShape(axlPathStart(list({points})) t "PACKAGE GEOMETRY/SILKSCREEN_TOP")')
        elif f[0]=="RECT" and len(f)>=10 and f[5]=="3" and f[9]=="none" and not any(f[10:]):
            x,y,w,h,width = (D(f[i]) for i in (1,2,3,4,8))
            if min(w,h,width)<=0:
                raise ValueError("顶层丝印矩形的尺寸或线宽无效")
            points = " ".join(point(a,b) for a,b in ((x,y),(x+w,y),(x+w,y+h),(x,y+h),(x,y)))
            commands.append(f'axlDBCreateLine(list({points}) {10*width:f} "PACKAGE GEOMETRY/SILKSCREEN_TOP")')
        elif f[0] == "SOLIDREGION" and f[1] == "5":
            paste.append(polygon(f[3]))
        elif f[0]=="SOLIDREGION" and f[1] in ("12","99") and "A" in f[3] and f[4]=="solid":
            for kind,segment in assembly_segments(f[3]):
                if kind == "arc":
                    commands.append(arc_command("ASSEMBLY_TOP",D(0),segment))
                else:
                    points = " ".join(point(x,y) for x,y in segment)
                    commands.append(f'axlDBCreateLine(list({points}) 0 "PACKAGE GEOMETRY/ASSEMBLY_TOP")')
        elif f[0] == "SOLIDREGION" and f[1] in ("99","12"):
            points = polygon(f[3])
            commands.append(f'axlDBCreateLine({points} 0 "PACKAGE GEOMETRY/ASSEMBLY_TOP")')
        elif f[0:2]==["TEXT","L"] and len(f)>=12 and f[5:8]==["0","0","3"]:
            width=D(f[4])*10
            if width<=0:
                raise ValueError("顶层丝印文字线宽无效")
            for stroke in silk_strokes(f[11]):
                points=" ".join(point(x,y) for x,y in stroke)
                commands.append(f'axlDBCreateLine(list({points}) {width:f} "PACKAGE GEOMETRY/SILKSCREEN_TOP")')
        elif f[0] == "TRACK" and f[2] == "3":
            coords = f[4].split()
            points = " ".join(point(x,y) for x,y in zip(coords[::2],coords[1::2],strict=True))
            commands.append(f'axlDBCreateLine(list({points}) {D(f[1])*10:f} "PACKAGE GEOMETRY/SILKSCREEN_TOP")')
        elif f[0] == "ARC" and f[2] == "3":
            for segment in silk_arcs(f[4]):
                commands.append(arc_command("SILKSCREEN_TOP",D(f[1])*10,segment))
        elif f[0]=="CIRCLE" and f[5] in ("3","12"):
            layer = "SILKSCREEN_TOP" if f[5]=="3" else "ASSEMBLY_TOP"
            commands.append(f'axlDBCreateCircle(list({point(f[1],f[2])} {10*D(f[3]):f}) {10*D(f[4]):f} "PACKAGE GEOMETRY/{layer}")')
        elif f[0]=="CIRCLE" and f[5]=="100" and any(
                layer.startswith("100~LeadShapeLayer~") for layer in pcb.get("layers",[])):
            continue  # Component lead illustration, separate from drill and copper.
        elif not (f[0] == "SVGNODE" or f[:2] == ["SOLIDREGION","100"] or
                  (f[0] == "CIRCLE" and f[5] == "101")):
            raise ValueError(f"尚未支持的 PCB 图元 {f[0]}")
    if len(pins)!=pin_count or (not general and pin_count==2 and len(paste)!=2):
        raise ValueError("PCB 焊盘或锡膏开窗数量不符合预期")
    for points in paste:
        commands.append(f'axlDBCreateShape(axlPathStart({points}) t "PACKAGE GEOMETRY/PASTEMASK_TOP")')
    # Large connectors and heatsinks can exceed the original +/-500 mil template.
    # Preserve the original command stream and fingerprint for ordinary parts.
    if reach >= 500:
        extent = (int(reach)//500 + 1)*500
        commands[1] = f'axlDBChangeDesignExtents(list(-{extent}:-{extent} {extent}:{extent}))'
    commands += [f'axlDBCreateText("{prefix}*" 0:{50 if pin_count==2 else 220} (make_axlTextOrientation ?textBlock "1" ?justify "center") "REF DES/SILKSCREEN_TOP")',
                 f'axlSaveDesign(?design "{footprint}.dra" ?noMru t ?noConfirm t)']
    if general:
        signature = "\n".join(commands[:-1]).encode()
        footprint = "JLC_"+hashlib.sha256(signature).hexdigest()[:16]
        commands[-1] = commands[-1].replace("JLC_PENDING",footprint)
    return commands,footprint,stacks.values()


def build(sample, directory, *, general=False):
    require_pcb_tools(*PCB_BUILD)
    shapes={}
    commands,footprint,stacks = build_commands(json.loads(sample.read_text(encoding="utf-8-sig"))["result"],
                                               general=general,shapes=shapes)
    directory = directory.resolve()
    directory.mkdir(parents=True, exist_ok=False)
    env = pcb_environment(directory)
    root = Path(env["CDSROOT"])
    shutil.copyfile(root/DRA_TEMPLATE,directory/"blank.dra")
    def invoke(exe,args,tag=""):
        path=directory/f"{tag}{exe}.log"
        status,log=run_native([root/f"tools/pcb/bin/{exe}.exe",*args],env=env,cwd=directory,log=path)
        if status or re.search(rb"(?:^|\n)(?:E-|\*Error\*|ERROR\(|nil\s*(?:\n|$))",log):
            raise RuntimeError(f"生成 PCB 文件失败，{exe} 退出码 {status}，请查看 {path.name}")

    def draw(lines,tag=""):
        script=directory/(tag+"build.scr")
        paths="set padpath = .\nset psmpath = .\n" if shapes else ""
        script.write_text(paths+"\n".join("skill "+c for c in lines)+"\nexit\n",encoding="ascii")
        invoke("allegro",["-safe","-nograph","-product","Allegro_performance","-s",script.name,"blank.dra"],tag)

    def compile_drawings(names,*,shape):
        for name in names:
            path=directory/(name+".dra")
            if not path.is_file() or not path.stat().st_size:
                raise RuntimeError(f"Cadence 未生成完整图纸 {path.name}，请检查生成日志")
        for name in names:
            out=name+(".ssm" if shape else ".psm")
            invoke("create_sym",["-s" if shape else "-p",name+".dra",out],name+"-" if shape else "")
            if not (directory/out).is_file() or not (directory/out).stat().st_size:
                raise RuntimeError(f"Cadence 未生成完整文件 {out}")

    if shapes:
        # Only edit the disposable blank. Saving invalidates DBIDs, so re-query
        # the sole shape before clearing it and stop the chain on any failure.
        lines=[*commands[:2],'jtcOk=null(axlDBGetShapes("ETCH/TOP"))']
        for i,(name,pts) in enumerate(shapes.items()):
            if i:
                lines.append('jtcOk=jtcOk && length(axlDBGetShapes("ETCH/TOP"))==1 && '
                             'axlDeleteObject(axlDBGetShapes("ETCH/TOP")) && null(axlDBGetShapes("ETCH/TOP"))')
            contour=" ".join(pts+pts[:1])
            lines.append(f'jtcOk=jtcOk && axlDBCreateShape(axlPathStart(list({contour})) t "ETCH/TOP") && '
                         f'axlSaveDesign(?design "{name}.dra" ?noMru t ?noConfirm t)')
        draw(lines,"shapes-")
        compile_drawings(shapes,shape=True)
    draw(commands)
    compile_drawings([footprint],shape=False)
    for name in stacks:
        if not (directory/(name+".pad")).stat().st_size:
            raise RuntimeError(f"焊盘文件为空 {name}.pad")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("sample",type=Path)
    cli.add_argument("new_output",type=Path)
    args = cli.parse_args()
    build(args.sample,args.new_output)
