"""Solid orthogonal or strictly convex SMD outlines in local mil coordinates."""
import hashlib

from svg_arcs import coordinate as D

MAX_SHAPES=10


def edges(points):
    return zip(points,points[1:]+points[:1])


def extents(points):
    x,y=zip(*points)
    return max(x)-min(x),max(y)-min(y)


def validate(points):
    """Reject touching/crossing edges, non-corners, and an origin outside the copper."""
    if any(x!=u and y!=v for (x,y),(u,v) in edges(points)):
        # Every other vertex and the pad centre must be strictly on the same
        # side of every edge. A local-turn test alone admits star polygons.
        sign=1 if sum(x*v-y*u for (x,y),(u,v) in edges(points))>0 else -1
        for i,((x,y),(u,v)) in enumerate(edges(points)):
            if sign*(x*v-y*u)<=0 or any(
                    sign*((u-x)*(b-y)-(v-y)*(a-x))<=0 for j,(a,b) in enumerate(points)
                    if j not in (i,(i+1)%len(points))):
                raise ValueError("斜边焊盘须为严格凸多边形，且包含焊盘中心")
        return True
    boxes=[]
    inside=False
    for i,((x,y),(u,v)) in enumerate(edges(points)):
        if (x==u)==(y==v) or (points[i-1][0]==x)==(x==u):
            raise ValueError("异形焊盘仅支持水平和垂直边相间的独立轮廓")
        left,right=sorted((x,u))
        low,high=sorted((y,v))
        if left<=0<=right and low<=0<=high:
            raise ValueError("焊盘中心不能在轮廓边上")
        if x==u and x>0 and low<=0<high:
            inside=not inside
        for j,(a,b,c,d) in enumerate(boxes):
            if i-j not in (1,len(points)-1) and left<=b and right>=a and low<=d and high>=c:
                raise ValueError("异形焊盘包含相交或接触的边")
        boxes.append((left,right,low,high))
    if not inside:
        raise ValueError("异形焊盘轮廓不包含焊盘中心")
    return False


def offset(points,delta,diagonal):
    """Intersect adjacent parallel offsets. Reject a cutout or bevel that collapses."""
    if not delta:
        return points
    area=sum(x*v-y*u for (x,y),(u,v) in edges(points))
    step=delta if area>0 else -delta
    result=[]
    if diagonal:
        normals=[]
        for (x,y),(u,v) in edges(points):
            length=((u-x)**2+(v-y)**2).sqrt()
            normals.append(((v-y)/length,(x-u)/length))
        for i,(x,y) in enumerate(points):
            a,b=normals[i-1]
            c,d=normals[i]
            divisor=1+a*c+b*d
            if divisor<D(".5"):
                raise ValueError("焊盘尖角扩展量超过设定开窗的两倍")
            # Only masks are rounded, after the full offset in board axes.
            result.append((round(x+step*(a+c)/divisor,3),round(y+step*(b+d)/divisor,3)))
    else:
        for i,((x,y),(u,v)) in enumerate(edges(points)):
            a,b=points[i-1]
            result.append((x+(step if v>b else -step),y-(step if u>a else -step)))
    for ((x,y),(u,v)),((a,b),(c,d)) in zip(edges(points),edges(result)):
        if (u-x)*(c-a)+(v-y)*(d-b)<=0:
            raise ValueError("异形焊盘开窗扩展后将改变轮廓结构")
    if validate(result)!=diagonal:
        raise ValueError("异形焊盘开窗扩展后轮廓改变")
    return result


def square_outline(f):
    """A 45-degree square is usable only with all four matching source corners."""
    if f[1]!="RECT" or D(f[11])%90==0:
        return f
    x,y,w,h=map(D,f[2:6])
    coords=f[10].split()
    error="旋转方焊盘要求 45° 对角且四个源顶点与标称尺寸相符"
    if D(f[11])%45 or w!=h or w<=0 or len(coords) not in (8,10):
        raise ValueError(error)
    pts=list(zip(map(D,coords[::2]),map(D,coords[1::2])))
    if len(pts)==5:
        if pts[-1]!=pts[0]:
            raise ValueError(error)
        pts.pop()
    radius=w/D(2).sqrt()
    corners=[(x-radius,y),(x+radius,y),(x,y-radius),(x,y+radius)]
    if not all(any(max(abs(a-u),abs(b-v))<=D(".0011") for a,b in pts) for u,v in corners):
        raise ValueError(error)
    # These are absolute board coordinates, not a local shape to rotate again.
    result=f.copy()
    result[1]="POLYGON"
    result[4:6]=map(str,extents(pts))
    result[10]=" ".join(coords[:8]+coords[:2])
    result[11]="0"
    return result


def shape_layers(f):
    if (f[6]!="1" or D(f[9]) or D(f[11])%180 or D(f[13] or "0") or f[14].strip()):
        raise ValueError("异形焊盘仅支持角度为 180° 整数倍、无孔槽的顶层焊盘")
    if not f[17].strip() or not f[18].strip():
        raise ValueError(f"焊盘 {f[8]} 缺少锡膏或阻焊开窗参数，请核对原封装")
    coords=f[10].split()
    if not 10<=len(coords)<=130 or len(coords)%2:
        raise ValueError("异形焊盘轮廓需要 4 至 64 个顶点和闭合点")
    x,y,w,h=map(D,f[2:6])
    points=[((D(u)-x)*10,(y-D(v))*10) for u,v in zip(coords[::2],coords[1::2])]
    if points[-1]!=points[0]:
        raise ValueError("异形焊盘未闭合")
    points.pop()
    width,height=extents(points)
    if max(abs(width-w*10),abs(height-h*10))>D(".011"):
        raise ValueError("异形焊盘顶点与标称宽高不符")
    diagonal=validate(points)
    layers={"TOP":points,"SOLDERMASK_TOP":offset(points,D(f[18])*10,diagonal),
            "PASTEMASK_TOP":offset(points,D(f[17])*10,diagonal)}
    if any(abs(n)>=500 or n!=round(n,3) for layer in layers.values() for p in layer for n in p):
        raise ValueError("异形焊盘超出 500 mil 范围或 0.001 mil 精度")
    return layers


def custom_stack(f,stacks,commands,shapes):
    """16.6 uses the SSM itself for size, even if figureSize is larger."""
    pads=[]
    for layer,pts in shape_layers(f).items():
        contour=tuple(f"{x:.3f}:{y:.3f}" for x,y in pts)
        digest=hashlib.sha256(" ".join(contour).encode()).hexdigest()
        shape="jsh_"+digest[:16]
        if shapes.setdefault(shape,contour)!=contour or len(shapes)>MAX_SHAPES:
            raise ValueError(f"异形焊盘图形冲突或超过单件 {MAX_SHAPES} 种轮廓")
        w,h=extents(pts)
        pads.append(f"""make_axlPadStackPad(?layer "{layer}" ?type 'REGULAR ?figure "{shape}" ?figureSize {w:f}:{h:f})""")
    key=" ".join(pads)
    if key not in stacks:
        name="jlc_"+hashlib.sha256(key.encode()).hexdigest()[:12]
        stacks[key]=name
        commands.extend([f'axlDBCreatePadStack("{name}" nil list({key}) t)',
                         f'axlPadstackToDisk("{name}" "{name}")'])
    return stacks[key]


def verify_contours(expected,actual):
    """Board polygons may start at a different vertex or run in reverse order."""
    if actual.keys()-expected.keys():
        raise ValueError("板上存在未预期的异形焊盘")
    def close(a,b):
        return max(abs(a[0]-b[0]),abs(a[1]-b[1]))<=D(".002")
    for (pin,layer),points in expected.items():
        observed=actual.get((pin,layer),[])
        if len(observed)==len(points) and any(
                all(close(p,observed[(i+direction*j)%len(points)]) for j,p in enumerate(points))
                for i,q in enumerate(observed) if close(points[0],q) for direction in (1,-1)):
            continue
        raise ValueError(f"异形焊盘 {pin} 的 {layer} 轮廓回读不符，已停止写库")
