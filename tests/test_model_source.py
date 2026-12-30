"""End-to-end input boundary tests using synthetic responses and no real network."""
import io
from contextlib import redirect_stdout
import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError, URLError

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"src"))
from test_compatibility import model
import model_source as source


def payload(part):
    return json.dumps({"success": True, "result": part}).encode()


class SourceTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.raw = Path(tmp.name)/"raw.json"
        fetch = patch.object(source, "urlopen")
        self.fetch = fetch.start()
        self.addCleanup(fetch.stop)

    def error(self, expected, *responses):
        self.fetch.side_effect = [io.BytesIO(r) if isinstance(r, bytes) else r for r in responses]
        with self.assertRaises(source.ModelError) as caught:
            source.read_model("C1", self.raw)
        self.assertEqual(caught.exception.kind, expected)
        self.assertEqual(self.fetch.call_count, len(responses))
        self.assertFalse(self.raw.exists())
        self.fetch.reset_mock()

    def test_network_recovery_only_commits_verified_bytes(self):
        for first in (TimeoutError(), URLError("network"), b'{"success":false,"code":404}'):
            response = payload(model())
            self.fetch.side_effect = [first if isinstance(first, Exception) else io.BytesIO(first), io.BytesIO(response)]
            self.assertEqual(source.read_model("C1", self.raw), model())
            self.assertEqual(self.raw.read_bytes(), response)
            self.assertEqual([c.args[0].host for c in self.fetch.call_args_list], ["lceda.cn","easyeda.com"])
            self.fetch.reset_mock()

    def test_verified_fallback_is_scoped_and_does_not_extend_its_own_timeout(self):
        route=source.ModelSession()
        self.fetch.side_effect=[TimeoutError(),*(io.BytesIO(payload(model())) for _ in range(4))]
        with patch.object(source,"monotonic",return_value=100) as now:
            source.read_model("C1",self.raw,session=route)
            self.assertEqual(route.last_host,"easyeda.com")
            now.return_value=159
            source.fetch("C1",session=route)
            source.fetch("C1",session=source.ModelSession())
            now.return_value=160
            source.fetch("C1",session=route)
        self.assertEqual([c.args[0].host for c in self.fetch.call_args_list],
                         ["lceda.cn","easyeda.com","easyeda.com","lceda.cn","lceda.cn"])

    def test_missing_code_never_changes_the_preferred_host_and_denial_stops_lookup(self):
        route=source.ModelSession()
        def missing():return io.BytesIO(b'{"success":false,"code":404}')
        def good():return io.BytesIO(payload(model()))
        self.fetch.side_effect=[missing(),good(),URLError("offline"),good(),
                                HTTPError("https://example.com",429,"limit",{},None),missing(),good(),good()]
        source.fetch("C1",session=route)
        source.fetch("C1",session=route)
        with self.assertRaises(source.ModelError) as caught:
            source.fetch("C1",session=route)
        self.assertEqual(caught.exception.kind,"LIMIT")
        self.assertTrue(caught.exception.pause_downloads)
        self.assertFalse(route.last_host)
        source.fetch("C1",session=route)
        source.fetch("C1",session=route)
        self.assertEqual([c.args[0].host for c in self.fetch.call_args_list],
                         ["lceda.cn","easyeda.com","lceda.cn","easyeda.com",
                          "easyeda.com","easyeda.com","lceda.cn","lceda.cn"])

    def test_only_full_network_outage_pauses_inconclusive_lookups(self):
        route=source.ModelSession()
        self.fetch.side_effect=[TimeoutError(),io.BytesIO(b'{"success":false,"code":404}'),
                                URLError("offline"),TimeoutError()]
        for pause in (False,True):
            with self.assertRaises(source.ModelError) as caught:
                source.fetch("C1",session=route)
            self.assertEqual(caught.exception.kind,"NETWORK")
            self.assertEqual(caught.exception.pause_downloads,pause)
        self.assertEqual([c.args[0].host for c in self.fetch.call_args_list],list(source.HOSTS)*2)

    def test_cli_shares_route_reports_origin_and_defers_untried_numbers(self):
        path=Path(__file__).resolve().parents[1]/"scripts"/"preflight.py"
        spec=importlib.util.spec_from_file_location("preflight",path)
        cli=importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cli)
        two=model()
        two["dataStr"]["head"]["c_para"]["Supplier Part"]="C2"
        self.fetch.side_effect=[TimeoutError(),io.BytesIO(payload(model())),io.BytesIO(payload(two)),
                                TimeoutError(),TimeoutError()]
        output=io.StringIO()
        with patch.object(sys,"argv",["preflight","C1","C2","C3","C4"]),redirect_stdout(output):
            self.assertEqual(cli.main(),2)
        first,second,failed,totals=map(json.loads,output.getvalue().splitlines())
        self.assertEqual([r["modelHost"] for r in (first,second)],["easyeda.com"]*2)
        self.assertNotIn("modelHost",failed)
        self.assertEqual(totals,dict(requested=4,checked=3,counts={"OK":2,"NETWORK":1}))
        self.assertEqual([c.args[0].host for c in self.fetch.call_args_list],
                         ["lceda.cn","easyeda.com","easyeda.com","easyeda.com","lceda.cn"])

    def test_missing_service_error_and_malformed_are_distinct(self):
        empty = b'{"success":false,"code":404}'
        self.error("NO_MODEL", empty, empty)
        self.error("NETWORK", URLError("offline"), empty)
        self.error("NETWORK", empty, TimeoutError())
        self.error("SERVICE", b'{"success":false,"code":123}')
        self.error("RESPONSE", b"<html>unknown</html>")
        self.error("RESPONSE", b'{}')
        self.error("RESPONSE", b'{"success":true,"result":"bad"}')
        self.error("RESPONSE", b'{"success":true,"result":{"dataStr":null}}')
        self.error("LIMIT", b'{"success":false,"code":429}')
        self.error("ACCESS", HTTPError("https://example.com",403,"denied",{},None))
        self.error("ACCESS", b'{"success":false,"code":401}')
        self.error("SERVICE", HTTPError("https://example.com",503,"busy",{},None), empty)

    def test_identity_conflict_never_retries(self):
        for field in ("lcsc", "szlcsc"):
            part = model()
            part[field] = {"number":"C2"}
            self.error("MISMATCH", payload(part))
        part = model()
        part["dataStr"]["head"]["c_para"]["Supplier Part"] = "C22"
        self.error("MISMATCH", payload(part))
        del part["dataStr"]["head"]["c_para"]["Supplier Part"]
        self.error("IDENTITY", payload(part))

    def test_missing_pcb_does_not_look_like_absent_product(self):
        part = model()
        del part["packageDetail"]
        self.error("NO_PCB", payload(part))
        part = model()
        part["dataStr"]["shape"] = []
        self.error("NO_SYMBOL", payload(part))

    def test_offline_sample_never_fetches_or_overwrites_good_output(self):
        sample = self.raw.with_name("bad.json")
        sample.write_bytes(b"null")
        self.raw.write_bytes(b"previous")
        with self.assertRaises(source.ModelError):
            source.read_model("C1", self.raw, sample)
        self.assertEqual(self.raw.read_bytes(), b"previous")
        self.fetch.assert_not_called()

    def test_split_copper_is_read_only_and_precedes_the_first_polygon_error(self):
        part=model()
        rows=part["packageDetail"]["dataStr"]["shape"]
        poly="PAD~POLYGON~4~0~2~2~1~~1~0~3 -1 5 -1 4 1 3 -1~90~id~0~~Y~0~0~0.2"
        rows.extend([poly,"HOLE~2~2~0.1~id~0"])
        shapes={}
        with self.assertRaises(source.ModelError) as caught:
            source.prepare(part,"C1",shapes=shapes)
        error=caught.exception
        self.assertEqual(error.kind,"SPLIT")
        self.assertIn("1 脚",str(error))
        self.assertFalse(shapes)
        self.assertEqual(error.diagram["repeated"],{"1":2})
        self.assertEqual(error.diagram["pads"][1][9],[3,-1,5,-1,4,1])
        self.assertEqual(error.diagram["pads"][2][6],"HOLE")
        self.assertNotIn("sourceHash",error.diagram)
        for bad in ("NaN","1E200","Infinity","<script>"):
            rows[1]=poly.replace("3 -1 5 -1","3 -1 "+bad+" -1")
            with self.assertRaises(source.ModelError) as denied:
                source.prepare(part,"C1")
            self.assertIsNone(denied.exception.diagram)

    def test_unclosed_outline_does_not_hide_a_pin_conflict_or_invent_copper(self):
        part=model()
        rows=part["packageDetail"]["dataStr"]["shape"]
        rows[0]="PAD~POLYGON~0~0~2~2~1~~P1~0~-1 -1 1 -1 1 1 -1 1~0~id~0~~Y~0~0~0.2"
        with self.assertRaises(source.ModelError) as caught:
            source.prepare(part,"C1")
        error=caught.exception
        self.assertEqual(error.kind,"PINS")
        self.assertIn("仅原理图有 1",str(error))
        self.assertIn("仅 PCB 有 P1",str(error))
        self.assertIn("轮廓",str(error))
        self.assertEqual(error.diagram["pcbOnly"],["P1"])
        self.assertEqual(error.diagram["pads"][0][6],"POLYLINE")
        rows[0]=rows[0].replace("~~P1~","~~1~")
        with self.assertRaises(source.ModelError) as caught:
            source.prepare(part,"C1")
        self.assertEqual(caught.exception.kind,"PCB")
        self.assertEqual(caught.exception.diagram["pads"][0][9],[-1,-1,1,-1,1,1,-1,1])

    def test_vias_are_visible_but_never_converted_to_holes_or_pins(self):
        part=model()
        rows=part["packageDetail"]["dataStr"]["shape"]
        rows.extend(["VIA~0~0~1.5~private-net~0.4~id~0","VIA~1~1~1.6~~0.3~id~0"])
        with self.assertRaises(source.ModelError) as caught:
            source.prepare(part,"C1")
        error=caught.exception
        self.assertEqual(error.kind,"VIA")
        self.assertIn("2 个过孔",str(error))
        self.assertEqual(len(error.diagram["pads"]),1)
        self.assertEqual(error.diagram["vias"],[[0,0,1.5],[1,1,1.6]])
        self.assertNotIn("private",str(error.diagram)+str(error))
        for bad in ("VIA~0~0~0~~0~id", "VIA~NaN~2~3~~0.4", "VIA~0~0~1~~-1", "VIA~0"):
            rows[-1]=bad
            with self.assertRaises(source.ModelError) as invalid:
                source.prepare(part,"C1")
            self.assertIsNone(invalid.exception.diagram)

    def test_slotted_split_mounts_keep_both_drills_in_read_only_view(self):
        part=model()
        slot="PAD~OVAL~0~0~8~4~11~~13~1~-2 0 2 0~0~id~6~-2 0 2 0~Y~0~0~0.2"
        rows=part["packageDetail"]["dataStr"]["shape"]
        rows.extend([slot,slot.replace("~0~0~8","~0~5~8").replace("-2 0 2 0","-2 5 2 5")])
        with self.assertRaises(source.ModelError) as caught:
            source.prepare(part,"C1")
        self.assertEqual(caught.exception.kind,"SPLIT")
        data=caught.exception.diagram
        self.assertEqual(data["repeated"],{"13":2})
        self.assertEqual([pad[6:] for pad in data["pads"][1:]],[["OVAL",2,6]]*2)
        rows[-1]=slot.replace("~Y~","~N~")
        with self.assertRaises(source.ModelError) as invalid:
            source.prepare(part,"C1")
        self.assertIsNone(invalid.exception.diagram)

    def test_stage_and_pin_map(self):
        part = model()
        self.assertTrue(source.prepare(part, "C1")[0].startswith("JLC_"))
        part["dataStr"]["shape"][1] = "PT~M1 1 Q0 0 3 3 Z~black~1~0~black"
        with self.assertRaises(source.ModelError) as caught:
            source.prepare(part, "C1")
        self.assertEqual(caught.exception.kind, "SYMBOL")
        part = model()
        part["packageDetail"]["dataStr"]["shape"][0] = "PAD~RECT"
        with self.assertRaises(source.ModelError) as caught:
            source.prepare(part, "C1")
        self.assertEqual(caught.exception.kind, "PCB")
        part = model()
        part["packageDetail"]["dataStr"]["shape"][0] = part["packageDetail"]["dataStr"]["shape"][0].replace("~~1~", "~~2~")
        with self.assertRaises(source.ModelError) as caught:
            source.prepare(part, "C1")
        self.assertEqual(caught.exception.kind, "PINS")

    def test_invalid_coordinates_never_reach_cadence(self):
        for bad in ("Infinity","NaN","-Inf","1e1999","0E-900","1000000000","3_0",""):
            part=model()
            rows=part["packageDetail"]["dataStr"]["shape"]
            row=rows[0].split("~")
            row[4]=bad
            rows[0]="~".join(row)
            with self.subTest(bad=bad),self.assertRaises(source.ModelError) as error:
                source.prepare(part,"C1")
            self.assertEqual(error.exception.kind,"PCB")
        part=model()
        part["dataStr"]["shape"][0]=part["dataStr"]["shape"][0].replace("^^0~0^^","^^Infinity~0^^")
        with self.assertRaises(source.ModelError) as error:
            source.prepare(part,"C1")
        self.assertEqual(error.exception.kind,"SYMBOL")

    def test_invalid_metadata_fails_during_preview_and_optional_nulls_are_absent(self):
        for key,value in (("package",{}),("Manufacturer Part",["mixed"]),("Value","x\0y"),
                          ("Manufacturer","bad\ud800"),("Value","A"*256)):
            part=model()
            part["dataStr"]["head"]["c_para"][key]=value
            with self.subTest(key=key):
                self.error("RESPONSE",payload(part))
        part=model()
        part["dataStr"]["head"]["c_para"].update({"Value":100,"Manufacturer":None})
        data=source.decode_model("C1",payload(part))
        self.assertNotIn("Manufacturer",data["dataStr"]["head"]["c_para"])
        self.assertEqual(data["dataStr"]["head"]["c_para"]["Value"],"100")
        part["dataStr"]["shape"][0]+="\0"
        self.error("RESPONSE",payload(part))

    def test_wire_with_coincident_rounded_endpoints_is_not_valid(self):
        part=model()
        part["dataStr"]["shape"][0]=part["dataStr"]["shape"][0].replace("h10","h0.05")
        with self.assertRaises(source.ModelError):
            source.prepare(part,"C1")


if __name__ == "__main__":
    unittest.main()
