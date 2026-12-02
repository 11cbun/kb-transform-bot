"""Compare the DIS plug-in with Soriya's 3 example days."""
import sys, tempfile
from pathlib import Path
import openpyxl
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from transforms.dis import TRANSFORM as T
from transforms.dksh import COLS
B = Path("/mnt/user-data/uploads/Claude/DIS transform/Soriya")
DAYS = {
    "2026-11-28": ("2026-11-28/Input/2026-11-28 Report KB 1213PM.xlsx", "2026-11-28/Input/2026-11-28 Clients KB 1213PM.xlsx",
                   "2026-11-28/Input/2026-11-28-DIS Sale Send Items Transactions KB 1213PM.xlsx"),
    "2026-11-29": ("2026-11-29/Input/2026-11-29 Report KB 1020AM.xlsx", "2026-11-30/Input/2026-11-30 Clients KB 1055AM.xlsx",
                   "2026-11-29/Output/2026-11-29 DIS Sale Send Items Transactions KB 1020AM (2).xlsx"),
    "2026-11-30": ("2026-11-30/Input/2026-11-30Report KB 1055AM.xlsx", "2026-11-30/Input/2026-11-30 Clients KB 1055AM.xlsx",
                   "2026-11-30/Output/2026-11-30 DIS Sale Send Items Transactions KB 1055AM.xlsx"),
}
def rows(p):
    ws = openpyxl.load_workbook(p, read_only=True).active
    return [tuple("" if c is None else str(c) for c in r[:len(COLS)])
            for r in ws.iter_rows(min_row=6, values_only=True) if r[0] and str(r[0]).startswith("INV")]
tot = ok = 0
for day, (rep, cli, exp) in DAYS.items():
    for f in (rep, cli): assert T.classify(B / f), f
    res = T.run({"report": B / rep, "clients": B / cli}, Path(tempfile.mkdtemp()))
    g, e = rows(res.output), rows(B / exp)
    diffs = {}
    for a, b in zip(g, e):
        for j, (x, y) in enumerate(zip(a, b)):
            if x != y: diffs.setdefault(COLS[j], []).append((x, y))
    same = sum(a == b for a, b in zip(g, e)); tot += len(e); ok += same
    print(day, res.output.name, f"got {len(g)} exp {len(e)} identical {same}", "|", res.summary)
    print("  diffs:", {k: (len(v), v[:3]) for k, v in diffs.items()})
    for w in res.warnings: print("  ⚠", w.splitlines()[0])
print(f"TOTAL identical {ok}/{tot}")
