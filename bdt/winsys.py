"""Everything that talks to Windows: power plans, brightness, battery health, hardware info,
performance counters and secret storage. Every function fails soft (returns None / False)
so a missing feature on one laptop never crashes the app."""

import base64
import ctypes
import json
import os
import platform
import re
import subprocess
import sys
import tempfile

IS_WIN = sys.platform == "win32"
if IS_WIN:
    from ctypes import wintypes

GUID_RE = re.compile(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}")


# ----------------------------------------------------------------------------------------
# folders
# ----------------------------------------------------------------------------------------

def app_data_dir():
    base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    path = os.path.join(base, "BatteryDurabilityTester")
    os.makedirs(path, exist_ok=True)
    return path


def desktop_dir():
    """Real Desktop folder (follows OneDrive redirection)."""
    if IS_WIN:
        buf = ctypes.create_unicode_buffer(260)
        if ctypes.windll.shell32.SHGetFolderPathW(None, 0x0010, None, 0, buf) == 0 and buf.value:
            return buf.value
    return os.path.join(os.path.expanduser("~"), "Desktop")


def results_dir():
    path = os.path.join(desktop_dir(), "Battery Tests")
    os.makedirs(path, exist_ok=True)
    return path


def exe_dir():
    if getattr(sys, "frozen", False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


# ----------------------------------------------------------------------------------------
# power plan, sleep, brightness
# ----------------------------------------------------------------------------------------

# (subgroup alias, setting alias, value), applied to plugged-in (AC) and battery (DC).
TEST_POWER_SETTINGS = [
    ("SUB_SLEEP", "STANDBYIDLE", 0),            # sleep after: never
    ("SUB_SLEEP", "HIBERNATEIDLE", 0),          # hibernate after: never
    ("SUB_VIDEO", "VIDEOIDLE", 0),              # turn off display: never
    ("SUB_VIDEO", "VIDEODIM", 0),               # dim display: never
    ("SUB_VIDEO", "ADAPTBRIGHT", 0),            # adaptive brightness: off
    ("SUB_ENERGYSAVER", "ESBATTTHRESHOLD", 0),  # battery saver: never
    ("SUB_BATTERY", "BATACTIONCRIT", 0),        # critical battery action: do nothing
    ("SUB_BATTERY", "BATACTIONLOW", 0),         # low battery action: do nothing
    ("SUB_BATTERY", "BATLEVELCRIT", 0),         # critical level 0%
    ("SUB_BATTERY", "BATLEVELLOW", 0),          # low level 0%
    ("SUB_BATTERY", "BATFLAGSLOW", 0),          # low battery notification: off
    ("SUB_PROCESSOR", "PERFBOOSTMODE", 0),      # turbo boost / AMD core boost: disabled
    ("SUB_PROCESSOR", "PERFBOOSTPOL", 0),       # boost policy 0% (older Windows builds)
]

ES_CONTINUOUS, ES_SYSTEM_REQUIRED, ES_DISPLAY_REQUIRED = 0x80000000, 0x1, 0x2


def powercfg(*args):
    """Run powercfg without a console window. Returns stdout, '' on any failure."""
    if not IS_WIN:
        return ""
    try:
        r = subprocess.run(["powercfg", *args], capture_output=True, text=True, timeout=20,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return r.stdout if r.returncode == 0 else ""
    except Exception:
        return ""


def keep_awake(on):
    if IS_WIN:
        try:
            flags = ES_CONTINUOUS | ES_SYSTEM_REQUIRED | ES_DISPLAY_REQUIRED if on else ES_CONTINUOUS
            ctypes.windll.kernel32.SetThreadExecutionState(flags)
        except Exception:
            pass


def _wmi(namespace="cimv2"):
    import wmi  # Windows only
    return wmi.WMI(namespace=namespace)


def get_brightness():
    if not IS_WIN:
        return None
    try:
        return int(_wmi("wmi").WmiMonitorBrightness()[0].CurrentBrightness)
    except Exception:
        return None


def set_brightness(level):
    if not IS_WIN or level is None:
        return False
    try:
        for m in _wmi("wmi").WmiMonitorBrightnessMethods():
            m.WmiSetBrightness(Brightness=int(level), Timeout=0)
        return True
    except Exception:
        return False


class PowerManager:
    """Temporary 'no interruptions, no turbo' copy of the active power plan.

    The user's own plan is never edited. A backup file plus a one-time sign-in task make sure
    everything is restored even if the battery dies before the app is closed."""

    STATE_FILE = os.path.join(app_data_dir(), "restore.json")
    RUNONCE_KEY = r"Software\Microsoft\Windows\CurrentVersion\RunOnce"
    RUNONCE_NAME = "BatteryDurabilityTesterRestore"

    def __init__(self):
        self.active = False

    @classmethod
    def _load(cls):
        try:
            with open(cls.STATE_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return None

    @classmethod
    def _save(cls, state):
        tmp = cls.STATE_FILE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(state, f)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, cls.STATE_FILE)

    @classmethod
    def _restore_command(cls):
        if getattr(sys, "frozen", False):
            return f'"{sys.executable}" --restore'
        pyw = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
        exe = pyw if os.path.exists(pyw) else sys.executable
        main_py = os.path.join(exe_dir(), "main.py")
        return f'"{exe}" "{main_py}" --restore'

    @classmethod
    def _set_runonce(cls, enabled):
        if not IS_WIN:
            return
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, cls.RUNONCE_KEY, 0, winreg.KEY_SET_VALUE) as k:
                if enabled:
                    winreg.SetValueEx(k, cls.RUNONCE_NAME, 0, winreg.REG_SZ, cls._restore_command())
                else:
                    try:
                        winreg.DeleteValue(k, cls.RUNONCE_NAME)
                    except FileNotFoundError:
                        pass
        except Exception:
            pass

    @classmethod
    def pending_restore(cls):
        return cls._load() is not None

    def apply(self):
        keep_awake(True)
        if not IS_WIN:
            self.active = True
            return
        if self._load():                      # leftovers from a test that never got restored
            self.restore_from_disk()
            keep_awake(True)
        cur = GUID_RE.search(powercfg("/getactivescheme"))
        state = {"original_scheme": cur.group(0) if cur else None, "test_scheme": None,
                 "brightness": get_brightness()}
        if state["original_scheme"]:
            dup = GUID_RE.search(powercfg("/duplicatescheme", state["original_scheme"]))
            if dup:
                test = dup.group(0)
                state["test_scheme"] = test
                self._save(state)
                powercfg("/changename", test, "Battery Test (temporary)",
                         "Created by Battery Durability Tester. Safe to delete.")
                for sub, setting, value in TEST_POWER_SETTINGS:
                    powercfg("/setacvalueindex", test, sub, setting, str(value))
                    powercfg("/setdcvalueindex", test, sub, setting, str(value))
                powercfg("/setactive", test)
        self._save(state)
        self._set_runonce(True)
        set_brightness(100)
        self.active = True

    def restore(self):
        if self.active or self._load():
            self.restore_from_disk()
        self.active = False

    @classmethod
    def restore_from_disk(cls):
        state = cls._load()
        if state and IS_WIN:
            if state.get("original_scheme"):
                powercfg("/setactive", state["original_scheme"])
            if state.get("test_scheme"):
                powercfg("/delete", state["test_scheme"])
            if state.get("brightness") is not None:
                set_brightness(state["brightness"])
        try:
            os.remove(cls.STATE_FILE)
        except FileNotFoundError:
            pass
        cls._set_runonce(False)
        keep_awake(False)


# ----------------------------------------------------------------------------------------
# battery health and live battery readings
# ----------------------------------------------------------------------------------------

def _parse_battery_report_xml(text):
    def tag(name):
        m = re.search(rf"<(?:\w+:)?{name}>\s*(\d+)\s*</(?:\w+:)?{name}>", text)
        return int(m.group(1)) if m else None
    return tag("DesignCapacity"), tag("FullChargeCapacity"), tag("CycleCount")


def battery_health():
    """Design vs full-charge capacity. Returns dict or None when no battery info exists."""
    if not IS_WIN:
        return None
    design = full = cycles = None
    source = None

    # 1) battery driver via WMI (summed, for laptops with two batteries)
    try:
        w = _wmi("wmi")
        d = sum(int(b.DesignedCapacity or 0) for b in w.BatteryStaticData())
        f = sum(int(b.FullChargedCapacity or 0) for b in w.BatteryFullChargedCapacity())
        if d > 0 and f > 0:
            design, full, source = d, f, "battery driver (WMI)"
        try:
            cycles = int(w.BatteryCycleCount()[0].CycleCount) or None
        except Exception:
            pass
    except Exception:
        pass

    # 2) Windows' own battery report (works without admin rights)
    if not design or not full:
        out = os.path.join(tempfile.gettempdir(), "bdt_battery_report.xml")
        try:
            if os.path.exists(out):
                os.remove(out)
        except Exception:
            pass
        powercfg("/batteryreport", "/xml", "/output", out)
        try:
            with open(out, "rb") as fh:
                raw = fh.read()
            if raw[:2] in (b"\xff\xfe", b"\xfe\xff") or b"\x00<" in raw[:200] or b"<\x00" in raw[:200]:
                text = raw.decode("utf-16", "ignore")
            else:
                text = raw.decode("utf-8", "ignore")
            d, f, c = _parse_battery_report_xml(text)
            if d and f:
                design, full, source = d, f, "Windows battery report"
                cycles = cycles or c
            os.remove(out)
        except Exception:
            pass

    # 3) generic Win32_Battery (filled in by some manufacturers only)
    if not design or not full:
        try:
            b = _wmi().Win32_Battery()[0]
            d, f = int(b.DesignCapacity or 0), int(b.FullChargeCapacity or 0)
            if d > 0 and f > 0:
                design, full, source = d, f, "Win32_Battery"
        except Exception:
            pass

    if not design or not full:
        return None
    return {"design_mwh": design, "full_mwh": full, "health_pct": round(full / design * 100, 1),
            "cycle_count": cycles if cycles else None, "source": source}


def battery_status():
    """Remaining capacity (mWh) and discharge rate (W) when the battery driver reports them."""
    if not IS_WIN:
        return None
    try:
        s = _wmi("wmi").BatteryStatus()[0]
        remaining = int(s.RemainingCapacity) if s.RemainingCapacity is not None else None
        rate = int(s.DischargeRate) if s.DischargeRate is not None else None
        return {"remaining_mwh": remaining if remaining and remaining > 0 else None,
                "discharge_w": round(rate / 1000, 2) if rate and 0 < rate < 500000 else None}
    except Exception:
        return None


# ----------------------------------------------------------------------------------------
# hardware identity
# ----------------------------------------------------------------------------------------

_PLACEHOLDERS = {"", "none", "default string", "to be filled by o.e.m.", "to be filled by oem",
                 "system serial number", "base board serial number", "not applicable", "n/a",
                 "0", "00000000", "123456789", "serial number", "oem", "invalid"}


def clean_serial(value):
    v = (value or "").strip()
    return None if v.lower() in _PLACEHOLDERS or set(v) <= {"0", " ", "-", "."} else v


def cpu_name():
    if IS_WIN:
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                                r"HARDWARE\DESCRIPTION\System\CentralProcessor\0") as k:
                return winreg.QueryValueEx(k, "ProcessorNameString")[0].strip()
        except Exception:
            pass
    return platform.processor() or "Unknown CPU"


def device_info():
    info = {"computer": platform.node(), "os": platform.platform(), "cpu": cpu_name(),
            "manufacturer": None, "model": None, "board_manufacturer": None, "board_product": None,
            "motherboard_serial": None, "bios_serial": None, "gpus": [], "ram_gb": None}
    try:
        import psutil
        info["ram_gb"] = round(psutil.virtual_memory().total / 1024 ** 3, 1)
    except Exception:
        pass
    if not IS_WIN:
        return info
    try:
        w = _wmi()
        try:
            cs = w.Win32_ComputerSystem()[0]
            info["manufacturer"], info["model"] = cs.Manufacturer, cs.Model
        except Exception:
            pass
        try:
            bb = w.Win32_BaseBoard()[0]
            info["board_manufacturer"], info["board_product"] = bb.Manufacturer, bb.Product
            info["motherboard_serial"] = clean_serial(bb.SerialNumber)
        except Exception:
            pass
        try:
            info["bios_serial"] = clean_serial(w.Win32_BIOS()[0].SerialNumber)
        except Exception:
            pass
        try:
            info["gpus"] = [g.Name for g in w.Win32_VideoController() if g.Name]
        except Exception:
            pass
        try:
            info["os"] = f"{w.Win32_OperatingSystem()[0].Caption} ({platform.version()})"
        except Exception:
            pass
    except Exception:
        pass
    return info


# ----------------------------------------------------------------------------------------
# secret storage (Windows DPAPI: only this Windows user on this PC can decrypt)
# ----------------------------------------------------------------------------------------

if IS_WIN:
    class _BLOB(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]


def protect_secret(text):
    if not text:
        return ""
    data = text.encode("utf-8")
    if IS_WIN:
        try:
            src = _BLOB(len(data), ctypes.cast(ctypes.create_string_buffer(data, len(data)),
                                               ctypes.POINTER(ctypes.c_char)))
            dst = _BLOB()
            if ctypes.windll.crypt32.CryptProtectData(ctypes.byref(src), None, None, None, None, 0,
                                                       ctypes.byref(dst)):
                raw = ctypes.string_at(dst.pbData, dst.cbData)
                ctypes.windll.kernel32.LocalFree(dst.pbData)
                return "dpapi:" + base64.b64encode(raw).decode()
        except Exception:
            pass
    return "b64:" + base64.b64encode(data).decode()


def unprotect_secret(stored):
    if not stored:
        return ""
    try:
        kind, payload = stored.split(":", 1)
        raw = base64.b64decode(payload)
    except Exception:
        return stored  # plain text (e.g. from frappe_config.json)
    if kind == "b64":
        return raw.decode("utf-8", "ignore")
    if kind == "dpapi" and IS_WIN:
        try:
            src = _BLOB(len(raw), ctypes.cast(ctypes.create_string_buffer(raw, len(raw)),
                                              ctypes.POINTER(ctypes.c_char)))
            dst = _BLOB()
            if ctypes.windll.crypt32.CryptUnprotectData(ctypes.byref(src), None, None, None, None, 0,
                                                         ctypes.byref(dst)):
                out = ctypes.string_at(dst.pbData, dst.cbData)
                ctypes.windll.kernel32.LocalFree(dst.pbData)
                return out.decode("utf-8", "ignore")
        except Exception:
            pass
    return ""
