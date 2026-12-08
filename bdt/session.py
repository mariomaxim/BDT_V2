"""Test session: timing, CSV log, validated time-left estimate, sudden-drop warnings, and a
small JSON record so the next launch can offer 'Resume', 'Retest' or 'Submit'."""

import csv
import json
import os
import time
from collections import deque
from datetime import datetime

from . import APP_NAME, APP_VERSION, AUTHOR, EMAIL, GITHUB_URL
from .winsys import app_data_dir, results_dir

LOG_INTERVAL_SEC = 30
DROP_WINDOW_SEC = 60          # a fall of more than DROP_LIMIT within this window = warning
DROP_LIMIT = 5
DROP_COOLDOWN_SEC = 300
CHECKPOINTS = (75, 50, 25)
CSV_FIELDS = ["timestamp", "elapsed", "elapsed_min", "battery_percent", "battery_health_pct",
              "design_capacity_mwh", "full_charge_capacity_mwh", "remaining_mwh",
              "discharge_w", "power", "est_left_min", "est_low_min", "est_high_min", "confidence",
              "windows_est_min", "event"]

STORE_FILE = os.path.join(app_data_dir(), "last_session.json")


def fmt_duration(seconds):
    seconds = max(0, int(seconds or 0))
    h, rem = divmod(seconds, 3600)
    m, s = divmod(rem, 60)
    return f"{h:02}:{m:02}:{s:02}"


def fmt_hm(seconds):
    seconds = max(0, int(seconds or 0))
    return f"{seconds // 3600}h {seconds % 3600 // 60:02}m"


# ----------------------------------------------------------------------------------------
# time-left estimate with validation
# ----------------------------------------------------------------------------------------

def _linfit(xs, ys):
    """Least squares y = a + b x. Returns (slope, r2, slope_stderr)."""
    n = len(xs)
    if n < 3:
        return None, None, None
    mx, my = sum(xs) / n, sum(ys) / n
    sxx = sum((x - mx) ** 2 for x in xs)
    if sxx <= 0:
        return None, None, None
    sxy = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
    b = sxy / sxx
    a = my - b * mx
    ss_res = sum((y - (a + b * x)) ** 2 for x, y in zip(xs, ys))
    ss_tot = sum((y - my) ** 2 for y in ys)
    r2 = 1 - ss_res / ss_tot if ss_tot > 0 else 0.0
    se = (ss_res / max(1, n - 2) / sxx) ** 0.5
    return b, r2, se


def estimate_time_left(readings, windows_secs=None, window_sec=1200):
    """Combine up to four independent estimates and only trust them when they agree.

    readings: list of (elapsed_s, percent, remaining_mwh|None, discharge_w|None), on battery.
    Returns dict(seconds, low, high, confidence, methods, note) or None while measuring."""
    if len(readings) < 3:
        return None
    now_t, now_pct, now_mwh, _ = readings[-1]
    recent = [r for r in readings if r[0] >= now_t - window_sec]
    span = recent[-1][0] - recent[0][0]
    estimates = {}
    fit_quality = 0.0

    # 1) energy trend (mWh over time): smooth and precise when the driver reports capacity
    pts = [(r[0], r[2]) for r in recent if r[2]]
    if len(pts) >= 5 and pts[-1][0] - pts[0][0] >= 300 and now_mwh:
        slope, r2, se = _linfit([p[0] for p in pts], [p[1] for p in pts])
        if slope and slope < 0:
            estimates["energy trend"] = now_mwh / -slope
            fit_quality = max(fit_quality, r2 or 0)
    # 2) percentage trend
    pts = [(r[0], r[1]) for r in recent]
    if span >= 300 and pts[0][1] - pts[-1][1] >= 2:
        slope, r2, se = _linfit([p[0] for p in pts], [p[1] for p in pts])
        if slope and slope < 0:
            estimates["percent trend"] = now_pct / -slope
            fit_quality = max(fit_quality, r2 or 0)
    # 3) instant power: remaining energy / average discharge rate of the last 2 minutes
    rates = [r[3] for r in readings if r[3] and r[0] >= now_t - 120]
    if rates and now_mwh:
        avg_w = sum(rates) / len(rates)
        if avg_w > 0.5:
            estimates["power draw"] = now_mwh / 1000 / avg_w * 3600
    # 4) Windows' own estimate (used only as a cross-check)
    if windows_secs and 0 < windows_secs < 48 * 3600 and len(estimates) >= 1:
        estimates["Windows"] = float(windows_secs)

    # sanity bounds: discard impossible values
    estimates = {k: v for k, v in estimates.items() if 120 <= v <= 48 * 3600}
    if not estimates:
        return {"seconds": None, "low": None, "high": None, "confidence": "measuring",
                "methods": [], "note": "needs ~5 minutes and 2% drop"}
    vals = sorted(estimates.values())
    mid = vals[len(vals) // 2] if len(vals) % 2 else (vals[len(vals) // 2 - 1] + vals[len(vals) // 2]) / 2
    low, high = vals[0], vals[-1]
    spread = (high - low) / mid if mid else 1
    if len(vals) >= 2 and spread < 0.15 and fit_quality > 0.9 and span >= 600:
        conf = "high"
    elif len(vals) >= 2 and spread < 0.35:
        conf = "medium"
    else:
        conf = "low"
    if len(vals) == 1:                     # one method only: give it a ±20% band
        low, high = mid * 0.8, mid * 1.2
    return {"seconds": mid, "low": low, "high": high, "confidence": conf,
            "methods": sorted(estimates), "note": f"{len(vals)} methods agree" if conf != "low" else "methods disagree"}


# ----------------------------------------------------------------------------------------
# session
# ----------------------------------------------------------------------------------------

class TestSession:
    def __init__(self, device, health, profile):
        self.device = device
        self.health_start = health
        self.profile = profile
        self.started_at = None
        self.start_percent = None
        self.elapsed_before = 0.0
        self.segment_start = None
        self.last_percent = None
        self.last_plugged = None
        self.last_log = 0.0
        self.readings = []                  # (elapsed_s, percent, mwh, watts) while on battery
        self.pct_window = deque()           # (monotonic, percent) for the sudden-drop check
        self.last_warning_at = -1e9
        self.warnings = []
        self.checkpoints = {}
        self.estimate = None
        self.csv_path = None
        self.status = "waiting"
        self.loads_sum = {"cpu": 0.0, "gpu": 0.0, "ram": 0.0, "disk": 0.0}
        self.loads_n = {"cpu": 0, "gpu": 0, "ram": 0, "disk": 0}

    @property
    def running(self):
        return self.segment_start is not None

    @property
    def elapsed(self):
        if self.segment_start is None:
            return self.elapsed_before
        return self.elapsed_before + (time.monotonic() - self.segment_start)

    def drain_rate(self):
        if self.start_percent is None or self.last_percent is None:
            return None
        used = self.start_percent - self.last_percent
        if used < 1 or self.elapsed < 120:
            return None
        return used / (self.elapsed / 3600)

    # -- feed --------------------------------------------------------------------------
    def update(self, percent, plugged, windows_secs, status=None, loads=None):
        """Called every second. Returns a warning dict when a sudden drop is detected."""
        now = time.monotonic()
        event = ""
        warning = None
        mwh = status.get("remaining_mwh") if status else None
        watts = status.get("discharge_w") if status else None

        if not plugged and not self.running:
            if self.started_at is None:
                self.started_at = datetime.now()
                self.start_percent = percent
                self._open_csv()
                event = "test started"
            else:
                event = "resumed (charger unplugged)"
            self.segment_start = now
            self.pct_window.clear()
            self.status = "running"
            self.save()
        elif plugged and self.running:
            self.elapsed_before = self.elapsed
            self.segment_start = None
            event = "paused (charger connected)"
            self.status = "paused"
            self.save()

        if self.running:
            self.readings.append((self.elapsed, percent, mwh, watts))
            if len(self.readings) > 200000:
                self.readings = self.readings[::2]
            # sudden drop: more than DROP_LIMIT % within DROP_WINDOW_SEC
            self.pct_window.append((now, percent))
            while self.pct_window and self.pct_window[0][0] < now - DROP_WINDOW_SEC:
                self.pct_window.popleft()
            top_t, top = max(self.pct_window, key=lambda x: x[1])
            if top - percent > DROP_LIMIT and now - self.last_warning_at > DROP_COOLDOWN_SEC:
                self.last_warning_at = now
                warning = {"time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                           "elapsed": fmt_duration(self.elapsed), "from": top, "to": percent,
                           "drop": top - percent, "seconds": round(now - top_t)}
                self.warnings.append(warning)
                event = f"WARNING: sudden drop {top}% -> {percent}% in {warning['seconds']} s"
                self.pct_window.clear()
                self.pct_window.append((now, percent))
            self.estimate = estimate_time_left(self.readings, windows_secs)
            for cp in CHECKPOINTS:
                if cp not in self.checkpoints and percent <= cp and self.start_percent > cp \
                        and self.estimate and self.estimate.get("seconds"):
                    self.checkpoints[cp] = {
                        "elapsed": self.elapsed,
                        "predicted_end_elapsed": self.elapsed + self.estimate["seconds"],
                        "confidence": self.estimate["confidence"]}
                    self.save()
            if loads:
                for k in self.loads_sum:
                    if loads.get(k) is not None:
                        self.loads_sum[k] += loads[k]
                        self.loads_n[k] += 1

        changed = percent != self.last_percent or plugged != self.last_plugged
        self.last_percent, self.last_plugged = percent, plugged
        if self.csv_path and (event or changed or now - self.last_log >= LOG_INTERVAL_SEC):
            self.last_log = now
            self._write_row(percent, plugged, mwh, watts, windows_secs, loads or {}, event)
        return warning

    # -- files -------------------------------------------------------------------------
    def _open_csv(self):
        stamp = self.started_at.strftime("%Y-%m-%d %H-%M-%S")
        self.csv_path = os.path.join(results_dir(), f"Battery Test {stamp}.csv")
        with open(self.csv_path, "w", newline="", encoding="utf-8") as f:
            csv.writer(f).writerow(CSV_FIELDS)

    def _write_row(self, percent, plugged, mwh, watts, windows_secs, loads, event):
        e = self.estimate or {}
        mins = lambda s: round(s / 60, 1) if s else ""
        h = self.health_start or {}
        row = [datetime.now().strftime("%Y-%m-%d %H:%M:%S"), fmt_duration(self.elapsed),
               round(self.elapsed / 60, 2), percent, h.get("health_pct", "n/a"),
               h.get("design_mwh", ""), h.get("full_mwh", ""), mwh or "", watts or "",
               "charging" if plugged else "battery", mins(e.get("seconds")), mins(e.get("low")),
               mins(e.get("high")), e.get("confidence", ""),
               mins(windows_secs) if windows_secs and windows_secs > 0 else "", event]
        try:
            with open(self.csv_path, "a", newline="", encoding="utf-8") as f:
                csv.writer(f).writerow(row)
                f.flush()
                os.fsync(f.fileno())
            if event or int(self.elapsed) % 60 < 2:
                self.save()
        except OSError:
            pass

    def avg_loads(self):
        return {k: round(self.loads_sum[k] / self.loads_n[k], 1) if self.loads_n[k] else None
                for k in self.loads_sum}

    def record(self):
        return {
            "app": f"{APP_NAME} v{APP_VERSION}", "author": AUTHOR, "github": GITHUB_URL, "email": EMAIL,
            "status": self.status, "submitted": False, "csv_path": self.csv_path,
            "started_at": self.started_at.isoformat(timespec="seconds") if self.started_at else None,
            "start_percent": self.start_percent, "last_percent": self.last_percent,
            "elapsed": self.elapsed, "last_update": datetime.now().isoformat(timespec="seconds"),
            "device": self.device, "health_start": self.health_start, "profile": self.profile,
            "warnings": self.warnings, "checkpoints": {str(k): v for k, v in self.checkpoints.items()},
            "avg_loads": self.avg_loads(),
        }

    def save(self, status=None):
        if status:
            self.status = status
        if self.started_at is None:
            return
        save_record(self.record())

    # -- resuming an interrupted test on a later launch ---------------------------------
    @classmethod
    def resume(cls, rec):
        """Rebuild a session from a saved record so a test that was closed before the
        battery ran out (crash, manual close, Windows restart) can keep logging onto the
        same CSV instead of starting over."""
        s = cls(rec.get("device"), rec.get("health_start"), rec.get("profile") or {"name": "light test"})
        s.started_at = datetime.fromisoformat(rec["started_at"]) if rec.get("started_at") else None
        s.start_percent = rec.get("start_percent")
        s.last_percent = rec.get("last_percent")
        s.elapsed_before = rec.get("elapsed") or 0.0
        s.csv_path = rec.get("csv_path")
        s.warnings = list(rec.get("warnings") or [])
        s.checkpoints = {int(k): v for k, v in (rec.get("checkpoints") or {}).items()}
        try:
            for row in read_csv_rows(s.csv_path):
                if row.get("power") != "battery" or not row.get("elapsed") or not row.get("battery_percent"):
                    continue
                h, m, sec = (int(x) for x in row["elapsed"].split(":"))
                pct = float(row["battery_percent"])
                mwh = float(row["remaining_mwh"]) if row.get("remaining_mwh") not in (None, "") else None
                watts = float(row["discharge_w"]) if row.get("discharge_w") not in (None, "") else None
                s.readings.append((h * 3600 + m * 60 + sec, pct, mwh, watts))
        except (OSError, ValueError):
            pass
        return s


def resumable(rec, current_percent, tolerance=3):
    """True if a test that ended without the battery running out can be continued: the
    battery hasn't been meaningfully recharged since the app closed."""
    if not rec or rec.get("status") == "finished (battery empty)":
        return False
    if not rec.get("csv_path") or not os.path.exists(rec["csv_path"]):
        return False
    last = rec.get("last_percent")
    if last is None or current_percent is None:
        return True
    return current_percent <= last + tolerance


# ----------------------------------------------------------------------------------------
# persistence for the Resume / Retest / Submit choice on next launch
# ----------------------------------------------------------------------------------------

def save_record(rec):
    tmp = STORE_FILE + ".tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(rec, f, indent=1, default=str)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, STORE_FILE)
    except OSError:
        pass


def load_pending():
    """The last test, if it was never submitted or discarded."""
    try:
        with open(STORE_FILE, "r", encoding="utf-8") as f:
            rec = json.load(f)
    except Exception:
        return None
    if rec.get("submitted") or rec.get("status") == "discarded":
        return None
    if not rec.get("csv_path") or not os.path.exists(rec["csv_path"]):
        return None
    if rec.get("status") in ("running", "paused", "waiting"):
        rec["status"] = "finished (battery empty)" if (rec.get("last_percent") or 100) <= 10 \
            else "finished (app closed unexpectedly)"
    return rec


def mark(rec, **fields):
    rec.update(fields)
    save_record(rec)


def read_csv_rows(path):
    rows = []
    with open(path, "r", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            rows.append(r)
    return rows
