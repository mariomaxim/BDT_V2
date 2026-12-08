"""Excel report: summary (device, battery health, results, estimate accuracy), all readings,
durability graphs and warnings."""

import os
from datetime import datetime

from openpyxl import Workbook
from openpyxl.chart import Reference, ScatterChart, Series
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from . import APP_NAME, APP_VERSION, AUTHOR, EMAIL, GITHUB_URL
from .session import fmt_duration, fmt_hm, read_csv_rows

VIOLET = "7C5CFF"
PINK = "FF5C8A"
DARK = "1B1730"
LIGHT = "F3F0FF"
THIN = Side(style="thin", color="DDD8F5")


def _num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def summarize(rec, rows):
    """Key results computed from the CSV rows (on-battery rows only)."""
    batt = [r for r in rows if r.get("power") == "battery"]
    out = {"rows": len(rows)}
    if not batt:
        return out
    first, last = batt[0], batt[-1]
    elapsed_s = (_num(last["elapsed_min"]) or 0) * 60
    start_pct = _num(rec.get("start_percent")) or _num(first["battery_percent"])
    end_pct = _num(last["battery_percent"])
    used = (start_pct or 0) - (end_pct or 0)
    watts = [_num(r["discharge_w"]) for r in batt if _num(r.get("discharge_w"))]
    out.update({
        "start_time": rows[0]["timestamp"], "end_time": last["timestamp"],
        "elapsed_s": elapsed_s, "start_pct": start_pct, "end_pct": end_pct, "used_pct": used,
        "drain_per_h": used / (elapsed_s / 3600) if elapsed_s > 0 and used > 0 else None,
        "full_runtime_s": elapsed_s * 100 / used if used >= 5 else None,
        "avg_w": sum(watts) / len(watts) if watts else None,
        "max_w": max(watts) if watts else None,
    })
    # estimate accuracy: what we predicted at 75/50/25% vs when the battery really ran out
    acc = []
    ran_to_empty = "battery empty" in (rec.get("status") or "") or (end_pct is not None and end_pct <= 5)
    for cp, c in sorted((rec.get("checkpoints") or {}).items(), key=lambda kv: -int(kv[0])):
        pred = c.get("predicted_end_elapsed")
        if pred and ran_to_empty and elapsed_s:
            err = (pred - elapsed_s) / elapsed_s * 100
            acc.append((int(cp), fmt_duration(c["elapsed"]), fmt_duration(pred), round(err, 1), c.get("confidence")))
        elif pred:
            acc.append((int(cp), fmt_duration(c["elapsed"]), fmt_duration(pred), None, c.get("confidence")))
    out["accuracy"] = acc
    out["ran_to_empty"] = ran_to_empty
    return out


def build_report(rec, out_path, health_now=None):
    rows = read_csv_rows(rec["csv_path"])
    s = summarize(rec, rows)
    dev = rec.get("device") or {}
    h0 = rec.get("health_start") or {}

    wb = Workbook()
    ws = wb.active
    ws.title = "Summary"
    ws.sheet_view.showGridLines = False
    ws.column_dimensions["A"].width = 34
    ws.column_dimensions["B"].width = 46
    for col in "CDEF":
        ws.column_dimensions[col].width = 18

    ws["A1"] = f"{APP_NAME} — Test Report"
    ws["A1"].font = Font(size=18, bold=True, color=VIOLET)
    ws["A2"] = f"Made by {AUTHOR} · {GITHUB_URL} · {EMAIL} · v{APP_VERSION}"
    ws["A2"].font = Font(size=9, color="888888")
    ws["A3"] = f"Report created {datetime.now():%Y-%m-%d %H:%M}"
    ws["A3"].font = Font(size=9, color="888888")

    # battery health headline: the first thing anyone sees in the file
    best = health_now or h0
    if not h0 and health_now:
        h0 = health_now
    ws["A5"] = "BATTERY HEALTH"
    ws["A5"].font = Font(bold=True, size=11, color="FFFFFF")
    ws["B5"] = f"{best['health_pct']}%" if best else "Not available"
    ws["B5"].font = Font(bold=True, size=22, color="FFFFFF")
    ws["A6"] = "Capacity"
    ws["B6"] = (f"{best['full_mwh'] / 1000:.1f} Wh of {best['design_mwh'] / 1000:.1f} Wh design  ·  "
                f"wear {max(0, 100 - best['health_pct']):.1f}%"
                + (f"  ·  {best['cycle_count']} cycles" if best.get("cycle_count") else "")) if best else \
        "Windows did not report the battery's design/full capacity on this laptop"
    for rr in (5, 6):
        for c in (1, 2):
            ws.cell(rr, c).fill = PatternFill("solid", fgColor=VIOLET if rr == 5 else LIGHT)
    ws["A6"].font = Font(color="555555")
    ws["B6"].font = Font(size=11, color="111111")
    ws.row_dimensions[5].height = 34
    ws["B5"].alignment = Alignment(vertical="center")
    ws["A5"].alignment = Alignment(vertical="center")
    r = 8

    def section(title):
        nonlocal r
        ws.cell(r, 1, title).font = Font(bold=True, color="FFFFFF", size=11)
        for c in (1, 2):
            ws.cell(r, c).fill = PatternFill("solid", fgColor=DARK)
        r += 1

    def row(label, value, highlight=False):
        nonlocal r
        a, b = ws.cell(r, 1, label), ws.cell(r, 2, "—" if value in (None, "") else value)
        a.font = Font(color="555555")
        b.font = Font(bold=highlight, size=12 if highlight else 11, color=PINK if highlight else "111111")
        b.alignment = Alignment(horizontal="left")
        for c in (a, b):
            c.border = Border(bottom=THIN)
            c.fill = PatternFill("solid", fgColor=LIGHT if highlight else "FFFFFF")
        r += 1

    section("Device")
    row("Computer name", dev.get("computer"))
    row("Manufacturer / model", " ".join(x for x in (dev.get("manufacturer"), dev.get("model")) if x))
    row("Motherboard serial number", dev.get("motherboard_serial") or "not reported by the motherboard", True)
    row("Motherboard", " ".join(x for x in (dev.get("board_manufacturer"), dev.get("board_product")) if x))
    row("BIOS / system serial", dev.get("bios_serial"))
    row("Processor", dev.get("cpu"))
    row("Graphics", ", ".join(dev.get("gpus") or []))
    row("Memory (GB)", dev.get("ram_gb"))
    row("Operating system", dev.get("os"))
    r += 1

    section("Battery health")
    if h0:
        row("Battery health (at test start)", f"{h0['health_pct']}%", True)
        row("Design capacity", f"{h0['design_mwh'] / 1000:.1f} Wh")
        row("Full charge capacity (at test start)", f"{h0['full_mwh'] / 1000:.1f} Wh")
        row("Wear", f"{max(0, 100 - h0['health_pct']):.1f}%")
        row("Charge cycles", h0.get("cycle_count"))
    else:
        row("Battery health", "not reported by this laptop")
    if health_now:
        row("Battery health (at submit, after recharge)", f"{health_now['health_pct']}%", True)
        row("Full charge capacity (at submit)", f"{health_now['full_mwh'] / 1000:.1f} Wh")
    r += 1

    section("Test result")
    row("Result", rec.get("status"))
    row("Test started", s.get("start_time"))
    row("Last reading", s.get("end_time"))
    row("Time on battery", fmt_hm(s["elapsed_s"]) if s.get("elapsed_s") else None, True)
    row("Battery", f"{s['start_pct']:.0f}% → {s['end_pct']:.0f}%  ({s['used_pct']:.0f}% used)"
        if s.get("start_pct") is not None else None)
    row("Average drain", f"{s['drain_per_h']:.1f}% per hour" if s.get("drain_per_h") else None)
    row("Projected full runtime (100% → 0%)", fmt_hm(s["full_runtime_s"]) if s.get("full_runtime_s") else None, True)
    row("Average power draw", f"{s['avg_w']:.1f} W" if s.get("avg_w") else None)
    row("Peak power draw", f"{s['max_w']:.1f} W" if s.get("max_w") else None)
    row("Sudden-drop warnings (>5% in 1 min)", len(rec.get("warnings") or []), bool(rec.get("warnings")))
    r += 1

    section("Test conditions")
    row("Test mode", "Light test — screen and video only, no extra CPU/GPU load")
    row("Screen", "100% brightness, fullscreen 640×360 video at 60 fps, no sound")
    row("Power settings", "Turbo boost off · sleep, dimming, battery saver and low-battery actions off")
    r += 1

    section("Time estimate validation")
    acc = s.get("accuracy") or []
    if not acc:
        row("Checkpoints", "not enough data (test too short)")
    for cp, at, pred, err, conf in acc:
        txt = f"at {at} predicted empty at {pred}"
        txt += f" → error {err:+.1f}%" if err is not None else " (test did not run to empty)"
        row(f"Prediction at {cp}% ({conf} confidence)", txt)

    # -- readings sheet ------------------------------------------------------------------
    wr = wb.create_sheet("Readings")
    headers = list(rows[0].keys()) if rows else []
    for c, h in enumerate(headers, 1):
        cell = wr.cell(1, c, h)
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor=VIOLET)
        wr.column_dimensions[get_column_letter(c)].width = max(10, len(h) + 2)
    wr.column_dimensions["A"].width = 20
    wr.column_dimensions[get_column_letter(len(headers))].width = 48
    for i, rr in enumerate(rows, 2):
        for c, h in enumerate(headers, 1):
            v = rr[h]
            n = _num(v)
            wr.cell(i, c, n if n is not None and h not in ("timestamp", "elapsed") else v)
    wr.freeze_panes = "A2"

    # -- charts ----------------------------------------------------------------------------
    wc = wb.create_sheet("Graph")
    if rows and "elapsed_min" in headers:
        n = len(rows) + 1
        xcol = headers.index("elapsed_min") + 1
        x = Reference(wr, min_col=xcol, min_row=2, max_row=n)

        def chart(title, col_name, ytitle, color, anchor, ymax=None):
            ch = ScatterChart()
            ch.title, ch.style, ch.height, ch.width = title, 13, 9, 26
            ch.x_axis.title, ch.y_axis.title = "Minutes on battery", ytitle
            ch.y_axis.scaling.min = 0
            if ymax:
                ch.y_axis.scaling.max = ymax
            ch.legend = None
            y = Reference(wr, min_col=headers.index(col_name) + 1, min_row=1, max_row=n)
            ser = Series(y, x, title_from_data=True)
            ser.graphicalProperties.line.solidFill = color
            ser.graphicalProperties.line.width = 28000
            ser.marker.symbol = "none"
            ser.smooth = True
            ch.series.append(ser)
            ch.x_axis.delete = False
            ch.y_axis.delete = False
            wc.add_chart(ch, anchor)

        hb = health_now or rec.get("health_start")
        title = "Battery durability (% over time)" + (f"  ·  battery health {hb['health_pct']}%" if hb else "")
        chart(title, "battery_percent", "Battery %", VIOLET, "A1", 100)
        chart("Power draw (W)", "discharge_w", "Watts", PINK, "A20")

    # -- warnings sheet --------------------------------------------------------------------
    ww = wb.create_sheet("Warnings")
    ww.append(["Time", "Elapsed", "From %", "To %", "Drop %", "Within (s)"])
    for c in range(1, 7):
        ww.cell(1, c).font = Font(bold=True, color="FFFFFF")
        ww.cell(1, c).fill = PatternFill("solid", fgColor=PINK)
        ww.column_dimensions[get_column_letter(c)].width = 18
    for w in rec.get("warnings") or []:
        ww.append([w["time"], w["elapsed"], w["from"], w["to"], w["drop"], w["seconds"]])
    if not rec.get("warnings"):
        ww.append(["No sudden drops detected"])

    wb.save(out_path)
    return out_path


def report_path_for(rec):
    base = os.path.splitext(rec["csv_path"])[0]
    return base + ".xlsx"
