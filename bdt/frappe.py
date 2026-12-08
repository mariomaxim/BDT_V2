"""Frappe Framework client (API key + secret) and the app's connection settings.

Submit = create one record in the configured DocType with the motherboard serial number,
then attach the Excel report to it."""

import json
import json as _json
import os

import requests

from .winsys import app_data_dir, exe_dir, protect_secret, unprotect_secret

SETTINGS_FILE = os.path.join(app_data_dir(), "settings.json")
DEFAULTS = {
    "url": "",
    "api_key": "",
    "api_secret": "",
    "doctype": "Battery Test",
    "serial_field": "motherboard_serial",
    "file_field": "test_report",
}


# ----------------------------------------------------------------------------------------
# settings
# ----------------------------------------------------------------------------------------

def load_settings():
    """User settings, falling back to an optional frappe_config.json placed next to the exe."""
    s = dict(DEFAULTS)
    try:
        with open(os.path.join(exe_dir(), "frappe_config.json"), "r", encoding="utf-8") as f:
            s.update({k: v for k, v in json.load(f).items() if k in DEFAULTS and v})
    except Exception:
        pass
    try:
        with open(SETTINGS_FILE, "r", encoding="utf-8") as f:
            saved = json.load(f)
        s.update({k: v for k, v in saved.items() if k in DEFAULTS and v})
    except Exception:
        pass
    s["api_secret"] = unprotect_secret(s.get("api_secret", ""))
    return s


def save_settings(s):
    data = {k: s.get(k, "") for k in DEFAULTS}
    data["api_secret"] = protect_secret(s.get("api_secret", ""))
    tmp = SETTINGS_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=1)
    os.replace(tmp, SETTINGS_FILE)


def is_configured(s):
    return all(s.get(k) for k in ("url", "api_key", "api_secret", "doctype"))


# ----------------------------------------------------------------------------------------
# client
# ----------------------------------------------------------------------------------------

class FrappeError(Exception):
    pass


def _error_text(resp):
    """Turn Frappe's error payloads into one readable sentence."""
    try:
        data = resp.json()
    except ValueError:
        return f"HTTP {resp.status_code}: {resp.text[:200]}"
    msgs = []
    if data.get("_server_messages"):
        try:
            for m in _json.loads(data["_server_messages"]):
                try:
                    msgs.append(_json.loads(m).get("message", m))
                except Exception:
                    msgs.append(str(m))
        except Exception:
            pass
    if not msgs and data.get("exception"):
        msgs.append(str(data["exception"]).split("\n")[0])
    if not msgs and data.get("exc_type"):
        msgs.append(data["exc_type"])
    if not msgs and data.get("message"):
        msgs.append(str(data["message"]))
    text = " ".join(msgs) or f"HTTP {resp.status_code}"
    import re
    text = re.sub(r"<[^>]+>", "", text)
    if resp.status_code in (401, 403):
        text = f"Not authorized ({resp.status_code}) — check the API key / secret and the user's permissions. {text}"
    return text.strip()


class FrappeClient:
    def __init__(self, url, api_key, api_secret, timeout=30):
        url = (url or "").strip().rstrip("/")
        if url and not url.startswith(("http://", "https://")):
            url = "https://" + url
        self.url = url
        self.s = requests.Session()
        self.s.headers.update({"Authorization": f"token {api_key.strip()}:{api_secret.strip()}",
                               "Accept": "application/json"})
        self.timeout = timeout

    def _req(self, method, path, **kw):
        try:
            r = self.s.request(method, self.url + path, timeout=self.timeout, **kw)
        except requests.exceptions.SSLError:
            raise FrappeError("Secure connection failed (SSL certificate problem).")
        except requests.exceptions.ConnectionError:
            raise FrappeError(f"Can't reach {self.url}. Check the address and the internet connection.")
        except requests.exceptions.Timeout:
            raise FrappeError("The server took too long to answer. Try again.")
        if r.status_code >= 400:
            raise FrappeError(_error_text(r))
        try:
            return r.json()
        except ValueError:
            raise FrappeError("The server answered with something that isn't JSON. Is the address a Frappe site?")

    def whoami(self):
        return self._req("GET", "/api/method/frappe.auth.get_logged_user").get("message")

    def submit(self, doctype, serial_field, file_field, serial, file_path):
        """Create the record with the serial number, attach the Excel file. Returns the record name."""
        doc = self._req("POST", f"/api/resource/{requests.utils.quote(doctype)}",
                        json={serial_field: serial}).get("data") or {}
        name = doc.get("name")
        if not name:
            raise FrappeError("The record was not created (no name returned).")
        with open(file_path, "rb") as fh:
            form = {"is_private": "1", "doctype": doctype, "docname": name, "folder": "Home/Attachments"}
            if file_field:
                form["fieldname"] = file_field
            up = self._req("POST", "/api/method/upload_file", data=form,
                           files={"file": (os.path.basename(file_path), fh,
                                           "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")})
        file_url = (up.get("message") or {}).get("file_url")
        if file_field and file_url:
            self._req("PUT", f"/api/resource/{requests.utils.quote(doctype)}/{requests.utils.quote(name)}",
                      json={file_field: file_url})
        return name, file_url
