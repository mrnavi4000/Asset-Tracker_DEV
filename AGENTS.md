# AGENTS.md - Asset Tracker Waveshare

## Read first
- Start by reading `CODEX_HANDOFF.md` in this repo root for full context and host/network notes.
- Use `README.md` for root ESP32-P4 workflows.
- Use `esp32wroom_mqtt_starter/AGENTS.md` for current WROOM app status.

## Project scope
- Multi-target ESP-IDF asset-tracking project.
- Active repo: `Asset_Tracker_Waveshare` (ESP32-P4 + ESP32-WROOM workstreams).
- Reference feature source: local repo `/Users/pnewland/dev/beacon_xiao_esp32s3` (ESP32-S3 beacon patterns).

## Current priority
- Keep `esp32wroom_mqtt_starter` stable and buildable on ESP-IDF `v5.5.2`.
- Implement feature migration from reference repo in controlled phases:
1. Battery telemetry config + status payload fields.
2. Awake/sleep cadence controls.
3. OTA controls.
4. BLE features only if target support is confirmed.

## Key code locations
- WROOM app logic: `esp32wroom_mqtt_starter/main/main.c`
- WROOM Kconfig: `esp32wroom_mqtt_starter/main/Kconfig.projbuild`
- WROOM readme: `esp32wroom_mqtt_starter/README.md`
- Reference app logic: `/Users/pnewland/dev/beacon_xiao_esp32s3/main/app_main.c`
- Reference Kconfig: `/Users/pnewland/dev/beacon_xiao_esp32s3/main/Kconfig.projbuild`

## Build/flash commands
### WROOM app
```bash
idf.py -C esp32wroom_mqtt_starter set-target esp32
idf.py -C esp32wroom_mqtt_starter reconfigure
idf.py -C esp32wroom_mqtt_starter build
idf.py -C esp32wroom_mqtt_starter -p <PORT> flash monitor
```

### Root P4 app
```bash
idf.py set-target esp32p4
idf.py build
idf.py -p <PORT> flash monitor
```

## Execution rules for Codex
- Make incremental changes only; avoid mixing phases in one patch.
- Prefer compile-verified changes (`idf.py ... build`) before claiming completion.
- Preserve existing behavior unless task explicitly requests behavior changes.
- Do not commit secrets, tokens, Wi-Fi passwords, or auth cache files.
- Treat `~/.codex/auth.json` as sensitive and never copy into repo artifacts.
- If host/SSH connectivity is required, report first-hop status explicitly before downstream checks.

## Session start checklist
1. Confirm current branch and commit.
2. Confirm active target (`esp32wroom_mqtt_starter` vs root P4).
3. Confirm immediate goal and expected output.
4. Run or propose the minimum commands needed to verify baseline before edits.

# SXM Asset Tracking PoC – Project Instructions (Condensed)

Created: Feb 11, 2026  
Last updated: Feb 26, 2026  
Current time (Detroit): Thu Feb 26, 2026 — 09:05 AM

---

## 1) Workflow Rules

1. When you say "complete" or "move to a new chat", I will:
   - Generate a summary markdown file
   - Save it locally
   - Attach it for next-chat context

2. File edits:
   - Provide full file copy/paste OR
   - Provide script/CLI to apply change

3. If you paste logs from Step 2, assume we are still on Step 2.

4. All timestamps use Detroit system time.

---

## 2) Network Architecture

Networks:
1. Mac ↔ Ubuntu management (USB)
2. Reader/PoE: 10.50.0.0/24
3. HA VM: 192.168.122.0/24

Mac:
- 192.168.200.1
- Primary SSH → sxm-assets@192.168.200.4
- Secondary SSH (diagnostics/build) → xamadmin@192.168.200.4
- HA via SSH tunnel → http://localhost:8123

Primary Host (sxm-assets-Hub1):
- Mgmt: 192.168.200.4
- br-esp: 10.50.0.1
- virbr0: 192.168.122.1
- HA VM host: KVM on Hub1 (canonical Home Assistant location)
- Mosquitto on 1883 (10.50.0.1 / 192.168.200.4 / 192.168.122.1 / 127.0.0.1)
- Reader PoE NIC: enp4s0

Secondary Host (xam-bench-mon-01):
- Mgmt: 192.168.200.4
- Used for diagnostics/build/debug
- Not canonical HA/MQTT/DHCP host unless explicitly testing failover

---

## 3) Reader DHCP Reservations (MAC = Identity)

30:ed:a0:e3:02:07 → 10.50.0.122  
30:ed:a0:e3:02:08 → 10.50.0.123  
30:ed:a0:e3:02:2f → 10.50.0.61  
30:ed:a0:e3:2b:3a → 10.50.0.102  
30:ed:a0:e1:f7:19 → 10.50.0.52  
30:ed:a0:e1:ff:09 → 10.50.0.133  

Power-cycle readers after DHCP updates.

---

## 4) SSH Config (~/.ssh/config)

```sshconfig
Host hub1-usb
  HostName 192.168.200.4
  User sxm-assets
  ServerAliveInterval 30
  ServerAliveCountMax 3

Host xam-bench-usb
  HostName 192.168.200.4
  User xamadmin
  ServerAliveInterval 30
  ServerAliveCountMax 3

Host ha-usb
  HostName 192.168.200.4
  User sxm-assets
  LocalForward 8123 192.168.122.162:8123
  ServerAliveInterval 30
  ServerAliveCountMax 3
```

Use:
ssh ha-usb
Browse: http://localhost:8123

---

## 5) Troubleshooting

Step 1 – Identify host
ip -br addr
ip route

Step 2 – DHCP
ip neigh | egrep '30:ed:a0:'
sudo cat /var/lib/misc/dnsmasq.leases
sudo tcpdump -ni enp4s0 'udp port 67 or 68' -c 50

Step 3 – MQTT
sudo ss -lntp | grep 1883
timeout 10 mosquitto_sub -h 10.50.0.1 -t 'ble_readers/#' -v

---

## 6) Design Principles

- MAC = identity
- DHCP reservation = stable IP
- IP = metadata only
- Never run two brokers on 10.50.0.1
