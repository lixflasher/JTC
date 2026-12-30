"""Desktop regression tests using a blank temporary root, no running CAD or network."""
from pathlib import Path
from unittest.mock import patch
import io
import json
import sys
import tempfile
from threading import Event
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import catalog
import failure_history as history
import workbench as wb
from model_source import ModelError
from test_compatibility import model


class DesktopTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        state = patch.multiple(wb, TMP=self.root, CACHE=self.root/"cache", PERSONAL=self.root/"personal",
                               SETTINGS=self.root/"settings.json", FAILURES=self.root/"log.json")
        state.start()
        self.addCleanup(state.stop)
        self.app = wb.Workbench(self.root/"empty")
        self.addCleanup(self.app.close)

    @staticmethod
    def download(code,path,*,session=None):
        data=model()
        data["dataStr"]["head"]["c_para"]["Supplier Part"]=code
        path.write_text(json.dumps({"success":True,"result":data}),encoding="utf-8")
        return data

    def test_each_running_step_has_its_own_clock_and_never_counts_waiting_parts(self):
        active,finish=Event(),Event()
        def publish(*args,progress,**kw):
            progress("试摆并回读 PCB")
            active.set()
            finish.wait(4)
            return "已导入"
        with patch.object(wb,"read_model",side_effect=self.download), \
             patch.object(wb,"run",side_effect=publish),patch.object(wb,"monotonic",return_value=20) as clock:
            worker=self.app.start("C1 C2")
            try:
                self.assertTrue(active.wait(2))
                clock.return_value=83.2
                step,waiting=self.app.state()["jobs"]
                self.assertEqual((step["message"],step["elapsed"]),("试摆并回读 PCB",63))
                self.assertNotIn("elapsed",waiting)
            finally:
                finish.set()
            worker.result(3)
        for job in self.app.state()["jobs"]:
            self.assertEqual(job["message"],"已导入")
            self.assertNotIn("elapsed",job)

    def test_pause_is_at_part_boundary_and_only_user_can_resume_remaining_jobs(self):
        import desktop_app
        active,finish=Event(),Event()
        def publish(code,*args,**kwargs):
            if code=="C1":
                active.set()
                if not finish.wait(5):
                    raise RuntimeError("test release timed out")
            return "已导入 "+code
        with patch.object(wb,"read_model",side_effect=self.download) as download, \
             patch.object(wb,"run",side_effect=publish) as write,patch.object(desktop_app,"check_installation"):
            worker=self.app.start("C1 C2 C3")
            try:
                self.assertTrue(active.wait(3))
                state=self.app.state()
                attempt=state["batchId"]
                self.assertTrue(state["canPause"])
                self.assertEqual(state["resumable"],[])
                with self.assertRaises(ValueError):
                    self.app.pause("stale")
                response=desktop_app.dispatch(self.app,"pause",{"batchId":attempt})
                self.assertTrue(response["pauseRequested"])
                self.assertTrue(self.app.busy)
                self.assertEqual(write.call_count,1)
                with self.assertRaises(ValueError):
                    self.app.start("C2 C3",resume=True,batch_id=attempt)
            finally:
                finish.set()
            worker.result(3)
            state=self.app.state()
            self.assertFalse(state["canPause"] or state["pauseRequested"])
            self.assertEqual(state["resumable"],["C2","C3"])
            self.assertEqual(download.call_count,1)
            self.assertEqual([j["status"] for j in state["jobs"]],["已导入","待处理","待处理"])
            self.assertFalse(self.app.failures())
            for text,token in (("C1 C2 C3",attempt),("C3 C2",attempt),("C2",attempt),("C2 C3","old"),("C2 C3",None)):
                with self.assertRaises(ValueError):
                    self.app.start(text,resume=True,batch_id=token)
                self.assertEqual(state,self.app.state())
            self.app.start("C2 C3",resume=True,batch_id=attempt).result(3)
            self.assertNotEqual(self.app.state()["batchId"],attempt)
            self.assertEqual([c.args[0] for c in write.call_args_list],["C1","C2","C3"])
            self.assertTrue(all(j["status"]=="已导入" and not j.get("deferred") for j in self.app.jobs))
            self.assertFalse(self.app.state()["resumable"])
            with self.assertRaises(ValueError):
                self.app.start("C2 C3",resume=True,batch_id=attempt)

    def test_resume_refuses_changed_review_before_writing_any_part(self):
        import cadence_env as env
        import desktop_app
        with patch.object(wb,"read_model",side_effect=self.download) as read, \
             patch.object(wb,"run",side_effect=env.CadenceRuntimeError("dll")) as write, \
             patch.object(desktop_app,"check_installation"):
            sources={code:self.app.preview(code)["sourceHash"] for code in ("C1","C2")}
            self.app.start("C1 C2",checked={"library":str(self.app.root),"sources":sources}).result(3)
            before=self.app.state()
            self.assertEqual(before["resumable"],["C1","C2"])
            self.app.samples["C2"].write_bytes(b"changed")
            data={"text":"C1 C2","batchId":before["batchId"]}
            self.assertIn("重新预检",desktop_app.dispatch(self.app,"resume",data)["notStarted"])
            self.assertEqual(self.app.state(),before)
            self.assertEqual((read.call_count,write.call_count),(2,1))
            with patch.object(wb,"check_installation"):
                self.app.select(self.root/"other")
            self.assertFalse(self.app.state()["resumable"])
            self.assertIn("notStarted",desktop_app.dispatch(self.app,"resume",data))
            self.assertEqual(write.call_count,1)

    def test_resume_never_replays_published_unverified_or_structural_failures(self):
        import desktop_app
        def fetch(code,path,*,session=None):
            if code=="C2":raise ModelError("SPLIT")
            if code=="C4":raise ModelError("NETWORK")
            return self.download(code,path)
        with patch.object(wb,"read_model",side_effect=fetch) as read, \
             patch.object(wb,"run",side_effect=[RuntimeError("器件已入库，索引待同步"),OSError("unknown"),"已导入 C4"]) as write, \
             patch.object(desktop_app,"check_installation"):
            self.app.start("C1 C2 C3 C4").result(3)
            state=self.app.state()
            self.assertEqual([j["kind"] for j in state["jobs"]],["PENDING","SPLIT","IMPORT","NETWORK"])
            self.assertEqual(state["resumable"],["C4"])
            read.side_effect=self.download
            data={"text":"C4","batchId":state["batchId"]}
            desktop_app.dispatch(self.app,"resume",data)
            self.app.executor.submit(lambda:None).result(3)
            self.assertEqual(self.app.jobs[:3],state["jobs"][:3])
            self.assertEqual(self.app.jobs[3]["status"],"已导入")
            self.assertEqual([c.args[0] for c in write.call_args_list],["C1","C3","C4"])

    def test_a_second_window_cannot_send_draft_to_a_different_library(self):
        import desktop_app
        old=self.app.state()["library"]
        with patch.object(wb,"check_installation"),patch.object(desktop_app,"check_installation"), \
             patch.object(wb,"read_model",side_effect=self.download) as fetch, \
             patch.object(wb,"run",return_value="已导入 C1") as write:
            self.app.select(self.root/"other")
            for data in ({"text":"C1","library":old},{"text":"C1"}):
                result=desktop_app.dispatch(self.app,"start",data)
                self.assertIn("目标库",result["notStarted"])
            fetch.assert_not_called()
            write.assert_not_called()
            self.assertFalse(self.app.state()["jobs"])
            desktop_app.dispatch(self.app,"start",{"text":"C1","library":self.app.state()["library"]})
            self.app.executor.submit(lambda:None).result(3)
            self.assertEqual(write.call_args.args[1],self.app.root)

    def test_batch_stops_new_lookups_after_denial_and_reuses_local_parts(self):
        for kind in ("LIMIT","ACCESS"):
            self.app.items = [{"code":"C3"}]
            with patch.object(wb, "read_model", side_effect=ModelError(kind)) as lookup, \
                 patch.object(wb, "run", return_value="已存在 JLC_C3") as publish:
                self.app.start("C1 C2 C3").result(3)
                self.assertEqual(lookup.call_count, 1)
                self.assertEqual(publish.call_count, 1)
                self.assertEqual([j["status"] for j in self.app.jobs], ["失败","待处理","已复用"])
                self.assertEqual(self.app.state()["resumable"],["C1","C2"])
                self.assertFalse(self.app.busy)

    def test_workbench_reuses_valid_fallback_between_preview_and_import_but_not_after_switch(self):
        def reply(code):
            data=model()
            data["dataStr"]["head"]["c_para"]["Supplier Part"]=code
            return io.BytesIO(json.dumps(dict(success=True,result=data)).encode())
        with patch("model_source.urlopen",side_effect=[TimeoutError(),reply("C1"),reply("C2"),reply("C3")]) as send, \
             patch.object(wb,"run",return_value="已导入") as save,patch.object(wb,"check_installation"):
            self.assertEqual(self.app.preview("C1")["modelHost"],"easyeda.com")
            self.app.start("C1 C2").result(4)
            self.assertEqual([c.args[0] for c in save.call_args_list],["C1","C2"])
            self.app.select(self.root/"another")
            self.assertEqual(self.app.preview("C3")["modelHost"],"lceda.cn")
            self.assertEqual([c.args[0].host for c in send.call_args_list],
                             ["lceda.cn","easyeda.com","easyeda.com","lceda.cn"])

    def test_offline_queue_defers_only_downloads_and_resumes_without_replaying(self):
        with patch.object(wb,"read_model",side_effect=self.download):
            self.app.preview("C3")
        self.app.items=[{"code":"C4"}]
        with patch("model_source.urlopen",side_effect=TimeoutError()) as send, \
             patch.object(wb,"run",return_value="已存在") as save:
            self.app.start("C1 C2 C3 C4").result(4)
            self.assertEqual([j["status"] for j in self.app.jobs],["失败","待处理","已复用","已复用"])
            self.assertEqual(send.call_count,2)
            self.assertEqual(self.app.state()["resumable"],["C1","C2"])
            with patch.object(wb,"read_model",side_effect=self.download):
                self.app.start("C1 C2",resume=True,batch_id=self.app.batch_id).result(4)
            self.assertEqual([c.args[0] for c in save.call_args_list],["C3","C4","C1","C2"])
            self.assertFalse(self.app.state()["resumable"])

    def test_malformed_optional_catalog_does_not_abort_conversion(self):
        for invalid in ({"productModel":None}, {"paramVOList":[None]},
                        {"paramVOList":[{"paramName":1,"paramValue":2}]},
                        {"pdfUrl":["not a URL"]}, {"encapStandard":{"bad":"type"}}):
            data = {"productCode":"C1", "productModel":"Demo", **invalid}
            response = io.BytesIO(json.dumps({"result":data}).encode())
            with patch.object(catalog,"urlopen",return_value=response):
                props, warning = catalog.catalog_properties("C1","Demo")
                self.assertIn("LCSC URL",props)
                self.assertTrue(warning)
                self.assertTrue(all(isinstance(v,str) for v in props.values()))

    def test_catalog_match_requires_the_exact_code_model_and_safe_metadata(self):
        item={"productCode":"C1","productModel":"Item","encapStandard":"0603",
              "brandNameEn":"Demo","catalogName":"Ceramic Capacitors","productId":123,
              "pdfUrl":"https://datasheet.lcsc.com/a.pdf",
              "paramVOList":[{"paramNameEn":"Capacitance","paramValueEn":"10nF"}]}
        def reply(**overrides):
            return io.BytesIO(json.dumps({"result":{**item,**overrides}}).encode())
        with patch.object(catalog,"urlopen",side_effect=[reply(),reply(productCode="C2"),reply(),
                reply(pdfUrl="https://lcsc.com.example.org/a"),reply(paramVOList=[
                    {"paramNameEn":"Resistance","paramValueEn":"12Ω"},
                    {"paramNameEn":"Resistance","paramValueEn":"15Ω"}])]):
            card=catalog.product_card("C1")
            self.assertEqual(card["model"],"Item")
            self.assertEqual(card["props"]["LCSC URL"],"https://item.szlcsc.com/123.html")
            self.assertEqual(card["props"]["Spec Capacitance"],"10nF")
            self.assertFalse(catalog.product_card("C1")["model"])
            self.assertNotIn("Package",catalog.catalog_properties("C1","other")[0])
            self.assertNotIn("Datasheet",catalog.product_card("C1")["props"])
            self.assertNotIn("Spec Resistance",catalog.product_card("C1")["props"])

    def test_replay_available_after_restart_without_logging_private_data(self):
        with patch.object(wb,"read_model",side_effect=ModelError("MISMATCH","sensitive/token")):
            with self.assertRaises(ModelError):
                self.app.preview("C2")
        with patch.object(wb,"read_model",return_value=model()), patch.object(wb,"run") as publish, \
             patch.object(wb,"filehash",return_value="test"):
            item=self.app.preview("C1")
            self.assertEqual(len(item["pads"]),1)
            self.assertTrue(item["symbol"])
            publish.assert_not_called()
        rows=history.describe_failures(wb.FAILURES)
        self.assertEqual([(r["code"],r["kind"]) for r in rows],[("C2","MISMATCH")])
        self.assertNotIn("sensitive",wb.FAILURES.read_text())
        self.assertFalse(self.app.root.exists())

    def test_failed_symbol_is_not_published_and_sibling_still_runs(self):
        bad = model()
        bad["dataStr"]["shape"][1]="UNKNOWN~unsupported"
        self.app.items = [{"code":"C2"}]
        with patch.object(wb,"read_model",return_value=bad), \
             patch.object(wb,"run",return_value="已存在 JLC_C2") as publish:
            self.app.start("C1 C2").result(3)
            self.assertEqual([j["status"] for j in self.app.jobs],["失败","已复用"])
            self.assertEqual(publish.call_count,1)
            self.assertEqual(publish.call_args.args[0],"C2")
            self.assertEqual(self.app.failures()[0]["kind"],"SYMBOL")

    def test_retry_after_cad_failure_reuses_only_a_verified_session_model(self):
        raw=json.dumps({"success":True,"result":model()}).encode()
        def read(code,path,*,session=None):
            path.write_bytes(raw)
            return model()
        with patch.object(wb,"read_model",side_effect=read) as fetch, \
             patch.object(wb,"run",side_effect=[PermissionError("busy"),"已导入 C1"]) as publish:
            self.app.start("C1").result(3)
            self.assertEqual(self.app.jobs[0]["status"],"失败")
            self.app.start("C1",retry=True).result(3)
            self.assertEqual(self.app.jobs[0]["status"],"已导入")
            self.assertEqual(fetch.call_count,1)
            expected=wb.filehash(self.app.samples["C1"])
            self.assertTrue(all(c.kwargs["expected_source"]==expected for c in publish.call_args_list))
            with patch.object(wb,"check_installation"):
                self.app.select(self.root/"other")
            self.assertFalse(self.app.samples)
            self.assertFalse(self.app.sample_hashes)

    def test_explicit_lookup_failure_clears_a_prior_success(self):
        def read(code,path,*,session=None):
            path.write_bytes(b"sample")
            return model()
        with patch.object(wb,"read_model",side_effect=read):
            self.app.preview("C1")
        with patch.object(wb,"read_model",side_effect=ModelError("ACCESS")), \
             self.assertRaises(ModelError):
            self.app.preview("C1")
        self.assertFalse(self.app.samples or self.app.sample_hashes)

    def test_failed_split_model_has_a_view_only_in_preview_and_direct_import(self):
        part=model()
        pads=part["packageDetail"]["dataStr"]["shape"]
        pads.append(pads[0].replace("RECT~0","RECT~5"))
        with patch.object(wb,"read_model",return_value=part),patch.object(wb,"run") as publish, \
             patch.object(wb,"cache_pads") as cache,patch.object(wb,"check_installation"):
            with self.assertRaises(ModelError) as caught:
                self.app.preview("C1")
            self.assertEqual(caught.exception.diagram["repeated"],{"1":2})
            self.app.start("C1").result()
            row,=self.app.state()["jobs"]
            self.assertEqual(row["status"],"失败")
            self.assertEqual(row["diagram"],caught.exception.diagram)
            self.assertFalse(self.app.samples or self.app.missing)
            self.assertNotIn("diagram",self.app.failures()[0])
            publish.assert_not_called()
            cache.assert_not_called()

    def test_optional_cache_failure_does_not_block_preview(self):
        with patch.object(wb,"read_model",return_value=model()), patch.object(wb,"filehash",return_value="test"), \
             patch.object(wb,"cache_pads",side_effect=PermissionError()):
            item=self.app.preview("C1")
            self.assertEqual(item["pads"][0][5],"1")

    def test_changed_package_cannot_overwrite_old_preview(self):
        old = {"code":"C1","fp":"JLC_previous","pads":[]}
        self.app.items = [old]
        with patch.object(wb,"read_model",return_value=model()), \
             patch.object(wb,"cache_pads") as cache, self.assertRaises(ModelError):
            self.app.preview("C1")
        self.assertEqual(self.app.failures()[0]["kind"],"CHANGED")
        self.assertEqual(old["pads"],[])
        self.assertNotIn("C1", self.app.samples)
        cache.assert_not_called()

    def test_library_health_check_is_read_only_even_if_settings_are_invalid(self):
        self.app.selection_error="坏配置"
        with patch.object(wb,"read_library",side_effect=AssertionError("unselected root")):
            checks=self.app.health()
        self.assertEqual(checks[0]["level"],"fail")
        self.app.busy=True
        with self.assertRaisesRegex(ValueError,"等待"):
            self.app.health()
        self.app.busy=False

    def test_healthy_empty_library_does_not_require_cis_or_a_network(self):
        with patch("cis.personal_config",side_effect=AssertionError("not personal")), \
             patch.object(wb,"read_model",side_effect=AssertionError("must be offline")), \
             patch.object(wb,"check_installation"):
            checks=self.app.health()
        self.assertTrue(any(c["level"]=="info" and "空库" in c["detail"] for c in checks))
        self.assertFalse(self.app.root.exists())

    def test_empty_personal_library_detects_another_dsn_before_first_import(self):
        import cis
        personal = self.app.root
        other = self.root/"daily"/"JLC_Personal.mdb"
        with patch.object(cis, "PERSONAL", personal), \
             patch.object(cis, "registered_database", return_value=other) as registered, \
             patch.object(cis, "read_index", side_effect=AssertionError("must not open another DSN")):
            entry = wb.health.personal_check(personal, {}, self.root)
            self.assertEqual(entry["level"], "warn")
            self.assertIn("其他库", entry["detail"])
            self.assertNotIn(str(other), entry["detail"])
            registered.return_value = None
            self.assertEqual(wb.health.personal_check(personal, {}, self.root)["level"], "info")
            registered.side_effect = PermissionError("registry")
            self.assertEqual(wb.health.personal_check(personal, {}, self.root)["level"], "warn")
            self.assertFalse(personal.exists())

    def test_trial_directory_checks_its_own_index_before_registration(self):
        import cis
        from types import SimpleNamespace
        personal=wb.PERSONAL
        personal.mkdir()
        (personal/"JLC_Personal.dbc").write_text(
            "<Config><DSNName>JLC_Personal_166</DSNName>"
            "<DbTableCfg><TableName>JLC_Parts</TableName></DbTableCfg></Config>",encoding="utf-8")
        database=personal/"JLC_Personal.mdb"
        database.write_bytes(b"local test data")
        row={"code":"C1","symbol":"example","footprint":"TEST"}
        def jet(cmd,**kw):
            env=kw["env"]
            local=Path(env["CHECK_LOCAL"])
            self.assertNotEqual(local,database)
            self.assertTrue(local.is_relative_to(self.root) and not local.is_relative_to(personal))
            self.assertEqual(local.read_bytes(),database.read_bytes())
            self.assertFalse(env["CHECK_DSN"])
            Path(env["CHECK_OUTPUT"]).write_text(json.dumps([row]))
            return SimpleNamespace(returncode=0)
        with patch.object(cis,"PERSONAL",personal),patch.object(cis,"registered_database") as dsn, \
             patch.object(cis.subprocess,"run",side_effect=jet) as query, \
             patch.object(wb.health,"verify_symbols") as verify:
            for n,other in enumerate((None,self.root/"daily/real.mdb")):
                dsn.return_value=other
                work=self.root/f"read-{n}"
                work.mkdir()
                library={"JLC_C1":object()}
                result=wb.health.personal_check(personal,library,work)
                self.assertEqual(result["level"],"warn")
                self.assertIn("本目录 1 项",result["detail"])
                self.assertIn("其他库" if other else "Setup-CIS.cmd",result["detail"])
                self.assertNotIn(str(self.root),result["detail"])
                verify.assert_called_with(personal,library,[row],work)
            self.assertEqual(query.call_count,2)
            self.assertEqual(database.read_bytes(),b"local test data")
            verify.side_effect=ValueError("封装关联异常")
            work=self.root/"bad"
            work.mkdir()
            result=wb.health.personal_check(personal,library,work)
            self.assertEqual(result["level"],"fail")
            self.assertIn("封装关联异常",result["detail"])

    def test_broken_local_index_never_falls_back_to_the_configured_odbc_dsn(self):
        import cis
        personal=wb.PERSONAL
        personal.mkdir()
        with patch.object(cis,"PERSONAL",personal),patch.object(cis,"registered_database",return_value=None), \
             patch.object(cis.subprocess,"run") as query:
            for old in ("","<x/>"):
                if old:
                    (personal/"JLC_Personal.dbc").write_text(old)
                    (personal/"JLC_Personal.mdb").write_bytes(b"test")
                result=wb.health.personal_check(personal,{"JLC_C1":object()},self.root)
                self.assertEqual(result["level"],"fail")
                query.assert_not_called()

    def test_cis_dependencies_use_only_32_bit_registry_reads(self):
        import cis
        import winreg
        health = wb.health
        with patch.object(cis, "PERSONAL", self.app.root), \
             patch.object(winreg, "OpenKey") as lookup, patch.object(winreg, "QueryValueEx", return_value=("registered",1)), \
             patch.object(cis, "cis_shell", return_value=Path(__file__)):
            self.assertEqual(health.cis_support(self.app.root/"other"), [])
            lookup.assert_not_called()
            result, = health.cis_support(self.app.root)
            self.assertEqual(result["level"], "pass")
            self.assertEqual(lookup.call_count, 3)
            for call in lookup.call_args_list:
                self.assertEqual(call.args[-1], winreg.KEY_READ | winreg.KEY_WOW64_32KEY)
            lookup.side_effect = FileNotFoundError()
            result, = health.cis_support(self.app.root)
            self.assertEqual(result["level"], "warn")
            for needed in ("Jet", "ADOX", "Access"):
                self.assertIn(needed, result["detail"])
            self.assertFalse(self.app.root.exists())

    def test_unconfigured_user_dsn_is_distinct_from_a_damaged_one(self):
        import cis
        import winreg
        with patch.object(winreg,"OpenKey",side_effect=FileNotFoundError()):
            self.assertIsNone(cis.registered_database())
        with patch.object(winreg,"OpenKey"),patch.object(winreg,"QueryValueEx") as dbq:
            dbq.side_effect=FileNotFoundError()
            with self.assertRaisesRegex(ValueError,"有效的数据库路径"):
                cis.registered_database()
            dbq.side_effect=None
            dbq.return_value=(str(self.root/"index.mdb"),1)
            self.assertEqual(cis.registered_database(),self.root/"index.mdb")

    def test_unavailable_cadence_does_not_consume_a_review_or_download_models(self):
        import desktop_app
        self.app.jobs = [dict(code="C8",status="失败")]
        self.app.checked_sources = {"C8":"old"}
        with patch.object(desktop_app, "check_installation", side_effect=ValueError("尚未配置 16.6")), \
             patch.object(wb,"read_model",side_effect=AssertionError("must be offline")), \
             patch.object(wb, "run", side_effect=AssertionError("must not write")):
            for op,text in [("start","C1 C2 C3"),("retry","C8"),("resume","C8")]:
                self.assertIn("16.6", desktop_app.dispatch(self.app, op, {"text":text})["unavailable"])
                self.assertEqual(self.app.jobs, [dict(code="C8",status="失败")])
                self.assertEqual(self.app.checked_sources, {"C8":"old"})
                self.assertFalse(self.app.busy or self.app.root.exists())

    def test_startup_when_tmp_is_a_file_preserves_it_and_uses_no_log_or_fallback(self):
        import desktop_app
        blocked=self.root/"tmp"
        blocked.write_bytes(b"keep")
        with patch.object(wb,"TMP",blocked),patch.object(desktop_app,"ROOT",self.root), \
             patch("ctypes.windll.user32.MessageBoxW") as message,patch.object(desktop_app,"create_server") as server:
            self.assertEqual(desktop_app.launch(),1)
            server.assert_not_called()
            message.assert_called_once()
            self.assertIn("可写",message.call_args.args[1])
            self.assertEqual(blocked.read_bytes(),b"keep")

    def test_cadence_picker_is_local_and_cannot_be_driven_by_http_path(self):
        import desktop_app
        import os
        selected=self.root/"chosen"
        with patch.dict(os.environ,CDSROOT="previous"),patch.object(desktop_app,"folder",return_value=selected) as picker, \
                patch.object(wb,"check_installation") as check:
            self.app.busy=True
            with self.assertRaises(ValueError):
                desktop_app.dispatch(self.app,"cadence",{})
            self.app.busy=False
            picker.assert_not_called()
            check.side_effect=ValueError("17.4")
            with self.assertRaisesRegex(ValueError,"17.4"):
                desktop_app.dispatch(self.app,"cadence",{"path":"outside"})
            self.assertEqual(os.environ["CDSROOT"],"previous")
            check.side_effect=None
            desktop_app.dispatch(self.app,"cadence",{"path":"outside"})
            check.assert_called_with(self.app.root,location=selected)
            self.assertEqual(os.environ["CDSROOT"],str(selected))
            self.assertFalse(wb.SETTINGS.exists() or self.app.root.exists())

    def test_native_shared_service_cannot_pin_an_import_or_board_tree(self):
        import cadence_env as env
        import os
        first,second=(self.root/name for name in ("import","board"))
        first.mkdir()
        second.mkdir()
        with patch.dict(os.environ,CDSROOT=str(self.root/"tools"),JTC_PCB_TEMP=str(self.root)):
            a=env.pcb_environment(first)
            b=env.pcb_environment(second)
            self.assertEqual(a["TMP"],a["TEMP"])
            self.assertEqual(a["TMP"],b["TMP"])
            self.assertEqual(Path(a["TMP"]).parent,self.root)
            self.assertTrue(Path(a["TMP"]).is_dir())
            self.assertEqual(Path(a["HOME"]),first/"home")
            self.assertEqual(Path(b["HOME"]),second/"home")
            self.assertTrue(Path(a["HOME"]).is_dir())
            self.assertEqual(env.pcb_environment(second)["HOME"],b["HOME"])
            os.environ["JTC_PCB_TEMP"]="relative"
            with self.assertRaisesRegex(ValueError,"临时目录"):
                env.pcb_environment(self.root)

    def test_installed_version_is_verified_before_use_and_cached_until_replaced(self):
        import os
        import cadence_env as env
        folder=self.root/"16.6 demo"
        for rel in (*env.VERSION_FILES,env.TCLSH):
            path=folder/rel
            path.parent.mkdir(parents=True,exist_ok=True)
            path.write_bytes(b"sample")
        with patch.dict(os.environ,CDSROOT="wrong",PATH="inherit",CHANDLE="dummy"), \
             patch.object(env.subprocess,"run") as versions:
            versions.return_value.returncode=0
            versions.return_value.stdout=b"16.6.0 d001\n16.6\n"
            for _ in range(2):
                env.check_installation(self.root/"lib",location=folder)
            self.assertEqual(versions.call_count,1)
            (folder/env.TCLSH).write_bytes(b"")
            with self.assertRaisesRegex(ValueError,"tclsh84"):
                env.check_installation(self.root/"lib",location=folder)
            (folder/env.TCLSH).write_bytes(b"test")
            self.assertEqual(versions.call_args.kwargs["env"]["CDSROOT"],str(folder))
            self.assertEqual(os.environ["CDSROOT"],"wrong")
            with self.assertRaises(ValueError):
                env.check_installation(folder/"lib",location=folder)
            (folder/env.VERSION_FILES[1]).write_bytes(b"different")
            versions.return_value.stdout=b"16.6.0 d001\n17.4\n"
            with self.assertRaisesRegex(ValueError,"16.6"):
                env.check_installation(self.root/"lib",location=folder)
            os.environ["CDSROOT"]=str(folder)
            inherited=env.tool_environment(HOME=str(self.root))
            self.assertTrue(inherited["PATH"].endswith(";inherit"))
            self.assertIn(str(folder/"tools/fet/bin"),inherited["PATH"].split(";")[:-1])
            self.assertIn("16.6 demo",inherited["PATH"])
            self.assertEqual(inherited["CHANDLE"],"dummy")
            self.assertEqual(os.environ["PATH"],"inherit")

    def test_optional_footprint_dependencies_do_not_block_install_selection(self):
        import cadence_env as env
        import os
        folder=self.root/"cad"
        with patch.dict(os.environ,CDSROOT=str(folder)),patch.object(wb,"check_installation"):
            self.app.use_cadence(folder)
            def report():
                return wb.health.installation(self.app.root,wb.check_installation)
            self.assertEqual(report()["level"],"warn")
            self.assertIn("create_sym.exe",report()["detail"])
            with self.assertRaisesRegex(env.PcbToolsError,"create_sym.exe"):
                env.require_pcb_tools(*env.PCB_BUILD)
            for rel in env.PCB_BUILD:
                path=folder/rel
                path.parent.mkdir(parents=True,exist_ok=True)
                path.write_bytes(b"demo")
            self.assertIn("Altium_Template1",report()["detail"])
            self.assertNotIn("create_sym.exe",report()["detail"])
            board=folder/env.BOARD_TEMPLATE
            board.parent.mkdir(parents=True)
            board.write_bytes(b"demo")
            self.assertEqual(report()["level"],"pass")

    def test_cis_template_is_checked_before_download_and_is_not_needed_by_a_separate_library(self):
        import cis
        import desktop_app
        import os
        target=self.app.root
        with patch.dict(os.environ,CDSROOT=str(self.root/"cad")),patch.object(cis,"PERSONAL",target), \
             patch.object(desktop_app,"PERSONAL",target),patch.object(desktop_app,"check_installation") as validate, \
             patch.object(self.app,"start") as start:
            report=wb.health.installation(target,validate)
            self.assertEqual((report["level"],report["title"]),("fail","Cadence 16.6"))
            result=desktop_app.dispatch(self.app,"start",{"text":"C1","library":str(target)})
            self.assertIn("Benchacc_Allegro",result["unavailable"])
            start.assert_not_called()
            self.assertFalse(target.exists())
            self.app.root=self.root/"other"
            desktop_app.dispatch(self.app,"start",{"text":"C1","library":str(self.app.root)})
            start.assert_called_once()

    def test_native_timeout_keeps_partial_log_and_defers_unattempted_parts(self):
        import cadence_env as env
        log=self.root/"capture.log"
        log.write_bytes(b"old\n")
        def fail(*args,**kwargs):
            command=[self.root/"private"/"tclsh84.exe","sensitive-file"]
            expired=env.subprocess.TimeoutExpired(command,90,output=b"partial",stderr=b"warn")
            with patch.object(env.subprocess,"run",side_effect=expired) as call:
                try:
                    env.run_native(command,cwd=self.root,env={},log=log,append=True)
                finally:
                    self.assertEqual(call.call_args.kwargs["timeout"],90)
        with patch.object(wb,"read_model",return_value=model()) as download, \
             patch.object(wb,"filehash",return_value="hash"),patch.object(wb,"run",side_effect=fail) as write:
            self.app.start("C1 C2").result(5)
        self.assertEqual((download.call_count,write.call_count),(1,1))
        one,two=self.app.jobs
        self.assertEqual((one["kind"],one["status"],two["status"]),("CAD_TIMEOUT","失败","待处理"))
        self.assertIn("90 秒",one["message"])
        self.assertIn("超时",two["message"])
        self.assertNotIn("private",one["message"])
        self.assertIn(b"old\npartialwarn",log.read_bytes())
        self.assertIn(b"TIMEOUT",log.read_bytes())
        self.assertNotIn("sensitive-file",wb.FAILURES.read_text("utf-8"))
        self.assertEqual(self.app.failures()[0]["kind"],"CAD_TIMEOUT")

    def test_allegro_allows_slow_startup_but_other_tools_keep_their_limits(self):
        import cadence_env as env
        log=self.root/"compile.log"
        for program,limit in (("allegro.exe",150),("create_sym.exe",60),("tclsh84.exe",90)):
            with patch.object(env.subprocess,"run",return_value=env.subprocess.CompletedProcess(
                    [program],0,stdout=b"ok",stderr=b"\n")) as call:
                result=env.run_native([self.root/program],cwd=self.root,env={},log=log)
                self.assertEqual(call.call_args.kwargs["timeout"],limit)
                self.assertEqual(result,(0,b"ok\n"))
                self.assertEqual(log.read_bytes(),b"ok\n")
        with patch.object(env.subprocess,"run",side_effect=env.subprocess.TimeoutExpired(["private"],150)):
            with self.assertRaisesRegex(env.CadenceTimeout,"150 秒"):
                env.run_native(["allegro.exe"],cwd=self.root,env={},log=self.root/"missing"/"allegro.log")
        with patch.object(env.subprocess,"run",side_effect=FileNotFoundError()):
            with self.assertRaisesRegex(env.CadenceRuntimeError,"create_sym.exe"):
                env.run_native(["create_sym.exe"],cwd=self.root,env={},log=log)

    def test_windows_dependency_failure_pauses_all_remaining_jobs_with_one_diagnosis(self):
        import cadence_env as env
        def fail(*args,**kwargs):
            try:
                env.check_runtime("allegro.exe",0xC0000135)
            except RuntimeError as exc:
                raise RuntimeError(str(exc)+"\n诊断目录 private") from exc
        with patch.object(wb,"read_model",return_value=model()) as download, \
             patch.object(wb,"filehash",return_value="hash"),patch.object(wb,"run",side_effect=fail) as write:
            self.app.start("C1 C2 C3").result(5)
            self.assertEqual((download.call_count,write.call_count),(1,1))
            self.assertEqual([j["status"] for j in self.app.jobs],["失败","待处理","待处理"])
            row,=self.app.failures()
            self.assertEqual(row["kind"],"CAD_RUNTIME")
            self.assertIn("CAD_RUNTIME",self.app.state()["errorCodes"])
            self.assertIn("0xC0000135",self.app.jobs[0]["message"])
            self.assertNotIn("private",self.app.jobs[1]["message"])
            self.assertNotIn("private",wb.FAILURES.read_text("utf-8"))
        for status in (-1073741515,0xC000007B):
            with self.assertRaisesRegex(env.CadenceRuntimeError,"16.6"):
                env.check_runtime("tclsh84.exe",status)
        for status in (0,1,0xC0000005):
            env.check_runtime("allegro.exe",status)

    def test_wrong_dbc_is_not_opened_even_if_the_private_dsn_exists(self):
        import cis
        db=self.root/"JLC_Personal.mdb"
        db.write_bytes(b"test")
        cfg=db.with_suffix(".dbc")
        with patch.object(cis,"PERSONAL",self.root), \
             patch.object(cis.winreg,"OpenKey",side_effect=AssertionError("wrong DBC")):
            for data in ("broken","<Config/>","<Config><DSNName>another</DSNName></Config>"):
                cfg.write_text(data)
                with self.assertRaisesRegex(ValueError,"DBC"):
                    cis.personal_config()

    def test_cache_preserves_bevel_and_diamond_without_double_rotation(self):
        from test_compatibility import Geometry
        for record in (Geometry.bevel,Geometry.diamond):
            part=model()
            part["packageDetail"]["dataStr"]["shape"]=[record]
            fp,_,pkg=wb.prepare(part,"C1")
            pads=wb.cache_pads(part,fp)
            self.assertEqual(wb.describe(pkg)["pads"],pads)
            self.assertEqual(pads[0][4],0)
            self.assertEqual(pads[0][6],"POLYGON")

    def test_custom_pad_preview_must_keep_the_recess(self):
        from test_compatibility import Geometry
        part=model()
        part["packageDetail"]["dataStr"]["shape"]=[Geometry.custom]
        fp,_,pkg=wb.prepare(part,"C1")
        pads=wb.cache_pads(part,fp)
        self.assertEqual(wb.describe(pkg)["pads"],pads)
        self.assertEqual(pads[0][6],"POLYGON")
        self.assertEqual(len(pads[0][9]),16)
        for invalid in ([1,1],None,["X"]*12,[-1,0,2,0,0,1,0,2]):
            pads[0][9]=invalid
            wb.save_json(wb.CACHE/(fp+".json"),pads)
            self.assertFalse(wb.describe(pkg)["pads"])

    def test_rotation_and_slot_information_survive_the_preview_cache(self):
        part=model()
        for pad in ("PAD~OVAL~0~0~4~8~11~~1~1~-2 0 2 0~90~id~6~-2 0 2 0~Y~0~0~0.2",
                    "PAD~OVAL~0~0~8~4~11~~1~1~-2 0 2 0~0~id~6~-2 0 2 0~Y~0~0~0.2",
                    "PAD~ELLIPSE~0~0~2~2~1~~1~0~~0~id~0~~Y~0~0~0.2"):
            part["packageDetail"]["dataStr"]["shape"]=[pad]
            fp,_,pkg=wb.prepare(part,"C1")
            pads=wb.cache_pads(part,fp)
            self.assertEqual(wb.describe(pkg)["pads"],pads)
            self.assertEqual(pads[0][6],pad.split("~")[1])
            if len(pads[0])==7:
                pads[0][2]=3
            else:
                pads[0][8]=9
            wb.save_json(wb.CACHE/(fp+".json"),pads)
            self.assertFalse(wb.describe(pkg)["pads"])

    def test_corrupt_preview_cache_cannot_break_the_library_or_cross_pins(self):
        part=model()
        fp,_,pkg=wb.prepare(part,"C1")
        pads=wb.cache_pads(part,fp)
        path=wb.CACHE/(fp+".json")
        self.assertEqual(wb.describe(pkg)["pads"],pads)
        for invalid in (None,{},[{}],[[1,1,2,2,0,"2"]],pads+pads,
                        [[1,1,2,2,0,"1","??"]],[[1,1,-2,2,0,"1"]],
                        [[float("nan"),1,2,2,0,"1"]],[[1,1,2,2,0,"1","RECT",3,0]],
                        [[1,1,2,2,0,"1","HOLE",2,0]],[[1,1,2,2,True,"1"]]):
            with self.subTest(invalid=invalid):
                path.write_text(json.dumps(invalid))
                self.assertEqual(wb.describe(pkg)["pads"],[])
        self.app.items=[wb.describe(pkg)]
        with patch.object(wb,"read_model",return_value=part),patch.object(wb,"run") as publish:
            self.assertEqual(self.app.preview("C1")["pads"],pads)
            self.assertEqual(wb.describe(pkg)["pads"],pads)
            publish.assert_not_called()
        path.write_text(json.dumps(pads))
        self.assertEqual(wb.describe(pkg)["pads"],pads)

    def test_failed_atomic_saves_keep_original_and_remove_temporary_files(self):
        fp,_,_=wb.prepare(model(),"C1")
        wb.cache_pads(model(),fp)
        wb.SETTINGS.write_text("original")
        original=set(self.root.rglob("*"))
        with patch.object(wb,"check_installation"),patch.object(wb.os,"replace",side_effect=PermissionError()):
            with self.assertRaises(PermissionError):
                self.app.select(self.root/"another")
            with self.assertRaises(PermissionError):
                wb.cache_pads(model(),fp)
        self.assertEqual(wb.SETTINGS.read_text(),"original")
        self.assertEqual(self.app.root,self.root/"empty")
        self.assertEqual(set(self.root.rglob("*")),original)

    def test_invalid_saved_path_requires_explicit_selection_even_after_refresh(self):
        self.assertEqual(wb.selected_library(),wb.PERSONAL)
        missing=json.dumps({"library":str(self.root/"moved")})
        for bad in ("{", "{}", '{"library":""}', '{"library":"relative"}','{"library":45}',missing):
            wb.SETTINGS.write_text(bad)
            with self.assertRaises(ValueError):
                wb.selected_library()
            with self.subTest(bad=bad),patch.object(wb,"inspect_library",return_value=[]) as inspect:
                app=wb.Workbench()
                try:
                    app.refresh()
                    self.assertFalse(app.state()["cis"])
                    self.assertTrue(app.error)
                    with self.assertRaises(ValueError):
                        app.start("C1")
                    inspect.assert_not_called()
                    with patch.object(wb,"check_installation"):
                        app.select(wb.PERSONAL)
                    self.assertTrue(app.state()["cis"])
                    self.assertFalse(app.error)
                finally:
                    app.close()

    def test_opening_private_capture_never_redirects_an_active_window(self):
        import cis
        profile=self.root/"profile"
        with patch.object(cis.subprocess,"run") as task, \
             patch.object(cis.subprocess,"Popen") as start, \
             patch.object(cis,"personal_config") as config:
            task.return_value.stdout=b'"CAPTURE.EXE","122"'
            with self.assertRaisesRegex(RuntimeError,"已在运行"):
                cis.open_capture(profile=profile)
            task.side_effect=PermissionError()
            with self.assertRaisesRegex(RuntimeError,"无法确认"):
                cis.open_capture(profile=profile)
            self.assertFalse(profile.exists())
            config.assert_not_called()
            start.assert_not_called()

    def test_idle_capture_stays_in_the_explicit_profile(self):
        import cis
        profile=self.root/"profile"
        config=self.root/"test.dbc"
        with patch.object(cis.subprocess,"run") as task,patch.object(cis.subprocess,"Popen") as start, \
             patch.object(cis,"personal_config",return_value=config), \
             patch.dict(cis.os.environ,CDSROOT=str(self.root),HOME="daily"):
            task.return_value.stdout=b'No matching tasks'
            with self.assertRaisesRegex(ValueError,"Capture.exe"):
                cis.open_capture(profile=profile)
            self.assertFalse(profile.exists())
            executable=self.root/cis.CAPTURE
            executable.parent.mkdir(parents=True)
            executable.write_bytes(b"test")
            cis.open_capture(profile=profile)
            self.assertEqual(start.call_args.kwargs["env"]["HOME"],str(profile))
            self.assertEqual(cis.os.environ["HOME"],"daily")
            ini=profile/"cdssetup/OrCAD_Capture/16.6.0/Capture.ini"
            self.assertIn("Enable3DViewer=False",ini.read_text(encoding="mbcs"))
            ini.write_text("[Part Management]\nConfiguration File=wrong.dbc")
            with self.assertRaisesRegex(ValueError,"未指向"):
                cis.open_capture(profile=profile)
            start.assert_called_once()

    def test_unrepresentable_profile_and_interrupted_publication_leave_no_partial_ini(self):
        import cis
        profile=self.root/"profile"
        ini=profile/"cdssetup/OrCAD_Capture/16.6.0/Capture.ini"
        with patch.object(cis,"require_idle"),patch.object(cis.subprocess,"Popen") as start, \
             patch.object(cis,"personal_config") as config,patch.dict(cis.os.environ,CDSROOT=str(self.root)):
            exe=self.root/cis.CAPTURE
            exe.parent.mkdir(parents=True)
            exe.write_bytes(b"test")
            # Simulate a legacy ANSI code page even on a UTF-8 Windows host.
            config.return_value=self.root/"test.dbc"
            with self.assertRaisesRegex(ValueError,"编码"):
                cis.profile_bytes(self.root/"\U0001f4cc.dbc",self.root,encoding="ascii")
            with patch.object(cis,"profile_bytes",side_effect=ValueError("编码")),self.assertRaises(ValueError):
                cis.open_capture(profile=profile)
            self.assertFalse(profile.exists())
            with patch.object(cis.os,"rename",side_effect=PermissionError()),self.assertRaises(PermissionError):
                cis.open_capture(profile=profile)
            self.assertFalse(ini.exists() or any(ini.parent.iterdir()))
            ini.write_bytes(b"")
            with self.assertRaisesRegex(ValueError,"空文件"):
                cis.open_capture(profile=profile)
            self.assertEqual(ini.read_bytes(),b"")
            start.assert_not_called()

    def test_unrelated_directory_and_path_to_file_are_not_selected(self):
        other=self.root/"documents"
        other.mkdir()
        file=other/"unrelated.txt"
        file.write_text("unrelated")
        with patch.object(wb,"check_installation"):
            for path in (other,file):
                with self.assertRaises(ValueError):
                    self.app.select(path)
        self.assertFalse(wb.SETTINGS.exists())
        self.assertEqual(self.app.root,self.root/"empty")

    def test_corrupt_optional_diagnostics_are_recoverable(self):
        for bad in (b"{",b"\xff",b"["*1500):
            wb.FAILURES.write_bytes(bad)
            self.assertEqual(self.app.failures(),[])
            history.record(wb.FAILURES,"C1","preview",ModelError("LIMIT"))
            self.assertEqual(self.app.failures()[0]["kind"],"LIMIT")


if __name__ == "__main__":
    unittest.main()
