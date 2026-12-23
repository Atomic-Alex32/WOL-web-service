# Wake on LAN

A shared device list for a trusted home LAN. Python serves the interface and API, SQLite stores devices, and Linux supplies neighbor information. No Python packages, cloud services, CDN assets or browser storage are needed.

## Install

Use a native Linux host with Docker Engine and the Compose plugin on the same Ethernet LAN as the targets. Choose a machine that stays on. The first image build needs access to Docker and Debian package repositories. The built service runs offline.

From the extracted wol directory run

    docker compose up -d
    docker compose ps
    curl http://127.0.0.1:8080/health

Open http://HOST-IP:8080/ using the server's LAN address. The default listener accepts connections on **all IPv4 interfaces**. Anyone with access can read and change the list, scan and wake devices. Restrict access to trusted clients with your firewall, or use the loopback setting and a protected reverse proxy below. Do not forward this service from the internet.

## Configure

Copy .env.example to .env if needed. Apply changes with `docker compose up -d`.

| Variable | Default | Purpose |
|---|---|---|
| BIND | 0.0.0.0 | HTTP listener IPv4 address. Use 127.0.0.1 for a same-host proxy. |
| HTTP_PORT | 8080 | Free TCP port above 1023 |
| SUBNET | automatic | Directly connected IPv4 CIDR, e.g. 192.168.1.0/24 |
| BROADCAST | 255.255.255.255 | UDP destination. Prefer the actual interface broadcast on multi-interface hosts, e.g. 192.168.1.255 for 192.168.1.0/24. |
| WOL_PORT | 9 | Destination UDP port, 1–65535 |

Check `ip -4 addr` on the host for the address, prefix and brd value. With multiple LAN interfaces, specify both SUBNET and BROADCAST. Discovery accepts /24 through /30 and requires one matching interface. On larger networks choose a /24 portion and use the real LAN broadcast for wake. Scans skip the selected range's network and broadcast addresses and the server interface address.

Compose uses host networking so Linux neighbor records and LAN broadcasts are available directly. There are no Docker port mappings. The container uses UID/GID 10001, drops all capabilities and uses unprivileged ICMP datagram sockets. Check `cat /proc/sys/net/ipv4/ping_group_range` on the host. The range must include group 10001 for scanning. If excluded, have the administrator include that group while preserving existing access. Manual wake works without ICMP. Docker Desktop, rootless networking and NAT-only VMs are outside the supported configuration. A bridged Linux VM needs direct LAN access.

## Use

1. Select **Scan Network**. A scan sends one echo request per host with up to 32 concurrent requests, checks the Linux neighbor table and tries reverse name resolution. Allow roughly 10–30 seconds on a /24.
2. Select **Save** beside each desired result, review the name and save. Unknown hostnames default to the IP in the form. Rescanning updates saved IPs by MAC and preserves names. Only unsaved results appear below the saved list.
3. Alternatively use **Add Device** with a name and the target's wired hardware address. Valid examples include 00:11:22:33:44:55, 00-11-22-33-44-55, 0011.2233.4455 and 001122334455. IPv4 is optional. Edit changes the saved record. Delete requires confirmation.
4. Select **Wake** even if the device is asleep or missing from discovery. A successful send means the local OS accepted the packet. Wait for boot and scan again. Online at scan means an echo response or a recently reachable neighbor entry. Cached entries can briefly outlast a shutdown. Not detected can also mean filtered traffic. Scan status is temporary and resets when the process restarts. Reload to see another browser's changes.

## Enable the target

Use wired Ethernet with standby power. Enable Wake on LAN or Power On by PCI-E in BIOS/UEFI. If deep sleep or ErP removes standby power from the adapter, review that setting. Test from sleep first. Shutdown support varies by board and driver.

- Windows — In Device Manager open the Ethernet adapter properties. Enable Wake on Magic Packet under Advanced. Under Power Management allow the adapter to wake the computer and limit wake to magic packets where available. If shutdown wake fails, test with Fast Startup disabled.
- Linux — Replace enp3s0 with the wired interface. Inspect `sudo ethtool enp3s0` for support for g and enable with `sudo ethtool -s enp3s0 wol g`. Persist in the network manager, for example `sudo nmcli connection modify "Wired connection 1" 802-3-ethernet.wake-on-lan magic`.
- macOS — Enable Wake for network access in Energy or Battery options if available. Hardware and power state can limit support.

## Nginx and HTTPS

Set BIND=127.0.0.1 and recreate with Compose for Nginx running directly on the host. Adapt nginx.conf with your DNS name and certificate paths and include the server block in the Nginx http context. Add your existing authentication or client allowlist. Check `sudo nginx -t` before `sudo systemctl reload nginx`. For an existing HTTPS virtual host, copy just the location block. For a prefix use `location /wol/` with the trailing slash on proxy_pass preserved and open /wol/. Assets and API URLs are relative. For a separate proxy machine or bridge container use a reachable host LAN address instead of loopback and firewall the backend to that proxy.

## Backup and updates

The Compose named volume data holds /data/devices.db. Keep the same project directory name or Compose project name to reuse it. Ordinary down/up, rebuilds and restarts preserve the volume. **down -v deletes it.** To test persistence, add a device, run `docker compose down`, then `docker compose up -d` and reload.

For a consistent backup stop writes first. Use a fresh filename and protect the copy.

    docker compose stop wol
    docker compose cp wol:/data/devices.db ./devices-backup.db
    docker compose start wol

To restore, back up the current database first. The following replaces it from a trusted backup while the service is stopped.

    docker compose stop wol
    docker compose run --rm -T --no-deps wol python -c 'import sqlite3,sys,pathlib; p=pathlib.Path("/data/restore.db"); p.write_bytes(sys.stdin.buffer.read()); c=sqlite3.connect(p); c.execute("SELECT id,name,mac,ip FROM devices"); assert c.execute("PRAGMA integrity_check").fetchone()==("ok",); c.close(); p.replace("/data/devices.db")' < devices-backup.db
    docker compose start wol

To update, back up, replace the source files while retaining .env and run

    docker compose build --pull
    docker compose up -d
    docker compose logs --tail=50 wol

## Troubleshooting and verification

- Empty results — Check the subnet, ping group range and LAN isolation. MAC discovery requires the same layer-2 segment. VLAN routing, Wi-Fi client isolation, sleep, packet filtering or missing reverse DNS can limit results. Add devices manually if needed.
- Wake fails — Check the wired MAC, actual broadcast address, outbound UDP firewall, port and standby link. Limited broadcasts may leave through the wrong interface. Routers usually block broadcasts between networks.
- Unhealthy or unreachable — Check logs, port conflicts, BIND and volume ownership. Health verifies HTTP and database reads. It cannot verify target computers. For proxy errors check the upstream address and scan timeout.
- Run `python3 -m unittest -v` from this directory with Python 3.11 or newer. Tests use temporary SQLite databases, loopback HTTP and UDP, and simulated discovery. For a hardware check, scan an awake target, save it, put it to sleep, send Wake and verify its response after boot.

## Files

| Path | Contents |
|---|---|
| app.py | HTTP server, SQLite, discovery and UDP |
| static/index.html, static/style.css, static/app.js | Browser interface |
| Dockerfile, docker-compose.yml, .dockerignore | Image and deployment |
| .env.example, .gitignore | Local settings example and exclusions |
| nginx.conf | TLS proxy example |
| test_app.py | Automated tests |
| README.md | This guide |
