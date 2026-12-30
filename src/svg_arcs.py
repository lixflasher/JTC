"""Read EasyEDA SVG paths without changing layer-specific geometry rules."""
from decimal import Decimal, InvalidOperation
import re


def coordinate(value):
    """Reject malformed geometry before integer conversion or fixed-point SKILL output."""
    if isinstance(value,str) and (len(value)>64 or "_" in value):
        raise ValueError("图元数值格式异常")
    try:
        number=Decimal(value)
    except (InvalidOperation,TypeError,ValueError) as error:
        raise ValueError("缺少有效的图元数值") from error
    if (not number.is_finite() or not -64<=number.as_tuple().exponent<=8
            or abs(number)>10_000_000):
        raise ValueError("图元数值超出可转换范围")
    return number


D = coordinate


# EasyEDA emits both "M 1 2 A 3 ..." and compact SVG such as "M1,2A3 ...".
# Match at the current position so an unrecognised segment can never disappear.
_NUMBER = r"([+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]{1,2})?)"
_SEP = r"(?:\s*,\s*|\s+|(?=[+-]))"
_MOVE = re.compile(r"\s*[Mm]\s*" + _NUMBER + _SEP + _NUMBER)
_ARC_OP = re.compile(r"\s*([Aa])\s*")
_ARC_REPEAT = re.compile(_SEP)
_ARC_ARGS = re.compile(_SEP.join([_NUMBER, _NUMBER, _NUMBER, "([01])", "([01])", _NUMBER, _NUMBER]))
_LINE = re.compile(r"\s*L\s*" + _NUMBER + _SEP + _NUMBER)
_MORE_POINTS = re.compile(_SEP + _NUMBER + _SEP + _NUMBER)
_ABS_ARC = re.compile(r"\s*A\s*" + _ARC_ARGS.pattern)


def assembly_segments(path):
    """Yield a closed assembly outline as connected straight runs and circular arcs."""
    move = _MOVE.match(path)
    if not move or not move[0].lstrip().startswith("M"):
        raise ValueError("装配轮廓缺少绝对起点 M")
    origin = tuple(map(D, move.groups()))
    points = [origin]
    pos = move.end()
    edges = 0
    while True:
        line = _LINE.match(path, pos)
        if line:
            end = tuple(map(D, line.groups()))
            if end == points[-1]:
                if len(points)==1 and edges and _ABS_ARC.match(path,line.end()):
                    # Some circular outlines repeat the shared point between two arcs.
                    pos=line.end()
                    continue
                raise ValueError("装配轮廓有零长度边")
            points.append(end)
            pos = line.end()
        elif arc := _ABS_ARC.match(path, pos):
            x,y = points[-1]
            rx,ry,_,large,sweep,ex,ey = map(D, arc.groups())
            if rx != ry or rx <= 0 or not 0 < (x-ex)**2+(y-ey)**2 <= 4*rx**2:
                raise ValueError("装配轮廓需要有效圆弧")
            if len(points)>1:
                yield "line", points
            yield "arc", (x,y,ex,ey,rx,large,sweep)
            points = [(ex,ey)]
            pos = arc.end()
        else:
            break
        edges += 1
    if path[pos:].strip() not in ("Z","z") or edges<2:
        raise ValueError("装配轮廓只支持单个闭合的 M、L、A 路径")
    if points[-1] != origin:
        points.append(origin)
    if len(points)>1:
        yield "line", points


def silk_strokes(path):
    """Read an explicit, absolute M/L stroke path, including pen lifts."""
    pos=0
    path=path.rstrip()
    if not path:
        raise ValueError("顶层丝印文字缺少笔画")
    while pos<len(path):
        move=_MOVE.match(path,pos)
        if not move or not move[0].lstrip().startswith("M"):
            raise ValueError("顶层丝印文字仅支持 M、L 笔画")
        points=[tuple(map(D,move.groups()))]
        pos=move.end()
        while line:=_LINE.match(path,pos):
            end=tuple(map(D,line.groups()))
            if end==points[-1]:
                raise ValueError("顶层丝印文字存在零长度边")
            points.append(end)
            pos=line.end()
        if len(points)<2:
            raise ValueError("顶层丝印文字缺少终点")
        yield points


def closed_lines(path, label, *, preserve_end=False):
    """A single absolute, straight-sided contour. Never skip unknown operators."""
    move = _MOVE.match(path)
    if not move or not move[0].lstrip().startswith("M"):
        raise ValueError(f"{label}缺少绝对起点 M")
    points = [tuple(map(D, move.groups()))]
    pos = move.end()
    # SVG permits successive coordinate pairs after either M or L.
    while segment := _LINE.match(path, pos) or _MORE_POINTS.match(path,pos):
        points.append(tuple(map(D, segment.groups())))
        pos = segment.end()
    if path[pos:].strip() not in ("Z", "z"):
        raise ValueError(f"{label}仅支持 M、L、Z 闭合直线轮廓")
    explicit=points[0]==points[-1]
    if not explicit:
        points.append(points[0])
    edges = list(zip(points, points[1:]))
    if (len(edges) < 3 or any(a == b for a,b in edges)
            or not sum(x*v-y*u for (x,y),(u,v) in edges)):
        raise ValueError(f"{label}存在零长度边或零面积")
    # Old assembly/paste commands included the final Z even after an explicit
    # return to the start. Keep their exact command stream and library identity.
    return points+points[:1] if explicit and preserve_end else points


def filled_circle(path):
    """Two exact semicircles with one sweep direction describe a single filled disc."""
    path=path.rstrip()
    error="实心圆丝印需要闭合、同向且等半径的两个半圆"
    if not path.endswith(("z","Z")):
        raise ValueError(error)
    try:
        first,second=arc_segments(path[:-1],"实心圆丝印")
    except ValueError as exc:
        raise ValueError(error) from exc
    x,y,u,v,r,ry,_,_,sweep=first
    if (not r==ry==second[4]==second[5] or r<=0 or second[2:4]!=(x,y)
            or second[-1]!=sweep or (u-x)**2+(v-y)**2!=4*r*r):
        raise ValueError(error)
    return (x+u)/2,(y+v)/2,r


def arc_segments(path, label):
    """Yield absolute elliptical segments, preserving SVG large-arc and sweep flags."""
    path = path.rstrip()
    move = _MOVE.match(path)
    if not move:
        raise ValueError(f"{label}缺少有效起点 M")
    x, y = map(D, move.groups())
    pos = move.end()
    command = None
    while True:
        op = _ARC_OP.match(path, pos)
        if op:
            command = op[1]
            pos = op.end()
        elif command:  # SVG may repeat arguments without repeating the command.
            sep = _ARC_REPEAT.match(path, pos)
            if not sep:
                raise ValueError(f"{label}在第 {pos+1} 个字符处缺少分隔符")
            pos = sep.end()
        else:
            raise ValueError(f"{label}缺少 A 或 a 指令")
        args = _ARC_ARGS.match(path, pos)
        if not args:
            raise ValueError(f"{label}在第 {pos+1} 个字符处参数无效，需半径、旋转角、两个 0/1 标志和终点")
        rx, ry, rotation, large, sweep, ex, ey = map(D, args.groups())
        if command == "a":
            ex, ey = x + ex, y + ey
        yield x, y, ex, ey, rx, ry, rotation, large, sweep
        x, y = ex, ey
        pos = args.end()
        if pos == len(path):
            return
