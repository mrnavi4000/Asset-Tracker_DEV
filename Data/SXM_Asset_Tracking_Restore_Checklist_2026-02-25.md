# SXM Asset Tracking -- Restore Checklist

Created: Feb 25, 2026\
Last Updated: Feb 25, 2026

------------------------------------------------------------------------

## 🔁 Purpose

This document provides a step-by-step restore procedure for the SXM
Asset Tracking PoC environment, including:

-   Ubuntu Host
-   Asset Tracking Web UI
-   MQTT / Mosquitto
-   Readers configuration
-   Systemd services
-   Home Assistant (KVM VM)

------------------------------------------------------------------------

# 1️⃣ Pre-Restore Preparation

### Confirm you have:

-   Backup tarball: `asset_tracking_backup_YYYY-MM-DD_HHMMSS.tgz`
-   Home Assistant Full Backup (.tar) downloaded separately
-   SSH access to target Ubuntu machine

------------------------------------------------------------------------

# 2️⃣ Restore Ubuntu Host Backup

## Step 1 -- Copy backup to target machine

From Windows:

``` powershell
scp asset_tracking_backup_*.tgz xamadmin@192.168.200.4:/home/xamadmin/
```

------------------------------------------------------------------------

## Step 2 -- Extract backup

On Ubuntu:

``` bash
sudo mkdir -p /root/restore_tmp
sudo tar -xzf /home/xamadmin/asset_tracking_backup_*.tgz -C /root/restore_tmp
```

------------------------------------------------------------------------

# 3️⃣ Restore Core Directories

⚠️ Review contents before copying to avoid overwriting unintended files.

## Restore Asset Tracking Project

``` bash
sudo rsync -a /root/restore_tmp/*/home_xamadmin_asset_tracking/ /home/xamadmin/asset_tracking/
```

## Restore Allowlist

``` bash
sudo rsync -a /root/restore_tmp/*/etc_xam/ /etc/xam/
```

## Restore Readers Configuration

``` bash
sudo rsync -a /root/restore_tmp/*/etc_ha-asset-triangulation/ /etc/ha-asset-triangulation/
```

## Restore Systemd Units

``` bash
sudo rsync -a /root/restore_tmp/*/etc_systemd_system/ /etc/systemd/system/
```

## Restore Mosquitto Config (if needed)

``` bash
sudo rsync -a /root/restore_tmp/*/etc_mosquitto/ /etc/mosquitto/
```

------------------------------------------------------------------------

# 4️⃣ Reload & Restart Services

``` bash
sudo systemctl daemon-reload
sudo systemctl restart mosquitto
sudo systemctl restart ha-discovery-assets
sudo systemctl restart xam-asset-locator
```

Verify:

``` bash
sudo systemctl status mosquitto
sudo systemctl status ha-discovery-assets
sudo systemctl status xam-asset-locator
```

------------------------------------------------------------------------

# 5️⃣ Network Validation

Confirm:

``` bash
ip addr
ip route
ss -lntp
```

Verify readers:

``` bash
ip neigh show to 10.50.0.0/24
```

Test MQTT:

``` bash
mosquitto_sub -h 127.0.0.1 -t "ble_readers/#" -C 5
```

------------------------------------------------------------------------

# 6️⃣ Restore Home Assistant (KVM VM)

1.  Access HA UI
2.  Settings → System → Backups
3.  Upload Full Backup
4.  Restore
5.  Reboot HA VM

------------------------------------------------------------------------

# 7️⃣ Post-Restore Validation Checklist

✅ Web UI loads\
✅ Readers page populates\
✅ MQTT traffic active\
✅ Assets update position\
✅ Map renders correctly\
✅ HA entities online\
✅ No MQTT discovery errors

------------------------------------------------------------------------

# 8️⃣ Optional: Git Validation

If using Git workflow:

``` bash
cd /home/xamadmin/asset_tracking
git status
git log -n 5 --oneline
```

Confirm branch and latest commit.

------------------------------------------------------------------------

# 9️⃣ Recommended Final Step

Create a new backup immediately after confirming successful restore.

``` bash
sudo /usr/local/sbin/xam_asset_tracking_backup.sh
```

------------------------------------------------------------------------

# 📌 Environment Reference

-   Ubuntu Host: xam-bench-mon-01
-   Reader Network: 10.50.0.0/24
-   USB Mgmt Link: 192.168.200.4
-   HA VM (KVM): 192.168.122.47
-   MQTT Broker: 10.50.0.1
-   Asset ID Standard: XAM0007
-   Reader Naming Standard: E30208 (not E3028)

------------------------------------------------------------------------

End of Restore Checklist
