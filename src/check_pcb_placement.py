"""Place a compiled PSM onto a disposable board, then reopen and verify its physical pins."""
import argparse
import json
from decimal import Decimal as D
from pathlib import Path
import re
import shutil

from cadence_env import BOARD_TEMPLATE, pcb_environment, require_pcb_tools, run_native
from orthogonal_pads import shape_layers, square_outline, verify_contours
from probe_0603_pcb import board_size, rectangular_outline


def land_bounds(f,center):
    """Top copper and masks in board mils, after pin rotation."""
    w,h=(v*10 for v in board_size(f))
    x,y=center
    layers={"ETCH/TOP":D(0),"PIN/SOLDERMASK_TOP":D(f[18])*10}
    if f[6]=="1" and min(w,h)+20*D(f[17])>0:
        layers["PIN/PASTEMASK_TOP"]=D(f[17])*10
    if f[6]=="11":
        layers.update({"ETCH/BOTTOM":D(0),"PIN/SOLDERMASK_BOTTOM":D(f[18])*10})
    return {(f[8],lay):(x-w/2-d,y-h/2-d,x+w/2+d,y+h/2+d) for lay,d in layers.items()}


def verify_lands(expected,lines):
    seen=set()
    for line in lines:
        pin,layer,*coords=line.split()
        key=pin,layer
        actual=list(map(D,coords))
        if (key in seen or key not in expected or len(actual)!=4
                or any(not a.is_finite() or abs(a-b)>D(".002") for a,b in zip(actual,expected[key]))):
            raise ValueError(f"焊盘 {pin} 的 {layer} 开口位置、尺寸或数量不符")
        seen.add(key)
    if seen!=expected.keys():
        pin,layer=next(iter(expected.keys()-seen))
        raise ValueError(f"未读到焊盘 {pin} 的 {layer} 开口")


def read_contours(path):
    contours={}
    for line in path.read_text(encoding="ascii").splitlines():
        pin,layer,*values=line.split()
        key=pin,layer.split("/")[-1]
        if key in contours or len(values)%3 or len(values)<12:
            raise ValueError(f"异形焊盘 {pin} 的 {layer} 轮廓数量或顶点异常")
        coords=list(map(D,values))
        if not all(n.is_finite() for n in coords) or any(coords[2::3]):
            raise ValueError(f"异形焊盘 {pin} 的 {layer} 回读出了曲线或异常坐标")
        contours[key]=list(zip(coords[::3],coords[1::3]))
    return contours


def verify(sample, build, target, *, read_geometry=False):
    part = json.loads(sample.read_text(encoding="utf-8-sig"))["result"]["packageDetail"]["dataStr"]
    ox, oy = (D(str(part["head"][k])) for k in ("x","y"))
    expected = {}
    contours = {}
    lands = {}
    holes = []
    drills = {}
    for row in part["shape"]:
        f = row.split("~")
        if f[0]=="PAD":
            if f[6]=="1":
                f=square_outline(f)
            expected[f[8]] = ((D(f[2])-ox)*10+1000, (oy-D(f[3]))*10+1000)
            if f[1]=="POLYGON" and not rectangular_outline(f):
                x,y=expected[f[8]]
                for layer,points in shape_layers(f).items():
                    contours[f[8],layer]=[(x+u,y+v) for u,v in points]
            else:
                lands.update(land_bounds(f,expected[f[8]]))
            if D(f[9]):
                width=D(f[9])*20
                slot=D(f[13] or "0")*10
                a,b=board_size(f)
                dx,dy=(slot or width,width) if a>b else (width,slot or width)
                drills[f[8]]=(dx,dy,"oval_slot" if slot else "circle_drill","plated")
        elif f[0]=="HOLE":
            holes.append(((D(f[1])-ox)*10+1000,(oy-D(f[2]))*10+1000,D(f[3])*20))
    require_pcb_tools(BOARD_TEMPLATE)
    target = target.resolve()
    target.mkdir(parents=True,exist_ok=False)
    env = pcb_environment(target)
    root = Path(env["CDSROOT"])
    if build.is_file() and build.suffix.lower()==".psm":
        psm, build = build, build.parent
    else:
        psm, = build.glob("*.psm")
    if not re.fullmatch(r"[a-zA-Z0-9_]+",psm.stem):
        raise ValueError("Unexpected test symbol name")
    for file in [psm,*build.glob("*.pad"),*build.glob("*.ssm")]:
        shutil.copyfile(file, target/file.name)
    shutil.copyfile(root/BOARD_TEMPLATE,target/"seed.brd")
    place = ['set psmpath = .','set padpath = .','skill axlDBChangeDesignUnits("mils" 3)',
             f'skill placed=axlDBCreateSymbol(list("{psm.stem}" "package") 1000:1000)',
             'skill when(placed axlSaveDesign(?design "placed.brd" ?noMru t ?noConfirm t))']
    inspect = ['skill report=outfile("pins.txt")',
               f'skill foreach(s axlDBGetDesign()->symbols when(upperCase(s->name)=="{psm.stem.upper()}" foreach(p s->pins fprintf(report "%s %.4f %.4f %.4f %.4f %.4f %s %s\\n" if(p->isMech then "-" else p->number) xCoord(p->xy) yCoord(p->xy) p->definition->drillDiameter p->definition->drillSizeWidth p->definition->drillSizeHeight p->definition->holeType p->definition->plating))))',
               'skill close(report)']
    if lands:
        inspect.extend([
            'skill out=outfile("lands.txt")',
            'skill foreach(s axlDBGetDesign()->symbols foreach(p s->pins unless(p->isMech '
            'foreach(lay list("ETCH/TOP" "PIN/SOLDERMASK_TOP" "PIN/PASTEMASK_TOP" "ETCH/BOTTOM" "PIN/SOLDERMASK_BOTTOM") '
            'pad=axlDBGetPad(p lay "REGULAR") when(pad && pad->figureName!="NULL" && pad->figureName!="SHAPE" '
            'foreach(poly axlPolyFromDB(p ?layer lay ?padType \'REGULAR) '
            'fprintf(out "%s %s %.4f %.4f %.4f %.4f\\n" p->number lay '
            'xCoord(car(poly->bBox)) yCoord(car(poly->bBox)) xCoord(cadr(poly->bBox)) yCoord(cadr(poly->bBox)))))))))',
            'skill close(out)'])
    if contours:
        inspect.extend([
            'skill out=outfile("contours.txt")',
            'skill foreach(s axlDBGetDesign()->symbols foreach(p s->pins '
            'foreach(lay list("ETCH/TOP" "PIN/SOLDERMASK_TOP" "PIN/PASTEMASK_TOP") '
            'pad=axlDBGetPad(p lay "REGULAR") when(pad && pad->figureName=="SHAPE" '
            'foreach(poly axlPolyFromDB(p ?layer lay ?padType \'REGULAR) '
            'fprintf(out "%s %s" p->number lay) '
            'foreach(vertex poly->vertices fprintf(out " %.4f %.4f %.4f" xCoord(car(vertex)) yCoord(car(vertex)) cadr(vertex))) '
            'fprintf(out "\\n"))))))',
            'skill close(out)'])
    if read_geometry:
        inspect.extend([
            'skill out=outfile("geometry.txt")',
            'skill foreach(s axlDBGetDesign()->symbols foreach(p s->children '
            'when(member(p->layer list("PACKAGE GEOMETRY/ASSEMBLY_TOP" "PACKAGE GEOMETRY/SILKSCREEN_TOP")) '
            'fprintf(out "graphic %s %s %L\\n" p->layer p->objType p->bBox))))',
            'skill foreach(s axlDBGetDesign()->symbols foreach(p s->children '
            'when(p->layer=="PACKAGE GEOMETRY/SILKSCREEN_TOP" foreach(g p->segments '
            'when(g->objType=="arc" fprintf(out "arc %L %L %L %L\\n" g->startEnd g->xy g->width g->isClockwise))))))',
            'skill foreach(s axlDBGetDesign()->symbols foreach(p s->pins '
            'foreach(lay list("ETCH/TOP" "PIN/SOLDERMASK_TOP" "PIN/PASTEMASK_TOP") '
            'pad=axlDBGetPad(p lay "REGULAR") when(pad fprintf(out "pad %s %s %L %L\\n" p->number lay pad->figureName pad->bBox)))))',
            'skill close(out)'])
    for name, lines, design in [('place',place,'seed.brd'),('inspect',inspect,'placed.brd')]:
        if not (target/design).is_file():
            raise ValueError(f"Missing {design}")
        script = target/(name+".scr")
        script.write_text("\n".join(lines+["exit",""]),encoding="ascii")
        status,log=run_native([root/"tools/pcb/bin/allegro.exe","-nograph","-safe","-product",
                               "Allegro_performance","-s",script.name,design],cwd=target,env=env,
                              log=target/(name+".log"))
        if status or re.search(rb"(?:^|\n)(?:E-|\*Error\*|ERROR\()",log):
            raise RuntimeError(f"临时试板验证失败，Allegro 退出码 {status}，请查看 {name}.log")
    if lands:
        verify_lands(lands,(target/"lands.txt").read_text(encoding="ascii").splitlines())
    if contours:
        verify_contours(contours,read_contours(target/"contours.txt"))
    actual = {}
    tolerance = D("0.002")
    for row in (target/"pins.txt").read_text().splitlines():
        number,x,y,diameter,w,h,kind,plating = row.split()
        kind,plating=kind.lower(),plating.lower().replace("_","-")
        if kind=="circle_drill":
            w=h=diameter
        if number=="-":
            match=next((hole for hole in holes if max(abs(hole[0]-D(x)),abs(hole[1]-D(y)),
                       abs(hole[2]-D(w)),abs(hole[2]-D(h)))<=tolerance),None)
            if not match or kind!="circle_drill" or plating!="non-plated":
                raise ValueError("定位孔位置、孔径或镀层错误 "+row)
            holes.remove(match)
            continue
        if number in drills:
            width,height,shape,metal=drills[number]
            if (shape,metal)!=(kind,plating) or max(abs(width-D(w)),abs(height-D(h)))>tolerance:
                raise ValueError("通孔/槽孔尺寸或镀层不符 "+row)
        elif D(w) or D(h):
            raise ValueError("贴片焊盘存在钻孔 "+row)
        if number in actual:
            raise ValueError(f"Duplicate pin {number}")
        actual[number] = D(x),D(y)
    if holes:
        raise ValueError("缺少定位孔")
    if actual.keys()!=expected.keys():
        raise ValueError(f"Unexpected pin map: {len(actual)} observed, {len(expected)} expected")
    error = max(abs(a-e) for k in actual for a,e in zip(actual[k],expected[k]))
    if error>D("0.002"):
        raise ValueError(f"Pin position differs by {error} mil")
    print(f"{psm.name}: {len(actual)} pins after board reopen; maximum coordinate error {error} mil")


if __name__ == "__main__":
    p=argparse.ArgumentParser(description=__doc__)
    for name in ("sample","build","new_output"):
        p.add_argument(name,type=Path)
    args=p.parse_args()
    verify(args.sample,args.build,args.new_output)
