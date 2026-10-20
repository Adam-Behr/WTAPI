"""Build the roster spreadsheet from export.json (made by tools/export_month.py).

    python tools/roster_xlsx.py export.json roster.xlsx

Sheets: "Roster" (one row per person per service) and "Roster grid"
(positions down the side, services across). Needs openpyxl.
"""
import json, sys
from datetime import datetime
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment
from openpyxl.utils import get_column_letter

data = json.load(open(sys.argv[1]))
out = sys.argv[2]
month = data["month"]
HDR = PatternFill("solid", fgColor="1F3864")
STATUS_FILL = {"declined": PatternFill("solid", fgColor="F8CBAD"), "waiting": PatternFill("solid", fgColor="FFF2CC")}


def when(s):
    ts = []
    for t in s.get("times") or []:
        try:
            ts.append(datetime.fromisoformat(str(t).replace("Z", "+00:00")).replace(tzinfo=None))
        except ValueError:
            pass
    ts = [t for t in ts if t.strftime("%Y-%m") == month]
    return min(ts) if ts else None


services = sorted([(when(s), s) for s in data["services"] if when(s)], key=lambda x: (x[0], x[1].get("type") or ""))
# Only services with a roster are worth a column; keep the rest listed as empty.
label = lambda d, s: d.strftime("%a %-d %b") + ("" if (s.get("type") or "").startswith("Sunday") else f" ({s.get('name') or s.get('type')})")


def head(ws):
    for c in ws[1]:
        c.font = Font(bold=True, color="FFFFFF"); c.fill = HDR
        c.alignment = Alignment(vertical="center", wrap_text=True)
    ws.freeze_panes = "B2" if ws.title == "Roster grid" else "A2"


wb = Workbook()
# Sheet 1: list, one row per person per service
ws = wb.active
ws.title = "Roster"
ws.append(["Date", "Day", "Time", "Service", "Team", "Position", "Person", "Status"])
rows = 0
for d, s in services:
    for r in sorted(s.get("roster") or [], key=lambda r: (r.get("team") or "~", r.get("position") or "", r.get("person") or "")):
        ws.append([d.date(), d.strftime("%A"), d.strftime("%-I:%M %p"), s.get("name") or s.get("type") or "",
                   r.get("team") or "", r.get("position") or "", r.get("person") or "", r.get("status") or ""])
        st = r.get("status")
        if st in STATUS_FILL:
            ws.cell(ws.max_row, 8).fill = STATUS_FILL[st]
        rows += 1
for i, w in enumerate([12, 11, 9, 24, 16, 22, 24, 10], 1):
    ws.column_dimensions[get_column_letter(i)].width = w
for row in ws.iter_rows(min_row=2):
    row[0].number_format = "ddd d mmm yyyy"
head(ws)
ws.auto_filter.ref = ws.dimensions

# Sheet 2: grid, positions down the side, services across
rostered = [(d, s) for d, s in services if s.get("roster")]
g = wb.create_sheet("Roster grid")
keys = sorted({(r.get("team") or "", r.get("position") or "") for _, s in rostered for r in s["roster"]},
              key=lambda k: (k[0] or "~", k[1]))
g.append(["Team / position"] + [label(d, s) for d, s in rostered])
for team, pos in keys:
    line = [f"{team} – {pos}" if team and pos else (team or pos or "(unknown)")]
    for _, s in rostered:
        names = [f"{r.get('person') or '?'}" + ("" if r.get("status") == "accepted" else f" ({r.get('status')})")
                 for r in s["roster"] if (r.get("team") or "", r.get("position") or "") == (team, pos)]
        line.append("\n".join(names))
    g.append(line)
g.column_dimensions["A"].width = 32
for i in range(2, len(rostered) + 2):
    g.column_dimensions[get_column_letter(i)].width = 22
for row in g.iter_rows(min_row=2):
    for c in row:
        c.alignment = Alignment(vertical="top", wrap_text=True)
head(g)

wb.save(out)
print("services", len(services), "with roster", len(rostered), "rows", rows)
for d, s in services:
    rs = s.get("roster") or []
    print(d.date(), s.get("type"), s.get("name"), len(rs), "no-name", sum(1 for r in rs if not r.get("person")),
          "no-pos", sum(1 for r in rs if not r.get("position")), s.get("role_status"))
