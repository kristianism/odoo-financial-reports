# SPDX-License-Identifier: LGPL-3.0-only
"""Check that the mockup fixture is internally consistent and present in the HTML."""

import re
import sys
from decimal import Decimal as D
from pathlib import Path
from typing import Any

html = Path(__file__).with_name("reports-mockup.html").read_text(encoding="utf-8")
text = re.sub(r"<[^>]+>", " ", html)

def f(v):
    return f"{abs(v):,.2f}"

def n(v):
    return f"({f(v)})" if v < 0 else f(v)

errors = []

# ---- Income statement: per column ----
cols: dict[str, dict[str, Any]] = {
    "Nov 2026": dict(vat=D("418000"), zero=D("44000"), cogs=D("-325000"),
                     subs=[D("39000"), D("8000"), D("7600"), D("5200"), D("6400"), D("4800"), D("3000")],
                     other=D("4000"), fin=D("-2000"), tax=D("-16250"), ni=D("48750"), opinexp=D("74000")),
    "Nov 2025": dict(vat=D("364000"), zero=D("38000"), cogs=D("-330000"),
                     subs=[D("36000"), D("8000"), D("7000"), D("4800"), D("5600"), D("4100"), D("2500")],
                     other=D("3000"), fin=D("-2500"), tax=D("-1125"), ni=D("3375"), opinexp=D("68000")),
    "YTD 2026": dict(vat=D("4360000"), zero=D("460000"), cogs=D("-3410000"),
                     subs=[D("420000"), D("96000"), D("84000"), D("58000"), D("62000"), D("46000"), D("30000")],
                     other=D("52000"), fin=D("-24000"), tax=D("-160500"), ni=D("481500"), opinexp=D("796000")),
    "YTD 2025": dict(vat=D("3780000"), zero=D("400000"), cogs=D("-3180000"),
                     subs=[D("500000"), D("96000"), D("70000"), D("60000"), D("66000"), D("58000"), D("80000")],
                     other=D("30000"), fin=D("-36000"), tax=D("-16000"), ni=D("48000"), opinexp=D("930000")),
}
for name, c in cols.items():
    rev = D(str(c["vat"])) + D(str(c["zero"]))
    gp = rev + D(str(c["cogs"]))
    opex = sum((D(str(x)) for x in c["subs"]), D("0"))
    op = gp - opex
    pbt = op + D(str(c["other"])) + D(str(c["fin"]))
    ni = pbt + D(str(c["tax"]))
    checks = [
        ("revenue sum", rev, None), ("gross profit", gp, None),
        ("opex sum", opex, D(str(c["opinexp"]))),
        ("operating income", op, None), ("profit before tax", pbt, None), ("net income", ni, D(str(c["ni"]))),
    ]
    for label, got, want in checks:
        if want is not None and got != want:
            errors.append(f"IS {name} {label}: computed {got}, fixture {want}")
    for v in (rev, c["cogs"], gp, opex, op, c["other"], c["fin"], pbt, c["tax"], c["ni"]):
        if n(v) not in text:
            errors.append(f"IS {name}: amount {n(v)} not found in HTML")

# ---- Balance sheet ----
def bs(ca, fixed, cl, ncl, share, re_, cur):
    ta = ca + fixed
    tl = cl + ncl
    te = share + re_ + cur
    return ta, tl, te

bs26 = bs(D("4060400"), D("612000"), D("1400900"), D("500000"), D("1000000"), D("1290000"), D("481500"))
bs25 = bs(D("3486000"), D("604000"), D("1246000"), D("554000"), D("1000000"), D("1236000"), D("54000"))
for label, (ta, tl, te) in (("2026", bs26), ("2025", bs25)):
    if ta != tl + te:
        errors.append(f"BS {label}: assets {ta} != liabilities {tl} + equity {te}")
for v in ("4,672,400.00", "1,900,900.00", "2,771,500.00", "4,090,000.00", "1,800,000.00", "2,290,000.00"):
    if v not in text:
        errors.append(f"BS: amount {v} missing from HTML")

# ---- Cash flow ----
ops = (D("481500") + D("84000") - D("122000") - D("254000") - D("12000") + D("68000")
       + D("21500") + D("13300") + D("2100"))
inv = D("-92000")
fin = D("-4000")
net = ops + inv + fin
ending = D("1100000") + net
if ops != D("282400"):
    errors.append(f"CF operating computed {ops}")
if net != D("186400") or ending != D("1286400"):
    errors.append(f"CF net {net} ending {ending}")
for v in ("282,400.00", "186,400.00", "1,286,400.00"):
    if v not in text:
        errors.append(f"CF: amount {v} missing from HTML")

# ---- SCE ----
if D("1000000") + D("1771500") != D("2771500") or D("1000000") + D("1290000") + D("481500") != D("2771500"):
    errors.append("SCE totals do not tie to the BS equity")

# ---- 2550Q ----
if D("160800") - D("110400") - D("12000") != D("38400"):
    errors.append("2550Q net VAT payable does not tie")

if errors:
    print("FIXTURE ERRORS:")
    for e in errors:
        print(" -", e)
    sys.exit(1)
print("fixture ok: all amounts reconcile and appear in the HTML")
