"""Build JTC from the clean Windows tree into a new directory. Never copy local outputs."""
from pathlib import Path
from hashlib import file_digest
from importlib.metadata import distribution
import os
import shutil
import subprocess
import sys
import tempfile
import ssl
import zlib

ROOT = Path(__file__).resolve().parent
UI_FILES = """app.css app.js base.css geometry.js gsap.min.js icons.js index.html jtc.ico
LUCIDE-LICENSE.txt marking.js motion.js MOTION-LICENSES.txt raster.js refine.css review.js
rive.min.js scene.css scene.js ScrambleTextPlugin.min.js studio.css taxonomy.js viewer.css viewer.js""".split()


def record_bundle(app,version):
    """Keep the build inventory path-free and the manifest scoped to a fresh bundle."""
    files=[]
    for path in sorted(app.rglob("*")):
        if path.resolve()!=path:
            raise ValueError("Unexpected link in distribution")
        if path.is_file():
            with path.open("rb") as stream:
                digest=file_digest(stream,"sha256").hexdigest()
            files.append(digest+"  "+path.relative_to(app).as_posix())
    manifest=app/"notices/files.sha256"
    with manifest.open("x",encoding="utf-8",newline="\n") as stream:
        stream.write(f"JTC {version} {len(files)}\n")
        stream.writelines(row+"\n" for row in files)


def build(dest):
    if os.name!="nt" or sys.maxsize<2**32:
        raise RuntimeError("Build with Windows x64 Python")
    if dest.exists():
        raise FileExistsError(dest)
    if (ROOT/"src/ui/star.mp4").exists():
        raise RuntimeError("Build only from the clean source tree")
    dest.mkdir(parents=True)
    tmp = ROOT/"tmp"
    tmp.mkdir(exist_ok=True)
    args = []
    for file in ["src/cis_index.ps1","src/library_bridge.tcl"]:
        args.extend(["--add-data",file+":."])
    for name in UI_FILES:
        args.extend(["--add-data","src/ui/"+name+":ui"])
    with tempfile.TemporaryDirectory(dir=tmp, prefix="freeze-") as d:
        env = dict(os.environ, PYINSTALLER_CONFIG_DIR=d, TEMP=d, TMP=d, PYTHONDONTWRITEBYTECODE="1")
        for variable, directory in (("TCL_LIBRARY","tcl8.6"),("TK_LIBRARY","tk8.6")):
            source = Path(sys.base_prefix)/"tcl"/directory
            if source.is_dir():
                env[variable] = str(source)
        subprocess.run([sys.executable, "-B", "-m","PyInstaller", "--name", "JTC",
                        "--windowed","--onedir","--contents-directory","runtime","--noupx",
                        "--icon",str(ROOT/"src/ui/jtc.ico"),"--log-level","WARN","--specpath",d,
                        "--distpath",str(dest),"--workpath",str(Path(d)/"work"),
                        *[str(ROOT/v) if v.startswith("src/") else v for v in args],
                        str(ROOT/"src/desktop_app.py")], cwd=ROOT,env=env,check=True)
    app = dest/"JTC"
    for name in ("使用教程.html","setup-cis.ps1","Setup-CIS.cmd","README.md","LICENSE","check-jtc.ps1","Check-JTC.cmd"):
        shutil.copyfile(ROOT/name, app/name)
    readme=app/"README.md"
    readme.write_text(
        readme.read_text(encoding="utf-8")
        .replace("(src/ui/LUCIDE-LICENSE.txt)", "(notices/lucide.txt)")
        .replace("(src/ui/MOTION-LICENSES.txt)", "(notices/motion-licenses.txt)"),
        encoding="utf-8",
    )
    notes = app/"notices"
    notes.mkdir()
    shutil.copyfile(Path(sys.base_prefix)/"LICENSE.txt", notes/"python.txt")
    dist = distribution("pyinstaller")
    license_file = next(f for f in dist.files if f.name=="COPYING.txt" and ".dist-info/" in f.as_posix())
    shutil.copyfile(dist.locate_file(license_file),notes/"pyinstaller.txt")
    shutil.copyfile(ROOT/"src/ui/LUCIDE-LICENSE.txt",notes/"lucide.txt")
    shutil.copyfile(ROOT/"src/ui/MOTION-LICENSES.txt",notes/"motion-licenses.txt")
    from src.jtc_version import VERSION
    versions=[f"JTC {VERSION} · Windows x64","Python "+sys.version.split()[0], "PyInstaller "+dist.version,
              "pyinstaller-hooks-contrib "+distribution("pyinstaller-hooks-contrib").version,
              ssl.OPENSSL_VERSION,"zlib "+zlib.ZLIB_RUNTIME_VERSION]
    (notes/"build.txt").write_text("\n".join(versions)+"\n",encoding="utf-8")
    for file in ("JTC.exe","runtime/cis_index.ps1","runtime/library_bridge.tcl","runtime/_tcl_data/init.tcl",
                 *["runtime/ui/"+n for n in UI_FILES]):
        if not (app/file).is_file():
            raise RuntimeError("Missing "+file)
    record_bundle(app,VERSION)
    print(app)


if __name__=="__main__":
    build(Path(sys.argv[1]).resolve() if len(sys.argv)>1 else ROOT/"dist")
