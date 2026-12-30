"""Check a batch without launching Cadence or writing a library."""
import argparse
from collections import Counter
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from failure_history import recent
from model_source import CODE, MAX_BYTES, ModelError, ModelSession, decode_model, fetch, prepare


def check(code, folder, session=None):
    if folder:
        with (folder / (code+".json")).open("rb") as stream:
            part = decode_model(code, stream.read(MAX_BYTES+1))
    else:
        part, _ = fetch(code,session=session)
    fp, stacks, pkg = prepare(part, code)
    return dict(footprint=fp, padstacks=len(list(stacks)), pins=len(pkg.findall(".//PinNumber")))


def main():
    cli = argparse.ArgumentParser(description="JTC 只读预检，仅检查模型与转换指令。默认联网，不启动 Cadence。")
    cli.add_argument("codes", nargs="*", help="C 编号，空格分隔")
    cli.add_argument("--samples", type=Path, help="仅使用指定目录的 C编号.json，禁用网络")
    cli.add_argument("--recent", action="store_true", help="加入本机最近的失败料号")
    args = cli.parse_args()
    codes = [c.strip().upper() for c in args.codes]
    if args.recent:
        codes.extend(r["code"] for r in reversed(recent()))
    if args.samples and not args.codes and not args.recent:
        codes.extend(sorted(p.stem for p in args.samples.glob("C*.json") if CODE.fullmatch(p.stem)))
    codes = list(dict.fromkeys(codes))
    if not 1 <= len(codes) <= 100 or not all(CODE.fullmatch(c) for c in codes):
        cli.error("需要 1 至 100 个有效 C 编号。无历史时请直接传入料号。")
    counts = Counter()
    session = ModelSession()
    for code in codes:
        row = {"code":code}
        pause=False
        try:
            row.update(check(code, args.samples,session), status="OK")
        except ModelError as exc:
            row["status"] = exc.kind
            pause=exc.pause_downloads
        except OSError:
            row["status"] = "FILE"
        if session.last_host:
            row["modelHost"]=session.last_host
        counts[row["status"]] += 1
        print(json.dumps(row), flush=True)
        if not args.samples and pause:
            break
    print(json.dumps({"requested":len(codes),"checked":counts.total(),"counts":counts}))
    return 0 if counts["OK"]==len(codes) else 2


if __name__=="__main__":
    sys.exit(main())
