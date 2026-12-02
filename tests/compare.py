import sys, glob, tempfile
from pathlib import Path
import openpyxl
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from transforms.dksh import TRANSFORM as T
BASE = Path("/mnt/user-data/uploads/Claude/DIS transform/Sreyoun")
def rows(p):
    ws = openpyxl.load_workbook(p).active
    return [r for r in ws.iter_rows(min_row=6, values_only=True) if r[0]]
for day in sorted(BASE.iterdir()):
    files = {}
    for f in (day/"Input").glob("*.xlsx"):
        role = T.classify(f); files[role] = f
    exp_p = [p for p in (day/"Output").glob("*.xlsx") if "Sale DKSH" not in p.name][0]
    out = T.run(files, Path(tempfile.mkdtemp()))
    got, exp = rows(out.output), rows(exp_p)
    print(day.name, "got", len(got), "exp", len(exp), "|", out.summary)
    diffcols = {}; client_diff = 0
    for g, e in zip(got, exp):
        for i, (a, b) in enumerate(zip(g, e)):
            if i in (4, 5):
                continue
            if (a if a not in ("",) else None) != (b if b not in ("",) else None) and not (isinstance(a,(int,float)) and isinstance(b,(int,float)) and abs(a-b)<0.005):
                diffcols.setdefault(i, []).append((a, b))
        if g[5] and g[5] != e[5]: client_diff += 1
    print("  non-client col diffs:", {k: (len(v), v[:2]) for k, v in diffcols.items()})
    print("  matched clients disagreeing with Sreyoun:", client_diff, " blank:", sum(1 for g in got if not g[5]))
