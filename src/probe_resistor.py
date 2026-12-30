"""Build a stage-A Capture XML fixture from the downloaded C25804 symbol."""
import argparse
import json
import xml.etree.ElementTree as ET
from pathlib import Path


# Capture 16.6 XML uses 0 for solid and 1 for a transparent outline.
OUTLINE_FILL = 1


def node(parent, tag, **fields):
    child = ET.SubElement(parent, tag)
    ET.SubElement(child, "Defn", {k: str(v) for k, v in fields.items()})
    return child


def build(source):
    part = source["result"]
    symbol = part["dataStr"]
    params = symbol["head"]["c_para"]
    if params["Supplier Part"] != "C25804":
        raise ValueError("This verification fixture requires C25804")
    pins, rectangles = [], []
    for shape in symbol["shape"]:
        fields = shape.split("~")
        if fields[0] == "P":
            header, _, path, label, number, dot, clock = shape.split("^^")
            header = header.split("~")
            pins.append((header, label.split("~"), number.split("~")))
            if dot.split("~")[0] != "0" or clock.split("~")[0] != "0":
                raise ValueError("Unexpected pin marker in resistor sample")
            if path.split("~")[0].split()[-1] not in ("h10", "h-10"):
                raise ValueError("Unexpected pin geometry")
        elif fields[0] == "R":
            rectangles.append(fields)
        else:
            raise ValueError(f"Unexpected sample geometry: {fields[0]}")
    if len(rectangles) != 1 or len(pins) != 2:
        raise ValueError("Expected a two-terminal rectangular resistor")
    rect = rectangles[0]
    x, y, w, h = map(int, (rect[1], rect[2], rect[5], rect[6]))
    root = ET.Element("Lib")
    ET.SubElement(root, "Defn", name="JLC_Library")
    package = node(root, "Package", name="JLC_C25804", refdesPrefix="R",
                   alphabeticNumbering=2, isHomogeneous=1, pcbFootprint="JLC_R0603_PROBE", pcbLib="")
    unit = node(package, "LibPart")
    view = node(unit, "NormalView", suffix=".Normal")
    for key, value in (("LCSC", params["Supplier Part"]), ("Manufacturer", params["Manufacturer"]),
                       ("MPN", params["Manufacturer Part"]), ("Value", params["Value"])):
        node(view, "SymbolUserProp", name=key, val=value)
    node(view, "PartValue", name=params["Value"])
    node(view, "Reference", name="R")
    node(view, "IsPinNamesVisible", val=0)
    node(view, "IsPinNumbersVisible", val=0)
    node(view, "SymbolBBox", x1=x, y1=y, x2=x+w, y2=y+h)
    node(view, "Rect", x1=x, y1=y, x2=x+w, y2=y+h,
         fillStyle=OUTLINE_FILL, hatchStyle=0, lineStyle=0, lineWidth=0)
    mapping = node(unit, "PhysicalPart")
    for i, (pin, label, number) in enumerate(pins):
        hot_x, hot_y = int(pin[4]), int(pin[5])
        if hot_x % 10 or hot_y % 10 or pin[3] != number[4]:
            raise ValueError("Unexpected endpoint or pin number")
        body_x = x if hot_x < x else x+w
        p = node(view, "SymbolPinScalar", name=label[4], position=i, type=4, visible=1,
                 hotptX=hot_x, hotptY=hot_y, startX=body_x, startY=hot_y)
        node(p, "IsLong", val=0)
        node(p, "IsNumberVisible", val=0)
        node(mapping, "PinNumber", number=pin[3], position=i)
    return ET.ElementTree(root)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sample", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    tree = build(json.loads(args.sample.read_text(encoding="utf-8-sig")))
    ET.indent(tree)
    with args.output.open("xb") as stream:
        tree.write(stream, encoding="utf-8", xml_declaration=True)
