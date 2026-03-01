#!/usr/bin/env python3
import argparse
import csv
import json
import math
import re
import signal
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, Optional

import paho.mqtt.client as mqtt
import yaml


@dataclass
class Reader:
    reader_id: str
    label: str
    lat: float
    lon: float
    ip: str = ""
    mac: str = ""


@dataclass
class Sighting:
    rssi: float
    ts: float


@dataclass
class AssetState:
    asset_id: str
    sightings: Dict[str, Sighting] = field(default_factory=dict)
    discovered: bool = False
    last_location_ts: float = 0.0
    last_publish_ts: float = 0.0
    filtered_lat: Optional[float] = None
    filtered_lon: Optional[float] = None


@dataclass
class SeenAsset:
    asset_id: str
    last_seen_ts: float = 0.0
    seen_count: int = 0
    last_reader_id: str = ""
    last_rssi: float = 0.0


class LocatorService:
    def __init__(self, config_path: Path, readers_path: Path):
        self.config_path = config_path
        self.config = self._load_yaml(config_path)
        self.readers = self._load_readers(readers_path)

        mqtt_cfg = self.config["mqtt"]
        ha_cfg = self.config.get("home_assistant", {})
        topics = self.config.get("topics", {})
        filtering_cfg = self.config.get("filtering", {})
        web_cfg = self.config.get("web_admin", {})

        self.discovery_prefix = str(ha_cfg.get("discovery_prefix", "homeassistant")).strip("/")
        self.reader_state_mode = str(ha_cfg.get("reader_state_mode", "fixed_home"))

        self.sightings_sub = topics["sightings"]
        self.reader_avail_tpl = topics["reader_availability_template"]
        self.reader_presence_tpl = topics.get("reader_presence_topic_template", "xam/readers/{reader_id}/presence")
        self.reader_loc_tpl = topics["reader_location_topic_template"]
        self.asset_presence_tpl = topics["asset_presence_topic_template"]
        self.asset_loc_tpl = topics["asset_location_topic_template"]

        algo = self.config.get("algorithm", {})
        self.max_sighting_age_sec = float(algo.get("max_sighting_age_sec", 20))
        self.stale_asset_not_home_sec = float(algo.get("stale_asset_not_home_sec", 45))
        self.top_readers = int(algo.get("top_readers", 4))
        self.min_rssi = float(algo.get("min_rssi", -100))
        self.max_rssi = float(algo.get("max_rssi", -20))

        # Stability controls for map rendering
        self.min_publish_interval_sec = float(algo.get("min_publish_interval_sec", 2.0))
        self.smoothing_alpha = float(algo.get("smoothing_alpha", 0.35))
        self.single_reader_rssi_floor = float(algo.get("single_reader_rssi_floor", -72))
        self.min_readers_for_publish = int(algo.get("min_readers_for_publish", 1))
        self.max_gps_accuracy = int(algo.get("max_gps_accuracy", 15))
        self.min_move_to_republish_m = float(algo.get("min_move_to_republish_m", 1.5))

        self.publish_readers = bool(filtering_cfg.get("publish_readers", True))
        self.publish_assets = bool(filtering_cfg.get("publish_assets", True))
        self.allow_mode = str(filtering_cfg.get("allow_mode", "allow_all")).strip().lower()
        if self.allow_mode not in ("allow_all", "allowlist_only"):
            raise ValueError("filtering.allow_mode must be allow_all or allowlist_only")

        self.allow_prefixes = [
            str(x).strip() for x in filtering_cfg.get("allow_prefixes", []) if str(x).strip()
        ]
        self.deny_exact = {str(x).strip() for x in filtering_cfg.get("deny_exact", []) if str(x).strip()}

        allowlist_file = str(filtering_cfg.get("allowlist_file", "allowlist_tokens.txt")).strip()
        self.allowlist_path = self._resolve_path(allowlist_file)

        self.web_enabled = bool(web_cfg.get("enabled", False))
        self.web_host = str(web_cfg.get("host", "0.0.0.0"))
        self.web_port = int(web_cfg.get("port", 8099))

        self.assets: Dict[str, AssetState] = {}
        self.seen_assets: Dict[str, SeenAsset] = {}
        self.allowed_assets = self._load_allowlist_file()
        self.discovered_readers = set()
        self.running = True
        self._lock = threading.RLock()

        self.client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="xam_asset_locator")
        username = str(mqtt_cfg.get("username") or "")
        password = str(mqtt_cfg.get("password") or "")
        if username:
            self.client.username_pw_set(username, password)

        self.client.on_connect = self._on_connect
        self.client.on_message = self._on_message
        self.client.on_disconnect = self._on_disconnect

        self.mqtt_host = mqtt_cfg["host"]
        self.mqtt_port = int(mqtt_cfg.get("port", 1883))
        self.keepalive = int(mqtt_cfg.get("keepalive", 60))

        self._regex = re.compile(r"^ble_readers/(?P<reader>[^/]+)/(?P<asset>[^/]+)/state$")

    @staticmethod
    def _load_yaml(path: Path) -> dict:
        with path.open("r", encoding="utf-8") as f:
            data = yaml.safe_load(f)
        if not isinstance(data, dict):
            raise ValueError(f"YAML root must be a map: {path}")
        return data

    @staticmethod
    def _sanitize_id(raw: str) -> str:
        return re.sub(r"[^a-z0-9_]+", "_", raw.lower()).strip("_")

    def _resolve_path(self, path_str: str) -> Path:
        path = Path(path_str)
        if path.is_absolute():
            return path
        return (self.config_path.parent / path).resolve()

    def _load_allowlist_file(self) -> set:
        allowed = set()
        if not self.allowlist_path.exists():
            return allowed
        with self.allowlist_path.open("r", encoding="utf-8", newline="") as f:
            reader = csv.reader(f)
            for row in reader:
                if not row:
                    continue
                token = str(row[0]).strip()
                if not token or token.startswith("#") or token.lower() == "token":
                    continue
                allowed.add(token)
        return allowed

    def _save_allowlist_file(self):
        self.allowlist_path.parent.mkdir(parents=True, exist_ok=True)
        with self.allowlist_path.open("w", encoding="utf-8", newline="") as f:
            writer = csv.writer(f)
            writer.writerow(["token"])
            for token in sorted(self.allowed_assets):
                writer.writerow([token])

    def _is_asset_allowed(self, asset_id: str) -> bool:
        if self.deny_exact and asset_id in self.deny_exact:
            return False
        if self.allow_prefixes and not any(asset_id.startswith(prefix) for prefix in self.allow_prefixes):
            return False
        if self.allow_mode == "allowlist_only":
            return asset_id in self.allowed_assets
        return True

    def _load_readers(self, readers_path: Path) -> Dict[str, Reader]:
        data = self._load_yaml(readers_path)
        out: Dict[str, Reader] = {}
        raw_readers = data.get("readers", {})
        if not isinstance(raw_readers, dict):
            raise ValueError("readers YAML missing readers: map")

        for reader_id, attrs in raw_readers.items():
            if not isinstance(attrs, dict):
                continue
            lat = attrs.get("lat")
            lon = attrs.get("lon")
            if lat is None or lon is None:
                continue
            out[reader_id] = Reader(
                reader_id=reader_id,
                label=str(attrs.get("label") or reader_id),
                lat=float(lat),
                lon=float(lon),
                ip=str(attrs.get("ip") or ""),
                mac=str(attrs.get("mac") or ""),
            )
        return out

    def _on_connect(self, client, userdata, flags, reason_code, properties):
        print(f"[MQTT] connected rc={reason_code}")
        client.subscribe(self.sightings_sub)
        if self.publish_readers:
            self._bootstrap_readers()

    def _on_disconnect(self, client, userdata, flags, reason_code, properties):
        print(f"[MQTT] disconnected rc={reason_code}")

    def _on_message(self, client, userdata, msg):
        topic = msg.topic
        match = self._regex.match(topic)
        if not match:
            return

        reader_id = match.group("reader")
        asset_id = match.group("asset")
        if reader_id not in self.readers:
            return

        payload = msg.payload.decode("utf-8", errors="ignore").strip()
        rssi = self._parse_rssi(payload)
        if rssi is None:
            return

        self._process_sighting(reader_id, asset_id, rssi)

    @staticmethod
    def _parse_rssi(payload: str) -> Optional[float]:
        if not payload:
            return None
        try:
            return float(payload)
        except ValueError:
            pass
        try:
            data = json.loads(payload)
            if isinstance(data, dict) and "rssi" in data:
                return float(data["rssi"])
        except Exception:
            return None
        return None

    def _process_sighting(self, reader_id: str, asset_id: str, rssi: float):
        now = time.time()
        with self._lock:
            seen = self.seen_assets.get(asset_id)
            if seen is None:
                seen = SeenAsset(asset_id=asset_id)
                self.seen_assets[asset_id] = seen
            seen.last_seen_ts = now
            seen.seen_count += 1
            seen.last_reader_id = reader_id
            seen.last_rssi = rssi

            if not self.publish_assets or not self._is_asset_allowed(asset_id):
                return

            asset = self.assets.get(asset_id)
            if asset is None:
                asset = AssetState(asset_id=asset_id)
                self.assets[asset_id] = asset

            asset.sightings[reader_id] = Sighting(rssi=rssi, ts=now)

            if self.publish_readers and reader_id not in self.discovered_readers:
                self._publish_reader_discovery(reader_id)

            if not asset.discovered:
                self._publish_asset_discovery(asset_id)
                asset.discovered = True

            self._publish_asset_state(asset, now)

    def _bootstrap_readers(self):
        for reader_id in self.readers:
            self._publish_reader_discovery(reader_id)

    def _reader_entity_id(self, reader_id: str) -> str:
        suffix = self._sanitize_id(reader_id.replace("p4_oem_reader_", ""))
        return f"reader_{suffix}"

    def _asset_entity_id(self, asset_id: str) -> str:
        return f"asset_{self._sanitize_id(asset_id)}"

    def _publish_reader_discovery(self, reader_id: str):
        reader = self.readers[reader_id]
        entity = self._reader_entity_id(reader_id)
        unique_id = f"xam_{entity}"
        config_topic = f"{self.discovery_prefix}/device_tracker/{entity}/config"
        location_topic = self.reader_loc_tpl.format(reader_id=reader_id)

        if self.reader_state_mode == "availability":
            state_topic = self.reader_avail_tpl.format(reader_id=reader_id)
            payload_home = "online"
            payload_not_home = "offline"
        else:
            state_topic = self.reader_presence_tpl.format(reader_id=reader_id)
            payload_home = "home"
            payload_not_home = "not_home"

        payload = {
            "name": reader.label,
            "unique_id": unique_id,
            "state_topic": state_topic,
            "payload_home": payload_home,
            "payload_not_home": payload_not_home,
            "source_type": "gps",
            "json_attributes_topic": location_topic,
            "icon": "mdi:radio-tower",
            "device": {
                "identifiers": [f"xam_reader_{self._sanitize_id(reader_id)}"],
                "name": reader.label,
                "model": "ESP32 Reader",
                "manufacturer": "XAM",
            },
        }
        self._publish_json(config_topic, payload, retain=True)

        if self.reader_state_mode != "availability":
            reader_presence_topic = self.reader_presence_tpl.format(reader_id=reader_id)
            self.client.publish(reader_presence_topic, "home", qos=0, retain=True)

        loc_payload = {
            "latitude": reader.lat,
            "longitude": reader.lon,
            "gps_accuracy": 3,
            "ip": reader.ip,
            "mac": reader.mac,
            "reader_id": reader.reader_id,
        }
        self._publish_json(location_topic, loc_payload, retain=True)
        self.discovered_readers.add(reader_id)

    def _publish_asset_discovery(self, asset_id: str):
        entity = self._asset_entity_id(asset_id)
        unique_id = f"xam_{entity}"
        config_topic = f"{self.discovery_prefix}/device_tracker/{entity}/config"
        presence_topic = self.asset_presence_tpl.format(asset_id=asset_id)
        location_topic = self.asset_loc_tpl.format(asset_id=asset_id)

        payload = {
            "name": f"Asset {asset_id}",
            "unique_id": unique_id,
            "state_topic": presence_topic,
            "payload_home": "home",
            "payload_not_home": "not_home",
            "source_type": "gps",
            "json_attributes_topic": location_topic,
            "icon": "mdi:tag",
            "device": {
                "identifiers": [f"xam_asset_{self._sanitize_id(asset_id)}"],
                "name": f"Asset {asset_id}",
                "model": "BLE Asset",
                "manufacturer": "XAM",
            },
        }
        self._publish_json(config_topic, payload, retain=True)

    def _clear_asset_discovery(self, asset_id: str):
        entity = self._asset_entity_id(asset_id)
        config_topic = f"{self.discovery_prefix}/device_tracker/{entity}/config"
        presence_topic = self.asset_presence_tpl.format(asset_id=asset_id)
        location_topic = self.asset_loc_tpl.format(asset_id=asset_id)
        self.client.publish(config_topic, "", qos=0, retain=True)
        self.client.publish(presence_topic, "not_home", qos=0, retain=True)
        self.client.publish(location_topic, "", qos=0, retain=True)

    def _publish_asset_state(self, asset: AssetState, now: float):
        location = self._estimate_location(asset, now)
        if location is None:
            return

        if asset.last_publish_ts and (now - asset.last_publish_ts) < self.min_publish_interval_sec:
            return

        raw_lat = float(location["latitude"])
        raw_lon = float(location["longitude"])

        if asset.filtered_lat is None or asset.filtered_lon is None:
            filt_lat = raw_lat
            filt_lon = raw_lon
        else:
            filt_lat = (self.smoothing_alpha * raw_lat) + ((1.0 - self.smoothing_alpha) * asset.filtered_lat)
            filt_lon = (self.smoothing_alpha * raw_lon) + ((1.0 - self.smoothing_alpha) * asset.filtered_lon)

            move_m = self._distance_m(asset.filtered_lat, asset.filtered_lon, filt_lat, filt_lon)
            if move_m < self.min_move_to_republish_m and (now - asset.last_publish_ts) < (self.min_publish_interval_sec * 2):
                return

        asset.filtered_lat = filt_lat
        asset.filtered_lon = filt_lon

        presence_topic = self.asset_presence_tpl.format(asset_id=asset.asset_id)
        location_topic = self.asset_loc_tpl.format(asset_id=asset.asset_id)

        location["latitude"] = round(filt_lat, 7)
        location["longitude"] = round(filt_lon, 7)
        location["updated_unix"] = int(now)

        self.client.publish(presence_topic, "home", qos=0, retain=True)
        self._publish_json(location_topic, location, retain=True)

        asset.last_location_ts = now
        asset.last_publish_ts = now

    def _estimate_location(self, asset: AssetState, now: float) -> Optional[dict]:
        active = []
        for reader_id, s in asset.sightings.items():
            age = now - s.ts
            if age <= self.max_sighting_age_sec and reader_id in self.readers:
                active.append((reader_id, s))

        if not active:
            return None

        active.sort(key=lambda x: x[1].rssi, reverse=True)
        active = active[: self.top_readers]

        if len(active) < self.min_readers_for_publish:
            return None

        if len(active) == 1 and active[0][1].rssi < self.single_reader_rssi_floor:
            return None

        weighted = []
        for reader_id, s in active:
            clamped = max(self.min_rssi, min(self.max_rssi, s.rssi))
            weight = 10 ** ((clamped - self.min_rssi) / 20.0)
            reader = self.readers[reader_id]
            weighted.append((reader, s, weight))

        total_w = sum(w for _, _, w in weighted)
        if total_w <= 0:
            return None

        lat = sum(r.lat * w for r, _, w in weighted) / total_w
        lon = sum(r.lon * w for r, _, w in weighted) / total_w

        best_reader, best_sighting, _ = weighted[0]
        spread_m = self._spread_m(lat, lon, [r for r, _, _ in weighted])
        gps_accuracy = max(3, min(self.max_gps_accuracy, int(6 + spread_m * 0.4)))

        return {
            "latitude": round(lat, 7),
            "longitude": round(lon, 7),
            "gps_accuracy": gps_accuracy,
            "num_readers": len(weighted),
            "best_reader": best_reader.reader_id,
            "best_rssi": best_sighting.rssi,
            "updated_unix": int(time.time()),
        }

    @staticmethod
    def _distance_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
        r = 6371000.0
        p1 = math.radians(lat1)
        p2 = math.radians(lat2)
        dp = math.radians(lat2 - lat1)
        dl = math.radians(lon2 - lon1)
        a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
        return 2 * r * math.atan2(math.sqrt(a), math.sqrt(1 - a))

    def _spread_m(self, lat: float, lon: float, readers) -> float:
        if len(readers) <= 1:
            return 10.0
        dists = [self._distance_m(lat, lon, r.lat, r.lon) for r in readers]
        return sum(dists) / len(dists)

    def _publish_json(self, topic: str, payload: dict, retain: bool):
        self.client.publish(topic, json.dumps(payload, separators=(",", ":")), qos=0, retain=retain)

    def sweep_stale_assets(self):
        while self.running:
            now = time.time()
            with self._lock:
                current_assets = list(self.assets.values())
            for asset in current_assets:
                has_fresh = any((now - s.ts) <= self.max_sighting_age_sec for s in asset.sightings.values())
                if has_fresh:
                    continue
                idle = now - asset.last_location_ts if asset.last_location_ts else now - min(
                    (s.ts for s in asset.sightings.values()), default=now
                )
                if idle >= self.stale_asset_not_home_sec:
                    presence_topic = self.asset_presence_tpl.format(asset_id=asset.asset_id)
                    self.client.publish(presence_topic, "not_home", qos=0, retain=True)
            time.sleep(2.0)

    def _start_web_admin(self):
        try:
            from flask import Flask, redirect, render_template_string, request, url_for
        except Exception as exc:
            print(f"[WEB] disabled: Flask import failed: {exc}")
            return

        svc = self
        app = Flask("xam_asset_admin")

        TEMPLATE = """<!doctype html>
<html>
<head>
  <meta charset="utf-8" />
  <title>XAM Asset Filter</title>
  <style>
    body { font-family: Arial, sans-serif; margin: 20px; background: #f7f8fb; color: #1b1f2a; }
    h1, h2 { margin: 0 0 12px; }
    .card { background: #fff; padding: 16px; margin: 12px 0; border-radius: 8px; box-shadow: 0 2px 8px rgba(0,0,0,.08); }
    table { width: 100%; border-collapse: collapse; }
    th, td { text-align: left; border-bottom: 1px solid #e8eaf0; padding: 8px; font-size: 14px; }
    .row { display: flex; gap: 12px; align-items: center; margin-bottom: 12px; }
    input[type="text"] { padding: 8px; min-width: 280px; }
    button { padding: 8px 12px; cursor: pointer; }
    .meta { font-size: 13px; color: #4a5166; margin-bottom: 8px; }
  </style>
</head>
<body>
  <h1>XAM MQTT -> Home Assistant Filter</h1>
  <div class="meta">Mode: {{ mode }} | Publish readers: {{ publish_readers }} | Publish beacons/assets: {{ publish_assets }}</div>
  <div class="card">
    <h2>Seen Beacons/Assets</h2>
    <form method="get" action="{{ url_for('seen') }}" class="row">
      <input type="text" name="q" placeholder="Filter by asset name/token" value="{{ query }}" />
      <button type="submit">Filter</button>
      <a href="{{ url_for('seen') }}">Clear</a>
    </form>
    <form method="post" action="{{ url_for('add_selected') }}">
      <button type="submit">Allow Selected</button>
      <table>
        <thead><tr><th>Allow</th><th>Asset</th><th>Last Seen</th><th>Reader</th><th>RSSI</th><th>Seen Count</th><th>Allowed</th></tr></thead>
        <tbody>
        {% for row in seen_rows %}
          <tr>
            <td><input type="checkbox" name="asset_ids" value="{{ row.asset_id }}" {% if row.allowed %}disabled{% endif %}></td>
            <td>{{ row.asset_id }}</td>
            <td>{{ row.last_seen }}</td>
            <td>{{ row.reader }}</td>
            <td>{{ row.rssi }}</td>
            <td>{{ row.count }}</td>
            <td>{{ "Yes" if row.allowed else "No" }}</td>
          </tr>
        {% endfor %}
        </tbody>
      </table>
    </form>
  </div>
  <div class="card">
    <h2>Allowed Beacons/Assets</h2>
    <form method="post" action="{{ url_for('remove_selected') }}">
      <button type="submit">Remove Selected</button>
      <table>
        <thead><tr><th>Remove</th><th>Asset</th></tr></thead>
        <tbody>
        {% for asset_id in allowed_assets %}
          <tr>
            <td><input type="checkbox" name="asset_ids" value="{{ asset_id }}"></td>
            <td>{{ asset_id }}</td>
          </tr>
        {% endfor %}
        </tbody>
      </table>
    </form>
  </div>
</body>
</html>"""

        @app.route("/")
        def home():
            return redirect(url_for("seen"))

        @app.route("/seen", methods=["GET"])
        def seen():
            query = (request.args.get("q") or "").strip().lower()
            with svc._lock:
                seen_list = list(svc.seen_assets.values())
                allowed = set(svc.allowed_assets)
            seen_list.sort(key=lambda x: x.last_seen_ts, reverse=True)

            rows = []
            for s in seen_list:
                if query and query not in s.asset_id.lower():
                    continue
                rows.append(
                    {
                        "asset_id": s.asset_id,
                        "last_seen": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(s.last_seen_ts))
                        if s.last_seen_ts
                        else "",
                        "reader": s.last_reader_id,
                        "rssi": int(s.last_rssi),
                        "count": s.seen_count,
                        "allowed": s.asset_id in allowed,
                    }
                )

            return render_template_string(
                TEMPLATE,
                seen_rows=rows,
                allowed_assets=sorted(allowed),
                mode=svc.allow_mode,
                publish_readers=svc.publish_readers,
                publish_assets=svc.publish_assets,
                query=query,
            )

        @app.route("/allowlist/add_selected", methods=["POST"])
        def add_selected():
            selected = [x.strip() for x in request.form.getlist("asset_ids") if x.strip()]
            if selected:
                with svc._lock:
                    for token in selected:
                        svc.allowed_assets.add(token)
                    svc._save_allowlist_file()
            return redirect(url_for("seen"))

        @app.route("/allowlist/remove_selected", methods=["POST"])
        def remove_selected():
            selected = [x.strip() for x in request.form.getlist("asset_ids") if x.strip()]
            if selected:
                with svc._lock:
                    for token in selected:
                        svc.allowed_assets.discard(token)
                        svc._clear_asset_discovery(token)
                        if token in svc.assets:
                            del svc.assets[token]
                    svc._save_allowlist_file()
            return redirect(url_for("seen"))

        def _runner():
            app.run(host=self.web_host, port=self.web_port, debug=False, use_reloader=False)

        t = threading.Thread(target=_runner, daemon=True)
        t.start()
        print(f"[WEB] admin listening on http://{self.web_host}:{self.web_port}/seen")

    def run(self):
        self.client.connect(self.mqtt_host, self.mqtt_port, self.keepalive)
        sweeper = threading.Thread(target=self.sweep_stale_assets, daemon=True)
        sweeper.start()
        if self.web_enabled:
            self._start_web_admin()
        self.client.loop_start()

        def _stop(*_):
            self.running = False

        signal.signal(signal.SIGINT, _stop)
        signal.signal(signal.SIGTERM, _stop)

        while self.running:
            time.sleep(0.5)

        self.client.loop_stop()
        self.client.disconnect()


def parse_args():
    parser = argparse.ArgumentParser(description="XAM HA asset locator")
    parser.add_argument("--config", default="config.yaml", help="Path to config YAML")
    parser.add_argument("--readers", default="readers.yaml", help="Path to readers YAML")
    return parser.parse_args()


def main():
    args = parse_args()
    svc = LocatorService(Path(args.config), Path(args.readers))
    svc.run()


if __name__ == "__main__":
    main()
