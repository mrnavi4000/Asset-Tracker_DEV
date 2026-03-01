# Asset Tracker Waveshare - Codex Handoff

Last updated: 2026-02-26

## Project objective
- Build and operate SXM asset-tracking firmware across multiple ESP32 hardware variants.
- Keep a stable ESP32-WROOM MQTT baseline app working now.
- Reuse proven patterns from a reference ESP32-S3 beacon project (battery/deep-sleep/OTA) in controlled phases.

## Primary repository (active workspace)
- Path: `/Users/pnewland/dev/Asset_Tracker_Waveshare`
- Remote: `https://github.com/mrnavi3000/Asset_Tracker_Waveshare.git`
- Branch: `main`
- Commit at handoff: `a12cb4f`

## Reference repository (feature source)
- Local path: `/Users/pnewland/dev/beacon_xiao_esp32s3`
- Remote (private SSH alias): `git@github-personal:mrnavi4000/beacon_xiao_esp32s3.git`
- Branch at handoff: `feature/always-on-8mb`
- Commit at handoff: `ccc6f85`
- Note: public HTTPS URL may return 404; treat as private repo access.

## Hardware in scope
- ESP32-P4 based board/workflow (root project flows in this repo).
- ESP32-WROOM (app in `esp32wroom_mqtt_starter`).
- Seeed XIAO ESP32-S3 (reference implementation only, in separate repo).

## Network and host context
- Known hosts:
  - `EHR4LZW4Y2.corp.siriusxm.com`
  - `sxm-assets@sxm-assets-Hub1` (`192.168.200.4`)
  - `xamadmin@xam-bench-mon-01` (`192.168.200.4`)
- Canonical infrastructure host:
  - Home Assistant is on `sxm-assets-Hub1` (`192.168.200.4`) as a KVM VM host.
  - Treat `xam-bench-mon-01` (`192.168.200.4`) as secondary/diagnostic unless explicitly stated otherwise.
- MQTT broker used in docs/examples: `10.50.0.1`
- Prior connectivity check from local machine to `EHR4LZW4Y2` timed out on SSH banner exchange (first hop unavailable at that time).

## Key docs in this repo
- Root guide: `README.md`
- WROOM status/notes: `esp32wroom_mqtt_starter/AGENTS.md`
- WROOM app readme: `esp32wroom_mqtt_starter/README.md`

## Build and flash workflows

### ESP32-WROOM starter app
```bash
idf.py -C esp32wroom_mqtt_starter set-target esp32
idf.py -C esp32wroom_mqtt_starter reconfigure
idf.py -C esp32wroom_mqtt_starter build
idf.py -C esp32wroom_mqtt_starter -p <PORT> flash monitor
```

### ESP32-P4 (root project)
```bash
idf.py set-target esp32p4
idf.py build
idf.py -p <PORT> flash monitor
```

## Current status: esp32wroom_mqtt_starter
- Builds on ESP-IDF `v5.5.2`.
- Wi-Fi station connect via menuconfig values.
- MQTT connect/subscribe/publish loop is implemented.
- Periodic status JSON includes `device_id`, `uptime_s`, `free_heap`.
- Command topic is subscribed; payload is logged (no action handlers yet).

## Config surfaces
- WROOM Kconfig: `esp32wroom_mqtt_starter/main/Kconfig.projbuild`
- WROOM main app: `esp32wroom_mqtt_starter/main/main.c`
- Reference app config: `/Users/pnewland/dev/beacon_xiao_esp32s3/main/Kconfig.projbuild`
- Reference app logic: `/Users/pnewland/dev/beacon_xiao_esp32s3/main/app_main.c`

## Intended migration path (from reference repo -> WROOM app)
1. Add battery telemetry options and publish fields.
2. Add configurable awake/sleep cycle behavior.
3. Add OTA control surface and update flow.
4. Add BLE features only if target hardware/profile supports it cleanly.

## OTA operational notes (from project docs)
- OTA URL host must be reachable by the reader.
- The machine serving firmware (`python3 -m http.server`) must match IP used in OTA URL.
- Existing docs include an Ubuntu SSH host OTA workflow and helper scripts.

## Environment baseline
- ESP-IDF expected: `v5.5.2`
- VS Code + Espressif IDF extension used.
- Codex CLI set up in WSL and authenticated via device auth.

## Important constraints
- Do not commit secrets, credentials, tokens, or local auth caches.
- Treat `~/.codex/auth.json` as sensitive.
- Keep feature additions incremental and testable on target hardware.

## Suggested first task for Codex
- Validate WROOM baseline still builds cleanly.
- Produce a minimal PR that adds battery telemetry config + payload fields only (no BLE/OTA in first change).
