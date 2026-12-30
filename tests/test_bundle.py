"""Exercise the actual Windows package verifier against a miniature temporary install."""
from importlib.util import module_from_spec, spec_from_file_location
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


ROOT=Path(__file__).resolve().parents[1]
TOOLS=ROOT if (ROOT/"build_windows.py").is_file() else ROOT/"release"
spec=spec_from_file_location("build_windows",TOOLS/"build_windows.py")
builder=module_from_spec(spec)
spec.loader.exec_module(builder)


class CheckBundle(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder=Path(temp.name).resolve()/"全新 试装"
        (self.folder/"notices").mkdir(parents=True)
        (self.folder/"runtime/ui").mkdir(parents=True)
        for path in ("Check-JTC.cmd","check-jtc.ps1"):
            shutil.copyfile(TOOLS/path,self.folder/path)
        for name in ("JTC.exe","README.md","LICENSE","使用教程.html","Setup-CIS.cmd","setup-cis.ps1",
                     "runtime/ui/index.html","runtime/library_bridge.tcl","runtime/cis_index.ps1"):
            (self.folder/name).write_bytes(b"sample")
        builder.record_bundle(self.folder,"0.1.0-preview.3")
        self.manifest=self.folder/"notices/files.sha256"
        (self.folder/"outputs").mkdir()
        (self.folder/"outputs/private").write_bytes(b"not in the manifest")

    def run_checker(self,code,*expected):
        shell=Path(os.environ["SystemRoot"])/"System32/cmd.exe"
        before={p.relative_to(self.folder):p.read_bytes() for p in self.folder.rglob("*") if p.is_file()}
        result=subprocess.run([shell,"/d","/c","Check-JTC.cmd -CheckOnly"],cwd=self.folder,capture_output=True,
                              timeout=15,creationflags=subprocess.CREATE_NO_WINDOW)
        self.assertEqual(result.returncode,code,result.stdout[-500:]+result.stderr[-500:])
        self.assertFalse(result.stderr,result.stderr[-500:])
        for status in expected:
            self.assertIn(status,result.stdout)
        self.assertNotIn(b"private",result.stdout)
        self.assertEqual(before,{p.relative_to(self.folder):p.read_bytes() for p in self.folder.rglob("*") if p.is_file()})

    def test_clean_bundle_then_missing_and_modified_files(self):
        self.run_checker(0,b"[FILES_OK]")
        (self.folder/"runtime/ui/index.html").unlink()
        (self.folder/"runtime/cis_index.ps1").write_bytes(b"corrupt")
        self.run_checker(1,b"[MISSING] runtime/ui/index.html",b"[CHANGED] runtime/cis_index.ps1")

    def test_incomplete_or_non_distribution_list_is_refused(self):
        contents=self.manifest.read_text(encoding="utf-8")
        self.manifest.write_text(contents.replace("  README.md","  outputs/private"),encoding="utf-8")
        self.run_checker(1,b"[CHECK_FAILED]")
        self.manifest.write_text(contents.splitlines()[0],encoding="utf-8")
        self.run_checker(1,b"[CHECK_FAILED]")
