"""Small, synthetic spreadsheets. Never open Excel or access a network."""
import io
from pathlib import Path
import sys
import unittest
from zipfile import ZipFile, ZIP_DEFLATED

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"src"))
from xlsx_bom import parse_workbook


HEADER="""<row r="3"><c r="A3" t="s"><v>0</v></c><c r="C3" t="inlineStr"><is>
<r><t>立创</t></r><r><t>编号</t></r></is></c>
<c r="D3" t="inlineStr"><is><t>精度</t></is></c>
<c r="E3" t="inlineStr"><is><t>DNP</t></is></c>
<c r="F3" t="inlineStr"><is><t>丝印</t></is></c></row>"""
PART="""<row r="7"><c r="A7" t="s"><v>1</v></c><c r="C7" t="s"><v>2</v></c>
<c r="D7" s="1"><v>0.01</v></c><c r="E7" t="b"><v>0</v></c>
<c r="F7"><v>104</v></c><c r="G7"><f>1+1</f></c></row>"""


def workbook(rows=HEADER+PART,*,more=False,target="worksheets/sheet2.xml",extra=None):
    # Order, tab ID, relationship ID and worksheet number are independent.
    stream=io.BytesIO()
    with ZipFile(stream,"w",ZIP_DEFLATED) as z:
        def write(path,body):
            z.writestr("xl/"+path,body.encode("utf-8"))
        first='<sheet name="备注" sheetId="5" r:id="r5"/>' if more else ''
        write("workbook.xml",'<workbook xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets>'+
              first+'<sheet name="备选" state="hidden" r:id="r6"/><sheet name="主板" sheetId="1" r:id="r7"/></sheets></workbook>')
        write("_rels/workbook.xml.rels",'<Relationships><Relationship Id="r5" Target="/xl/worksheets/sheet1.xml"/>'+
              f'<Relationship Id="r7" Target="{target}"/></Relationships>')
        write("worksheets/sheet1.xml","<worksheet><sheetData/></worksheet>")
        write("worksheets/sheet2.xml",'<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>'+
              '<row r="1"><c r="A1" t="inlineStr"><is><t>项目清单</t></is></c></row>'+rows+'</sheetData></worksheet>')
        write("sharedStrings.xml","<sst><si><t>位号</t></si><si><t>R2</t></si><si><t>C99</t><rPh><t>IGNORE</t></rPh></si></sst>")
        write("styles.xml",'<styleSheet><numFmts><numFmt numFmtId="165" formatCode="0000"/></numFmts>'+
              '<cellXfs><xf numFmtId="0"/><xf numFmtId="10"/><xf numFmtId="165"/></cellXfs></styleSheet>')
        if extra:
            write(*extra)
    return stream.getvalue()


class SheetTests(unittest.TestCase):
    def test_excel_reference_range_uses_the_same_conflict_check_as_csv(self):
        rows=HEADER+PART.replace('t="s"><v>1</v>', 't="inlineStr"><is><t>R1-R3</t></is>')+(
            '<row r="9"><c r="A9" t="s"><v>1</v></c><c r="C9" t="inlineStr"><is><t>C22</t></is></c></row>')
        a,b=parse_workbook(workbook(rows))["rows"]
        self.assertEqual(a["refs"],"R1, R2, R3")
        self.assertTrue(all("位号冲突 · R2" in row["issue"] for row in [a,b]))

    def test_zero_padded_footprint_is_preserved_only_for_explicit_format(self):
        header=HEADER.replace("丝印","封装")
        padded=PART.replace('<c r="F7"><v>104','<c r="F7" s="2"><v>603')
        self.assertEqual(parse_workbook(workbook(header+padded))["rows"][0]["size"],"0603")
        self.assertFalse(parse_workbook(workbook(header+padded.replace(' s="2"','')))["rows"][0]["size"])

    def test_pick_visible_sheet_keep_excel_rows_and_convert_stored_percent(self):
        content=workbook(more=True)
        self.assertEqual(parse_workbook(content),{"sheets":["备注","主板"]})
        with self.assertRaises(ValueError):
            parse_workbook(content,0)
        with self.assertRaises(ValueError):
            parse_workbook(content,2)
        result=parse_workbook(content,1)
        self.assertEqual(result["sheet"],"主板")
        row,=result["rows"]
        self.assertEqual((row["lines"],row["code"],row["refs"]),([7],"C99","R2"))
        self.assertEqual((row["tolerance"],row["nominal"],row["issue"]),("1%","R:100000",""))

    def test_formula_cache_error_and_hidden_data_cannot_authorize_a_part(self):
        for column,cell,hint in (("C7",'<f>"C99"</f><v>2</v>',"C7"),
                                 ("E7","<f>0</f><v>0</v>","E7")):
            old='<v>2</v>' if column=="C7" else '<v>0</v>'
            rows=HEADER+PART.replace(old,cell)
            bad,=parse_workbook(workbook(rows))["rows"]
            self.assertIn(hint,bad["issue"])
            self.assertFalse(bad["missing"])
        for row in (PART.replace('<row r="7"','<row hidden="1" r="7"'),
                    PART.replace('t="b"><v>0','t="e"><v>#N/A')):
            self.assertTrue(parse_workbook(workbook(HEADER+row))["rows"][0]["issue"])

    def test_skips_and_conflicts_reuse_the_delimited_bom_rules(self):
        data=HEADER+PART+'''<row r="12"><c r="A12" t="s"><v>1</v></c>
        <c r="C12" t="inlineStr"><is><t>C77</t></is></c></row>
        <row r="13"><c r="C13" t="s"><v>2</v></c><c r="E13" t="b"><v>1</v></c></row>'''
        a,b,skip=parse_workbook(workbook(data))["rows"]
        self.assertIn("位号冲突",a["issue"])
        self.assertIn("位号冲突",b["issue"])
        self.assertTrue(skip["skip"])

    def test_reject_invalid_sheet_and_unsafe_container_with_user_message(self):
        for sample in (b"not a spreadsheet",workbook(target="../external.xml"),
                       workbook(target="https://example.invalid/parts.xlsx"),
                       workbook(extra=("vbaProject.bin","data")),
                       workbook(extra=("large.xml"," "*(9*1024*1024))),
                       workbook(HEADER+PART.replace('r="A7"','r="A8"')),
                       workbook(HEADER+PART.replace('r="C7"','r="A7"')),
                       workbook("<!DOCTYPE foo>"+HEADER+PART)):
            with self.assertRaisesRegex(ValueError,"Excel|XLSX"):
                parse_workbook(sample)
