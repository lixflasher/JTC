"""Synthetic source records only. No CAD installation, web access or local library."""
import sys
from pathlib import Path
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from capture_symbol import symbol_package, symbol_arc
from svg_arcs import arc_segments
from probe_0603_pcb import build_commands, silk_arcs, pad_geometry
from orthogonal_pads import shape_layers, verify_contours
from check_pcb_placement import land_bounds, verify_lands


def model():
    pin = "P~show~0~1~0~0~0^^0~0^^M0,0h10^^0~~~~A^^1~~~~1^^0^^0"
    pad = "PAD~RECT~0~0~2~2~1~~1~0~~0~id~0~~Y~0~0~0.2~0,0"
    return {
        "title": "Example",
        "dataStr": {"head": {"c_para": {"Supplier Part": "C1", "pre": "D?"}},
                    "shape": [pin, "PT~M10,-5L20 0 L10,5 Z~black~1~0~black"]},
        "packageDetail": {"dataStr": {"head": {"x": 0, "y": 0}, "shape": [pad]}},
    }


class Geometry(unittest.TestCase):
    def test_spice_order_is_not_a_physical_pin_number(self):
        from capture_symbol import PinMapError
        part=model()
        pin=part["dataStr"]["shape"][0]
        records=part["dataStr"]["shape"]
        records[0]=pin.replace("P~show~0~1~","P~show~0~13~")
        pkg=symbol_package(part,"C1","JLC_test")
        self.assertEqual(pkg.find(".//PinNumber/Defn").get("number"),"1")
        records[0]=pin.replace("^^1~~~~1","^^1~~~~13")
        with self.assertRaises(PinMapError):
            symbol_package(part,"C1","JLC_test")
        for invalid in (pin.replace("show","hide"),pin.replace("^^1~~~~1","^^1~~~~")):
            records[0]=invalid
            with self.assertRaises(ValueError):
                symbol_package(part,"C1","JLC_test")

    custom="PAD~POLYGON~0~0~6~4~1~~1~0~-3 -2 3 -2 3 2 1 2 1 1 -1 1 -1 2 -3 2 -3 -2~0~id~0~~Y~0~0~0.2~0,0"
    bevel="PAD~POLYGON~0~0~6~4~1~~1~0~-3 -2 3 -2 3 1 2 2 -3 2 -3 -2~180~id~0~~Y~0~-0.1~0.19685"
    diamond="PAD~RECT~0~0~2.8284~2.8284~1~~1~0~-2 0 0 -2 2 0 0 2~45~id~0~~Y~0~0~0.2"

    def test_bevel_keeps_rotation_in_points_and_offsets_normal_to_each_side(self):
        source=self.bevel.split("~")
        layers=shape_layers(source)
        copper=layers["TOP"]
        self.assertEqual(copper,[(-30,20),(30,20),(30,-10),(20,-20),(-30,-20)])
        for k,delta in (("SOLDERMASK_TOP",1.9685),("PASTEMASK_TOP",-1)):
            points=layers[k]
            self.assertAlmostEqual(float(points[2][0]-points[2][1]),40+delta*2**.5,delta=.0011)
            self.assertAlmostEqual(float(points[3][0]-points[3][1]),40+delta*2**.5,delta=.0011)
            self.assertAlmostEqual(float(points[1][1]),20+delta,delta=.00051)
        source[10]="-3 -2 -3 2 2 2 3 1 3 -2 -3 -2"
        for layer,pts in shape_layers(source).items():
            self.assertEqual(pts,layers[layer][:1]+list(reversed(layers[layer][1:])))
        part=model()
        part["packageDetail"]["dataStr"]["shape"]=[self.bevel]
        lines,_,_=build_commands(part,general=True)
        self.assertTrue(next(cmd for cmd in lines if "axlDBCreatePin" in cmd).endswith(" 0)"))
        self.assertEqual(pad_geometry(part)[0][4],0)

    def test_rotated_square_requires_matching_source_vertices(self):
        part=model()
        rows=part["packageDetail"]["dataStr"]["shape"]
        rows[0]=self.diamond
        shapes={}
        lines,_,_=build_commands(part,general=True,shapes=shapes)
        self.assertEqual(len(shapes),2)
        self.assertIn(("-20.000:0.000","0.000:20.000","20.000:0.000","0.000:-20.000"),shapes.values())
        self.assertNotIn("'SQUARE",str(lines))
        pad,=pad_geometry(part)
        self.assertEqual(pad[2:7],[4,4,0,"1","POLYGON"])
        self.assertEqual(pad[9],[-2,0,0,-2,2,0,0,2])
        for bad in [self.diamond.replace("~45~","~44~"),self.diamond.replace("0 -2","0 -1.9"),
                    self.diamond.replace("~2.8284~","~2.8~",1),self.diamond.replace("0 -2 2 0","2 0 0 -2"),
                    self.diamond.replace("0 2~","0 2 -2 1~"),self.diamond.replace("~0~0.2","~~0.2")]:
            rows[0]=bad
            with self.subTest(bad=bad),self.assertRaises(ValueError):
                build_commands(part,general=True)

    def test_diagonal_pad_refuses_collapsed_cutout_star_and_unrepresentable_copper(self):
        for ring in ("-3 -2 3 -2 3 1 2 0 -3 2 -3 -2","-3 -2 2 2 3 -2 -3 1 3 1 -3 -2",
                     "-3 -2 3 -2 3 1.99999 2.99999 2 -3 2 -3 -2",
                     "-3 -2 3 1 3 2 2 1 -3 -2","-3 -2 3 -2 3 1 3 1 2 2 -3 2 -3 -2"):
            source=self.bevel.split("~")
            source[10]=ring
            with self.subTest(ring=ring), self.assertRaises(ValueError):
                shape_layers(source)
        for delta in ("-2","-4",""):
            source=self.bevel.split("~")
            source[17]=delta
            with self.subTest(delta=delta), self.assertRaises(ValueError):
                shape_layers(source)

    def test_custom_pad_has_distinct_mask_outlines_and_stable_names(self):
        part=model()
        part["packageDetail"]["dataStr"]["shape"]=[self.custom]
        shapes={}
        lines,fp,stacks=build_commands(part,general=True,shapes=shapes)
        self.assertEqual(len(list(stacks)),1)
        self.assertEqual(len(shapes),2)
        self.assertIn('?figure "jsh_',"\n".join(lines))
        self.assertEqual(fp,build_commands(part,general=True)[1])
        layers=shape_layers(self.custom.split("~"))
        self.assertEqual(layers["TOP"],layers["PASTEMASK_TOP"])
        self.assertIn((30,-20),layers["TOP"])
        self.assertIn((32,-22),layers["SOLDERMASK_TOP"])
        part["packageDetail"]["dataStr"]["shape"]=[self.custom.replace("~0.2~","~0.3~")]
        self.assertNotEqual(fp,build_commands(part,general=True)[1])

    def test_invalid_custom_paths_cannot_become_rectangles(self):
        bad=[self.custom.replace(" 1 1"," 2 1",1),self.custom.replace(" -3 -2~"," -3 0~"),
             self.custom.replace("~0.2~","~1.1~"),self.custom.replace("~0~id","~90~id"),
             self.custom.replace("~6~4","~5~4"),self.custom.replace("~1~0~-","~1~1~-"),
             self.custom.replace(" 1 1 -1 1"," 1 -3 -1 -3"),
             self.custom.replace(" 1 1 -1 1"," 1 -1 -1 -1")]
        for pad in bad:
            part=model()
            part["packageDetail"]["dataStr"]["shape"]=[pad]
            with self.subTest(pad=pad),self.assertRaises(ValueError):
                build_commands(part,general=True)

    def test_reopened_board_compares_all_edges_not_only_extents(self):
        required={("1",k):v for k,v in shape_layers(self.custom.split("~")).items()}
        actual={k:list(reversed(v[1:]+v[:1])) for k,v in required.items()}
        verify_contours(required,actual)
        for key in required:
            wrong=actual[key][:]
            wrong[2]=(0,0)
            with self.assertRaisesRegex(ValueError,key[1]):
                verify_contours(required,{**actual,key:wrong})
            with self.assertRaisesRegex(ValueError,key[1]):
                verify_contours(required,{k:v for k,v in actual.items() if k!=key})

    def test_two_pin_polarity_keeps_both_names_and_a_visible_marker(self):
        part=model()
        p1="P~show~0~1~0~0~180^^0~0^^M0,0h10^^1~13~3~0~+~start^^0~~~~1^^0^^0"
        p2="P~show~0~2~0~10~180^^0~10^^M0,10h10^^0~13~13~0~2~start^^0~~~~2^^0^^0"
        syms=[p1,p2,"PL~10 -2 20 -2 20 12 10 12 10 -2~black~1~0~none"]
        part["dataStr"]["shape"]=syms
        pads=part["packageDetail"]["dataStr"]["shape"]
        pads.append(pads[0].replace("~~1~","~~2~"))
        pkg=symbol_package(part,"C1","JLC_test")
        self.assertEqual([p.get("name") for p in pkg.findall(".//SymbolPinScalar/Defn")],["+","2"])
        self.assertEqual(pkg.find(".//IsPinNamesVisible/Defn").get("val"),"0")
        self.assertEqual(len(pkg.findall(".//Line")),6)
        for bad in (p1.replace("~+~","~VSS~"),p1.replace("13~3","18~3")):
            syms[0]=bad
            with self.assertRaisesRegex(ValueError,"混合"):
                symbol_package(part,"C1","JLC_test")

    def test_rounded_symbol_ellipse_keeps_endpoints_and_extremum(self):
        # The negative plate meets a horizontal lead at the left extremum.
        part=model()
        part["dataStr"]["shape"][1]="A~M20.222 -7.667 A9 10 0 0 0 19.747 7.193~~black~1~0~none"
        part["dataStr"]["shape"].append("R~4~0~~~0.1~4~black~1~0~black")
        pkg=symbol_package(part,"C1","JLC_123")
        lines=[tuple(int(p.get(k)) for k in ("x1","y1","x2","y2")) for p in pkg.findall(".//Line/Defn")]
        self.assertFalse(pkg.findall(".//Rect"))
        self.assertGreater(len(lines),3)
        self.assertTrue(all(a[2:]==b[:2] for a,b in zip(lines[:-2],lines[1:-1])))
        self.assertEqual(lines[0][:2],(20,2))
        self.assertEqual(lines[-2][2:],(20,17))
        self.assertIn((17,10),[line[:2] for line in lines])
        self.assertEqual(lines[-1],(4,10,4,14))
        self.assertIsNotNone(pkg.find(".//SymbolUserProp/Defn[@name='JLC_SYMBOL_REVIEW']"))

    def test_near_half_turn_is_only_repaired_on_the_capture_grid(self):
        xy=lambda x,y:(round(x),round(y))
        def turn(path):
            seg,=arc_segments(path,"符号弧线")
            return symbol_arc(seg,xy,1)
        self.assertEqual(turn("M0 -0.02 A4 4 0 1 1 8 0.02"), turn("M0 0 A4 4 0 1 1 8 0"))
        for path in ("M0 0 A4 4 0 1 1 8.01 0","M0 0 A2 3 10 0 0 1 1","M1 1A4 4 0 0 0 1.01 1"):
            with self.subTest(path=path), self.assertRaises(ValueError):
                turn(path)

    def test_assembly_round_outline_and_explicit_polarity_strokes(self):
        part=model()
        shapes=part["packageDetail"]["dataStr"]["shape"]
        shapes.extend(["SOLIDREGION~99~~M0 0 A4 4 0 0 1 8 0 L8 0 A4 4 0 0 1 0 0Z~solid",
                       "TEXT~L~1~2~0.6~0~0~3~~4~+~M1 -1L1 3 M-1 1L3 1~~id~~0~"])
        lines=build_commands(part,general=True)[0]
        self.assertEqual(sum("axlPathArcRadius" in cmd and "ASSEMBLY_TOP" in cmd for cmd in lines),2)
        self.assertEqual(sum("axlDBCreateLine" in cmd and "SILKSCREEN_TOP" in cmd for cmd in lines),2)
        self.assertIn("list(10:10 10:-30) 6.0", " ".join(lines))
        for bad in ("M1 1 Q2 2 3 4","M0 0L0 0","M0 0L1 1 M1 1","m0 0l1 0"):
            shapes[-1]="TEXT~L~0~0~0.6~0~0~3~~4~+~"+bad
            with self.subTest(path=bad),self.assertRaises(ValueError):
                build_commands(part,general=True)

    def test_extent_grows_for_large_contour_without_moving_origin(self):
        part = model()
        part["packageDetail"]["dataStr"]["shape"].append("TRACK~1~3~~-61 1 62 1")
        commands = build_commands(part, general=True)[0]
        self.assertIn("list(-1000:-1000 1000:1000)",commands[1])
        self.assertIn("-610:-10 620:-10"," ".join(commands))

    def test_silk_rounding_is_bounded(self):
        radius = list(silk_arcs("M0 0 A3.7996 3.7996 0 0 1 0.0047 7.5992"))[0][4]
        self.assertGreater(float(radius), 3.7996)
        self.assertLess(float(radius), 3.79961)
        with self.assertRaises(ValueError):
            list(silk_arcs("M0 0 A3.7996 3.7996 0 0 1 0.1 7.5992"))

    def test_assembly_contour_and_reject_unknown_segment(self):
        part = model()
        shapes = part["packageDetail"]["dataStr"]["shape"]
        shapes.append("SOLIDREGION~12~~M0 0 L1 0 A1 1 0 0 1 2 1 L0 1 Z~solid")
        commands = build_commands(part, general=True)[0]
        assembly = [c for c in commands if "ASSEMBLY_TOP" in c]
        self.assertEqual(len(assembly), 3)
        self.assertIn("axlPathArcRadius", assembly[1])
        self.assertIn("20:-10", assembly[1])
        self.assertIn("0:0", assembly[-1])
        for bad in ("Q1 1", "A1 2", "A0 0"):
            shapes[-1] = "SOLIDREGION~12~~M0 0 L1 0 "+bad+" 0 0 1 2 1 L0 1 Z~solid"
            with self.assertRaises(ValueError):
                build_commands(part, general=True)

    def test_triangle_is_closed_once_and_unfilled(self):
        part = model()
        for shape in (part["dataStr"]["shape"][1], "PL~10 -5 20 0 10 5 10 -5~black~1~0~black"):
            with self.subTest(shape=shape):
                part["dataStr"]["shape"][1] = shape
                pkg = symbol_package(part, "C1", "JLC_test")
                lines = pkg.findall(".//NormalView/Line/Defn")
                self.assertEqual(len(lines), 3)
                self.assertEqual([int(r.get("x2")) - int(r.get("x1")) for r in lines], [10,-10,0])
                self.assertEqual(pkg.find(".//PinNumber/Defn").get("number"), "1")

    def test_unsupported_paths_fail_closed(self):
        for path in ("M0 0L1 1Z", "M0 0Q2 0 0 3Z", "M0 0L4 0L1 1Z garbage",
                     "M0 0 L0 1L0 2Z", "M0 0L0 1L1 1", "M0 0L0 2L1 1ZZ"):
            part = model()
            part["dataStr"]["shape"][1] = "PT~" + path + "~black~1~0~black"
            with self.subTest(path=path), self.assertRaises(ValueError):
                symbol_package(part, "C1", "JLC_test")

    def test_compact_assembly_has_the_same_edges_and_identity_as_explicit_lines(self):
        part=model()
        rows=part["packageDetail"]["dataStr"]["shape"]
        rows.append("SOLIDREGION~12~~M 0 0 L 1 0 L 1 2 L 0 2 Z~solid")
        original,fp,_=build_commands(part,general=True)
        for outline in ("M0 0 L1 0 1 2 0 2z","M0,0 1,0 1,2 0,2 Z","M0,0L1,0,1,2L0,2Z"):
            rows[-1]="SOLIDREGION~12~~"+outline+"~solid"
            commands,new,_=build_commands(part,general=True)
            self.assertEqual((commands,new),(original,fp))
        for bad in ("M0 0 L1 0 1 2 0Z","M0 0 L1 0 1 2 M2 2Z","M0 0L1 0 1 2 0 2"):
            rows[-1]="SOLIDREGION~12~~"+bad+"~solid"
            with self.assertRaises(ValueError):
                build_commands(part,general=True)

    def test_solid_round_silk_requires_exactly_two_matching_semicircles(self):
        part=model()
        rows=part["packageDetail"]["dataStr"]["shape"]
        outline="M 1 2 A 0.5 0.5 0 1 1 2 2 A 0.5 0.5 0 1 1 1 2 Z"
        rows.append("SOLIDREGION~3~~"+outline+"~solid")
        commands,_,_=build_commands(part,general=True)
        self.assertIn('axlDBCreateShape(axlPathStartCircle(list(15.0:-20 5.0) 0.0) t "PACKAGE GEOMETRY/SILKSCREEN_TOP")',commands)
        for bad in (outline.replace("1 1 1 2 Z","1 0 1 2 Z"),outline.replace("0.5","0.6"),
                    outline.replace("1 2 Z","1 3 Z"),outline.replace("0.5 0.5","0.4 0.5"),
                    outline+" M1 2",outline.rstrip("Z")):
            rows[-1]="SOLIDREGION~3~~"+bad+"~solid"
            with self.subTest(bad=bad),self.assertRaises(ValueError):
                build_commands(part,general=True)

    def test_silk_separate_from_paste_and_copper(self):
        part = model()
        pcb = part["packageDetail"]["dataStr"]
        base, old, stacks = build_commands(part, general=True)
        pcb["shape"] += ["SOLIDREGION~3~~M1 2 L3 4 L1 4 Z~solid~id~~~~0",
                         "RECT~1~2~3~4~3~id~0~0.5~none~~~"]
        commands, fp, new_stacks = build_commands(part, general=True)
        self.assertEqual(list(stacks), list(new_stacks))
        self.assertNotEqual(fp, old)
        self.assertEqual([c for c in commands if c.startswith("axlDBCreatePin")],
                         [c for c in base if c.startswith("axlDBCreatePin")])
        self.assertIn('axlDBCreateShape(axlPathStart(list(10:-20 30:-40 10:-40 10:-20)) t "PACKAGE GEOMETRY/SILKSCREEN_TOP")', commands)
        self.assertIn('axlDBCreateLine(list(10:-20 40:-20 40:-60 10:-60 10:-20) 5.0 "PACKAGE GEOMETRY/SILKSCREEN_TOP")', commands)
        self.assertFalse(any("GEOMETRY/PASTEMASK_TOP" in c for c in commands))

    def test_unknown_silk_and_layers_do_not_disappear(self):
        for shape in ("SOLIDREGION~3~~M0 0L1 1L2 0Z~cutout",
                      "SOLIDREGION~3~~M0 0L0 0L2 0Z~solid",
                      "RECT~1~2~3~4~1~id~0~0.5~none~~~",
                      "RECT~1~2~3~4~3~id~0~0.5~red~~~",
                      "CIRCLE~1~2~3~1~100~id"):
            part = model()
            part["packageDetail"]["dataStr"]["shape"].append(shape)
            with self.subTest(shape=shape), self.assertRaises(ValueError):
                build_commands(part, general=True)

    def test_round_drill_in_oblong_copper_is_not_slot(self):
        part = model()
        pcb = part["packageDetail"]["dataStr"]
        pcb["shape"] = ["PAD~OVAL~0~0~6~8~11~~1~1.5~0 -1 0 1~0~id~0~~Y~0~0~0.2~0,0"]
        commands, _, _ = build_commands(part, general=True)
        text = " ".join(commands)
        self.assertIn("?drillDiameter 30.0", text)
        self.assertIn("'OBLONG_Y", text)
        self.assertNotIn("OVAL_SLOT", text)
        pcb["shape"][0] = pcb["shape"][0].replace("0 -1 0 1","0 -2 0 1")
        with self.assertRaises(ValueError):
            build_commands(part, general=True)

    def test_rotated_long_pad_requires_horizontal_source_stroke(self):
        part=model()
        pads=part["packageDetail"]["dataStr"]["shape"]
        pads[0]="PAD~OVAL~0~0~2~6~1~~1~0~-2 0 2 0~90~id~0~~Y~0~0~0.2"
        text="\n".join(build_commands(part,general=True)[0])
        self.assertIn("'OBLONG_Y",text)
        self.assertIn(' ?text "1") 90)',text)
        for bad in ("0 -2 0 2","-2 1 2 1","-2 0 3 0"):
            copy=model()
            copy["packageDetail"]["dataStr"]["shape"][0]=pads[0].replace("-2 0 2 0",bad)
            with self.assertRaises(ValueError):
                build_commands(copy,general=True)

    def test_round_surface_copper_is_distinct_from_a_square_with_same_size(self):
        part=model()
        pads=part["packageDetail"]["dataStr"]["shape"]
        original=pads[0]
        pads.append(original.replace("RECT","ELLIPSE").replace("~~1~","~~2~"))
        commands,_,stacks=build_commands(part,general=True)
        self.assertEqual(len(set(stacks)),2)
        self.assertEqual("\n".join(commands).count("'CIRCLE"),3)
        for bad in (pads[1].replace("~2~2~1~","~2~3~1~"),original.replace("~id~0~","~id~1~")):
            pads[1]=bad.replace("~~1~","~~2~")
            with self.assertRaises(ValueError):
                build_commands(part,general=True)

    def test_plated_horizontal_slots_normalize_once_in_board_axes(self):
        part=model()
        pads=part["packageDetail"]["dataStr"]["shape"]
        horizontal="PAD~OVAL~0~0~8~4~11~~1~1~-2 0 2 0~0~id~6~-2 0 2 0~Y~0~0~0.2"
        rotated=horizontal.replace("~8~4~","~4~8~").replace("~0~id","~90~id")
        rect=horizontal.replace("OVAL","RECT").replace("~-2 0 2 0~0~id","~-4 -2 4 -2 4 2 -4 2~0~id")
        for record,kind in ((horizontal,"OBLONG_X"),(rotated,"OBLONG_X"),(rect,"RECTANGLE")):
            pads[0]=record
            text="\n".join(build_commands(part,general=True)[0])
            self.assertIn("?slotSize 60:20",text)
            self.assertIn("'"+kind,text)
            self.assertIn(' ?text "1") 0)',text)
        for bad in (rotated.replace("~90~","~45~"),horizontal.replace("~6~-2 0 2 0","~6~0 -2 0 2"),
                    rect.replace("4 -2 4 2","4 -2 3 2"),horizontal.replace("~6~-2 0","~6~-2 1")):
            pads[0]=bad
            with self.assertRaises(ValueError):
                build_commands(part,general=True)

    def test_reopened_board_masks_compare_global_extents_and_suppressed_paste(self):
        pad="PAD~OVAL~0~0~2~6~1~~1~0~-2 0 2 0~90~id~0~~Y~0~-1~0.2".split("~")
        expected=land_bounds(pad,(1000,1000))
        rows=["1 ETCH/TOP 970 990 1030 1010","1 PIN/SOLDERMASK_TOP 968 988 1032 1012"]
        verify_lands(expected,rows)
        for bad in (rows[:1],rows+rows,rows+["1 PIN/PASTEMASK_TOP 970 990 1030 1010"],
                    [rows[0].replace("970 990","990 970"),rows[1]],
                    [rows[0],rows[1].replace("1032","1032.01")],[rows[0].replace("970","NaN"),rows[1]]):
            with self.assertRaises(ValueError):
                verify_lands(expected,bad)


if __name__ == "__main__":
    unittest.main()
