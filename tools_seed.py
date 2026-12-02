"""Learn customer-code -> client choices from Sreyoun's finished import files.
usage: python tools_seed.py out.json <raw report> <finished import> [<raw> <import> ...]  (oldest first)"""
import json, sys
import openpyxl
from transforms.dksh import read_report, _num, _s
CATCH_ALL = {"CLT0003849", "CLT0004310"}
def learn(raw, finished, cmap):
    rep = [d for d in read_report(raw)
           if _num(d.get("Net Sales - Incl VAT")) >= 0 and not _s(d.get("Return Reason")).upper().startswith("RUD")
           and (_num(d.get("Sales Qty")) or _num(d.get("FOC Qty")))]
    rep.sort(key=lambda d: _s(d["Billing No."]))
    exp = [r for r in openpyxl.load_workbook(finished).active.iter_rows(min_row=6, values_only=True) if r[0]]
    assert len(rep) == len(exp), (len(rep), len(exp))
    for d, e in zip(rep, exp):
        assert _s(d["Billing No."]) == str(e[0])
        if e[5] and e[5] not in CATCH_ALL:
            cmap[_s(d["Customer Code"])] = e[5]
if __name__ == "__main__":
    out, pairs = sys.argv[1], sys.argv[2:]
    cmap = {}
    for i in range(0, len(pairs), 2):
        learn(pairs[i], pairs[i + 1], cmap)
    json.dump(cmap, open(out, "w"), ensure_ascii=False, indent=1)
    print(len(cmap), "customer codes learned")
