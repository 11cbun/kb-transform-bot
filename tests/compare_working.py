"""Compare our '<date> Sale DKSH.xlsx' against Sreyoun's three example days."""
import json, sys, tempfile
from pathlib import Path
import openpyxl
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from transforms.dksh import TRANSFORM as T
BASE = Path("/mnt/user-data/uploads/Claude/DIS transform/Sreyoun")
SEED = Path(__file__).resolve().parents[1] / "transforms/dksh/seed_memory.json"

def norm(v):
    if isinstance(v, float): return round(v, 2)
    if v in ("", None): return None
    return v.strip() if isinstance(v, str) else v

for day in sorted(BASE.iterdir()):
    files = {T.classify(f): f for f in (day / "Input").glob("*.xlsx")}
    mem = json.loads(SEED.read_text()) if SEED.exists() else {}
    res = T.run(files, Path(tempfile.mkdtemp()), mem)
    got = openpyxl.load_workbook(res.extra[0])
    exp = openpyxl.load_workbook(next((day / "Output").glob("*Sale DKSH.xlsx")))
    en = exp.sheetnames
    print("==", day.name, res.extra[0].name, got.sheetnames, "vs", en)
    pairs = [(got["Sheet2"], exp[en[0]], 3), (got["Sheet3"], exp[en[1]], 1)]
    for g, e, start in pairs:
        gr = [tuple(norm(c) for c in r) for r in g.iter_rows(min_row=start, values_only=True)]
        er = [tuple(norm(c) for c in r) for r in e.iter_rows(min_row=start, values_only=True)]
        bad = [(i, a, b) for i, (a, b) in enumerate(zip(gr, er)) if a != b]
        print(f"  {g.title}: rows {len(gr)} vs {len(er)}, diffs {len(bad)}", bad[:4])
    g, e = got["Sheet1"], exp["Sheet1"]
    gh = [norm(c.value) for c in g[1]]; eh = [norm(c.value) for c in e[1]]
    print("  Sheet1 header diffs:", [(a, b) for a, b in zip(gh, eh) if a != b])
    key = lambda r: (r[8], r[4], r[10], r[19])
    gr = sorted((tuple(norm(c) for c in r) for r in g.iter_rows(min_row=2, values_only=True)), key=lambda r: str(key(r)))
    er = sorted((tuple(norm(c) for c in r) for r in e.iter_rows(min_row=2, values_only=True) if any(r)), key=lambda r: str(key(r)))
    coldiff = {}
    for a, b in zip(gr, er):
        for j, (x, y) in enumerate(zip(a, b)):
            if x != y: coldiff.setdefault(gh[j], []).append((x, y))
    print(f"  Sheet1 rows {len(gr)} vs {len(er)}; col diffs:", {k: (len(v), v[:2]) for k, v in coldiff.items()})
    sty = lambda c: (c.font.name, c.font.sz, c.font.b, c.fill.fgColor.rgb if c.fill.fill_type else None, c.number_format, c.border.bottom.style)
    print("  Sheet1 style diffs hdr/row2:", [(gh[j], sty(a), sty(b)) for j, (a, b) in enumerate(zip(g[1] + g[2], e[1] + e[2])) if sty(a) != sty(b)][:3])
