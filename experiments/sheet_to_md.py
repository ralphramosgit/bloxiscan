#!/usr/bin/env python3
"""Write results/data_results.md from results/bloxiscan_results.xlsx, table for table.

Fill in the Excel file, save it, then run:

    .venv/bin/pip install openpyxl          # once
    .venv/bin/python experiments/sheet_to_md.py

Don't edit the .md by hand: the next run replaces it.
"""
import datetime as dt
import re
from pathlib import Path

from openpyxl import load_workbook

RESULTS = Path(__file__).resolve().parents[1] / "results"
SHEET, OUT = RESULTS / "bloxiscan_results.xlsx", RESULTS / "data_results.md"


def show(cell):
    """The cell as Excel shows it."""
    v, f = cell.value, cell.number_format.split(";")[0]
    if v is None:
        return ""
    if isinstance(v, dt.datetime):
        return f"{v:%Y-%m-%d %H:%M}"
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        digits = len(re.sub(r"[^0#]", "", f.split(".")[1])) if "." in f else 0
        if "%" in f:
            return f"{v:{'+' if f.startswith('+') else ''}.{digits}%}"
        if f == "General":
            return f"{v:g}"
        return f"{v:{',' if ',' in f else ''}.{digits}f}"
    return re.sub(r"\s+", " ", str(v)).replace("|", "\\|")


def table(rows):
    """Rows of text -> a Markdown table, padded so it also lines up as plain text."""
    wide = [max(3, *(len(r[c]) for r in rows)) for c in range(len(rows[0]))]
    line = lambda r: "| " + " | ".join(v.ljust(w) for v, w in zip(r, wide)) + " |"  # noqa: E731
    return [line(rows[0]), "|" + "|".join("-" * (w + 2) for w in wide) + "|", *map(line, rows[1:]), ""]


def grid(ws, header, columns, key):
    """The table under row `header`; rows with nothing in column `key` are left out."""
    rows = [[show(c) for c in r] for r in ws.iter_rows(min_row=header, max_col=columns)]
    return table([rows[0]] + [r for r in rows[1:] if r[key]])


def settings(ws):
    out, rows = [], []
    for r in ws.iter_rows(min_row=2, max_col=5):
        cells = [show(c) for c in r if c.value not in (None, "")]
        if len(cells) > 1:
            rows.append([f"**{v}**" if r[0].font.b and rows else v for v in cells])
            continue
        if rows:
            out += [*table(rows)]
            rows = []
        if cells:
            out += [f"### {cells[0]}" if r[0].font.b else cells[0], ""]
    return out + (table(rows) if rows else [])


def main():
    wb = load_workbook(SHEET, data_only=True)
    ob, sc = wb["Objects"], wb["Scans"]
    if ob["H6"].value is None:
        raise SystemExit("The sheet has no calculated values yet. Open it in Excel, save it, and run this again.")
    md = ["# Bloxiscan data results", "",
          "The same tables as `bloxiscan_results.xlsx`. Fill in the Excel file, save it, then run "
          "`.venv/bin/python experiments/sheet_to_md.py` to update this page.", "",
          "## Objects", "", *grid(ob, 5, 20, 1),
          "Width and depth are the sides of the tightest rectangle around the model seen from above, shorter side "
          "first. Height has no error column, because the height typed on the site sets the model's scale.", "",
          "## Scans", "", *grid(sc, 4, 25, 2),
          "## What each setting does", "", *settings(wb["Settings tests"]),
          "Every run is in [settings_tests.csv](settings_tests.csv).", "", "## Figures", ""]
    for p in sorted((RESULTS / "figures").glob("*.jpg")):
        md += [f"**{p.stem.replace('_', ' ')}**", "", f"![{p.stem.replace('_', ' ')}](figures/{p.name})", ""]
    OUT.write_text("\n".join(md).rstrip() + "\n", encoding="utf-8")
    print(f"Wrote {OUT}")


if __name__ == "__main__":
    main()
