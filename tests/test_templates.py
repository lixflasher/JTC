"""Template eligibility, approval, and publication using local synthetic parts."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"src"))
import import_component as ic
import workbench as wb
from test_compatibility import model
from test_publication import xml_bridge
from model_source import ModelError


def reference(prefix="R"):
    part=model()
    part["dataStr"]["head"]["c_para"].update({"pre":prefix+"?","package":"0603","Value":"old"})
    part["dataStr"]["shape"]=[
        "P~show~0~1~0~0~0^^0~0^^M0,0h10^^0~~~~1^^0~~~~1^^0^^0",
        "P~show~0~2~40~0~180^^40~0^^M40,0h-10^^0~~~~2^^0~~~~2^^0^^0",
    ]+ (["R~10~-4~~~20~8~black~1~0~none"] if prefix=="R" else [
        "PL~10 0 18 0~black~1~0~none","PL~18 -8 18 8~black~1~0~none",
        "PL~22 -8 22 8~black~1~0~none","PL~22 0 30 0~black~1~0~none"])
    part["packageDetail"]["dataStr"]["shape"]=[
        "PAD~RECT~-3~0~3~3~1~~1~0~~0~id~0~~Y~0~0~0.2~0,0",
        "PAD~RECT~3~0~3~3~1~~2~0~~0~id2~0~~Y~0~0~0.2~0,0"]
    return part


def card(prefix="R"):
    r=prefix=="R"
    return dict(code="C2",model="Verified",maker="New maker",notice="",
                category="Chip Resistor - Surface Mount" if r else "Ceramic Capacitors",
                props={"Package":"0603","LCSC URL":"https://item.szlcsc.com/123.html",
                       "Datasheet":"https://datasheet.lcsc.com/target.pdf",
                       "Spec Resistance" if r else "Spec Capacitance":"3.48kΩ" if r else "10uF"})


class TemplateTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name).resolve()
        self.lib=self.root/"lib"
        self.lib.mkdir()
        (self.lib/ic.MARK).touch()
        (self.lib/"pcb").mkdir()
        for state in (patch.multiple(wb,TMP=self.root,CACHE=self.root/"cache",FAILURES=self.root/"log",
                                     bridge=xml_bridge),patch.multiple(ic,bridge=xml_bridge,
                                     check_installation=lambda *args:None)):
            state.start()
            self.addCleanup(state.stop)
        self.app=wb.Workbench(self.lib)
        self.addCleanup(self.app.close)
        self.seed()

    def seed(self,prefix="R",*,extra=None):
        part=reference(prefix)
        fp,stacks,pkg=ic.prepare(part,"C1")
        self.fp=fp
        pads=[p+".pad" for p in stacks]
        hashes={}
        for name in [fp+".psm",fp+".dra",*pads]:
            path=self.lib/"pcb"/name
            path.write_text(name)
            hashes[name]=ic.filehash(path)
        fields={"Package":"0603","JLC_ASSET_HASHES":json.dumps(hashes),
                "JLC_PADSTACKS":" ".join(pads),"Spec private":"stale",
                "Spec Resistance" if prefix=="R" else "Spec Capacitance":"old",**(extra or {})}
        for key,value in fields.items():
            ic.node(pkg.find(".//NormalView"),"SymbolUserProp",name=key,val=value)
        doc=ET.Element("Lib")
        doc.append(pkg)
        ET.ElementTree(doc).write(self.lib/ic.TOTAL,encoding="utf-8")
        wb.cache_pads(part,fp)
        self.app.refresh()

    def missing(self,kind="NO_MODEL"):
        with patch.object(wb,"read_model",side_effect=ModelError(kind)),self.assertRaises(ModelError):
            self.app.preview("C2")

    def offer(self,product):
        with patch.object(wb,"product_card",return_value=product):
            return self.app.template_options("C2")["options"]

    def accept(self,item):
        self.app.start("C2",checked={"library":str(self.lib),"sources":{"C2":item["sourceHash"]}}).result(5)

    def test_explicit_choice_copies_only_geometry_and_records_provenance(self):
        self.missing()
        old=(self.lib/ic.TOTAL).read_bytes()
        chosen,=self.offer(card())
        self.assertEqual(chosen["template"],"C1")
        self.assertEqual(chosen["value"],"3.48kΩ")
        self.assertNotIn("private",chosen["specs"])
        self.assertEqual((self.lib/ic.TOTAL).read_bytes(),old)
        before={p.name:ic.filehash(p) for p in (self.lib/"pcb").iterdir()}
        with patch.object(ic,"build",side_effect=AssertionError("shared PCB")), \
             patch.object(ic,"read_model",side_effect=AssertionError("no source")):
            self.accept(chosen)
        self.assertEqual(self.app.jobs[0]["status"],"已导入",self.app.jobs)
        self.assertEqual(before,{p.name:ic.filehash(p) for p in (self.lib/"pcb").iterdir()})
        new=next(i for i in self.app.items if i["code"]=="C2")
        self.assertEqual(new["model"],"Verified")
        self.assertEqual(new["maker"],"New maker")
        self.assertEqual(new["template"],"C1")
        self.assertIn("模板",new["review"])
        self.assertNotIn("private",new["specs"])

    def test_normal_submit_does_not_accept_a_suggestion(self):
        self.missing()
        self.offer(card())
        with patch.object(wb,"read_model",side_effect=ModelError("NO_MODEL")),patch.object(wb,"run") as publish:
            self.app.start("C2").result(3)
            publish.assert_not_called()
            self.assertEqual(self.app.jobs[0]["kind"],"NO_MODEL")
            self.assertEqual(self.app.jobs[0]["status"],"失败")

    def test_denial_or_unverified_code_cannot_request_suggestions(self):
        for kind in ("ACCESS","LIMIT","MISMATCH","PINS","NETWORK"):
            self.missing(kind)
            with self.subTest(kind=kind),patch.object(wb,"product_card") as lookup,self.assertRaises(ValueError):
                self.app.template_options("C2")
            lookup.assert_not_called()

    def test_only_similar_verified_nonpolar_passives(self):
        self.missing()
        for target in (card("C"),{**card(),"category":"Networks"},{**card(),"maker":""},
                       {**card(),"code":"C9"},{**card(),"props":{**card()["props"],"Package":"0805"}},
                       {**card(),"props":{**card()["props"],"Spec Resistance":""}}):
            with self.subTest(target=target):
                self.assertFalse(self.offer(target))
        self.seed("C")
        chosen,=self.offer(card("C"))
        self.assertEqual(chosen["value"],"10uF")
        self.seed(extra={"JLC_TEMPLATE_SOURCE":"C3"})
        self.assertFalse(self.offer(card()))
        self.seed(extra={"JLC_PASTE_REVIEW":"unverified"})
        self.assertFalse(self.offer(card()))

    def test_tampered_source_or_unsealed_choice_never_publishes(self):
        self.missing()
        chosen,=self.offer(card())
        with self.assertRaises(ValueError):
            self.accept({"sourceHash":"template:spoof"})
        self.seed(extra={"Spec note":"updated"})
        self.accept(chosen)
        self.assertEqual(self.app.jobs[0]["status"],"失败")
        self.assertEqual(len(self.app.items),1)
        self.assertFalse((self.lib/"previous.olb").exists())

    def test_missing_assets_or_stale_graphics_invalidate_suggestions(self):
        self.missing()
        with patch.object(wb,"cached_pads",return_value=[]):
            self.assertFalse(self.offer(card()))
        chosen,=self.offer(card())
        pad=next((self.lib/"pcb").glob("*.pad"))
        pad.write_bytes(b"different")
        self.accept(chosen)
        self.assertEqual(self.app.jobs[0]["status"],"失败")
        self.assertEqual(len(self.app.items),1)
        self.assertFalse(self.offer(card()))

    def test_later_identity_error_revokes_previous_offer(self):
        self.missing()
        chosen,=self.offer(card())
        self.missing("MISMATCH")
        with self.assertRaises(ValueError):
            self.accept(chosen)

    def test_direct_import_returns_to_manual_matching(self):
        with patch.object(wb,"read_model",side_effect=ModelError("NO_MODEL")):
            self.app.start("C2").result(3)
        self.assertEqual(self.app.jobs[0]["kind"],"NO_MODEL")
        self.assertEqual(len(self.offer(card())),1)


if __name__=="__main__":
    unittest.main()
