"""Build the uploadable worker directly from src, excluding local bytecode."""
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED, ZipInfo

BASE = Path(__file__).resolve().parents[1]
src = BASE / "src"
target = BASE / "volume/corridorkey.pyz"
target.parent.mkdir(exist_ok=True)
with ZipFile(target, "w") as z:
    for p in sorted(src.rglob("*")):
        if p.suffix in {".py", ".txt", ".json"}:
            z.writestr(ZipInfo(p.relative_to(src).as_posix()), p.read_bytes().replace(b"\r\n", b"\n"),
                       compress_type=ZIP_DEFLATED)
print(target)
