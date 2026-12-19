# Dinosaur NAS & DinoLab Infrastructure Architecture

This document describes the complete two-node declarative homelab architecture combining **Dinosaur NAS** (`dinosaur-nas`, `192.168.100.50`) and the **PiHome** always-on control plane (`pi-home` submodule, `192.168.100.33`).

![Dinosaur NAS & DinoLab Infrastructure Architecture](infrastructure-diagram.svg)

---

## 1. System Overview

The homelab is split across two dedicated Debian 13 + K3s single-node clusters on `192.168.100.0/24`, connected securely to remote devices over a declarative Tailscale WireGuard mesh:

- **PiHome (`192.168.100.33`, Raspberry Pi 4B, always-on 24/7):** provides split-horizon LAN & VPN DNS filtering and encrypted DNS-over-TLS upstream (`Pi-hole` + `Stubby`), remote WireGuard access (`Tailscale` Subnet Router + Exit Node, `100.102.18.34`), centralized SSO identity (`Authelia`) backed by a lightweight LDAP user & group directory (`LLDAP`, `users.dinolab.space`), human password manager (`DinoVault` / Vaultwarden), machine secrets engine (`DinoBao` / OpenBao KV v2 + Raft), wildcard certificate automation (`Certbot`), and the **DinoLab Hub** (`v0.4.17`) control center (Wake-on-LAN, guarded SSH power control, live NAS/Pi telemetry, admin user management shortcut, and 11-service health monitoring).
- **Dinosaur NAS (`192.168.100.50`, Xeon / GTX 1050 Ti, on-demand):** hosts GPU-accelerated media services (`DinoPlay` / Jellyfin, `DinoCinema` Downloader, `Samba`), full GitOps delivery (`Argo CD` managing 13 apps & Helm charts), centralized secret sync (`External Secrets Operator v1` ← DinoBao), boot-triggered maintenance audits (`DinoFlow` / Argo Workflows), TLS automation (`cert-manager`), multi-disk `mergerfs` storage, and full observability (`Prometheus`, `Alertmanager`, `Grafana`, SMART/GPU/PKI/Blackbox exporters).

```mermaid
flowchart TB
    subgraph access["Clients & Remote Access"]
        clients["LAN Clients - Browsers / TVs / SMB"]
        mobile["Remote / Mobile (Tailscale IPv6 P2P)"]
        router["Orange Fiber Gateway (192.168.100.1 · DS-Lite CGNAT · IPv6 /64)"]
    end

    subgraph pihome["PiHome - Raspberry Pi 4B (192.168.100.33 · VPN 100.102.18.34 · ARM64 K3s)"]
        nft["nftables (inet pihome_guard)"]
        pi_traefik["Traefik v3 (:80 / :443, hostNetwork)"]
        pihole["Pi-hole DNS (:53, Mode ALL) + Web UI (:8081)"]
        stubby["Stubby DoT Proxy (127.0.0.1:8053)"]
        tailscale["Tailscale Subnet Router + Exit Node"]
        authelia["Authelia SSO (auth.dinolab.space)"]
        lldap["LLDAP Directory (users.dinolab.space · :3890)"]
        hub["DinoLab Hub v0.4.17 (dinolab.space, hostNetwork)"]
        vault["DinoVault - Vaultwarden (vault.dinolab.space)"]
        bao["DinoBao - OpenBao KV v2 + Raft (secrets.dinolab.space)"]
        certbot["Certbot CronJob (DNS-01 Wildcard)"]
    end

    subgraph nas["Dinosaur NAS - Xeon E5 / GTX 1050 Ti (192.168.100.50 · x86_64 K3s)"]
        nas_traefik["Traefik Ingress (:80 / :443)"]
        coredns["CoreDNS (coredns-custom)"]
        jellyfin["DinoPlay - Jellyfin (:8096 + NVENC GPU)"]
        downloader["DinoCinema Downloader v0.8.6 (:8085 + CronJobs)"]
        samba["Samba SMB (:445 /media)"]
        argocd["Argo CD GitOps (13 Apps)"]
        dinoflow["DinoFlow - Argo Workflows (Boot Audit DAG)"]
        eso["External Secrets Operator v1 (15 Synced Secrets)"]
        mon["Monitoring Stack (Prometheus / Grafana / Alertmanager)"]
        certmgr["cert-manager (Let's Encrypt + dinosaur-ca)"]
        sshguard["Restricted SSH (dinosaur-control + Power Guard)"]
        storage["mergerfs Pool (/mnt/storage -> disk1 + disk2 + disk3)"]
    end

    subgraph ext["External Services & Supply Chain"]
        quad9["Quad9 DoT (9.9.9.9:853)"]
        cf["Cloudflare DNS API + Let's Encrypt ACME"]
        github["GitHub + Actions + Mend Renovate + Private GHCR"]
        media_ext["Webshare / FastShare / TMDB / CSFD"]
    end

    clients -->|"DNS :53 / HTTPS :443"| pi_traefik
    clients -->|"DNS :53"| pihole
    clients -->|"HTTPS :443 / SMB :445"| nas_traefik
    clients -->|"SMB :445"| samba
    mobile <-->|"WireGuard IPv6 P2P"| tailscale
    mobile -.-> router

    tailscale --> pihole
    tailscale --> pi_traefik
    tailscale --> nas_traefik
    tailscale --> samba

    pihole -->|"127.0.0.1:8053"| stubby
    stubby -->|"DoT TCP :853"| quad9
    coredns -->|"dinolab.space / dinosaur.lan"| pihole

    nft --- pi_traefik
    pi_traefik --> authelia
    pi_traefik --> lldap
    pi_traefik --> hub
    pi_traefik --> vault
    pi_traefik --> bao
    pi_traefik --> pihole
    authelia -->|"LDAP :3890"| lldap

    nas_traefik --> jellyfin
    nas_traefik --> downloader
    nas_traefik --> argocd
    nas_traefik --> dinoflow
    nas_traefik --> mon
    nas_traefik -->|"ForwardAuth HTTPS"| authelia

    eso <-->|"AppRole Read-Only (5m)"| bao
    hub -->|"Wake-on-LAN UDP :9"| nas
    hub -->|"Restricted SSH :22"| sshguard
    hub -->|"HTTPS /dinolab-api/query + Health Probes"| nas_traefik
    dinoflow -->|"Health Audits"| pi_traefik

    jellyfin --> storage
    downloader --> storage
    samba --> storage
    downloader -->|"HTTPS API & Transfers"| media_ext
    argocd -->|"GitOps Sync + Private GHCR Pull"| github
    certbot -->|"DNS-01"| cf
    certmgr -->|"DNS-01"| cf
```

---

## 2. Nodes & Hardware Baseline

| Attribute | Dinosaur NAS (`dinosaur`) | PiHome (`pihome`) |
| --- | --- | --- |
| **Role** | Media NAS, GPU transcoding, GitOps, Workflows, Observability | Always-on DNS, WireGuard VPN, SSO Identity, Vaults, Control Panel |
| **IPv4 / VPN Address** | `192.168.100.50` (`enp15s0`) | `192.168.100.33` (`eth0`) · Tailscale `100.102.18.34` |
| **Hardware** | ASUS X99-E WS/USB 3.1, Xeon E5-2650 v4 (24T), 32 GB DDR4 ECC, NVIDIA GTX 1050 Ti, TP-Link Archer TX55E | Raspberry Pi 4B, 4 GB RAM |
| **OS & Arch** | Debian 13 (`trixie`), `x86_64` | Debian 13 (`trixie`), `arm64` |
| **Kubernetes** | K3s `v1.37.2+k3s1` (`flannel-backend: vxlan`, `secrets-encryption: true`) | K3s `v1.34.5+k3s1` (`coredns`, bundled `traefik`, `servicelb` disabled; custom Traefik `v3.7.20`) |
| **Storage** | 240 GB OS SSD (`/dev/sda`) + 2× 2 TB WD Red + 1× 4 TB WD Red Plus CMR (`ext4`) pooled via `mergerfs` (`epmfs`, ~7.2 TiB) at `/mnt/storage` | SD card with K3s `local-path` PVs (`Retain` policy for Pi-hole, Certbot, Tailscale, Authelia, LLDAP, Vaultwarden, OpenBao) |
| **Host Hardening** | Restricted SSH (`dinosaur-control`), `sudoers` whitelist, `sysctl` writeback tuning, `smartd`, boot-triggered DinoFlow systemd unit | `nftables` (`inet pihome_guard` on `eth0`), IPv4/IPv6 forwarding (`accept_ra=2`), UDP GRO offload, non-root & `readOnlyRootFilesystem` pods |
| **Repository** | `m4r3kmo/dinosaur-nas` (public) | `m4r3kmo/pi-home` (private, linked as `pi-home/` submodule) |

---

## 3. DNS, Remote VPN & Ingress

### DNS, Tailscale VPN & Certificate Architecture

All LAN clients use Pi-hole (`192.168.100.33`) as their primary DNS server. Pi-hole runs with `FTLCONF_dns_listeningMode: ALL` (protected on `eth0` by `nftables` `pihome_guard`), serves local `dinolab.space` and `dinosaur.lan` A-records declaratively from Git (`FTLCONF_dns_hosts`), validates DNSSEC, filters ads/trackers, and forwards external lookups exclusively over encrypted DNS-over-TLS via Stubby (`127.0.0.1:8053`) to Quad9 (`9.9.9.9` / `149.112.112.112`).

**Remote Access without Public IPv4:** Orange Fiber IPv4 is behind DS-Lite CGNAT, while PiHome receives a native global IPv6 address (`/64`). PiHome runs **Tailscale (`v1.106.6`)** declaratively as a K3s Helm chart (`hostNetwork: true`, `iptables-nft` wrapper, persistent state PVC) advertising both `192.168.100.0/24` and Exit Node (`0.0.0.0/0`, `::/0`). Tailscale Admin configures Global Nameserver `100.102.18.34` (`Use with exit node` + `Override DNS servers`), allowing remote devices to establish direct IPv6 P2P WireGuard tunnels (~22 ms) with full access to `*.dinolab.space`, Pi-hole ad-blocking, and Samba shares.

Inside Dinosaur's K3s cluster, `kube-system/coredns-custom` forwards `dinolab.space` and `dinosaur.lan` to `192.168.100.33` so pods (Traefik ForwardAuth, Argo CD OIDC, Downloader OIDC, External Secrets Operator, and DinoFlow) resolve PiHome services cleanly.

```mermaid
flowchart LR
    lan_dns["LAN Clients"] -->|"DNS :53"| pihole["Pi-hole (192.168.100.33)"]
    vpn_dns["Remote Tailscale Clients"] -->|"WireGuard DNS (100.102.18.34)"| pihole
    k3s_dns["NAS K3s CoreDNS (coredns-custom)"] -->|"dinolab.space / dinosaur.lan"| pihole
    pihole -->|"Local A-records"| local_res["192.168.100.33 or 192.168.100.50"]
    pihole -->|"External Queries (127.0.0.1:8053)"| stubby["Stubby DoT"]
    stubby -->|"TLS :853 (dns.quad9.net)"| quad9["Quad9"]

    subgraph tls["TLS Certificate Issuance"]
        cf_api["Cloudflare DNS-01 + Let's Encrypt"]
        pi_certbot["PiHome Certbot CronJob (every 6h)"] -->|"*.dinolab.space -> dinolab-tls"| cf_api
        nas_cm["NAS cert-manager (letsencrypt-prod)"] -->|"media / monitoring / argocd / workflows TLS"| cf_api
        nas_ca["NAS cert-manager (dinosaur-ca)"] -->|"Internal CA -> *.dinosaur.lan"| nas_lan["Legacy LAN Ingresses"]
    end
```

### Service & Endpoint Catalog

| Primary URL | Legacy LAN URL | Node | Namespace / Service | Port | Auth | TLS Secret / Issuer |
| --- | --- | --- | --- | --- | --- | --- |
| `https://dinolab.space` | — | PiHome (`.33`) | `default` / `dinolab-hub` | `:8088` | Authelia OIDC (`dinolab-hub`) | `dinolab-tls` (Certbot LE) |
| `https://auth.dinolab.space` | — | PiHome (`.33`) | `default` / `authelia` | `:80` | Authelia (LLDAP backend) | `dinolab-tls` (Certbot LE) |
| `https://users.dinolab.space` | — | PiHome (`.33`) | `default` / `lldap` (`10.43.216.150`) | `:17170` / `:3890` | Authelia ForwardAuth (`dinolab-admins`) | `dinolab-tls` (Certbot LE) |
| `https://vault.dinolab.space` | — | PiHome (`.33`) | `default` / `vaultwarden` | `:8080` | Bitwarden Master Password / 2FA | `dinolab-tls` (Certbot LE) |
| `https://secrets.dinolab.space` | — | PiHome (`.33`) | `default` / `openbao` | `:8200` | OpenBao Token / AppRole Auth | `dinolab-tls` (Certbot LE) |
| `https://dns.dinolab.space/admin/` | `https://pihome.lan` (redirects) | PiHome (`.33`) | `default` / `pihole-svc` | `:8081` | Authelia ForwardAuth (`dinolab-admins`) | `dinolab-tls` (Certbot LE) |
| `https://jellyfin.dinolab.space` | `https://jellyfin.dinosaur.lan` | Dinosaur (`.50`) | `media` / `jellyfin` (also LB `:8096`) | `:8096` | Authelia OIDC (`dinolab-jellyfin-sso`, `media-access`) + local users | `dinolab-media-tls` (cert-manager LE) |
| `https://download.dinolab.space` | `https://download.dinosaur.lan` | Dinosaur (`.50`) | `media` / `dinosaur-downloader` | `:8085` | Authelia OIDC (`dinosaur-downloader`, `media-access`) | `dinolab-media-tls` (cert-manager LE) |
| `https://argocd.dinolab.space` | `https://argocd.dinosaur.lan` | Dinosaur (`.50`) | `argocd` / `argocd-server` | `:80` | Authelia OIDC (`argocd`) + RBAC | `dinolab-argocd-tls` (cert-manager LE) |
| `https://workflows.dinolab.space` | — | Dinosaur (`.50`) | `argo` / `argo-workflows-server` | `:2746` | Authelia ForwardAuth (`dinolab-admins`) | `dinolab-workflows-tls` (cert-manager LE) |
| `https://grafana.dinolab.space` | `https://grafana.dinosaur.lan` | Dinosaur (`.50`) | `monitoring` / `monitoring-grafana` | `:80` | Authelia OIDC (`grafana`) | `dinolab-monitoring-tls` (cert-manager LE) |
| `https://prometheus.dinolab.space` | `https://prometheus.dinosaur.lan` | Dinosaur (`.50`) | `monitoring` / `dinosaur-monitoring-prometheus` | `:9090` | Authelia ForwardAuth (`dinolab-admins`, `dinolab-monitoring`) | `dinolab-monitoring-tls` (cert-manager LE) |
| `https://prometheus.dinolab.space/dinolab-api/query` | — | Dinosaur (`.50`) | `monitoring` / `dinolab-telemetry` | `:9090` | Dedicated Basic Auth (`dinolab-hub-auth`) | `dinolab-monitoring-tls` (cert-manager LE) |
| `https://alertmanager.dinolab.space` | `https://alertmanager.dinosaur.lan` | Dinosaur (`.50`) | `monitoring` / `dinosaur-monitoring-alertmanager` | `:9093` | Authelia ForwardAuth (`dinolab-admins`) | `dinolab-monitoring-tls` (cert-manager LE) |
| `smb://192.168.100.50/media` | `smb://dinosaur.lan/media` | Dinosaur (`.50`) | `media` / `samba` (LB `:445`) | `:445` | Samba user (`samba-credentials`) | LAN & Tailscale VPN |

---

## 4. Authentication & Single Sign-On (DinoLab Identity)

**Authelia** (`4.39.28-dinolab.1`) runs on PiHome at `https://auth.dinolab.space` with a shared session cookie scoped to `dinolab.space` (`8h` expiration, `30m` inactivity, `7d` remember-me). User accounts, passwords, and RBAC group memberships are managed centrally in **LLDAP** (`lldap/lldap:v0.6.4-alpine-rootless`, `https://users.dinolab.space`), which Authelia queries over internal LDAP (`ldap://10.43.216.150:3890`, `implementation: lldap`, service user `uid=authelia,ou=people,dc=dinolab,dc=space`). Administrators in `dinolab-admins` also get a direct **`MANAGE USERS ↗`** shortcut to `https://users.dinolab.space` from the identity menu in both **DinoLab Hub** (`v0.4.17`) and **DinoCinema** (`v0.8.6`).

Authelia protects services through two mechanisms:

1. **OpenID Connect (OIDC, RS256):** native login integration for `dinolab-hub`, `jellyfin` (`media-access`), `dinosaur-downloader` (`media-access`), `grafana`, and `argocd` (`argocd-access`).
2. **Traefik ForwardAuth:** transparent reverse-proxy protection for services without native OIDC (`dns.dinolab.space` and `users.dinolab.space` on PiHome; `prometheus.dinolab.space`, `alertmanager.dinolab.space`, and `workflows.dinolab.space` on Dinosaur NAS).

```mermaid
flowchart LR
    user["User Browser"] -->|"1. Access *.dinolab.space"| proxy["Traefik Ingress (PiHome or NAS)"]
    auth["Authelia SSO (auth.dinolab.space)"]
    lldap["LLDAP Directory (users.dinolab.space · :3890)"]

    subgraph oidc["OIDC Clients (RS256)"]
        hub_c["DinoLab Hub (PKCE)"]
        jf_c["DinoPlay / Jellyfin SSO (PKCE · media-access)"]
        dl_c["DinoCinema Downloader (PKCE · media-access)"]
        gr_c["Grafana (PKCE + groups)"]
        argo_c["Argo CD (argocd-access · groups RBAC)"]
    end

    subgraph fwd["ForwardAuth Protected"]
        pi_f["Pi-hole & LLDAP UI (dinolab-admins)"]
        wf_f["DinoFlow Workflows (dinolab-admins)"]
        prom_f["Prometheus (dinolab-admins / dinolab-monitoring)"]
        am_f["Alertmanager (dinolab-admins)"]
    end

    proxy --> oidc
    proxy -->|"Verify Session /api/authz/forward-auth"| auth
    auth -->|"LDAP :3890 (uid=authelia)"| lldap
    oidc <-->|"OIDC Authorization Code + ID Token"| auth
    auth -->|"200 OK + Headers"| fwd
```

**RBAC Groups (managed in LLDAP):**
- `dinolab-admins`: full admin access across Pi-hole, LLDAP UI (`users.dinolab.space`), DinoFlow, Prometheus, Alertmanager, Grafana, Argo CD (`role:admin`), DinoLab Hub (`MANAGE USERS ↗`), DinoPlay, and DinoCinema (`MANAGE USERS ↗`).
- `dinolab-media`: media-only access via the `media-access` OIDC authorization policy (**DinoPlay / Jellyfin** and **DinoCinema Downloader**).
- `dinolab-monitoring`: read-only access to Prometheus and Argo CD (`role:readonly`).

---

## 5. Dinosaur NAS Workloads, Storage & GPU

### Storage Pool & Media Pipeline

Dinosaur NAS separates the OS SSD from bulk media storage using individual `ext4` data drives pooled under `/mnt/storage` via `mergerfs` with `category.create=epmfs` (existing path, most free space). Systemd (`k3s.service.d/storage.conf`) ensures K3s starts only after `/mnt/storage` and every pool drive are mounted, and Linux writeback parameters (`infrastructure/sysctl/99-dinosaur-storage.conf`: `vm.dirty_bytes=256 MiB`, `vm.dirty_background_bytes=64 MiB`) prevent SMR HDD write stalls.

```mermaid
flowchart TB
    subgraph disks["Host Storage Layer (dinosaur)"]
        ssd["OS SSD (240 GB) - Debian / K3s / local-path"]
        d1["/mnt/disk1 (2 TB WD Red ext4)"]
        d2["/mnt/disk2 (2 TB WD Red ext4)"]
        d3["/mnt/disk3 (4 TB WD Red Plus CMR ext4)"]
        mfs["mergerfs Pool (/mnt/storage, policy: epmfs, ~7.2 TiB)"]
        d1 --> mfs
        d2 --> mfs
        d3 --> mfs
        d1_mon["/mnt/disk1/monitoring/* (Local PVs: Retain)"]
        d1 --> d1_mon
    end

    subgraph k8s_storage["Kubernetes Persistent Storage"]
        pvc_media["dinosaur-media-pvc (3500 Gi, Retain -> /mnt/storage/media)"]
        pvc_dl["dinosaur-downloader-state (1 Gi local-path, SQLite WAL)"]
        pvc_jf["jellyfin-config (20 Gi local-path)"]
        pvc_mon["Prometheus 20 Gi / Grafana 5 Gi / Alertmanager 2 Gi"]
        mfs --> pvc_media
        ssd --> pvc_dl
        ssd --> pvc_jf
        d1_mon --> pvc_mon
    end

    subgraph media_ns["Namespace: media"]
        dl["DinoCinema Downloader v0.8.6 (GHCR sha-* · 2 download workers)"]
        dl_cron1["CronJob: availability-scanner (06:00 daily)"]
        dl_cron2["CronJob: csfd-enrichment (suspended, */4h)"]
        jf["DinoPlay - Jellyfin (runtimeClass: nvidia, GTX 1050 Ti)"]
        smb["Samba SMB (:445, share: media — LAN & Tailscale)"]
        maint["CronJob: media-pod-cleanup (*/15m, 6h retention)"]
    end

    dl --> pvc_dl
    dl -->|"Download .part -> Verify -> Hardlink Import"| pvc_media
    dl -->|"POST /Library/Refresh"| jf
    dl_cron1 --> pvc_dl
    dl_cron2 --> pvc_dl
    jf --> pvc_media
    jf --> pvc_jf
    smb --> pvc_media
    maint -.->|"Prunes old completed/failed pods"| media_ns
```

### Disk Lifecycle Tooling

All storage scripts dynamically discover pool disks from `storage/disks.conf` and `storage/fstab.conf` (no hardcoded disk count):

- `make storage-disks` — prints a table of all connected block devices, roles (`OS`, `POOL`, `AVAILABLE`), usage, and `/dev/disk/by-id/...` paths.
- `make storage-check-disk DEV=/dev/disk/by-id/...` — read-only pre-flight health check (SMART short self-test, extended SMART & WD attributes, 1 GiB sequential read benchmark, kernel `dmesg` I/O check).
- `make storage-add-disk DEV=/dev/disk/by-id/...` — validates, formats `ext4`, mounts `/mnt/disk<N>`, updates `storage/` config + `/etc/fstab` + K3s systemd dependencies, and hot-adds the branch to `mergerfs` with zero downtime.
- `make storage-remove-disk SLOT=N` — protects `disk1` (monitoring PVs) and non-empty disks, backs up configs to `/var/backups/dinosaur-nas/`, hot-removes the branch from `mergerfs`, updates `/etc/fstab` + K3s dependencies, and unmounts `/mnt/disk<N>`.

---

## 6. Control Plane, Power Guard & Telemetry

**DinoLab Hub** (`v0.4.17`, `https://dinolab.space` on PiHome, pulled from private `ghcr.io/m4r3kmo/dinolab-hub`) manages Dinosaur NAS lifecycle safely without granting unrestricted root SSH access:

- **Startup:** sends a Wake-on-LAN magic packet (UDP broadcast port `9`, requiring `hostNetwork: true` on `dinolab-hub`).
- **Status / Poweroff / Reboot:** connects over SSH (`ed25519`, pinned `known_hosts`, restricted to PiHome's IP) as `dinosaur-control`, where `authorized_keys` forces `/usr/local/bin/dinosaur-control` allowing only `status`, `check`, `poweroff`, and `reboot`.
- **Power Guard (`/usr/local/sbin/dinosaur-power-guard`):** blocks shutdown/reboot whenever Downloader has queued/running/importing jobs, Jellyfin has any active or paused playback session, or a required health check fails.
- **Telemetry & Service Health:** queries NAS Prometheus every 10 s over HTTPS at `https://prometheus.dinolab.space/dinolab-api/query` (dedicated Basic Auth) and directly probes **11 services** across PiHome and Dinosaur NAS (including DinoVault, DinoBao `SEALED`/`ONLINE` status, and DinoFlow).

```mermaid
sequenceDiagram
    participant U as Admin Browser
    participant Hub as DinoLab Hub (PiHome .33)
    participant SSH as dinosaur-control + Power Guard (NAS .50)
    participant Svc as Downloader & Jellyfin (NAS .50)
    participant Prom as Prometheus via Traefik (NAS .50)

    Note over U,Hub: Startup Flow (NAS Powered Off)
    U->>Hub: POST Wake NAS (Authenticated via Authelia OIDC)
    Hub->>SSH: UDP :9 Wake-on-LAN Magic Packet (192.168.100.255)
    Hub-->>U: Live boot progress polling (SSH status + service health)

    Note over U,Prom: Live Telemetry Loop (10s cache)
    Hub->>Prom: GET /dinolab-api/query (HTTPS + Basic Auth)
    Prom-->>Hub: CPU / GPU / RAM / NIC / SMART / Disk Space metrics

    Note over U,Svc: Guarded Shutdown / Reboot Flow
    U->>Hub: Request Poweroff or Reboot
    Hub->>SSH: SSH dinosaur-control@192.168.100.50 "poweroff"
    SSH->>Svc: Check Downloader queue/import & Jellyfin Sessions API
    alt Active download, pending import, or playback
        Svc-->>SSH: Workload active
        SSH-->>Hub: Exit 3 (BLOCKED_BUSY)
        Hub-->>U: Shutdown blocked - active workload
    else Idle and healthy
        Svc-->>SSH: Safe (0 downloads, 0 playback)
        SSH-->>Hub: Exit 0 (SAFE_TO_SHUTDOWN) + systemctl poweroff
        Hub-->>U: Shutdown accepted
    end
```

---

## 7. Observability, Alerting & Boot-Triggered Audits (DinoFlow)

Dinosaur NAS runs `kube-prometheus-stack` in the `monitoring` namespace with persistent local volumes on `/mnt/disk1/monitoring/*`, complemented by **DinoFlow** (`Argo Workflows v4.1.7`) for on-boot verification:

| Component | Details |
| --- | --- |
| **Prometheus** | 15-day / 15 GiB retention, `30s` scrape & evaluation interval, WAL compression, scrapes cluster, Argo CD, Downloader, and exporters |
| **Alertmanager** | Evaluates Kubernetes, SMART/storage, Blackbox, PKI, and streaming catalog alert rules |
| **Grafana** | 8 provisioned dashboards (`main-overview`, `system-overview`, `storage-health`, `gpu-monitoring`, `services-overview`, `pki-overview`, `streaming-catalogs`, `csfd-api`) |
| **smartctl-exporter** | Scrapes `sd[a-z]+` every 60 s (`standby` powermode check) + SMART/temperature/sector/I/O alerts |
| **smartd (host)** | Weekly short self-tests (Sun 03:00) and monthly long self-tests (1st 04:00) via `infrastructure/smartd/smartd.conf` |
| **blackbox-exporter** | Probes HTTPS endpoints (`https_200`, `https_401`, `https_sso`, `https_lan_redirect`, internal HTTP, TCP) using `dinosaur-root-ca` |
| **Host Textfile Timers** | Systemd timers collecting NVIDIA GTX 1050 Ti metrics (`dinosaur-gpu-metrics.timer`) and certificate/PKI expiry metrics (`dinosaur-pki-metrics.timer`) |
| **DinoFlow (Argo Workflows)** | Boot-triggered by `dinosaur-boot-pipeline.service` (20h cooldown gate) — runs parallel `hw-disk-audit`, `k8s-eso-audit`, and `pihome-vault-audit`, then records summary state |

---

## 8. GitOps, CI/CD & Dependency Automation

![DinoLab Deployment, CI/CD & Automation Lifecycle](deployment-pipeline.svg)

### Argo CD GitOps (`dinosaur-nas`)

Argo CD (`v3.6.3`, Helm chart `10.20.0`) manages **13 declarative Applications** (`infrastructure/argocd/applications/`):

- **6 Auto-Synced Applications (`automated: { prune: false, selfHeal: true }`):**
  1. `dinosaur-downloader` (`apps/downloader` → `media`)
  2. `jellyfin` (`apps/jellyfin` → `media`)
  3. `media-maintenance` (`apps/media-maintenance` → `media`)
  4. `samba` (`apps/samba` → `media`)
  5. `dinobao-secrets` (`external-secrets` → `external-secrets`, `ServerSideApply=true`)
  6. `argo-workflows-config` (`argo-workflows` → `argo`, `ServerSideApply=true`)
- **7 Multi-Source Upstream Helm Charts (`ServerSideApply=true`, manual Sync gate for CRD safety):**
  `argo-workflows` (`2.0.22`), `external-secrets` (`2.15.0`), `cert-manager` (`v1.21.3`), `nvidia-device-plugin` (`0.20.2`), `monitoring` (`kube-prometheus-stack` `93.11.0`), `blackbox-exporter` (`11.22.0`), `smartctl-exporter` (`0.19.2`).

Because `pi-home` is a **private** companion submodule while Argo CD tracks public `dinosaur-nas` over unauthenticated HTTPS, Argo CD explicitly disables submodule fetching in [infrastructure/argocd/values.yaml](../infrastructure/argocd/values.yaml).

### CI & Automated GHCR Image Delivery

- **CI Validation (`.github/workflows/ci.yaml`):** `helm lint` + `helm template`, YAML/JSON/Python/Bash syntax checks, and full Git history secret scan with `gitleaks`.
- **Automated Image Build & GitOps Rollout (`.github/workflows/images.yml`):** builds `linux/amd64` images for `dinosaur-downloader` and `dinolab-jellyfin-sso`, pushes immutable `sha-<7chars>` + `:latest` tags to private GHCR (`ghcr.io/m4r3kmo/*`), commits the updated tag back to `apps/*/values.yaml` with `[skip ci]`, and lets Argo CD auto-deploy the new pods.
- **Mend Renovate (`renovate.json`):** tracks all 7 upstream Helm charts, Argo CD apps, K8s manifests, Dockerfiles, npm/pip dependencies, and GitHub Actions via Dependency Dashboard, with `nvidia/cuda < 13.0.0` pinned for GTX 1050 Ti Pascal safety.

---

## 9. Security Boundaries & Centralized Secrets (DinoBao + ESO)

No credentials, private keys, or API tokens are stored in Git. All **15 Dinosaur Kubernetes Secrets** are centralized in **DinoBao** (`OpenBao v2.7.3` KV v2 + Raft on PiHome, Shamir 2/3 seal) and automatically synced every 5 minutes by **External Secrets Operator (`external-secrets.io/v1`)** using least-privilege read-only AppRole (`dinosaur-eso`, scoped strictly to `secret/data/dinosaur/*`):

| Namespace / Host | Synced Secrets | Delivery Mechanism |
| --- | --- | --- |
| **NAS (`media`)** | `downloader-credentials`, `dinosaur-downloader-webshare`, `dinosaur-downloader-oidc`, `dinosaur-downloader-metrics-auth`, `downloader-web-auth`, `dinosaur-discover-credentials`, `dinosaur-czdb-credentials`, `samba-credentials`, `ghcr-pull-secret` (`dockerconfigjson`) | ESO v1 ← DinoBao (`secret/dinosaur/media/*`) |
| **NAS (`monitoring`)** | `dinolab-hub-auth`, `monitoring-web-auth`, `grafana-admin`, `grafana-oidc` | ESO v1 ← DinoBao (`secret/dinosaur/monitoring/*`) |
| **NAS (`argocd`)** | `argocd-oidc` | ESO v1 ← DinoBao (`secret/dinosaur/argocd/*`) |
| **NAS (`cert-manager`)** | `dinolab-cloudflare` | ESO v1 ← DinoBao (`secret/dinosaur/cert-manager/*`) |
| **NAS (`external-secrets`)** | `openbao-approle` (`role-id`, `secret-id`) | Bootstrap credential for `ClusterSecretStore/dinobao` |
| **NAS (Host)** | `/etc/dinosaur-control/jellyfin-api-key`, `~dinosaur-control/.ssh/authorized_keys` | Host-side Power Guard & IP-restricted forced-command SSH |
| **PiHome (`default`)** | `pihole-secret`, `certbot-cloudflare`, `dinolab-tls`, `dinolab-authelia-*`, `lldap-secrets`, `dinolab-hub-*`, `ghcr-pull-secret`, `tailscale-auth` | Bootstrap secrets outside Git; DinoBao Raft snapshots, LLDAP & DinoVault SQLite backups |
