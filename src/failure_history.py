"""Local diagnostics. Never store free-form exceptions, model bodies or library paths."""
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import tempfile
from threading import Lock

from model_source import CODE, ModelError, REASONS
from cadence_env import CadenceRuntimeError, CadenceTimeout, PcbToolsError

LABELS = {**REASONS, "IMPORT":"入库失败，请检查本地诊断目录", "PENDING":"已入库，需复核后续步骤",
          "PCB_TOOLS":"此封装所需的 PCB 组件或试板模板不可用，请检查 16.6 安装后继续",
          "LIBRARY_WRITE":"目标库被占用或无法写入，请检查使用状态、可用空间和目录权限",
          "CAD_TIMEOUT":"Cadence 工具响应超时，请检查许可和后台进程后继续",
          "CAD_RUNTIME":"Cadence 运行组件未能加载，请先核对 16.6 安装环境"}

FAILURES = Path(__file__).resolve().parents[1]/"outputs"/"diagnostics"/"failures.json"
_lock = Lock()


class LibraryWriteError(ValueError):
    """A shared write prerequisite failed before the library was committed."""


def recent(path=FAILURES):
    try:
        if not path.is_file() or path.stat().st_size>256_000:
            return []
        rows = json.loads(path.read_bytes())
    except (ValueError,RecursionError):
        return []
    if not isinstance(rows, list):
        return []
    result = []
    for row in rows[-100:]:
        if not isinstance(row, dict):
            continue
        code, action, kind = (row.get(k) for k in ("code","action","kind"))
        if not isinstance(code,str) or not CODE.fullmatch(code) or action not in ("preview","import"):
            continue
        if not isinstance(kind,str) or kind not in LABELS:
            continue
        try:
            when = datetime.fromisoformat(row["time"]).isoformat(timespec="seconds")
        except (KeyError, TypeError, ValueError):
            continue
        result.append(dict(code=code,action=action,kind=kind,time=when))
    return result


def describe_failures(path):
    try:
        return [dict(row, reason=LABELS[row["kind"]]) for row in reversed(recent(path))]
    except OSError:
        return []


def failure_kind(error):
    if str(error).startswith("器件已入库"):
        return "PENDING"
    for exc in (error,error.__cause__):
        if isinstance(exc,ModelError):
            return exc.kind
        if isinstance(exc,CadenceTimeout):
            return "CAD_TIMEOUT"
        if isinstance(exc,CadenceRuntimeError):
            return "CAD_RUNTIME"
        if isinstance(exc,PcbToolsError):
            return "PCB_TOOLS"
        if isinstance(exc,LibraryWriteError):
            return "LIBRARY_WRITE"
    return "IMPORT"


def record(path, code, action, error):
    kind = failure_kind(error)
    if not CODE.fullmatch(code):
        return
    try:
        with _lock:
            path.parent.mkdir(parents=True, exist_ok=True)
            rows = recent(path)
            rows.append(dict(time=datetime.now(timezone.utc).isoformat(timespec="seconds"),
                             code=code, kind=kind, action=action))
            data = json.dumps(rows[-100:], indent=2).encode()
            with tempfile.NamedTemporaryFile(dir=path.parent,delete=False) as stream:
                tmp = Path(stream.name)
            try:
                tmp.write_bytes(data)
                os.replace(tmp, path)
            finally:
                tmp.unlink(missing_ok=True)
    except OSError:
        pass  # A read-only log location must never hide the original error or stop a batch.
