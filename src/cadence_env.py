"""Check the selected 16.6 installation without altering the user's Windows environment."""
from functools import lru_cache
import os
from pathlib import Path
import re
import subprocess


VERSION_FILES=("tools/capture/orDb_Dll_Tcl.dll","tools/pcb/bin/allegro.exe")
TCLSH="tools/tcltk/8.4/bin/tclsh84.exe"
CAPTURE="tools/capture/Capture.exe"
CIS_TEMPLATE="tools/capture/samples/Benchacc_Allegro.dbc"
DRA_TEMPLATE="share/pcb/pcb_lib/symbols/template/sym_template.dra"
PCB_BUILD=("tools/pcb/bin/create_sym.exe",DRA_TEMPLATE)
BOARD_TEMPLATE="share/pcb/translators/altium_proj_template/worklib/top/physical/Altium_Template1.brd"


class CadenceRuntimeError(RuntimeError):
    """A native tool failure affects the batch, not a particular part."""


class CadenceTimeout(CadenceRuntimeError):
    """A shared Cadence tool exceeded its deadline."""


class PcbToolsError(ValueError):
    """Only the footprints requiring this operation need to wait for a repair."""


def missing_files(base,*paths):
    missing=[]
    for relative in paths:
        path=base/relative
        try:
            if path.is_file() and path.stat().st_size:
                continue
        except OSError:
            pass
        missing.append(path.name)
    return missing


def require_pcb_tools(*paths):
    missing=missing_files(install_root(),*paths)
    if missing:
        raise PcbToolsError("此封装需要 "+"、".join(missing)+"，文件缺失、为空或无法读取。"
                            "请在「环境与库体检」中核对 16.6 组件后继续导入。")


def check_runtime(program,returncode):
    # MS-ERREF NTSTATUS. A process can fail before it produces any log output.
    code=returncode & 0xffffffff
    reasons={0xC0000135:"找不到所需的 DLL",0xC000007B:"无法加载程序或不兼容的 DLL"}
    if code in reasons:
        raise CadenceRuntimeError(f"{program} {reasons[code]}（0x{code:08X}）。"
                                  "请在「环境与库体检」中核对 16.6 安装目录及组件，检查是否混用了不同版本。")


def run_native(command,*,cwd,env,log,append=False):
    """Run one isolated tool. A 16.6 MPS handshake alone can take over a minute."""
    program=Path(command[0]).name
    timeout={"allegro.exe":150,"tclsh84.exe":90}.get(program.lower(),60)
    mode="ab" if append else "wb"
    try:
        proc=subprocess.run(command,cwd=cwd,env=env,capture_output=True,timeout=timeout,
                            creationflags=subprocess.CREATE_NO_WINDOW)
    except subprocess.TimeoutExpired as exc:
        try:
            with log.open(mode) as stream:
                stream.write((exc.stdout or b"")+(exc.stderr or b"")+f"\n[TIMEOUT] {timeout}s\n".encode())
        except OSError:
            pass  # A diagnostic write must not conceal a shared failure.
        raise CadenceTimeout(f"{program} 运行超过 {timeout} 秒。请检查 16.6 许可与后台进程，"
                             "待工具恢复后重试。") from exc
    except (FileNotFoundError,PermissionError) as exc:
        raise CadenceRuntimeError(f"未能启动 {program}。请检查 16.6 安装目录与执行权限。") from exc
    output=proc.stdout+proc.stderr
    with log.open(mode) as stream:
        stream.write(output)
    check_runtime(program,proc.returncode)
    return proc.returncode,output


def install_root(location=None):
    location=location if location is not None else os.environ.get("CDSROOT")
    if not location:
        raise ValueError("未找到 CDSROOT。请在「环境与库体检」中指定 16.6 安装目录。")
    base=Path(location)
    if not base.is_absolute() or ";" in str(base):
        raise ValueError("请指定有效的 Cadence 16.6 安装目录")
    return base.resolve()


@lru_cache(maxsize=4)
def _verify_versions(base,signature):
    # The key includes both files' identity and modification data. Failed probes are not cached.
    command=(
        "$ErrorActionPreference='Stop'; "
        "foreach ($p in '"+ "','".join(VERSION_FILES)+"') "
        "{(Get-Item -LiteralPath (Join-Path $env:CDSROOT $p)).VersionInfo.ProductVersion}"
    )
    shell=Path(os.environ["SystemRoot"])/"System32/WindowsPowerShell/v1.0/powershell.exe"
    probe=subprocess.run([shell,"-NoProfile","-NonInteractive","-Command",command],
                         env=dict(os.environ,CDSROOT=str(base)),capture_output=True,
                         timeout=15,creationflags=subprocess.CREATE_NO_WINDOW)
    versions=probe.stdout.decode("ascii",errors="replace").splitlines()
    if probe.returncode or len(versions)!=len(VERSION_FILES) or not all(re.match(r"^16\.6\b",v) for v in versions):
        raise ValueError("所选目录中的 Capture 和 Allegro 必须都是 16.6，请在「环境与库体检」中核对。")


def check_installation(root,*,location=None):
    base=install_root(location)
    if root.is_relative_to(base):
        raise ValueError("请选择 Cadence 安装目录以外的个人库目录")
    try:
        files=[(base/rel).stat() for rel in VERSION_FILES]
        _verify_versions(base,tuple((s.st_ino,s.st_size,s.st_mtime_ns) for s in files))
    except (OSError,subprocess.SubprocessError) as exc:
        raise ValueError("无法读取 Capture 和 Allegro 的版本。请指定含 tools 文件夹的 16.6 安装目录。") from exc
    if missing_files(base,TCLSH):
        raise ValueError("缺少可用的 tclsh84.exe，无法读写原理图库。请核对 16.6 的 Tcl/Tk 组件。")


def tool_environment(**overrides):
    base=install_root()
    # Desktop shortcuts and portable installs may not inherit the installer PATH.
    # Allegro 16.6 also needs FET libraries before it can even open its log.
    search=[str(base/rel) for rel in ("tools/capture","tools/pcb/bin","tools/bin",
                                      "tools/fet/bin","openaccess/bin/win32/opt")]
    if os.environ.get("PATH"):
        search.append(os.environ["PATH"])
    return dict(os.environ,CDSROOT=str(base),PATH=";".join(search),**overrides)


def pcb_environment(work):
    """Allegro's shared cdsNameServer may keep its temp directory open after exit."""
    default=Path(__file__).resolve().parents[1]/"tmp"
    parent=Path(os.environ.get("JTC_PCB_TEMP",default))
    if not parent.is_absolute() or parent.resolve()!=parent or (parent!=default and not parent.is_dir()):
        raise ValueError("请为 PCB 临时目录指定已有的绝对路径")
    scratch=parent/"cadence-16.6"
    if scratch.resolve()!=scratch or scratch.is_relative_to(work):
        raise ValueError("PCB 临时目录应独立于单次工作目录，且不可指向其他位置")
    scratch.mkdir(parents=True,exist_ok=True)
    home=work/"home"
    if home.resolve()!=home:
        raise ValueError("PCB 工作配置目录不可指向其他位置")
    home.mkdir(exist_ok=True)
    return tool_environment(HOME=str(home),TEMP=str(scratch),TMP=str(scratch))
