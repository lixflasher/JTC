"""Publish a searchable, independent Capture CIS index of the managed OLB."""
import hashlib
from catalog import domestic_url
from cadence_env import CAPTURE, CIS_TEMPLATE, install_root, missing_files, tool_environment
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import winreg
import xml.etree.ElementTree as ET


DSN = "JLC_Personal_166"
PERSONAL = Path(__file__).resolve().parents[1]/"outputs"/"JLC_CIS"
TABLE = "JLC_Parts"
FIELDS = ("Part Number", "Part Type", "Value", "Manufacturer Part Number", "Manufacturer",
          "Package", "Voltage", "Tolerance", "Temperature Coefficient",
          "Schematic Part", "Allegro PCB Footprint", "Datasheet", "LCSC URL", "Review")


def same_location(candidate, expected):
    """A workspace junction can change the spelling of an existing absolute path."""
    if not candidate.is_absolute() or not expected.is_absolute():
        return False
    if candidate == expected:
        return True
    try:
        return candidate.samefile(expected)
    except OSError:
        return False


def index_files(root):
    """Check the managed files before using Jet, including on the first sync before ODBC setup."""
    config=root/"JLC_Personal.dbc"
    database=root/"JLC_Personal.mdb"
    directory=root/"cis_symbols"
    if root.resolve()!=root.absolute() or directory.is_symlink() or directory.resolve()!=directory.absolute():
        raise ValueError("CIS 符号目录指向了其他位置。请检查个人库副本。")
    for path in (config,database):
        if path.is_symlink() or (path.exists() and (not path.is_file() or path.stat().st_nlink!=1)):
            raise ValueError("个人 CIS 文件指向其他位置或有其他硬链接，请检查库副本")
    if database.exists() and not database.stat().st_size:
        raise ValueError("个人 CIS 的 MDB 是空文件，请核对库备份后再导入。")
    if not config.exists():
        return config,database
    try:
        document=ET.parse(config)
    except ET.ParseError as error:
        raise ValueError("个人 CIS 的 DBC 无法读取，请检查库副本") from error
    if not expected_config(document):
        raise ValueError("个人 DBC 指向了其他数据源或数据表，请核对个人库副本")
    return config,database


def expected_config(document):
    return (len(document.findall("DSNName"))==1 and document.findtext("DSNName")==DSN
            and len(document.findall("DbTableCfg"))==1 and len(document.findall("DbTableCfg/TableName"))==1
            and document.findtext("DbTableCfg/TableName")==TABLE)


class TemplateError(ValueError):
    """Selecting a complete Capture installation may restore first-time setup."""


def prepare_index(root):
    """Validate the first-use DBC in memory before committing the OLB or PCB."""
    config,_=index_files(root)
    profile_bytes(config,root)
    if not cis_shell().is_file():
        raise ValueError("未找到 32 位 Windows PowerShell，无法同步个人 CIS。也可另选独立 OLB 库。")
    if config.exists():
        return None
    template=install_root()/CIS_TEMPLATE
    try:
        document=make_config(template)
        if not expected_config(document):
            raise ValueError("unexpected table or DSN")
        return ET.tostring(document,encoding="utf-8",xml_declaration=True,short_empty_elements=False)
    except (OSError,ET.ParseError,LookupError,AttributeError,ValueError,RecursionError) as error:
        raise TemplateError(f"首次创建个人 CIS 需要可用的 {template.name}，请检查 Capture 16.6 样例组件，"
                            "或另选独立目录生成 OLB 和 PCB。") from error


def registered_database():
    """Return only the user DSN setting. Never open the database during discovery."""
    try:
        key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, rf"Software\ODBC\ODBC.INI\{DSN}",
                             0, winreg.KEY_READ | winreg.KEY_WOW64_32KEY)
    except FileNotFoundError:
        return None
    with key:
        try:
            value = winreg.QueryValueEx(key, "DBQ")[0]
        except FileNotFoundError:
            value = None
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"已有 {DSN} 用户数据源，但没有有效的数据库路径。请保留原设置并核对。")
    return Path(value)


def personal_config():
    """Check the private DSN before either the smoke test or Capture opens it."""
    config,database=index_files(PERSONAL)
    if not config.is_file() or not database.is_file():
        raise ValueError(f"个人 CIS 配置或数据库缺失，请检查 {PERSONAL}")
    registered = registered_database()
    if registered is None:
        raise ValueError(f"缺少 32 位用户数据源 {DSN}，请按使用教程配置个人 CIS")
    if not same_location(registered, database):
        raise ValueError(f"{DSN} 数据源指向其他库，请从原 JTC 目录打开个人 CIS，勿覆盖已有配置")
    return config


def cis_shell():
    return Path(os.environ["SystemRoot"])/"SysWOW64/WindowsPowerShell/v1.0/powershell.exe"


def read_index(work,*,local_root=None):
    """Read the registered DSN or check a standalone MDB on a private copy."""
    exe = cis_shell()
    local=""
    if local_root is not None:
        config,database=index_files(local_root)
        if not config.is_file() or not database.is_file():
            raise ValueError("本目录缺少个人 CIS 配置或数据库，请先核对入库结果。")
        copy=work/"index-copy.mdb"
        with database.open("rb") as source,copy.open("xb") as target:
            shutil.copyfileobj(source,target)
        local=str(copy)
    command = """
    $ErrorActionPreference = 'Stop'
    if ($env:CHECK_LOCAL) {
        $builder = New-Object System.Data.OleDb.OleDbConnectionStringBuilder
        $builder.Provider = 'Microsoft.Jet.OLEDB.4.0'
        $builder['Data Source'] = $env:CHECK_LOCAL
        $builder['Mode'] = 'Read'
        $conn = New-Object System.Data.OleDb.OleDbConnection($builder.ConnectionString)
    } else {
        $conn = New-Object System.Data.Odbc.OdbcConnection("DSN=$env:CHECK_DSN")
    }
    $conn.Open()
    try {
        $cmd = $conn.CreateCommand()
        $cmd.CommandText = "SELECT [Part Number],[Part Type],[LCSC URL],[Datasheet],[Schematic Part],[Allegro PCB Footprint] FROM [$env:CHECK_TABLE]"
        $data = New-Object System.Data.DataTable
        $data.Load($cmd.ExecuteReader())
        $rows = @($data | ForEach-Object {
            @{code=$_.'Part Number'; kind=$_.'Part Type'; product=$_.'LCSC URL'; pdf=$_.'Datasheet'; symbol=$_.'Schematic Part'; footprint=$_.'Allegro PCB Footprint'}
        })
        [IO.File]::WriteAllText($env:CHECK_OUTPUT,(ConvertTo-Json -InputObject $rows -Compress))
    } finally { $conn.Dispose() }
    """
    path = work/"index.json"
    env = dict(os.environ, CHECK_LOCAL=local, CHECK_DSN="" if local else DSN, CHECK_TABLE=TABLE, CHECK_OUTPUT=str(path))
    with (work/"odbc.log").open("wb") as log:
        status = subprocess.run([exe,"-NoProfile","-NonInteractive","-Command",command],
                                env=env,stdout=log,stderr=log,timeout=20,
                                creationflags=subprocess.CREATE_NO_WINDOW)
    if status.returncode:
        if local:
            raise RuntimeError("32 位 Jet 无法读取本目录的 MDB 副本，请核对数据库与驱动")
        raise RuntimeError("32 位 ODBC 查询失败，请检查个人 CIS 数据源和 32 位 Access 驱动")
    return json.loads(path.read_text(encoding="utf-8-sig"))


def verify_profile(ini,config):
    """Refuse to start with another library, without rewriting an existing INI."""
    if not ini.stat().st_size:
        raise ValueError(f"个人窗口配置是空文件，已保留原文件。请关闭 Capture 后仅备份并移走 {ini}，"
                         "再打开个人 CIS。不要改动日常 Capture.ini。")
    section = ""
    paths = []
    for line in ini.read_text(encoding="mbcs",errors="replace").splitlines():
        line = line.strip()
        if line.startswith("[") and line.endswith("]"):
            section = line.casefold()
        key,_,value = line.partition("=")
        if section=="[part management]" and key.strip().casefold()=="configuration file":
            paths.append(Path(value.strip().strip('"')))
    if len(paths)!=1 or not same_location(paths[0],config):
        raise ValueError(f"个人窗口的 CIS 配置未指向 {config}，已停止启动。请检查 {ini}，不要改动日常 Capture.ini。")


def require_idle(exe):
    """Only interactive sessions need this guard. Never close other processes."""
    cmd=Path(os.environ["SystemRoot"])/"System32/tasklist.exe"
    try:
        tasks=subprocess.run([cmd,"/FI","IMAGENAME eq "+exe,"/FO","CSV","/NH"],
                             capture_output=True,check=True,timeout=10,creationflags=subprocess.CREATE_NO_WINDOW)
    except (OSError,subprocess.SubprocessError) as exc:
        raise RuntimeError("无法确认 "+exe+" 的运行状态，未启动新窗口。") from exc
    if ('"'+exe.lower()+'"').encode() in tasks.stdout.lower():
        if exe.lower()=="capture.exe":
            raise RuntimeError("Capture 已在运行，保留当前窗口。若已打开个人 CIS，可直接在原理图按 Z。否则请保存工程，退出后再打开个人 CIS。")
        raise RuntimeError(exe+" 已在运行，跳过该端实测")


def profile_bytes(config,root,*,encoding="mbcs"):
    text=(f"[Part Management]\nConfiguration File={config}\n"
          "[Footprint Viewer Type]\nType=Allegro\n"
          f"[Allegro Footprints]\nDir0={root/'pcb'}\n"
          f"[Part Library Directories]\nDir0={root}\n"
          "[Application]\nVersion=16.6.0.d001\n"
          "[Preferences]\nEnableStartPage=False\nEnable3DViewer=False\n"
          "[Window Placement]\nShow...........=ShowMaximized\n"
          "[Docking]\nsession_show=0\n").replace("\n","\r\n")
    try:
        payload=text.encode(encoding)
        if payload.decode(encoding)==text:
            return payload
    except UnicodeError:
        pass
    raise ValueError("当前 Windows 编码无法完整保存个人 CIS 路径。请保留原库，"
                     r"在简短的英文路径（例如 D:\JTC）重新解压试用包。")


def open_capture(project=None, *, profile=None):
    """Start a private Capture session without changing the daily profile."""
    require_idle("Capture.exe")
    config = personal_config()
    base=install_root()
    if missing_files(base,CAPTURE):
        raise ValueError("找不到可用的 Capture.exe，请在「环境与库体检」中核对 16.6 安装目录。")
    profile = profile or PERSONAL.parent / "capture_profile"
    ini = profile / "cdssetup/OrCAD_Capture/16.6.0/Capture.ini"
    if ini.resolve()!=ini.absolute() or ini.is_symlink():
        raise ValueError("个人窗口配置指向了其他位置，未启动 Capture。")
    if not ini.exists():
        payload=profile_bytes(config,PERSONAL)
        ini.parent.mkdir(parents=True,exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=ini.parent,delete=False) as stream:
            temp=Path(stream.name)
        try:
            temp.write_bytes(payload)
            verify_profile(temp,config)
            # On Windows, rename fails if a concurrent launch created Capture.ini.
            os.rename(temp,ini)
        finally:
            temp.unlink(missing_ok=True)
    verify_profile(ini,config)
    command = [base/CAPTURE]
    if project:
        command.append(Path(project).resolve())
    return subprocess.Popen(command, cwd=profile, env=tool_environment(HOME=str(profile)))


def make_config(template):
    doc = ET.parse(template)
    root = doc.getroot()
    root.find("DSNName").text = DSN
    root.find("RefDesAssoc").clear()
    tables = root.findall("DbTableCfg")
    table = tables[0]
    for extra in tables[1:]:
        root.remove(extra)
    table.find("TableName").text = TABLE
    defs = {f.findtext("DBFieldName"):f for f in table.findall("DbFieldDef")}
    for field in defs.values():
        table.remove(field)
    for index,name in enumerate(FIELDS):
        field = ET.fromstring(ET.tostring(defs.get(name,defs["Description"])))
        field.set("indx",str(index))
        field.find("DBFieldName").text = name
        if name == "LCSC URL":
            field.find("Browse").text = "1"
        table.append(field)
    return root


def canonical_symbol(pkg):
    return ET.canonicalize(ET.tostring(pkg,encoding="unicode"),strip_text=True)


def verify_versions(packages, originals, work, bridge):
    """Inspect copies so Capture never opens the live version files for verification."""
    names=list(originals)
    for start in range(0,len(names),15):
        batch=names[start:start+15]
        args=[]
        for name in batch:
            original=originals[name]
            if not re.fullmatch(r"JLC_C[1-9][0-9]{0,11}",name):
                raise ValueError("未知的库符号名称")
            if original.is_symlink() or not original.is_file() or not original.stat().st_size:
                raise ValueError(name+" 的 CIS 版本库缺失、为空或指向其他位置。请核对库副本。")
            local=work/(name+".olb")
            shutil.copyfile(original,local)
            args.extend(("inspect",local,work/(name+".xml")))
        bridge(work,*args)
        for name in batch:
            parts=ET.parse(work/(name+".xml")).findall("Package")
            if len(parts)!=1 or canonical_symbol(parts[0])!=canonical_symbol(packages[name]):
                raise ValueError(name+" 的 CIS 版本库与总库不符。请核对同一次备份中的文件。")


def publish_new(temp,target):
    """Never replace another writer's new CIS file."""
    try:
        os.link(temp,target)
    except FileExistsError as exc:
        raise ValueError("同步期间出现同名 CIS 文件，请检查后重试 · "+target.name) from exc
    temp.unlink()


def symbol_file(root,name,canonical):
    digest=hashlib.sha256(canonical.encode()).hexdigest()[:12]
    return root/"cis_symbols"/f"{name}_{digest}.olb"


def symbol_paths(root, packages, work, bridge):
    # Capture caches OLBs by path during a session. Give each definition a stable,
    # immutable path so a newly imported part can be resolved without a restart.
    directory = root/"cis_symbols"
    if directory.is_symlink() or directory.resolve()!=directory.absolute():
        raise ValueError("CIS 符号目录指向了其他位置。请检查个人库副本。")
    directory.mkdir(exist_ok=True)
    paths = {}
    existing = {}
    pending = []
    for name,pkg in packages.items():
        if not re.fullmatch(r"JLC_C[1-9][0-9]{0,11}", name):
            raise ValueError("未知的库符号名称")
        canonical = canonical_symbol(pkg)
        target = symbol_file(root,name,canonical)
        paths[name] = str(target.with_suffix("")/name)
        if target.exists() or target.is_symlink():
            existing[name]=target
            continue
        xml = ET.Element("Lib")
        ET.SubElement(xml,"Defn",name=target.stem)
        xml.append(pkg)
        source = work/(name+".xml")
        ET.ElementTree(xml).write(source,encoding="utf-8",xml_declaration=True)
        temp = work/target.name
        check = work/(name+"-check.xml")
        pending.append((source,temp,check,target,canonical))
    verify_versions(packages,existing,work,bridge)
    for offset in range(0,len(pending),15):
        args = []
        batch = pending[offset:offset+15]
        for source,temp,check,target,canonical in batch:
            args.extend(("create",source,temp,"inspect",temp,check))
        bridge(work,*args)
        for source,temp,check,target,canonical in batch:
            parts = ET.parse(check).findall("Package")
            if len(parts)!=1 or canonical_symbol(parts[0])!=canonical:
                raise ValueError(f"CIS 版本库回读不一致 {target.name}")
        for source,temp,check,target,canonical in batch:
            publish_new(temp,target)
    return paths


def index_row(name,pkg,symbol):
    """Match the order and UTF-16 column limit used by cis_index.ps1."""
    info = pkg.find("Defn")
    props = {p.get("name"):p.get("val") for p in pkg.findall(".//SymbolUserProp/Defn")}
    number = props.get("LCSC")
    if not number or name != "JLC_"+number:
        raise ValueError("无法确定器件的立创料号 "+name)
    prefix = info.get("refdesPrefix")
    kind = {"C":"Capacitor", "R":"Resistor", "U":"IC", "L":"Inductor"}.get(prefix,prefix)
    if props.get("JLC_GROUP") in ("Connector","Thyristor"):
        kind=props["JLC_GROUP"]
    row=[number,kind,props.get("Value"),props.get("MPN"),props.get("Manufacturer"),
         props.get("Package"),props.get("Spec Voltage Rating"),props.get("Spec Tolerance"),
         props.get("Spec Temperature Coefficient"),symbol,info.get("pcbFootprint"),
         props.get("Datasheet"),domestic_url(number,props.get("LCSC URL")),props.get("JLC_PASTE_REVIEW")]
    for field,value in zip(FIELDS,row,strict=True):
        if value and len(value.encode("utf-16-le"))>510:
            tip="请保留原库，在较短路径试装。" if field=="Schematic Part" else "请核对该字段或另选独立 OLB 库。"
            raise ValueError(f"{number} 的 CIS 字段 {field} 超过 255 个 UTF-16 单元，未截断。"+tip)
    return row


def validate_part(root,name,pkg):
    target=symbol_file(root,name,canonical_symbol(pkg))
    index_row(name,pkg,str(target.with_suffix("")/name))


def publish(root, packages, work, bridge, *, config=None):
    cfg,database=index_files(root)
    if not cfg.exists() and not config:
        raise ValueError("个人 DBC 在导入期间消失，已停止同步，请核对库备份。")
    paths = symbol_paths(root, packages, work, bridge)
    rows = [index_row(name,pkg,paths[name]) for name,pkg in packages.items()]
    payload = work/"cis.json"
    payload.write_text(json.dumps({"fields":FIELDS,"rows":rows}),encoding="utf-8")
    index_files(root)
    create=not database.exists()
    dest=work/database.name if create else database
    new_config=not cfg.exists()
    if new_config:
        if not config:
            raise ValueError("个人 DBC 在同步期间消失，请核对库备份。")
        with (work/cfg.name).open("xb") as stream:
            stream.write(config)
    exe = cis_shell()
    proc = subprocess.run([exe,"-NoProfile","-NonInteractive","-ExecutionPolicy","RemoteSigned",
                           "-File",Path(__file__).with_name("cis_index.ps1").resolve(),
                           dest,payload],cwd=work,capture_output=True,
                          timeout=45,creationflags=subprocess.CREATE_NO_WINDOW)
    (work/"cis.log").write_bytes(proc.stdout+proc.stderr)
    if proc.returncode:
        if b"UNMANAGED_ROW" in proc.stderr:
            raise RuntimeError("CIS 含总库以外或重复的料号。已保留原索引，请先核对个人库备份。")
        raise RuntimeError("CIS 索引更新失败，请查看 cis.log 后重试")
    if create:
        publish_new(dest,database)
    if new_config:
        publish_new(work/cfg.name,cfg)
    return len(rows)
