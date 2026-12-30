"""BOM input and preview-to-import boundaries. No real CAD or network."""
from pathlib import Path
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from bom import parse_bom, nominal, package_size, decode_marking
from test_compatibility import model
import workbench as wb


class BomTests(unittest.TestCase):
    def test_grouped_designators_take_part_in_conflicts_and_marking_checks(self):
        a,b,c,d=parse_bom('Designator,LCSC,Marking,DNP\n"r1 - R4, R4, R7",C11,104,\n'
                          'R3,C12,1003,\nC008~C011,C13,104,\nC009,C14,,yes\nC12,C13,104,')
        self.assertEqual((a["refs"],a["nominal"]),("R1, R2, R3, R4, R7","R:100000"))
        self.assertTrue(all("位号冲突 · R3" in row["issue"] for row in (a,b)))
        self.assertEqual((c["refs"],c["refKind"],c["issue"]),("C008, C009, C010, C011, C12","C",""))
        self.assertEqual(c["nominal"],"C:0.0000001")
        self.assertTrue(d["skip"])

    def test_reference_ranges_preserve_prefixes_and_do_not_guess_malformed_intervals(self):
        row,=parse_bom('位号,立创编号\n"FB9–FB11、USB-C1、U1A、LED1～LED2",C1')
        self.assertEqual(row["refs"],"FB9, FB10, FB11, USB-C1, U1A, LED1, LED2")
        self.assertFalse(row["issue"])
        for sample in ("C5-C1","R9-C12","R02-R5","J2-5","R1-R3-R8","X0-X1000000000","R1~R"):
            with self.subTest(sample=sample):
                bad,good=parse_bom("Designator,LCSC\n"+sample+",C1\nR100,C2")
                self.assertIn("位号范围",bad["issue"])
                self.assertFalse(good["issue"])
        with self.assertRaisesRegex(ValueError,"位号"):
            parse_bom("Designator,LCSC\nR1-R6000,C1\nU1-U6000,C2")

    def test_same_supplier_code_with_conflicting_passive_references_is_blocked(self):
        a,b,c=parse_bom('Designator,LCSC\nR1-R3,C1\nC9,C1\n"R6,L2",C2\n"R4,FB5",C3')
        self.assertTrue(all("位号类别" in row["issue"] for row in (a,b)))
        self.assertFalse(c["issue"])
    def test_all_eia96_indices_and_decimal_multipliers(self):
        from decimal import Decimal
        # Independent check against standard preferred values, not the decoder's formula.
        expected=[100,102,105,107,110,113,115,118,121,124,127,130,133,137,140,143,
                  147,150,154,158,162,165,169,174,178,182,187,191,196,200,205,210,
                  215,221,226,232,237,243,249,255,261,267,274,280,287,294,301,309,
                  316,324,332,340,348,357,365,374,383,392,402,412,422,432,442,453,
                  464,475,487,499,511,523,536,549,562,576,590,604,619,634,649,665,
                  681,698,715,732,750,768,787,806,825,845,866,887,909,931,953,976]
        for i,base in enumerate(expected,1):
            for exp,suffix in enumerate("ZYXABCDEFGH",-3):
                text=f"{i:02d}{suffix}"
                value=Decimal(base).scaleb(exp).normalize()
                self.assertEqual(nominal(decode_marking(text,"R")),f"R:{value:f}",text)

    def test_marking_lookup_has_two_interpretations_but_never_guesses_codes_or_precision(self):
        from bom import lookup_marking
        r,c=lookup_marking(" 104 ")
        self.assertEqual([r["value"],c["value"]],["100 kΩ","100 nF"])
        self.assertEqual(r["series"],["E24","E96"])
        self.assertEqual(r["codes"],["104","1003","01D"])
        self.assertEqual(c["codes"],["104"])
        self.assertEqual(c["series"],[])
        self.assertIn("10 ×",r["rule"])
        self.assertIn("100 ×",lookup_marking("1003")[0]["rule"])
        self.assertIn("01",lookup_marking("01d")[0]["rule"])
        for text in ("1003","01d","0.1MΩ","100k"):
            match,=lookup_marking(text)
            self.assertEqual(match["nominal"],r["nominal"])
            self.assertEqual(match["codes"],r["codes"])
        self.assertEqual(lookup_marking("0.1μF")[0]["nominal"],c["nominal"])
        self.assertEqual(lookup_marking("104 Ω")[0]["value"],"104 Ω")
        self.assertEqual(lookup_marking("4K7")[0]["series"],["E24"])
        self.assertEqual(lookup_marking("4.75kΩ")[0]["series"],["E96"])
        self.assertEqual(lookup_marking("0 Ω")[0]["series"],[])
        self.assertEqual(lookup_marking("12.345kΩ")[0]["codes"],[])
        for text in ("0R2","000","4R7","96H","01Z","1.02Ω","1nF","10.2kΩ","2.7kΩ","4p7F"):
            for match in lookup_marking(text):
                for code in match["codes"]:
                    self.assertEqual(nominal(decode_marking(code,match["nominal"][0])),match["nominal"])
        for bad in ("","R1A","C25804","104K","1.23","0.1","0.1H","01I","001","00D","1"*41):
            self.assertEqual(lookup_marking(bad),[],bad)

    def test_empty_optional_code_with_structured_passives_has_no_invented_ids(self):
        table=('Comment,Designator,Footprint,LCSC Part #（optional）\n'
               '"100nF, 0603, 50V","C1, C2",0603 CAP,\n'
               '"10kΩ,0603,1%",R1,0603 RES,\n'
               'C37208,J3,HDR,\n"10uF, 1206",C5,CAP_1206,\n'
               '"100nF, 0603, 16V",C3,0805,\n"10kΩ,0603,1%",R2,0603,C0')
        cap,res,comment,large,wrong,bad=parse_bom(table)
        self.assertEqual((cap["nominal"],cap["size"],cap["voltage"]),(nominal("100nF"),"0603","50 V"))
        self.assertEqual((res["nominal"],res["tolerance"]),(nominal("10kΩ"),"1%"))
        self.assertEqual(large["size"],"1206")
        self.assertFalse(comment["code"] or comment["mpn"] or comment["nominal"])
        self.assertTrue(all(row["missing"] and not row["code"] and row["issue"] for row in [cap,res,comment,large]))
        self.assertIn("封装",wrong["issue"])
        self.assertFalse(wrong["missing"] or bad["missing"])

    def test_unnumbered_review_requires_named_columns_and_clean_rows(self):
        a,b,c,d=parse_bom("位号,器件值,封装,DNP\nR1,10k,0603,1\nC1,104,0603,\nR3,1k,0603,\nR3,1k,0603,")
        self.assertFalse(a["missing"] or c["missing"] or d["missing"])
        self.assertTrue(b["missing"] and b["candidate"])
        self.assertEqual(b["refKind"],"C")
        item,=parse_bom("Ref,MPN\nU1,EXAMPLE-8")
        self.assertTrue(item["missing"] and not item["code"])
        for suffix in ("(optional)","（选填）","(可选)"):
            row,=parse_bom("LCSC Part #"+suffix+",Ref\nC123,U1")
            self.assertEqual(row["code"],"C123")
        with self.assertRaises(ValueError):
            parse_bom("LCSC Part # (optional),lcsc\nC1,C2")

    def test_ratings_need_units_and_must_agree_across_lines(self):
        text=("LCSC,Ref,Value,封装,额定电压,精度\n"
              "C1,C1,100nF,0603,50 V,±10.0%\nC1,C3,0.1uF,0603,50.00V,+/-10%\n"
              "C2,C2,104,0603,6.3V,\nC2,C4,104,0603,25V,\n"
              "C3,R5,1k,0603,,1%\nC3,R6,1k,0603,,5%\n"
              ",C8,100nF,0603,50,custom")
        a,b,c,d=parse_bom(text)
        self.assertEqual((a["voltage"],a["tolerance"],a["issue"]),("50 V","10%",""))
        self.assertIn("电压",b["issue"])
        self.assertIn("精度",c["issue"])
        self.assertFalse(d["missing"])

    def test_marking_codes_are_not_tolerance_or_package_codes(self):
        for text,want in (("104","100 kΩ"),("1003","100 kΩ"),("01D","100 kΩ"),("01C","10 kΩ"),
                          ("96A","976 Ω"),("01X","10 Ω"),("49Z","0.316 Ω"),("30C","20 kΩ"),
                          ("0","0 Ω"),("000","0 Ω"),("R47","0.47 Ω"),("4R70","4.7 Ω")):
            self.assertEqual(decode_marking(text,"R"),want,text)
        for text,want in (("104","100 nF"),("472","4.7 nF"),("105","1 µF"),("0R2","0.2 pF")):
            self.assertEqual(decode_marking(text,"C"),want,text)
        for text,kind in (("104",""),("04","R"),("104","U"),("104","L"),("01D","C"),
                          ("00A","R"),("97A","R"),("96K","R"),("104K","C"),("109","C"),
                          ("0603","R"),("1003","C"),("000","C"),("1D","R")):
            self.assertFalse(decode_marking(text,kind),text)

    def test_markings_need_a_single_unambiguous_ref_type(self):
        rows=parse_bom("位号,立创编号,标码,Value\nR1,C1,104,100k\nR2,C1,01D,\n"
                       "C3,C2,104,\nR4,C3,1003,10kΩ\nU4,C4,104,\n\"R5, C5\",C5,104,\n"
                       "\"R6, FB6\",C6,104,\n,C7,104,\nR8,C8,104,\nR9,C8,472,")
        self.assertEqual(rows[0]["nominal"],nominal("100kΩ"))
        self.assertFalse(rows[0]["issue"])
        self.assertIn("01D",rows[0]["marking"])
        self.assertEqual(rows[1]["nominal"],nominal("100nF"))
        self.assertIn("标码",rows[2]["issue"])
        for row in rows[3:7]:
            self.assertFalse(row["nominal"] or row["candidate"])
            self.assertIn("未解读",row["marking"])
        self.assertIn("标码",rows[7]["issue"])

    def test_plain_value_suggests_but_does_not_apply_code(self):
        r,c,other,conflict,letter=parse_bom("Designator,LCSC,Value\nR1,C1,104\nC2,C2,104\nU1,C3,104\n"
                                           "R3,C4,104\nR4,C4,103\nR5,C5,01F")
        self.assertFalse(r["nominal"] or c["nominal"] or letter["nominal"])
        self.assertEqual(r["candidate"]["nominal"],nominal("100kΩ"))
        self.assertEqual(c["candidate"]["label"],"100 nF")
        self.assertEqual(letter["candidate"]["label"],"10 MΩ")
        self.assertFalse(other["candidate"] or conflict["candidate"])
        self.assertIn("多种",conflict["marking"])

    def test_nominal_values_compare_units_without_guessing_codes(self):
        for kind,forms in (("R",["4700Ω","4.7 kOhm","4K7","4.700kΩ"]),
                           ("R",["0R","0R0","0.0 OHMS"]),("L",["2.2µH","2200nH","2u2"]),
                           ("C",["100nF","0.1μF","100000pF","0.10uF","100n"])):
            with self.subTest(forms=forms):
                items={nominal(v,kind) for v in forms}
                self.assertEqual(len(items),1)
                self.assertTrue(items.pop().startswith(kind+":"))
        self.assertNotEqual(nominal("1mΩ"),nominal("1MΩ"))
        for bad in ("104","1000","0402","1,000","X7R","1n","4k7/1%","4.7k 1%","=100+1","","0603WAF"):
            self.assertFalse(nominal(bad),bad)

    def test_conservative_package_matching(self):
        for text in ("0603","C0603","R-0603","R_0603_1608Metric","Capacitor_SMD:C_0603_1608Metric"):
            self.assertEqual(package_size(text),"0603",text)
        for text in ("SMT","QFN-16","custom0603","SOT-223","0603Metric","0603/0805","C_0603_1005Metric"):
            self.assertFalse(package_size(text),text)

    def test_grouped_rows_keep_checks_and_do_not_infer_from_notes(self):
        table=("Designator,Value,Footprint,LCSC,Comment,DNF\n"
               "C1,0.1uF,C_0603_1608Metric,C1,part ABC,\n"
               "C2,100nF,C0603,C1,100pF,\n"
               "R1,4K7,0603,C2,,\nR2,1K,0805,C2,,\n"
               "R3,0R,0402,C1,,Yes")
        a,b,c=parse_bom(table)
        self.assertFalse(a["issue"])
        self.assertEqual(a["nominal"],nominal("100nF"))
        self.assertEqual(a["size"],"0603")
        self.assertIn("多个器件值",b["issue"])
        self.assertIn("多个封装",b["issue"])
        self.assertTrue(c["skip"])
        r,=parse_bom("位号,立创编号,阻值,封装\nR1,C123,10kΩ,0805")
        self.assertEqual(r["nominal"],nominal("10K","R"))
        self.assertEqual(r["size"],"0805")
        fallback,=parse_bom("LCSC,Designator,Comment\nC456,R4,22k")
        self.assertEqual(fallback["nominal"],nominal("22kΩ"))

    def test_two_supplier_columns_may_be_empty_or_agree_but_not_disagree(self):
        head="Designator,Footprint,JLCPCB Part #,LCSC Part #\n"
        a,b=parse_bom(head+"C1,C0603,,C123\nC2,C0603,c123,C123\nC3,C0805,C456,")
        self.assertEqual((a["code"],a["lines"],b["code"]),("C123",[2,3],"C456"))
        self.assertFalse(a["issue"] or b["issue"])
        bad=parse_bom(head+"R1,0603,C11,C22\nR2,0603,C11,\nR3,0603,,C22")
        self.assertTrue(all("两列" in row["issue"] for row in bad))

    def test_empty_supplier_columns_and_dnp_conflict_are_not_parts(self):
        rows=parse_bom("LCSC,JLCPCB Part #,DNP\n,,No\nC1,C2,1\nC1,C1,0")
        self.assertTrue(rows[0]["issue"])
        self.assertTrue(rows[1]["skip"])
        self.assertFalse(rows[2]["issue"])

    def test_only_named_column_is_a_supplier_code(self):
        table = '\ufeffDesignator,LCSC Part #,MPN,Notes\r\n"C1,C2",c100,Ab-C,"x,\ny"\r\nC3,C100,ab-c,C123\r\n'
        rows = parse_bom(table)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["code"], "C100")
        self.assertEqual(rows[0]["lines"], [2, 4])
        self.assertEqual(rows[0]["refs"], "C1, C2, C3")
        self.assertEqual(rows[0]["mpn"], "Ab-C")
        self.assertFalse(rows[0]["issue"])

    def test_conflicts_block_both_sides_and_invalid_rows_survive(self):
        a,b,c,d = parse_bom("位号\t立创编号\t制造商料号\nR1\tC1\tA\nr1\tC2\tY\nR2\tC2\tZ\nC3\t\tP\nC4\tC0\tQ")
        for item in (a,b):
            self.assertIn("R1", item["issue"])
        self.assertIn("型号", b["issue"])
        self.assertFalse(c["code"])
        self.assertTrue(c["issue"])
        self.assertFalse(d["code"])
        self.assertIn("C0", d["issue"])

    def test_ambiguous_or_shifted_columns_are_never_guessed(self):
        for text in ("Designator,Value\nC1,C10", "C1,C2\nC3,C4", "LCSC,立创编号\nC1,C1",
                     "LCSC,MPN,型号\nC1,X,Y", "LCSC,MPN\nC1,X,Y", 'LCSC,MPN\nC1,"bad',
                     "LCSC\n\n", "LCSC\nC1\x00", "LCSC\n"+"\n".join("C"+str(n) for n in range(1,102))):
            with self.subTest(text=text[:25]), self.assertRaises(ValueError):
                parse_bom(text)

    def test_semicolon_and_explicit_exclusions(self):
        skip,unknown,ok = parse_bom("JLCPCB Part #;DNP;Ref\nC9;Yes;R1\nC3;?;R2\nC4;0;R1")
        self.assertTrue(skip["skip"])
        self.assertTrue(unknown["issue"])
        self.assertFalse(ok["issue"])
        self.assertEqual(ok["code"],"C4")

    def test_invalid_line_does_not_accidentally_clear_a_valid_conflict(self):
        a,b,c=parse_bom("RefDes,LCSC\nR1,C1\nR1,\nR1,C1\nR2,C2")
        self.assertTrue(a["issue"])
        self.assertTrue(b["issue"])
        self.assertFalse(c["issue"])
        self.assertEqual(a["lines"],[2,4])

    def test_single_column_and_limit(self):
        self.assertEqual(len(parse_bom("立创料号\n"+"\n".join("C"+str(n) for n in range(1,101)))),100)
        self.assertEqual(parse_bom("LCSC Part #\nC1\nC1")[0]["lines"],[2,3])


class PreviewTests(unittest.TestCase):
    def test_pin_numbers_join_by_position_not_name_or_order(self):
        pkg=ET.fromstring("""<Package><LibPart><NormalView>
          <SymbolPinScalar><Defn name="VOUT" position="3" hotptX="0" hotptY="10" startX="0" startY="20"/></SymbolPinScalar>
          <SymbolPinScalar><Defn name="VOUT" position="1" hotptX="30" hotptY="0" startX="30" startY="10"/></SymbolPinScalar>
          </NormalView><PhysicalPart>
          <PinNumber><Defn number="4" position="1"/></PinNumber>
          <PinNumber><Defn number="2" position="3"/></PinNumber>
          </PhysicalPart></LibPart></Package>""")
        self.assertEqual([row[5:] for row in wb.drawing(pkg)],[["VOUT","2"],["VOUT","4"]])
        pkg.find(".//PinNumber/Defn").set("position","3")
        self.assertEqual([row[6] for row in wb.drawing(pkg)],["",""])

    def test_checked_batch_is_bound_to_library_and_previewed_source(self):
        with tempfile.TemporaryDirectory() as tmp, patch.multiple(
                wb, TMP=Path(tmp), CACHE=Path(tmp)/"cache", FAILURES=Path(tmp)/"log"), \
             patch.object(wb,"run",return_value="新增") as publish:
            app = wb.Workbench(Path(tmp)/"test")
            try:
                def read(code,raw,*,session=None):
                    raw.write_bytes(b"original")
                    return model()
                with patch.object(wb,"read_model",side_effect=read) as fetch:
                    item=app.preview("C1")
                    check={"library":str(app.root), "sources":{"C1":item["sourceHash"]}}
                    for codes,wrong in (("C1 C2",check),("C1",{**check,"library":"old"}),("C1",{})):
                        with self.assertRaises(ValueError):
                            app.start(codes,checked=wrong)
                    app.samples["C1"].write_bytes(b"changed")
                    with self.assertRaises(ValueError):
                        app.start("C1",checked=check)
                    publish.assert_not_called()
                    app.samples["C1"].write_bytes(b"original")
                    app.start("C1",checked=check).result(3)
                    self.assertEqual(fetch.call_count,1)
                    self.assertEqual(publish.call_args.kwargs["sample"],app.samples["C1"])
            finally:
                app.close()


if __name__=="__main__":
    unittest.main()
