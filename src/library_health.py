"""Read-only checks shared by desktop inventory, BOM and the diagnostics panel."""
import os
from pathlib import Path
import re
import subprocess
import winreg
import xml.etree.ElementTree as ET

import cis
from cadence_env import BOARD_TEMPLATE, CAPTURE, PCB_BUILD, missing_files
import import_component as ic


def asset_issues(root,library):
    """Hash each shared file once. Attribute failures to every referencing part."""
    owners={}
    hashes={}
    problems={}
    pcb=root/"pcb"
    if pcb.resolve()!=pcb:
        return dict.fromkeys(library,"PCB 文件夹指向了其他位置")
    for name,pkg in library.items():
        try:
            assets=ic.asset_manifest(pkg)
        except ValueError as error:
            problems[name]=str(error)
            continue
        for file,digest in assets.items():
            owners.setdefault(file,[]).append(name)
            if hashes.setdefault(file,digest)!=digest:
                hashes[file]=None
    for file,names in owners.items():
        try:
            if not hashes[file]:
                raise ValueError(f"共享 PCB 文件 {file} 校验值冲突")
            ic.verify_assets(pcb,[file],hashes)
        except (OSError,ValueError) as exc:
            problem=str(exc) if isinstance(exc,ValueError) else "无法读取 "+file
            for name in names:
                problems.setdefault(name,problem)
    return problems


def check(level,title,detail):
    return dict(level=level,title=title,detail=detail)


def installation(root,validate):
    """Check prerequisites only. Do not start a GUI or borrow a PCB licence."""
    if not os.environ.get("CDSROOT"):
        return check("fail","Cadence 16.6","未找到 CDSROOT。请指定含 tools 文件夹的 16.6 安装目录。")
    try:
        validate(root)
    except ValueError as error:
        return check("fail","Cadence 16.6",str(error))
    except (OSError,subprocess.SubprocessError):
        return check("fail","Cadence 16.6","无法验证 Capture 和 Allegro 的版本，或库路径在安装目录内。请核对 CDSROOT 与库路径。")
    base=Path(os.environ["CDSROOT"])
    warnings=[]
    if root==cis.PERSONAL:
        try:
            cis.prepare_index(root)
        except cis.TemplateError as error:
            return check("fail","Cadence 16.6",str(error))
        except (OSError,ValueError) as error:
            return check("fail","个人 CIS",str(error))
        if missing_files(base,CAPTURE):
            warnings.append("缺少 Capture.exe，无法打开个人 CIS 窗口。")
    if missing:=missing_files(base,*PCB_BUILD):
        warnings.append("缺少 "+"、".join(missing)+"，无法生成新封装，校验通过的已有封装仍可复用。")
    if missing_files(base,BOARD_TEMPLATE):
        warnings.append("缺少 Altium_Template1.brd，仅拦截需试板复核的新封装。")
    if warnings:
        return check("warn","Cadence 16.6","".join(warnings))
    return check("pass","Cadence 16.6","版本、转换工具和模板已核对。未测试许可。")


def verify_symbols(root,library,rows,work):
    """Validate index paths before reading. Inspect copies of the versioned OLBs."""
    records={"JLC_"+r["code"]:r for r in rows}
    if set(records)!=set(library) or len(records)!=len(rows):
        raise ValueError("CIS 与总库料号不一致或有重复项。请重新导入已入库的料号以同步索引。")
    directory=root/"cis_symbols"
    if directory.resolve()!=directory:
        raise ValueError("CIS 符号目录指向了其他位置。请检查个人库副本。")
    originals={}
    for name in library:
        row=records[name]
        path=Path(row["symbol"] or "")
        if (path.name!=name or path.drive.casefold()!=directory.drive.casefold()
                or not re.fullmatch(re.escape(name)+r"_[a-f0-9]{12}",path.parent.name)
                or not cis.same_location(path.parent.parent,directory)
                or row["footprint"]!=library[name].find("Defn").get("pcbFootprint")):
            raise ValueError(name+" 的 CIS 符号或封装关联异常。请核对当前库位置和索引。")
        originals[name]=directory/(path.parent.name+".olb")
    cis.verify_versions(library,originals,work,ic.bridge)


def cis_support(root):
    """Spot missing dependencies without executing COM, ODBC or a write probe."""
    if root!=cis.PERSONAL:
        return []
    missing=[]
    if not cis.cis_shell().is_file():
        missing.append("PowerShell")
    for hive, subkey, name, label in (
        (winreg.HKEY_CLASSES_ROOT, r"Microsoft.Jet.OLEDB.4.0\CLSID", "", "Jet 4.0"),
        (winreg.HKEY_CLASSES_ROOT, r"ADOX.Catalog\CLSID", "", "ADOX"),
        (winreg.HKEY_LOCAL_MACHINE, r"Software\ODBC\ODBCINST.INI\Microsoft Access Driver (*.mdb)", "Driver", "Access MDB 驱动"),
    ):
        try:
            with winreg.OpenKey(hive,subkey,0,winreg.KEY_READ | winreg.KEY_WOW64_32KEY) as key:
                if winreg.QueryValueEx(key,name)[0]:
                    continue
        except OSError:
            pass
        missing.append(label)
    if missing:
        return [check("warn","32 位组件","未能确认 "+"、".join(missing)+"。个人 CIS 可能无法同步或按 Z 选件。可另选独立目录生成 OLB 和 PCB 库。")]
    return [check("pass","32 位组件","检测到 PowerShell 和 Jet、ADOX、Access MDB 驱动的注册信息。未试写数据库。")]


def personal_check(root,library,work):
    if root!=cis.PERSONAL:
        return check("info","个人 CIS","当前是独立 OLB 库，无须配置数据源。")
    if not library and not (root/"JLC_Personal.mdb").exists():
        try:
            previous=cis.registered_database()
        except (ValueError,OSError):
            return check("warn","个人 CIS","无法核对用户数据源，请保留原设置，确认库路径后再配置。")
        # No database exists here yet. Do not probe a foreign or network path.
        if previous is not None and previous!=root/"JLC_Personal.mdb":
            return check("warn","个人 CIS",cis.DSN+" 已指向其他库。请从原目录打开个人 CIS。此处生成的库不会出现在原数据源中。")
        return check("info","个人 CIS","首次成功入库后再配置个人数据源。")
    try:
        registered=cis.registered_database()
        database=root/"JLC_Personal.mdb"
        linked=(registered is not None and registered.drive.casefold()==database.drive.casefold()
                and cis.same_location(registered,database))
        if not linked:
            # A separate trial must never connect to an existing DSN in another directory.
            rows=cis.read_index(work,local_root=root)
            verify_symbols(root,library,rows,work)
            action=("数据源尚未配置。核对路径后运行 Setup-CIS.cmd，再打开个人 CIS。" if registered is None
                    else "同名数据源已指向其他库。请从原目录打开个人 CIS。未连接或修改其他库。")
            return check("warn","个人 CIS",f"本目录 {len(library)} 项索引、封装关联及版本库已核对。"+action)
        config=cis.personal_config()
        ini=root.parent/"capture_profile/cdssetup/OrCAD_Capture/16.6.0/Capture.ini"
        if ini.is_file():
            cis.verify_profile(ini,config)
    except (ValueError,OSError,TypeError) as exc:
        return check("fail","个人 CIS",str(exc))
    except (KeyError,RuntimeError,subprocess.SubprocessError,ET.ParseError):
        return check("fail","个人 CIS","未能回读本目录的 MDB 副本或版本库。请检查 32 位 Jet、文件完整性及占用。")
    try:
        verify_symbols(root,library,cis.read_index(work),work)
    except ValueError as exc:
        return check("fail","个人 CIS",str(exc))
    except (OSError,KeyError,TypeError,RuntimeError,subprocess.SubprocessError,ET.ParseError):
        return check("fail","个人 CIS","未能回读索引或版本库。请检查 32 位 Access 驱动、数据源和文件占用。")
    return check("pass","个人 CIS",f"数据源位置、{len(library)} 项封装关联及版本库与总库一致。")


def inventory(items):
    if not items:
        return [check("info","器件库","当前为空库，首次导入后再检查文件。")]
    issues=[i for i in items if i.get("assetIssue")]
    missing=[i["code"] for i in items if not i["pads"]]
    checks=[check("pass","原理图库",f"已回读总库中的 {len(items)} 个符号。")]
    if issues:
        checks.append(check("fail","PCB 文件",f"{len(issues)} 项异常。{issues[0]['code']} · {issues[0]['assetIssue']}。"
                            "请从同一次备份中核对文件，避免覆盖总库。"))
    else:
        checks.append(check("pass","PCB 文件","封装、焊盘及异形图形与总库登记的文件摘要一致。"))
    if missing:
        checks.append(check("warn","焊盘预览",f"{len(missing)} 项缺少可用预览，如 {missing[0]}。在详情页点「读取在线焊盘」，不会改动封装。"))
    else:
        checks.append(check("pass","焊盘预览","缓存中的焊盘编号与原理图物理脚号对应。"))
    return checks
