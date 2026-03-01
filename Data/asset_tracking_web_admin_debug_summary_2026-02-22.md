# SXM Asset Tracking – Web Admin (/seen + allowlist) Debug & Status

Created: Feb 22, 2026  
Last updated: Feb 22, 2026  

**Current Date/Time (Detroit): February 22, 2026 – 1:40 AM EST (Detroit)**

---

## Goal

Expose a small web admin UI (Flask) to:
- Show **Seen** BLE tokens coming from MQTT (`ble_readers/<reader>/<token>/state`)
- Maintain an **allowlist / tracking list** stored in `assets.csv` (canonical path: `/etc/xam/assets.csv`)
- Allow selecting “seen” tokens via checkbox and adding them to the allowlist, so downstream HA discovery / filtering only publishes entities for the allowlisted assets.

---

## Key Findings / Verified Facts

### Network / Interfaces on xam-bench-mon-01
The host has multiple IPs and networks:
- `192.168.1.4` (LAN)
- `10.50.0.1` (br-esp)
- `192.168.122.1` (virbr0)
- `192.168.200.4` (eth0 – laptop-access network)
- `100.112.193.64` (tailscale0)

### Web server port
- The intended web UI port is **8099**.
- When the service is healthy, it should show a listener like:
  - `LISTEN ... 0.0.0.0:8099 ... python3`

### Canonical allowlist file
- `/etc/xam/assets.csv` is a symlink:
  - `/etc/xam/assets.csv -> /home/xamadmin/asset_tracking/assets.csv`
- Existing allowlisted tokens included:
  - `XAM0001`, `XAM0002`, `XAM0003`, plus at least one MAC token (`10:3A:DD:67:35:22`)

### Seen cache
- Seen tokens are persisted at:
  - `/home/xamadmin/asset_tracking/web/state/seen_macs.json`
- A JSON corruption event occurred (`JSONDecodeError`), and the recovery step was to quarantine/rename the corrupt file and restart the app.

---

## What Broke

### 1) Shell vs file confusion
Python decorators like `@app.route("/")` were accidentally pasted into the **bash shell**, causing:
- `-bash: syntax error near unexpected token`

Correct approach:
- Python code must be written **into `app.py`**, not executed in the shell.

### 2) App stopped listening (connection refused)
Laptop browsing `http://192.168.200.4:8099/seen` failed with “refused/failed to connect” because:
- `ss` showed **nothing listening on 8099**
- `curl` to `127.0.0.1:8099` also failed

### 3) `app.py` became truncated
`tail -n 80 app.py` showed the file ended right after:
```py
@app.route("/")
def home():
    return redirect(url_for("seen"))
```
Meaning:
- missing `/seen`, `/allowlist` routes
- missing MQTT worker startup
- missing `app.run(...)`
➡️ Python exited immediately (no server process), so 8099 was closed.

---

## What Was Working (When Healthy)

### MQTT ingest confirmed
Logging showed MQTT messages arriving, e.g.:
- topic: `ble_readers/p4_OEM_reader_E3022F/<token>/state`
- payload: RSSI values (e.g., `-66`)

Seen cache size example when healthy:
- `seen_macs.json` contained **141** entries at one point.

---

## Required UI/UX changes requested

1. **Seen screen**
   - Add **checkboxes** for seen tokens to select and add to allowlist.
   - Already-allowlisted items should **NOT** be checked; ideally **disabled** so they can’t be re-added.
   - “Last Seen” should be human-readable date/time (not raw epoch).

2. **Modern styling**
   - Update page styling to a more modern look using SiriusXM brand colors.
   - Integrate SiriusXM logo (served via `static/`).

3. **Navigation**
   - Add navigation buttons/links between:
     - Seen
     - Tracking List (Allowlist)

---

## Operational Commands (Reference)

### Check listener
```bash
sudo ss -lntp | grep ':8099' || echo "nothing listening"
```

### Start app (foreground)
```bash
cd /home/xamadmin/asset_tracking/web
APP_PORT=8099 APP_HOST=0.0.0.0 python3 ./app.py
```

### Start app (background)
```bash
cd /home/xamadmin/asset_tracking/web
sudo fuser -k 8099/tcp || true
APP_PORT=8099 APP_HOST=0.0.0.0 nohup python3 ./app.py >/tmp/xam-asset-web.log 2>&1 &
```

### Logs
```bash
tail -n 120 /tmp/xam-asset-web.log
```

### Validate /seen HTML has rows
```bash
curl -s http://127.0.0.1:8099/seen | grep -c "<tr"
```

---

## Next Actions

1. **Restore a complete, known-good `app.py`**
   - Ensure routes exist: `/`, `/seen`, `/allowlist`, `/allowlist/add_selected`
   - Ensure MQTT worker thread runs and updates `seen_macs.json`
   - Ensure `app.run(host=APP_HOST, port=APP_PORT)` exists

2. **Confirm access from laptop network**
   - Once listening on 0.0.0.0:8099, browse:
     - `http://192.168.200.4:8099/seen`

3. **Re-apply modern template + filters**
   - Seen filters: All / Allowlisted / MAC+XAM / MAC-only / XAM-only
   - Disable checkbox for allowlisted tokens
   - Human-readable Last Seen

4. (Optional) convert to a systemd service for persistence
   - So the web UI stays up across reboots, with logs in `journalctl`.
