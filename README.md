# ⚡ Battery Durability Tester v3.1

A Windows 10/11 app that measures how long a laptop battery really lasts and how healthy it is. It sends the result straight to your Frappe system.

**Made by [Mario Maxim](https://github.com/mariomaxim)** · mario.mathio.m@gmail.com

---

## What it does

- **Light test, full drain.** The only load is the screen: a fullscreen 640×360 silent video at 60 fps and 100% brightness, with no extra CPU, GPU, RAM or disk load. Windows won't sleep, dim, start battery saver or act on low battery, so the test runs until the battery is empty.
- **Fits any screen.** The interface scales to the screen, from 1024×600 netbooks to 4K, including Windows 125%/150%/175% scaling. On wide screens the graph sits beside the stats, on narrower ones it goes below them, and on short screens it is hidden so nothing gets cut off.
- **Turbo boost off** during the test: Intel Turbo Boost and AMD Core Performance Boost, so results are comparable between laptops.
- **Battery health**: design capacity vs. full-charge capacity, wear and charge cycles.
- **Live graph** of battery % over time, with a dashed projection to empty.
- **Validated time estimate.** Up to four methods are compared (energy trend, % trend, power draw, Windows' estimate), and the app shows a range and a confidence level. The Excel report also checks the predictions made at 75/50/25% against the real result.
- **Sudden-drop warning** when the battery falls more than 5% within one minute, a sign of a faulty battery.
- **Safe alongside other apps.** No extra load is generated, and errors are logged instead of crashing the app.
- **Your settings come back.** Power plan, turbo boost and brightness are restored when you close the app. If the battery dies, they're restored automatically at the next sign-in or app start.

## How a test works

1. Charge to 100%, open the app, unplug the charger. The test starts.
2. Let the laptop run until it shuts down, or press **Esc / End test** to stop early.
3. Open the app again (charging first, or right away). What it offers depends on how the test ended:
   - **Battery ran all the way to empty (Windows stopped it):** **↻ Retest** (discard and start over) or **⬆ Submit** (create the Excel report — battery health measured again after recharging — and send it with the **motherboard serial number** to Frappe).
   - **App was closed before the battery ran out, and it hasn't been charged since:** **▶ Resume test** (keep logging onto the same test, right where it left off) or **↻ Retest**.
   - **App was closed before the battery ran out, and it has been charged since:** only **↻ Retest** — the result is incomplete and can no longer be resumed or submitted.

Files are saved in `Desktop\Battery Tests\`: a live `.csv` log and the `.xlsx` report (Summary, Readings, Graph and Warnings sheets).

Keys: **H** hides the dashboard, **Esc** ends the test.

## Frappe setup (once)

1. In Frappe, create a DocType, for example **Battery Test**, with:
   - `motherboard_serial`: Data
   - `test_report`: Attach
2. Create (or pick) a user with permission to create Battery Test records. Then go to **User → Settings → API Access → Generate Keys**.
3. In the app's Submit window, click **Settings…** and enter the site address, API key, API secret, DocType and field names. **Test connection** checks them. The secret is stored encrypted for that Windows user.

   To skip typing on every laptop, copy `frappe_config.example.json` next to the .exe as `frappe_config.json` and fill it in.

## Build the portable .exe

```bat
build.bat
```
This creates `dist\BatteryDurabilityTester.exe`, one file with Python and all libraries inside. Copy it to any Windows 10/11 laptop and run it; nothing needs to be installed. The GitHub Actions workflow in `.github/workflows/build.yml` builds the same file on GitHub's servers.

Run from source instead: `run.bat`.

## Manual restore

If power settings ever look wrong: `BatteryDurabilityTester.exe --restore`, or choose your usual plan under **Control Panel → Power Options** and delete "Battery Test (temporary)".

## Project files

| File | Purpose |
|---|---|
| `main.py` | App window, dashboard, Retry/Submit screens |
| `bdt/winsys.py` | Power plan, turbo boost, brightness, battery health, hardware info |
| `bdt/session.py` | Test timing, CSV log, time-estimate validation, sudden-drop warning |
| `bdt/report.py` | Excel report |
| `bdt/frappe.py` | Frappe API client and settings |
| `test.mp4` | 640×360, 60 fps silent test video (6.7 MB) |
| `tools/` | Scripts that generated the video |
