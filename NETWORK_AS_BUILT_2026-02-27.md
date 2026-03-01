# SXM Asset Tracking PoC - As-Built Network State

Updated: 2026-02-27 (Detroit time)

## 1) Topology (Current Canonical)
- Primary app host: `sxm-assets-Hub1` (Ubuntu Mini PC)
- Reader/PoE network: Hub1 `enp4s0` -> Cisco PoE switch -> readers
- Management network: `192.168.200.0/24`
- Home Assistant: running as KVM VM on `sxm-assets-Hub1`
- MQTT broker: `mosquitto` on `sxm-assets-Hub1`
- DHCP server for readers: `dnsmasq` on `sxm-assets-Hub1`
- Secondary Ubuntu laptop: `xam-bench-mon-01` for build/debug access
- Windows/Mac access over management path (`192.168.200.x`) with SSH/RDP/tunnel

## 2) Host/IP Map
- `sxm-assets-Hub1`
- Mgmt IP: `192.168.200.4`
- Reader gateway IP: `10.50.0.1` (on `br-esp`)
- Reader physical NIC: `enp4s0` (bridge member)
- Services: MQTT + DHCP + HA VM host

- `xam-bench-mon-01`
- Mgmt IP: `192.168.200.4`
- Not authoritative for reader DHCP/MQTT
- Old HA VM (`vm1`) intentionally shut off

- Windows jump host
- Mgmt IP observed in session: `192.168.200.3`

## 3) Service Ownership Rules
- Run only one DHCP server on reader LAN: `sxm-assets-Hub1`
- Run only one MQTT broker for readers: `sxm-assets-Hub1`
- Keep `xam-bench-mon-01` `dnsmasq` and `mosquitto` disabled unless explicitly needed for testing

## 4) Home Assistant Access
- HA VM name on Hub1: `haos`
- Example VM IP seen: `192.168.122.162`
- From Windows, tunnel and open localhost:

```powershell
ssh -L 8123:192.168.122.162:8123 sxm-assets@192.168.200.4
```

Then browse:

```text
http://localhost:8123
```

MQTT integration in HA:
- Broker host: `192.168.122.1`
- Port: `1883`
- Auth: none (current state)

## 5) Reader/MQTT Status Snapshot (Feb 28, 2026 — CONFLICT DETECTED)
- Discovery and state publishing confirmed for:
  - `E30207`
  - `E30208`
  - `E3022F`
  - `E32B3A`

- `E1FF09` (MAC: `30:ed:a0:e1:ff:09`)  —  **OPERATIONAL ✅** (Feb 28, 2026)
  - Reservation: `dhcp-host=30:ed:a0:e1:ff:09,10.50.0.53,12h`
  - Current IP: `10.50.0.53` (lease confirmed)
  - Network status: REACHABLE, ping 2/2 successful
  - **MQTT publishing**: `ble_readers/p4_OEM_reader_E1FF09/availability online` ✅

- `E1F719` (MAC: `30:ed:a0:e1:f7:19`)  —  **OFFLINE ❌** (Feb 28, 2026)
  - Reservation: `dhcp-host=30:ed:a0:e1:f7:19,10.50.0.52,12h`
  - Current IP: None (no DHCP lease)
  - Network status: Unreachable (ping fails)
  - **MQTT**: Not publishing
  - **Likely cause**: Hardware failure, wrong MAC label, or not powered on

### 5a) Config Status (Feb 28, 2026)
**RESOLVED**: `/etc/dnsmasq.d/br-esp-dhcp.conf` was moved out.
- Active config: `/etc/dnsmasq.d/br-esp.conf` only
- Single DHCP range: `10.50.0.3–10.50.0.253` (accommodates all reservations)
- Lease assignments working correctly

## 6) Core Validation Commands

### On xam-bench-mon-01 (diagnostic host):

**Step 1: Fix dnsmasq config overlap**
```bash
# Disable the secondary (conflicting) dhcp range config
sudo mv /etc/dnsmasq.d/br-esp-dhcp.conf /etc/dnsmasq.d/br-esp-dhcp.conf.disabled
sudo systemctl restart dnsmasq
sudo systemctl status dnsmasq --no-pager -l
```

**Step 2: Capture DHCP for the two problem MACs during power-cycle**
```bash
# Start in Terminal 1 (listen for DHCP from both MACs)
sudo timeout 120 tcpdump -ni br-esp '(udp port 67 or 68) and (ether host 30:ed:a0:e1:f7:19 or ether host 30:ed:a0:e1:ff:09)' -vv
# While this runs, power-cycle E1FF09 and E1F719 physically. Wait ~30 sec per device.
# If no packets: readers are statically configured, not requesting DHCP.
```

**Step 3: Check leases after power-cycles**
```bash
sudo cat /var/lib/misc/dnsmasq.leases | egrep -i '30:ed:a0:e1:f7:19|30:ed:a0:e1:ff:09'
```

**Step 4: Check current ARP/neighbor table**
```bash
sudo arp -n | grep 10.50.0
ip neigh show dev br-esp
```

**Step 5: Monitor MQTT availability topics (should see E1F719 and E1FF09 after fix)**
```bash
timeout 20 mosquitto_sub -h 10.50.0.1 -t 'ble_readers/+/availability' -v
```

### On sxm-assets-Hub1 (canonical host — if no reader traffic on xam):
```bash
ip -br addr
ip route
sudo ss -lntup | egrep ':67|:68|:1883'
timeout 20 mosquitto_sub -h 127.0.0.1 -t 'ble_readers/+/availability' -v
```

### Reader-specific debug (if reader IP becomes known):
```bash
# Example for E1FF09 at hypothetical 10.50.0.133 (after fix)
curl -s http://10.50.0.133/api/logs | tail -n 200
curl -s http://10.50.0.133/api/status
```

## 7) OTA Notes (from AGENTS.md)
- Always bump `PROJECT_VER` before OTA image release
- Current documented workflow baseline in repo notes: `v1.2.5`
- P4 OTA topic:

```text
ble_readers/<reader_id>/ota
```

- C6 OTA topic (only when BLE remains inactive after P4 OTA):

```text
ble_readers/<reader_id>/c6_ota
```
