"""First-run installer checks. Run only a temporary copy with no real ODBC commands."""
import os
from pathlib import Path
import re
import subprocess
import tempfile
import unittest


ROOT=Path(__file__).resolve().parents[1]
SCRIPT=ROOT/"setup-cis.ps1"
if not SCRIPT.is_file():
    SCRIPT=ROOT/"release/setup-cis.ps1"

MOCKS=r"""
function Get-TrialDsn {
    if ($env:TEST_CASE -eq 'other' -or ($env:TEST_CASE -eq 'race' -and $script:asked)){
        [pscustomobject]@{Name='JLC_Personal_166'}
    }
}
function Get-TrialDriver {
    param($Platform)
    if ($Platform -eq '32-bit' -and $env:TEST_CASE -ne 'nodriver'){
        [pscustomobject]@{Name='Microsoft Access Driver (*.mdb)'}
    }
}
function Read-TrialAnswer {
    $script:asked=$true
    Write-Host TEST_PROMPT
    if ($env:TEST_CASE -eq 'changed') { [IO.File]::AppendAllText($db,'new') }
    if ($env:TEST_CASE -eq 'cancel') { return '' }
    return 'JTC'
}
function Get-TrialPath {
    param($LiteralPath,$Name)
    if ($env:TEST_CASE -in @('foreign','redirected')) { return 'Z:\example\other.mdb' }
    return $db
}
function Add-TrialDsn {
    param($Name,$DriverName,$DsnType,$Platform,$SetPropertyValue)
    Write-Host TEST_CREATE
    if ($Name -cne 'JLC_Personal_166' -or $DriverName -cne 'Microsoft Access Driver (*.mdb)' -or
        $DsnType -cne 'User' -or $Platform -cne '32-bit' -or
        $SetPropertyValue.Count -ne 1 -or $SetPropertyValue[0] -cne "DBQ=$db"){
        throw 'Unexpected simulated registration'
    }
}
foreach ($case in $env:TEST_CASES.Split(',')) {
    $env:TEST_CASE = $case
    $script:asked = $false
    Write-Host "TEST_BEGIN $case"
    $trial = Join-Path $env:TEST_SETUP "$case\trial.ps1"
    if ($case -eq 'check') { & $trial -CheckOnly } else { & $trial }
    Write-Host "TEST_END $LASTEXITCODE"
}
exit 0
"""


class SetupTests(unittest.TestCase):
    def setUp(self):
        work=tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root=Path(work.name)/"试装 JTC"
        # Remove the registration command and registry paths before PowerShell sees the file.
        text=SCRIPT.read_text(encoding="utf-8-sig")
        text=re.sub(r'(?m)^\$key\s*=.*$',"$key = Join-Path $PSScriptRoot 'simulated.key'",text)
        for command,fake in (("Add-OdbcDsn","Add-TrialDsn"),("Get-OdbcDriver","Get-TrialDriver"),
                             ("Get-OdbcDsn","Get-TrialDsn"),("Get-ItemPropertyValue","Get-TrialPath"),
                             ("Read-Host","Read-TrialAnswer")):
            self.assertIn(command,text)
            text=text.replace(command,fake)
        self.assertNotRegex(text.lower(),r"odbc(?:dsn|driver)|hkcu:|hklm:|registry::")
        self.text=text
        self.valid="<Config><DSNName>JLC_Personal_166</DSNName><DbTableCfg><TableName>JLC_Parts</TableName></DbTableCfg></Config>"
        self.cases={}

    def trial(self,case,*,ok=False,prompt=False,write=False,config=None):
        root=self.root/case
        library=root/"outputs/JLC_CIS"
        library.mkdir(parents=True)
        (root/"trial.ps1").write_text(self.text,encoding="utf-8-sig")
        if case in ("same","foreign"):
            (root/"simulated.key").touch()
        (library/"JLC_Personal.dbc").write_text(config or self.valid)
        (library/".jlc-cadence166").touch()
        (library/"JLC_Library.olb").write_bytes(b"synthetic OLB")
        db=library/"JLC_Personal.mdb"
        db.write_bytes(b"" if case=="empty" else b"synthetic MDB")
        if case=="linked":
            os.link(db,root/"second.mdb")
        self.cases[case]=(ok,prompt,write)

    def run_cases(self):
        shell=Path(os.environ["SystemRoot"])/"System32/WindowsPowerShell/v1.0/powershell.exe"
        result=subprocess.run([shell,"-NoProfile","-NonInteractive","-ExecutionPolicy","RemoteSigned","-Command",MOCKS],cwd=self.root,
            env=dict(os.environ,TEST_SETUP=str(self.root),TEST_CASES=",".join(self.cases)),capture_output=True,timeout=20,
            creationflags=subprocess.CREATE_NO_WINDOW)
        self.assertFalse(result.stderr,result.stderr[-300:])
        self.assertEqual(result.returncode,0)
        runs=re.findall(rb"TEST_BEGIN (\w+)(.*?)TEST_END (\d+)",result.stdout,re.S)
        self.assertEqual([name.decode() for name,_,_ in runs],list(self.cases))
        for case,output,rc in runs:
            ok,prompt,write=self.cases[case.decode()]
            self.assertEqual(int(rc),0 if ok else 1,(case,output[-260:]))
            self.assertEqual(output.count(b"TEST_PROMPT"),int(prompt),case)
            self.assertEqual(output.count(b"TEST_CREATE"),int(write),case)
            self.assertEqual(b"DSN_CONFLICT" in output,case in (b"foreign",b"other"))
            self.assertEqual(b"SETUP_READY" in output,case==b"check")

    def test_setup_only_registers_an_explicitly_confirmed_user_dsn(self):
        self.trial("check",ok=True)
        self.trial("cancel",ok=True,prompt=True)
        self.trial("new",ok=True,prompt=True,write=True)
        self.trial("redirected",prompt=True,write=True)
        self.trial("nodriver")
        self.trial("other")
        self.trial("race",prompt=True)
        self.trial("same",ok=True)
        self.trial("foreign")
        self.run_cases()

    def test_reject_wrong_configuration_and_changes_while_confirming(self):
        self.trial("badtable",config=self.valid.replace("JLC_Parts","AnotherTable"))
        self.trial("wrong",config=self.valid.replace("JLC_Personal_166","Other"))
        self.trial("duplicate",config=self.valid.replace("<Config>","<Config><DSNName>Other</DSNName>"))
        self.trial("linked")
        self.trial("changed",prompt=True)
        self.trial("empty")
        self.run_cases()
