# Home Assistant MQTT Asset Locator

This service sits between reader MQTT traffic and Home Assistant discovery/state topics. It can filter what gets sent to HA and auto-creates map entities for approved readers/assets.

## What it does

- Discovers all configured readers as `device_tracker.reader_*` entities with fixed GPS coordinates.
- Auto-discovers approved assets seen on MQTT as `device_tracker.asset_*`.
- Estimates asset location from multiple reader RSSI values and publishes map-ready latitude/longitude.
- Marks stale assets as `not_home` automatically.
- Optional web admin lets you filter by asset name/token and check a box to allow sending to Home Assistant.

## Expected input topics

Reader sightings (from your current firmware):

- `ble_readers/<reader_id>/<asset_id>/state`

Payload can be numeric RSSI (`-67`) or JSON containing `rssi`.

Reader availability:

- `ble_readers/<reader_id>/availability`

Payload should be `online` / `offline`.

## Setup

1. Create files from examples:

```powershell
Copy-Item .\config.example.yaml .\config.yaml
Copy-Item .\readers.example.yaml .\readers.yaml
```

2. Edit `config.yaml` for your MQTT host/credentials.
3. Configure filtering mode:

- `filtering.allow_mode: allowlist_only` means only allowlisted assets get published to HA.
- `filtering.publish_readers` and `filtering.publish_assets` control reader/beacon publishing separately.
- `filtering.allowlist_file` stores selected assets.

4. Install deps and run:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python .\asset_locator_service.py --config .\config.yaml --readers .\readers.yaml
```

5. Open web admin:

- `http://<host>:8099/seen`
- Filter by name/token, check boxes, and click `Allow Selected`.
- Remove entries from the allowlist in the `Allowed Beacons/Assets` section.

## Home Assistant map card

If you have `custom:auto-entities` installed:

```yaml
type: custom:auto-entities
card:
  type: map
  hours_to_show: 24
filter:
  include:
    - entity_id: device_tracker.reader_*
    - entity_id: device_tracker.asset_*
```

If not, use a normal map card and add entities manually once. New assets will still auto-appear in HA Entities and can be added to dashboards as needed.

## Notes on location accuracy

Current algorithm is weighted centroid (fast, robust baseline). For tighter triangulation later, you can swap in distance-calibrated trilateration while keeping the same MQTT/HA entity pipeline.

## Filtering behavior

- The service still listens to all `ble_readers/<reader>/<asset>/state` messages.
- In `allowlist_only` mode, only allowlisted assets are forwarded to HA discovery/state topics.
- `deny_exact` blocks known noise IDs even if other rules would allow them.
