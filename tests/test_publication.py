"""Exercise the actual library transaction with synthetic files and no CAD or network."""
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"src"))
import import_component as ic
from test_compatibility import model


def xml_bridge(work, operation, *args):
    if operation=="inspect":
        shutil.copyfile(args[0],args[1])
        return
    source, target, _, _, check=args
    doc=ET.parse(source)
    if operation=="append":
        doc.getroot().extend(ET.parse(target).findall("Package"))
    doc.write(target,encoding="utf-8")
    shutil.copyfile(target,check)


def pcb_build(sample, directory, *, general):
    data=json.loads(sample.read_bytes())["result"]
    shapes={}
    fp,pads,_=ic.prepare(data,data["dataStr"]["head"]["c_para"]["Supplier Part"],shapes=shapes)
    directory.mkdir()
    for name in (fp+".psm",fp+".dra",*(p+".pad" for p in pads),*ic.shape_files(shapes)):
        (directory/name).write_bytes(name.encode())


class PublicationTests(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.temp=Path(temp.name)
        self.root=self.temp/"managed"
        self.pcb=self.root/"pcb"
        self.lib=self.root/ic.TOTAL
        fake=patch.multiple(ic,bridge=xml_bridge,build=pcb_build,check_installation=lambda root:None,
                            catalog_properties=lambda *args:({},""))
        fake.start()
        self.addCleanup(fake.stop)

    def add(self,code="C1",gate=None,*,different=False):
        part=model()
        part["dataStr"]["head"]["c_para"]["Supplier Part"]=code
        if different:
            rows=part["packageDetail"]["dataStr"]["shape"]
            rows[0]=rows[0].replace("~2~2~1~","~3~2~1~")
        sample=self.temp/(code+".json")
        sample.write_text(json.dumps({"success":True,"result":part}))
        return ic.run(code,self.root,sample=sample,before_commit=gate)

    def snapshot(self):
        return {f.name:f.read_bytes() for f in [self.lib,*self.pcb.iterdir()] if f.is_file()}

    def project_session(self):
        import workbench as wb
        state=patch.multiple(wb,TMP=self.temp,CACHE=self.temp/"cache",bridge=xml_bridge)
        state.start()
        self.addCleanup(state.stop)
        app=wb.Workbench(self.root)
        self.addCleanup(app.close)
        self.assertFalse(app.error,app.error)
        return app

    def test_project_export_includes_exactly_selected_definitions_and_shared_files(self):
        import csv
        import desktop_app
        self.add("C1")
        self.add("C2")
        self.add("C3",different=True)
        for path in (self.root/"private.mdb",self.pcb/"other.psm",self.pcb/"log.txt"):
            path.write_text("private")
        before=self.snapshot()
        app=self.project_session()
        folder=self.temp/"输出 子目录"
        folder.mkdir()
        chosen={row["code"]:row["revision"] for row in app.items if row["code"]!="C3"}
        with patch.object(desktop_app,"folder",side_effect=[None,folder,folder]) as pick:
            data=dict(library=str(self.root),selected=chosen,target=str(self.pcb))
            self.assertTrue(desktop_app.dispatch(app,"export",data)["cancelled"])
            result=desktop_app.dispatch(app,"export",data)
            second=desktop_app.dispatch(app,"export",data)
            self.assertEqual(pick.call_count,3)
        project=Path(result["path"])
        self.assertEqual(project.parent,folder)
        self.assertNotEqual(result["path"],second["path"])
        self.assertEqual((result["parts"],result["footprints"]),(2,1))
        lib=project/result["library"]
        self.assertEqual({p.name for p in project.iterdir()},{lib.name,"pcb","parts.csv","README.txt","SHA256SUMS.txt"})
        subset=ic.packages(lib)
        self.assertEqual(set(subset),{"JLC_C1","JLC_C2"})
        expected=ic.known_assets(subset)
        self.assertEqual({p.name for p in (project/"pcb").iterdir()},set(expected))
        checks=(project/"SHA256SUMS.txt").read_text("ascii").splitlines()
        self.assertEqual(len(checks),len(expected)+3)
        for line in checks:
            digest,name=line.split("  ")
            self.assertEqual(ic.filehash(project/name),digest)
        with (project/"parts.csv").open(encoding="utf-8-sig",newline="") as stream:
            self.assertEqual({r["立创编号"] for r in csv.DictReader(stream)},{"C1","C2"})
        (project/"pcb"/next(iter(expected))).write_bytes(b"user edit")
        self.assertEqual(self.snapshot(),before)
        self.assertEqual(app.root,self.root)

    def test_project_export_rechecks_source_selection_and_discards_incomplete_results(self):
        import project_export
        self.add()
        app=self.project_session()
        parent=self.temp/"out"
        parent.mkdir()
        chosen={"C1":app.items[0]["revision"]}
        before=self.snapshot()
        for path,selection in ((self.root,chosen),(self.pcb,chosen),(parent,{}),(parent,{"C1":"stale"}),
                               (parent,{"C2":"x"}),(parent,{"../C1":"x"})):
            with self.subTest(path=path,selection=selection),self.assertRaises(ValueError):
                app.export_project(str(self.root),selection,path)
        with self.assertRaises(ValueError):
            app.export_project("old selection",chosen,parent)
        app.busy=True
        with self.assertRaises(ValueError):
            app.export_project(str(self.root),chosen,parent)
        app.busy=False
        with ic.exclusive(self.root),self.assertRaisesRegex(ValueError,"正在导入"):
            app.export_project(str(self.root),chosen,parent)
        def wrong(work,task,*args):
            xml_bridge(work,task,*args)
            if task=="create":
                doc=ET.parse(args[-1])
                doc.find(".//Package/Defn").set("pcbFootprint","changed")
                doc.write(args[-1])
        with patch.object(ic,"bridge",side_effect=wrong),self.assertRaisesRegex(ValueError,"回读"):
            app.export_project(str(self.root),chosen,parent)
        with patch.object(project_export,"copyfile",side_effect=OSError("no space")),self.assertRaises(OSError):
            app.export_project(str(self.root),chosen,parent)
        self.assertEqual(before,self.snapshot())
        next(self.pcb.glob("*.pad")).write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError,"改变"):
            app.export_project(str(self.root),chosen,parent)
        self.assertEqual(list(parent.iterdir()),[])

    def test_project_export_rejects_unrelated_managed_destination_and_late_change(self):
        import project_export
        self.add()
        app=self.project_session()
        chosen={"C1":app.items[0]["revision"]}
        folder=self.temp/"other"/"pcb"
        folder.mkdir(parents=True)
        marker=folder.parent/ic.MARK
        write_index=project_export.write_index
        def late_change(*args):
            write_index(*args)
            marker.touch()
        with patch.object(project_export,"write_index",side_effect=late_change),self.assertRaisesRegex(ValueError,"器件库"):
            app.export_project(str(self.root),chosen,folder)
        with self.assertRaisesRegex(ValueError,"器件库"):
            app.export_project(str(self.root),chosen,folder)
        self.assertEqual(list(folder.iterdir()),[])
        if os.name=="nt":
            with self.assertRaisesRegex(ValueError,"本机磁盘"):
                app.export_project(str(self.root),chosen,Path(r"\\invalid.invalid\share"))

    def test_project_csv_prevents_formula_execution(self):
        from project_export import cell
        for word in ("=1+1","@x"," +cmd","\t-1","－1","＝HYPERLINK()","\ufeff\u200b @x"):
            self.assertTrue(cell(word).startswith("'"))
        self.assertEqual(cell(""),"")
        self.assertEqual(cell("10 kΩ"),"10 kΩ")

    def test_checked_ratings_and_model_are_one_snapshot_even_if_only_catalog_changes(self):
        import workbench as wb
        part=model()
        part["dataStr"]["head"]["c_para"]["Manufacturer Part"]="MPN-TEST"
        def fetch(code,path,*,session=None):
            path.write_text(json.dumps({"success":True,"result":part}))
            return part
        def card(volts):
            return dict(code="C1",model="MPN-TEST",notice="",props={
                "Package":"0603","Spec Tolerance":"±1%","Spec Voltage Rating":volts})
        with patch.multiple(wb,TMP=self.temp,CACHE=self.temp/"cache",bridge=xml_bridge,
                            FAILURES=self.temp/"log",read_model=fetch), \
             patch.object(ic,"catalog_properties",side_effect=AssertionError("unexpected second lookup")), \
             patch.object(wb,"product_card",side_effect=[card("50V"),card("16V")]) as lookup:
            app=wb.Workbench(self.root)
            try:
                first=app.preview("C1",with_specs=True)
                self.assertEqual(first["voltage"],"50 V")
                self.assertEqual(first["tolerance"],"1%")
                self.assertEqual(lookup.call_args.args,("C1","MPN-TEST"))
                first["voltage"]="changed"
                first["specs"]["Voltage Rating"]="changed"
                with patch.object(wb,"read_model",side_effect=AssertionError("model already checked")):
                    second=app.preview("C1",with_specs=True,recheck=first["sourceHash"])
                with self.assertRaisesRegex(ValueError,"STALE"):
                    app.preview("C1",with_specs=True,recheck=first["sourceHash"])
                check={"library":str(self.root),"sources":{"C1":first["sourceHash"]}}
                self.assertNotEqual(first["sourceHash"],second["sourceHash"])
                with self.assertRaisesRegex(ValueError,"预检"):
                    app.start("C1",checked=check)
                self.assertFalse(self.root.exists())
                check["sources"]["C1"]=second["sourceHash"]
                app.cards["C1"]["props"]["Spec Voltage Rating"]="changed"
                app.start("C1",checked=check).result(5)
                self.assertEqual(app.jobs[0]["status"],"已导入",app.jobs)
                self.assertEqual(app.items[0]["voltage"],"16 V")
                self.assertEqual(lookup.call_count,2)
                ic.catalog_properties.assert_not_called()
            finally:
                app.close()

    def test_post_commit_cleanup_error_preserves_success_and_reports_own_directory(self):
        with patch.object(ic.shutil,"rmtree",side_effect=PermissionError("busy")) as clean:
            message=self.add()
        work,=clean.call_args.args
        self.assertIn("清理",message)
        self.assertIn(str(work),message)
        self.assertEqual(work.parent,self.root)
        self.assertTrue(self.lib.is_file())
        before=self.snapshot()
        self.assertTrue(self.add().startswith("已存在"))
        self.assertEqual(before,self.snapshot())

    def test_shape_drawings_share_one_isolated_session_and_fail_closed(self):
        import probe_0603_pcb as pcb
        from test_compatibility import Geometry
        part=model()
        part["packageDetail"]["dataStr"]["shape"]=[Geometry.bevel,Geometry.diamond.replace("~~1~","~~5~")]
        sample=self.temp/"sample.json"
        sample.write_text(json.dumps({"result":part}))
        template=self.temp/pcb.DRA_TEMPLATE
        template.parent.mkdir(parents=True)
        template.write_bytes(b"clean")
        shapes={}
        _,fp,stacks=pcb.build_commands(part,general=True,shapes=shapes)
        self.assertEqual(len(shapes),5)
        sessions=[]
        def invoke(cmd,*,cwd,env,log):
            if cmd[0].name=="allegro.exe":
                self.assertEqual(cmd[-1],"blank.dra")
                text=(cwd/cmd[-2]).read_text()
                sessions.append(text)
                if "axlDBCreateShape" in text:
                    for name in shapes:
                        (cwd/(name+".dra")).write_bytes(b"shape")
                else:
                    (cwd/(fp+".dra")).write_bytes(b"package")
                    for name in stacks:
                        (cwd/(name+".pad")).write_bytes(b"pad")
            else:
                (cwd/cmd[-1]).write_bytes(b"compiled")
            return 0,b"ok\n"
        with patch.object(pcb,"pcb_environment",return_value={"CDSROOT":str(self.temp)}), \
             patch.object(pcb,"require_pcb_tools"), patch.object(pcb,"run_native",side_effect=invoke) as call:
            pcb.build(sample,self.pcb,general=True)
            self.assertEqual(len(sessions),2)
            self.assertEqual(sessions[0].count("axlDBCreateShape"),5)
            self.assertEqual(sessions[0].count("axlDeleteObject"),4)
            self.assertNotIn("axlDeleteObject",sessions[1])
            self.assertEqual(len(list(self.pcb.glob("*.ssm"))),5)
            for log in (b"t\nnil\r\n",b"t\n*Error* failed\n",b"ok\n"):
                call.reset_mock()
                call.side_effect=None
                call.return_value=0,log
                with self.subTest(log=log),self.assertRaises(RuntimeError):
                    pcb.build(sample,self.temp/str(len(log)),general=True)
                self.assertEqual(call.call_count,1)
        self.assertEqual(template.read_bytes(),b"clean")

    def test_reported_steps_follow_real_work_and_skip_native_rebuild_on_reuse(self):
        sample=self.temp/"record.json"
        sample.write_text(json.dumps({"success":True,"result":model()}))
        steps=[]
        ic.run("C1",self.root,sample=sample,progress=steps.append)
        self.assertEqual(steps,["检查目标库","核对器件参数","生成 PCB 封装","生成并回读原理图","写入器件库"])
        steps.clear()
        ic.run("C1",self.root,progress=steps.append)
        self.assertEqual(steps,["检查目标库","读取原理图库","核对已有封装"])

    def test_bevel_and_rotated_square_both_appear_in_stencil_review(self):
        from test_compatibility import Geometry
        part=model()
        part["packageDetail"]["dataStr"]["shape"]=[Geometry.bevel,Geometry.diamond.replace("~~1~","~~5~")]
        self.assertIn("异形焊盘 1、5",ic.paste_review(part))

    def test_shape_symbols_are_verified_and_reused_as_part_of_the_footprint(self):
        import cadence_env as env
        from test_compatibility import Geometry
        template=self.temp/env.BOARD_TEMPLATE
        template.parent.mkdir(parents=True)
        template.write_bytes(b"board")
        part=model()
        part["packageDetail"]["dataStr"]["shape"]=[Geometry.custom]
        with patch.dict(os.environ,CDSROOT=str(self.temp)), \
             patch.object(sys.modules[__name__],"model",return_value=part),patch("check_pcb_placement.verify") as verify:
            verify.side_effect=ValueError("轮廓不符")
            with self.assertRaisesRegex(RuntimeError,"轮廓不符"):
                self.add()
            self.assertFalse(self.lib.exists() or any(self.pcb.iterdir()))
            verify.side_effect=None
            self.add()
            template.unlink()
            self.add("C2")
            self.assertEqual(verify.call_count,2)
            self.assertEqual(len(list(self.pcb.glob("*.ssm"))),2)
            self.assertEqual(len(list(self.pcb.glob("*.dra"))),3)
            next(self.pcb.glob("*.ssm")).write_bytes(b"changed")
            with self.assertRaisesRegex(RuntimeError,"已改变"):
                self.add("C2")

    def test_missing_trial_board_defers_only_new_footprints_needing_placement(self):
        import cadence_env as env
        import workbench as wb
        from test_compatibility import Geometry
        def lookup(code,path,*,session=None):
            part=model()
            part["dataStr"]["head"]["c_para"]["Supplier Part"]=code
            if code=="C1":
                part["packageDetail"]["dataStr"]["shape"]=[Geometry.custom]
            path.write_text(json.dumps({"success":True,"result":part}))
            return part
        board=self.temp/"cad"/env.BOARD_TEMPLATE
        board.parent.mkdir(parents=True)
        board.touch()
        with patch.dict(os.environ,CDSROOT=str(self.temp/"cad")), \
             patch.multiple(wb,TMP=self.temp,CACHE=self.temp/"cache",bridge=xml_bridge,
                            FAILURES=self.temp/"log",read_model=lookup), \
             patch.object(ic,"build",wraps=pcb_build) as build,patch("check_pcb_placement.verify") as verify:
            app=wb.Workbench(self.root)
            try:
                app.start("C1 C2").result(5)
                self.assertEqual([j["status"] for j in app.jobs],["失败","已导入"],app.jobs)
                self.assertEqual(app.jobs[0]["kind"],"PCB_TOOLS")
                self.assertIn(board.name,app.jobs[0]["message"])
                self.assertEqual(set(ic.packages(self.lib)),{"JLC_C2"})
                self.assertEqual(app.state()["resumable"],["C1"])
                self.assertEqual(build.call_count,1)
                verify.assert_not_called()
                board.write_bytes(b"board")
                with patch.object(wb,"read_model",side_effect=AssertionError("repeat download")):
                    app.start("C1",resume=True,batch_id=app.batch_id).result(5)
                self.assertEqual(set(ic.packages(self.lib)),{"JLC_C1","JLC_C2"})
                verify.assert_called_once()
                self.assertEqual(app.state()["resumable"],[])
            finally:
                app.close()

    def test_broken_first_cis_template_fails_before_any_library_or_footprint_write(self):
        import cadence_env as env
        import cis
        template=self.temp/"cad"/env.CIS_TEMPLATE
        template.parent.mkdir(parents=True)
        with patch.dict(os.environ,CDSROOT=str(self.temp/"cad")),patch.object(ic,"PERSONAL",self.root), \
             patch.object(ic,"read_model") as fetch,patch.object(ic,"publish") as publish:
            for payload in (None,b"",b"<Cfg/>",b"<bad"):
                if payload is not None:
                    template.write_bytes(payload)
                with self.assertRaisesRegex(ValueError,"Benchacc_Allegro"):
                    self.add()
            fetch.assert_not_called()
            publish.assert_not_called()
            self.assertFalse(self.lib.exists() or self.pcb.exists())
            cfg=self.root/"JLC_Personal.dbc"
            cfg.write_text(f"<Config><DSNName>{cis.DSN}</DSNName><DbTableCfg><TableName>{cis.TABLE}</TableName></DbTableCfg></Config>")
            self.assertIsNone(cis.prepare_index(self.root))

    def test_reuse_and_previous_library(self):
        self.add()
        original=self.snapshot()
        with patch.object(ic,"build",side_effect=AssertionError("already built")):
            self.assertIn("已存在",self.add())
            self.assertEqual(self.snapshot(),original)
            self.add("C2")
        self.assertEqual((self.root/"previous.olb").read_bytes(),original[ic.TOTAL])
        self.assertEqual(set(ic.packages(self.lib)),{"JLC_C1","JLC_C2"})
        self.assertEqual(len(list(self.pcb.iterdir())),3)

    def test_missing_known_asset_cannot_be_silently_rebuilt(self):
        self.add()
        next(self.pcb.glob("*.pad")).unlink()
        before=self.snapshot()
        with self.assertRaisesRegex(RuntimeError,"缺少"):
            self.add("C2")
        self.assertEqual(self.snapshot(),before)

    def test_library_inspection_checks_shared_assets_once_and_flags_all_owners(self):
        import workbench as wb
        self.add()
        self.add("C2")
        with patch.multiple(wb,bridge=xml_bridge,TMP=self.temp,CACHE=self.temp/"cache"):
            with patch.object(ic,"filehash",wraps=ic.filehash) as sha:
                items=wb.inspect_library(self.root)
                self.assertEqual(sha.call_count,3)
                self.assertFalse(any(i["assetIssue"] for i in items))
            next(self.pcb.glob("*.pad")).unlink()
            before=self.snapshot()
            items=wb.inspect_library(self.root)
            self.assertTrue(all("缺少" in i["assetIssue"] for i in items))
            app=wb.Workbench(self.root)
            self.addCleanup(app.close)
            with self.assertRaisesRegex(ValueError,"缺少"):
                app.preview("C2")
            with self.assertRaisesRegex(ValueError,"缺少"):
                app.start("C1",checked={"library":str(self.root),"sources":{"C1":"existing"}})
            self.assertEqual(self.snapshot(),before)

    def test_bad_manifest_does_not_become_a_cache_hit(self):
        self.add()
        doc=ET.parse(self.lib)
        field=doc.find(".//SymbolUserProp/Defn[@name='JLC_ASSET_HASHES']")
        for val in ("{}","not json","[]",'{"../bad":"any"}'):
            field.set("val",val)
            doc.write(self.lib)
            with self.subTest(val=val),self.assertRaisesRegex(RuntimeError,"校验"):
                self.add()

    def test_cis_inspection_checks_paths_and_reads_version_copies(self):
        import library_health as health
        self.add()
        lib=ic.packages(self.lib)
        work=self.temp/"check"
        work.mkdir()
        symbol=self.root/"cis_symbols"/"JLC_C1_aaaaaaaaaaaa.olb"
        symbol.parent.mkdir()
        shutil.copyfile(self.lib,symbol)
        fp=lib["JLC_C1"].find("Defn").get("pcbFootprint")
        row=dict(code="C1",footprint=fp,symbol=str(symbol.with_suffix("")/"JLC_C1"))
        with patch.object(ic,"bridge",wraps=xml_bridge) as bridge:
            health.verify_symbols(self.root,lib,[row],work)
            self.assertNotIn(symbol,bridge.call_args.args)
            self.assertEqual(bridge.call_args.args[2].parent,work)
        for wrong in ([],[row,row],[dict(row,footprint="bad")],
                      [dict(row,symbol=str(self.temp/"wrong"/"JLC_C1"))]):
            with self.assertRaises(ValueError),patch.object(ic,"bridge",side_effect=AssertionError("untrusted")):
                health.verify_symbols(self.root,lib,wrong,work)
        symbol.write_bytes(symbol.read_bytes().replace(fp.encode(),b"old"))
        with self.assertRaisesRegex(ValueError,"不符"):
            health.verify_symbols(self.root,lib,[row],work)

    def test_cis_reuse_validates_content_and_does_not_replace_a_concurrent_version(self):
        import cis
        self.add()
        library=ic.packages(self.lib)
        def versions(label,bridge=xml_bridge):
            work=self.temp/label
            work.mkdir()
            return cis.symbol_paths(self.root,library,work,bridge)
        def collide(work,*args):
            xml_bridge(work,*args)
            (self.root/"cis_symbols"/args[2].name).write_bytes(b"other")
        with self.assertRaisesRegex(ValueError,"同名"):
            versions("race",collide)
        target,=(self.root/"cis_symbols").glob("*.olb")
        self.assertEqual(target.read_bytes(),b"other")
        target.unlink()
        generated=versions("fresh")
        self.assertEqual(generated,versions("reuse"))
        target.write_bytes(b"<Lib/>")
        with self.assertRaisesRegex(ValueError,"不符"):
            versions("mismatch")
        self.assertEqual(target.read_bytes(),b"<Lib/>")

    def test_wrong_config_or_shared_database_prevents_cis_publication(self):
        import cis
        import os
        self.add()
        cfg=self.root/"JLC_Personal.dbc"
        cfg.write_text("<Config><DSNName>SomeoneElse</DSNName></Config>")
        library=ic.packages(self.lib)
        with patch.object(cis.subprocess,"run",side_effect=AssertionError("database opened")):
            with self.assertRaisesRegex(ValueError,"DBC"):
                cis.publish(self.root,library,self.temp,xml_bridge)
            cfg.unlink()
            external=self.temp/"other.mdb"
            external.write_bytes(b"preserve me")
            os.link(external,self.root/"JLC_Personal.mdb")
            with self.assertRaisesRegex(ValueError,"其他"):
                cis.publish(self.root,library,self.temp,xml_bridge)
        self.assertFalse((self.root/"cis_symbols").exists())
        self.assertEqual(external.read_bytes(),b"preserve me")

    def test_personal_index_text_limits_are_checked_before_publishing_any_new_asset(self):
        import cis
        self.add()
        before=self.snapshot()
        with patch.object(ic,"PERSONAL",self.root),patch.object(ic,"prepare_index"), \
             patch.object(ic,"publish") as publish:
            with patch.object(ic,"catalog_properties",return_value=({"Manufacturer":"\U0001f4cc"*128},"")):
                with self.assertRaisesRegex(RuntimeError,"Manufacturer.*255"):
                    self.add("C2",different=True)
            self.assertEqual(before,self.snapshot())
            publish.assert_not_called()
            part=ic.packages(self.lib)["JLC_C1"]
            self.assertEqual(len(cis.index_row("JLC_C1",part,"x"*255)),len(cis.FIELDS))
            with self.assertRaisesRegex(ValueError,"Schematic Part.*255"):
                cis.index_row("JLC_C1",part,"x"*256)
    def test_new_collision_never_becomes_an_unverified_asset(self):
        def collide(raw,fp,pcb,work,digests):
            (pcb/(fp+".dra")).write_bytes(b"someone else")
        with self.assertRaisesRegex(RuntimeError,"同名"):
            self.add(gate=collide)
        self.assertFalse(self.lib.exists())
        self.assertEqual([p.read_bytes() for p in self.pcb.iterdir()],[b"someone else"])

    def test_new_library_collision_never_replaces_other_writer(self):
        def collide(*args):
            self.lib.write_bytes(b"other library")
        with self.assertRaisesRegex(RuntimeError,"同名"):
            self.add(gate=collide)
        self.assertEqual(self.lib.read_bytes(),b"other library")
        self.assertFalse(list(self.pcb.iterdir()))

    def test_worker_checks_reviewed_bytes_before_conversion(self):
        import workbench as wb
        sample=self.temp/"source.json"
        original=json.dumps({"success":True,"result":model()}).encode()
        sample.write_bytes(original)
        digest=wb.filehash(sample)
        # Same identity, but its preview is no longer what would be imported.
        sample.write_bytes(original.replace(b"~2~2~1~",b"~3~2~1~"))
        with patch("model_source.fetch",side_effect=AssertionError("network")), \
             patch.object(ic,"build",side_effect=AssertionError("CAD")):
            with self.assertRaisesRegex(RuntimeError,"预检"):
                ic.run("C1",self.root,sample=sample,expected_source=digest)
            with self.assertRaisesRegex(RuntimeError,"预检"):
                ic.run("C1",self.root,expected_source="existing")
        self.assertFalse(self.lib.exists() or any(self.pcb.iterdir()))
        sample.write_bytes(original)
        self.assertIn("已导入",ic.run("C1",self.root,sample=sample,expected_source=digest))
        with self.assertRaisesRegex(RuntimeError,"预检"):
            ic.run("C1",self.root,sample=sample,expected_source=digest)
        self.assertIn("已存在",ic.run("C1",self.root,expected_source="existing"))

    def test_different_hashes_for_shared_files_stop_further_writes(self):
        self.add()
        self.add("C2")
        doc=ET.parse(self.lib)
        field=doc.find(".//SymbolUserProp/Defn[@name='JLC_ASSET_HASHES']")
        manifest=json.loads(field.get("val"))
        manifest[next(iter(manifest))]="0"*64
        field.set("val",json.dumps(manifest))
        doc.write(self.lib)
        original=self.snapshot()
        with self.assertRaisesRegex(RuntimeError,"冲突"):
            self.add("C3")
        self.assertEqual(self.snapshot(),original)

    def test_marker_is_locked_through_publication(self):
        with ic.exclusive(self.root):
            with self.assertRaisesRegex(ValueError,"正在导入"):
                self.add()
        self.assertFalse(self.lib.exists())
        self.add()

    def test_real_library_lock_stops_remaining_downloads_then_continues_once(self):
        import desktop_app
        import workbench as wb
        seen=[]
        def fetch(code,path,*,session=None):
            seen.append(code)
            part=model()
            part["dataStr"]["head"]["c_para"]["Supplier Part"]=code
            path.write_text(json.dumps({"success":True,"result":part}))
            return part
        with patch.multiple(wb,TMP=self.temp,CACHE=self.temp/"cache",bridge=xml_bridge,
                            FAILURES=self.temp/"log",read_model=fetch):
            app=wb.Workbench(self.root)
            try:
                with ic.exclusive(self.root):
                    with patch.object(desktop_app,"check_installation"):
                        response=desktop_app.dispatch(app,"start",dict(text="C1 C2 C3",library=str(self.root)))
                    self.assertIn("正在导入",response["notStarted"])
                    self.assertEqual(seen,[])
                    self.assertFalse(app.jobs)
                    # A contending process may also acquire the lock after the desktop precheck.
                    app.start("C1 C2 C3").result(5)
                    self.assertEqual(seen,["C1"])
                    self.assertEqual([job["status"] for job in app.jobs],["失败","待处理","待处理"])
                    self.assertEqual([f["kind"] for f in app.failures()],["LIBRARY_WRITE"])
                    self.assertEqual(app.state()["resumable"],["C1","C2","C3"])
                    self.assertEqual(list(self.root.iterdir()),[self.root/ic.MARK])
                app.start("C1 C2 C3",resume=True,batch_id=app.batch_id).result(5)
                self.assertEqual(seen,["C1","C2","C3"])
                self.assertTrue(all(j["status"]=="已导入" for j in app.jobs),app.jobs)
                self.assertEqual(set(ic.packages(self.lib)),{"JLC_C1","JLC_C2","JLC_C3"})
            finally:
                app.close()

    def test_read_only_location_and_unsupported_links_are_named_without_damaging_prior_library(self):
        import failure_history as history
        with patch.object(Path,"mkdir",side_effect=PermissionError()):
            with self.assertRaisesRegex(ValueError,"写入") as busy:
                self.add()
        self.assertEqual(history.failure_kind(busy.exception),"LIBRARY_WRITE")
        self.add()
        before=self.snapshot()
        with patch.object(ic.os,"link",side_effect=OSError("unsupported")):
            with self.assertRaisesRegex(RuntimeError,"硬链接") as blocked:
                self.add("C2",different=True)
        self.assertEqual(history.failure_kind(blocked.exception),"LIBRARY_WRITE")
        self.assertEqual(before,self.snapshot())

    def test_interrupted_copy_removes_new_links(self):
        self.add()
        original=self.snapshot()
        copy=shutil.copyfile
        def interrupted(src,dest):
            if dest.name=="previous.olb":
                raise KeyboardInterrupt()
            return copy(src,dest)
        with patch.object(ic.shutil,"copyfile",side_effect=interrupted),self.assertRaises(KeyboardInterrupt):
            self.add("C2",different=True)
        self.assertEqual(self.snapshot(),original)

    def test_interrupt_after_commit_preserves_published_assets(self):
        self.add()
        replace=ic.os.replace
        def committed(src,dest):
            replace(src,dest)
            if dest==self.lib:
                raise KeyboardInterrupt()
        with patch.object(ic.os,"replace",side_effect=committed),self.assertRaises(KeyboardInterrupt):
            self.add("C2",different=True)
        self.assertIn("已存在",self.add("C2",different=True))

    def test_interrupted_replace_rolls_back_only_our_files(self):
        self.add()
        original=self.snapshot()
        replace=ic.os.replace
        def busy(source,dest):
            if dest==self.lib:
                # An external tool replaced a newly linked file in the meantime.
                dra=next(p for p in self.pcb.glob("*.dra") if p.name not in original)
                dra.unlink()
                dra.write_bytes(b"new unrelated copy")
                raise PermissionError()
            replace(source,dest)
        with patch.object(ic.os,"replace",side_effect=busy),self.assertRaisesRegex(RuntimeError,"无法更新"):
            self.add("C2",different=True)
        after=self.snapshot()
        self.assertEqual({k:after[k] for k in original},original)
        self.assertEqual([v for k,v in after.items() if k not in original],[b"new unrelated copy"])

    def test_changed_library_or_shared_asset_never_gets_overwritten(self):
        self.add()
        def edit(raw,fp,pcb,work,digests):
            next(pcb.glob("*.pad")).write_bytes(b"external edit")
        original=self.lib.read_bytes()
        with self.assertRaisesRegex(RuntimeError,"变"):
            self.add("C2",gate=edit)
        self.assertEqual(self.lib.read_bytes(),original)
        def change(raw,fp,pcb,work,digests):
            self.lib.write_bytes(b"manual edit")
        with self.assertRaisesRegex(RuntimeError,"总库"):
            self.add("C3",gate=change,different=True)
        self.assertEqual(self.lib.read_bytes(),b"manual edit")

    def test_foreign_directory_is_never_adopted(self):
        self.root.mkdir()
        self.lib.write_bytes(b"not owned")
        with self.assertRaises(ValueError):
            self.add()
        self.assertEqual(list(self.root.iterdir()),[self.lib])


if __name__=="__main__":
    unittest.main()
