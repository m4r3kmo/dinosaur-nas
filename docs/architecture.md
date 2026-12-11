# Dinosaur NAS & DinoLab Infrastructure Architecture

This document describes the complete two-node homelab architecture combining **Dinosaur NAS** (`dinosaur-nas`, `192.168.100.50`) and the **PiHome** control plane (`pi-home` submodule, `192.168.100.33`).

![Dinosaur NAS & DinoLab Infrastructure Diagram](infrastructure-diagram.svg)

---

## 1. System Overview

The homelab is split across two dedicated Debian 13 + K3s single-node clusters on `192.168.100.0/24`:

- **PiHome (`192.168.100.33`, Raspberry Pi 4B, always-on):** provides LAN DNS filtering and encrypted DNS-over-TLS upstream (`Pi-hole` + `Stubby`), centralized SSO identity (`Authelia`), Let's Encrypt wildcard certificate automation (`Certbot`), and the **DinoLab Hub** management panel (Wake-on-LAN, guarded SSH power control, live NAS telemetry, and service health monitoring).
- **Dinosaur NAS (`192.168.100.50`, Xeon / GTX 1050 Ti, on-demand or always-on):** hosts media services (`Jellyfin`, `DinoCinema Downloader`, `Samba`), GitOps delivery (`Argo CD`), TLS automation (`cert-manager`), multi-disk `mergerfs` storage, and full observability (`Prometheus`, `Alertmanager`, `Grafana`, hardware/SMART/GPU/PKI/Blackbox exporters).

```mermaid
flowchart TB
    subgraph lan["Home LAN (192.168.100.0/24)"]
        clients["LAN Clients - Browsers / TVs / SMB"]
        router["Router / Gateway (192.168.100.1)"]
    end

    subgraph pihome["PiHome - Raspberry Pi 4B (192.168.100.33, ARM64 K3s)"]
        nft["nftables (inet pihome_guard)"]
        pi_traefik["Traefik v3 (:80 / :443, hostNetwork)"]
        pihole["Pi-hole DNS (:53) + Web UI (:8081)"]
        stubby["Stubby DoT Proxy (127.0.0.1:8053)"]
        authelia["Authelia SSO (auth.dinolab.space)"]
        hub["DinoLab Hub (dinolab.space, :8088, hostNetwork)"]
        certbot["Certbot CronJob (DNS-01 Wildcard)"]
    end

    subgraph nas["Dinosaur NAS - Xeon E5 / GTX 1050 Ti (192.168.100.50, x86_64 K3s)"]
        nas_traefik["Traefik Ingress (:80 / :443)"]
        coredns["CoreDNS (coredns-custom)"]
        jellyfin["Jellyfin - DINOCINEMA (:8096 + NVENC GPU)"]
        downloader["DinoCinema Downloader (:8085 + CronJobs)"]
        samba["Samba SMB (:445)"]
        argocd["Argo CD GitOps (argocd.dinolab.space)"]
        mon["Monitoring Stack (Prometheus / Grafana / Alertmanager)"]
        certmgr["cert-manager (Let's Encrypt + dinosaur-ca)"]
        sshguard["Restricted SSH (dinosaur-control + Power Guard)"]
        storage["mergerfs Pool (/mnt/storage -> disk1 + disk2 + disk3)"]
    end

    subgraph ext["External Services"]
        quad9["Quad9 DoT (9.9.9.9:853)"]
        cf["Cloudflare DNS API + Let's Encrypt ACME"]
        github["GitHub (dinosaur-nas + pi-home)"]
        media_ext["Webshare / FastShare / TMDB / CSFD"]
    end

    clients -->|"DNS :53"| pihole
    clients -->|"HTTPS :443"| pi_traefik
    clients -->|"HTTPS :443 / SMB :445 / :8096"| nas_traefik
    clients -->|"SMB :445"| samba
    clients -.-> router

    pihole -->|"127.0.0.1:8053"| stubby
    stubby -->|"DoT TCP :853"| quad9
    coredns -->|"dinolab.space / dinosaur.lan"| pihole

    nft --- pi_traefik
    pi_traefik --> authelia
    pi_traefik --> hub
    pi_traefik --> pihole

    nas_traefik --> jellyfin
    nas_traefik --> downloader
    nas_traefik --> argocd
    nas_traefik --> mon
    nas_traefik -->|"ForwardAuth HTTPS"| authelia

    hub -->|"Wake-on-LAN UDP :9"| nas
    hub -->|"Restricted SSH :22"| sshguard
    hub -->|"HTTPS /dinolab-api/query + Health Probes"| nas_traefik

    jellyfin --> storage
    downloader --> storage
    samba --> storage
    downloader -->|"HTTPS API & Transfers"| media_ext
    argocd -->|"HTTPS Git Sync"| github
    certbot -->|"DNS-01"| cf
    certmgr -->|"DNS-01"| cf
```

---

## 2. Nodes & Hardware Baseline

| Attribute | Dinosaur NAS (`dinosaur`) | PiHome (`pihome`) |
| --- | --- | --- |
| **Role** | Media NAS, GPU transcoding, GitOps, Observability | Always-on DNS, Identity (SSO), Control Panel |
| **IPv4 Address** | `192.168.100.50` (`enp15s0`) | `192.168.100.33` (`eth0`) |
| **Hardware** | ASUS X99-E WS/USB 3.1, Xeon E5-2650 v4, 32 GB DDR4 ECC, NVIDIA GTX 1050 Ti, TP-Link Archer TX55E | Raspberry Pi 4B, 4 GB RAM |
| **OS & Arch** | Debian 13 (trixie), `x86_64` | Debian 13 (trixie), `arm64` |
| **Kubernetes** | K3s `v1.37.2+k3s1` (`flannel-backend: vxlan`, `secrets-encryption: true`) | K3s `v1.34.5+k3s1` (`coredns`, bundled `traefik`, `servicelb` disabled; custom Traefik `v3.7.20`) |
| **Storage** | 240 GB OS SSD + 2x 2 TB WD Red + 1x 4 TB WD Red Plus CMR (`ext4`) pooled via `mergerfs` (`epmfs`, ~7.2 TiB) at `/mnt/storage` (expandable Icy Dock bays) | SD card with K3s `local-path` PVs (`Retain` policy) |
| **Host Hardening** | Restricted SSH (`dinosaur-control`), `sudoers` whitelist, `sysctl` writeback tuning, `smartd` | `nftables` (`inet pihome_guard` on `eth0` allowing LAN `:22/:53/:80/:443`, blocking `:6443/:8081/:8472/:10250`) |
| **Repository** | `m4r3kmo/dinosaur-nas` (public) | `m4r3kmo/pi-home` (private, linked as `pi-home/` submodule) |

---

## 3. DNS, Networking & Ingress

### DNS & Certificate Architecture

All LAN clients use Pi-hole (`192.168.100.33`) as their primary DNS server. Pi-hole serves local `dinolab.space` and `dinosaur.lan` A-records declaratively from Git (`FTLCONF_dns_hosts`), validates DNSSEC, filters ads/trackers, and forwards external lookups exclusively over encrypted DNS-over-TLS via Stubby (`127.0.0.1:8053`) to Quad9 (`9.9.9.9` / `149.112.112.112`).

Inside the Dinosaur NAS K3s cluster, `kube-system/coredns-custom` forwards `dinolab.space` and `dinosaur.lan` to `192.168.100.33` so pods (such as Traefik ForwardAuth, Argo CD OIDC, and Downloader OIDC) resolve `auth.dinolab.space` cleanly to PiHome.

```mermaid
flowchart LR
    lan_dns["LAN Clients"] -->|"DNS :53"| pihole["Pi-hole (192.168.100.33)"]
    k3s_dns["NAS K3s CoreDNS (coredns-custom)"] -->|"dinolab.space / dinosaur.lan"| pihole
    pihole -->|"Local A-records"| local_res["192.168.100.33 or 192.168.100.50"]
    pihole -->|"External Queries (127.0.0.1:8053)"| stubby["Stubby DoT"]
    stubby -->|"TLS :853 (dns.quad9.net)"| quad9["Quad9"]

    subgraph tls["TLS Certificate Issuance"]
        cf_api["Cloudflare DNS-01 + Let's Encrypt"]
        pi_certbot["PiHome Certbot CronJob (every 6h)"] -->|"*.dinolab.space -> dinolab-tls"| cf_api
        nas_cm["NAS cert-manager (letsencrypt-prod)"] -->|"dinolab-media/monitoring/argocd-tls"| cf_api
        nas_ca["NAS cert-manager (dinosaur-ca)"] -->|"Internal CA -> *.dinosaur.lan"| nas_lan["Legacy LAN Ingresses"]
    end
```

### Service & Endpoint Catalog

| Primary URL | Legacy LAN URL | Node | Namespace / Service | Port | Auth | TLS Secret / Issuer |
| --- | --- | --- | --- | --- | --- | --- |
| `https://dinolab.space` | — | PiHome (`.33`) | `default` / `dinolab-hub` | `:8088` | Authelia OIDC (`dinolab-hub`) | `dinolab-tls` (Certbot LE) |
| `https://auth.dinolab.space` | — | PiHome (`.33`) | `default` / `authelia` | `:80` | Authelia (1FA file backend) | `dinolab-tls` (Certbot LE) |
| `https://dns.dinolab.space/admin/` | `https://pihome.lan` (redirects) | PiHome (`.33`) | `default` / `pihole-svc` | `:8081` | Authelia ForwardAuth (`dinolab-admins`) | `dinolab-tls` (Certbot LE) |
| `https://jellyfin.dinolab.space` | `https://jellyfin.dinosaur.lan` | Dinosaur (`.50`) | `media` / `jellyfin` (also LB `:8096`) | `:8096` | Authelia OIDC (SSO plugin) + local users | `dinolab-media-tls` (cert-manager LE) |
| `https://download.dinolab.space` | `https://download.dinosaur.lan` | Dinosaur (`.50`) | `media` / `dinosaur-downloader` | `:8085` | Authelia OIDC (`dinosaur-downloader`) / Basic Auth on `.lan` | `dinolab-media-tls` (cert-manager LE) |
| `https://grafana.dinolab.space` | `https://grafana.dinosaur.lan` | Dinosaur (`.50`) | `monitoring` / `monitoring-grafana` | `:80` | Authelia OIDC (`grafana`) | `dinolab-monitoring-tls` (cert-manager LE) |
| `https://prometheus.dinolab.space` | `https://prometheus.dinosaur.lan` (redirects) | Dinosaur (`.50`) | `monitoring` / `dinosaur-monitoring-prometheus` | `:9090` | Authelia ForwardAuth (`dinolab-admins`, `dinolab-monitoring`) | `dinolab-monitoring-tls` (cert-manager LE) |
| `https://prometheus.dinolab.space/dinolab-api/query` | — | Dinosaur (`.50`) | `monitoring` / `dinolab-telemetry` IngressRoute | `:9090` | Dedicated Basic Auth (`dinolab-hub-auth`) | `dinolab-monitoring-tls` (cert-manager LE) |
| `https://alertmanager.dinolab.space` | `https://alertmanager.dinosaur.lan` (redirects) | Dinosaur (`.50`) | `monitoring` / `dinosaur-monitoring-alertmanager` | `:9093` | Authelia ForwardAuth (`dinolab-admins`) | `dinolab-monitoring-tls` (cert-manager LE) |
| `https://argocd.dinolab.space` | `https://argocd.dinosaur.lan` | Dinosaur (`.50`) | `argocd` / `argocd-server` | `:80` | Authelia OIDC (`argocd`) + RBAC | `dinolab-argocd-tls` (cert-manager LE) |
| `smb://192.168.100.50/media` | `smb://dinosaur.lan/media` | Dinosaur (`.50`) | `media` / `samba` (LB `:445`) | `:445` | Samba user (`samba-credentials`) | SMB over LAN |

---

## 4. Authentication & Single Sign-On (DinoLab Identity)

**Authelia** (`localhost/dinolab-authelia:4.39.28-dinolab.1`) runs on PiHome at `https://auth.dinolab.space` with a shared session cookie scoped to `dinolab.space` (`8h` expiration, `30m` inactivity, `7d` remember-me). It protects services through two mechanisms:

1. **OpenID Connect (OIDC, RS256):** native login integration for `dinolab-hub`, `jellyfin`, `dinosaur-downloader`, `grafana`, and `argocd`.
2. **Traefik ForwardAuth:** transparent reverse-proxy protection for services without native OIDC (`dns.dinolab.space` on PiHome; `prometheus.dinolab.space` and `alertmanager.dinolab.space` on Dinosaur NAS).

```mermaid
flowchart LR
    user["User Browser"] -->|"1. Access *.dinolab.space"| proxy["Traefik Ingress (PiHome or NAS)"]
    auth["Authelia SSO (auth.dinolab.space)"]

    subgraph oidc["OIDC Clients (RS256)"]
        hub_c["DinoLab Hub (PKCE)"]
        jf_c["Jellyfin SSO Plugin (PKCE)"]
        dl_c["DinoCinema Downloader (PKCE)"]
        gr_c["Grafana (PKCE + groups)"]
        argo_c["Argo CD (groups RBAC)"]
    end

    subgraph fwd["ForwardAuth Protected"]
        pi_f["Pi-hole (group: dinolab-admins)"]
        prom_f["Prometheus (dinolab-admins / dinolab-monitoring)"]
        am_f["Alertmanager (group: dinolab-admins)"]
    end

    proxy --> oidc
    proxy -->|"Verify Session /api/authz/forward-auth"| auth
    oidc <-->|"OIDC Authorization Code + ID Token"| auth
    auth -->|"200 OK + Headers"| fwd
```

**RBAC Groups:**
- `dinolab-admins`: full admin access across Pi-hole, Prometheus, Alertmanager, Grafana, and Argo CD (`role:admin`).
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
        mfs["mergerfs Pool (/mnt/storage, policy: epmfs, 7.2 TiB)"]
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
        dl["DinoCinema Downloader (2 download workers + import worker)"]
        dl_cron1["CronJob: availability-scanner (06:00 daily)"]
        dl_cron2["CronJob: csfd-enrichment (suspended, */4h)"]
        jf["Jellyfin - DINOCINEMA (runtimeClass: nvidia, GTX 1050 Ti)"]
        smb["Samba SMB (:445, share: media)"]
        maint["CronJob: media-pod-cleanup (*/15m, 7d retention)"]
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

DinoLab Hub (`dinolab.space` on PiHome) manages Dinosaur NAS lifecycle safely without granting unrestricted root SSH access:

- **Startup:** sends a Wake-on-LAN magic packet (UDP broadcast port `9`, requiring `hostNetwork: true` on `dinolab-hub`).
- **Status / Poweroff / Reboot:** connects over SSH (`ed25519`, pinned `known_hosts`, restricted to PiHome's IP) as `dinosaur-control`, where `authorized_keys` forces `/usr/local/bin/dinosaur-control` allowing only `status`, `check`, `poweroff`, and `reboot`.
- **Power Guard (`/usr/local/sbin/dinosaur-power-guard`):** blocks shutdown/reboot whenever Downloader has queued/running/importing jobs, Jellyfin has any active or paused playback session, or a required health check fails.
- **Telemetry & Service Health:** queries NAS Prometheus every 10 s over HTTPS at `https://prometheus.dinolab.space/dinolab-api/query` (dedicated Basic Auth) and directly probes 8 services across PiHome and Dinosaur NAS.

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

## 7. Observability, Alerting & Scheduled Checks

Dinosaur NAS runs `kube-prometheus-stack` in the `monitoring` namespace with persistent local volumes on `/mnt/disk1/monitoring/*`:

| Component | Details |
| --- | --- |
| **Prometheus** | 15-day / 15 GiB retention, `30s` scrape & evaluation interval, WAL compression, scrapes cluster, Argo CD, Downloader, and exporters |
| **Alertmanager** | Evaluates Kubernetes, SMART/storage, Blackbox, PKI, and streaming catalog alert rules |
| **Grafana** | 8 provisioned dashboards (`main-overview`, `system-overview`, `storage-health`, `gpu-monitoring`, `services-overview`, `pki-overview`, `streaming-catalogs`, `csfd-api`) with dynamic `/mnt/disk[0-9]+` regex queries |
| **smartctl-exporter** | DaemonSet/Deployment scraping `sd[a-z]+` every 60 s (`standby` powermode check) + expanded Prometheus alerts (SMART status, reallocated/pending/uncorrectable sectors, temperature, CRC errors, disk I/O latency, read-only FS) |
| **smartd (host)** | Weekly short self-tests (Sun 03:00) and monthly long self-tests (1st 04:00) via `infrastructure/smartd/smartd.conf` |
| **blackbox-exporter** | Probes HTTPS endpoints (`https_200`, `https_401`, `https_sso`, `https_lan_redirect`, internal HTTP, TCP) using `dinosaur-root-ca` |
| **Host Textfile Timers** | Systemd timers collecting NVIDIA GTX 1050 Ti metrics (`dinosaur-gpu-metrics.timer`) and certificate/PKI expiry metrics (`dinosaur-pki-metrics.timer`) |

---

## 8. GitOps, CI/CD & Repository Layout

### Argo CD GitOps (`dinosaur-nas`)

Argo CD (`v3.6.3`, Helm chart `10.20.0`) manages the four workloads in project `dinosaur-media` with **manual sync** (`targetRevision: main`, `https://github.com/m4r3kmo/dinosaur-nas.git`):

1. `dinosaur-downloader` (`apps/downloader` -> `media`)
2. `jellyfin` (`apps/jellyfin` -> `media`)
3. `media-maintenance` (`apps/media-maintenance` -> `media`)
4. `samba` (`apps/samba` -> `media`)

Because `pi-home` is a **private** companion repository linked as a Git submodule while Argo CD tracks public `dinosaur-nas` over unauthenticated HTTPS, Argo CD explicitly disables submodule fetching in [infrastructure/argocd/values.yaml](../infrastructure/argocd/values.yaml):

```yaml
configs:
  params:
    reposerver.enable.git.submodule: "false"
    applicationsetcontroller.enable.git.submodule: "false"
```

### CI Pipeline (`.github/workflows/ci.yaml`)

Every push and pull request to `main` runs three jobs:
1. **Helm Validation:** `helm lint` + `helm template` for every `Chart.yaml` tracked in `dinosaur-nas`.
2. **Code Validation:** YAML (`PyYAML`), JSON, Python AST (`ast.parse`), and Bash (`bash -n`) syntax checks across all tracked files.
3. **Security Scan:** full Git history scan with `gitleaks` (`v8.30.1`).

### Companion Submodule (`pi-home/`)

`pi-home/` is tracked as an SSH Git submodule (`git@github.com:m4r3kmo/pi-home.git`). Authorized developers can initialize or update it locally with:

```bash
git submodule update --init
```

Standard clones (`git clone https://github.com/m4r3kmo/dinosaur-nas.git`), GitHub Actions CI, and Argo CD continue working without SSH access to `pi-home`.

---

## 9. Security Boundaries & External Secrets

No credentials, private keys, or API tokens are stored in Git. All runtime secrets are provisioned out-of-band:

| Location | Secret / File | Purpose |
| --- | --- | --- |
| **NAS (`media`)** | `downloader-credentials`, `dinosaur-downloader-webshare`, `dinosaur-downloader-oidc`, `dinosaur-downloader-metrics-auth`, `downloader-web-auth`, `dinosaur-discover-credentials`, `dinosaur-czdb-credentials`, `samba-credentials` | Provider accounts, OIDC client secret, TMDB/CZDB API tokens, SMB auth |
| **NAS (`monitoring`)** | `dinolab-hub-auth`, `monitoring-web-auth`, Grafana OIDC secret | DinoLab telemetry Basic Auth, Grafana OIDC |
| **NAS (`argocd`)** | `argocd-oidc` | Argo CD OIDC client secret |
| **NAS (`cert-manager`)** | `dinolab-cloudflare`, `dinosaur-intermediate-ca` | Cloudflare DNS-01 token, internal LAN CA |
| **NAS (Host)** | `/etc/dinosaur-control/jellyfin-api-key`, `~dinosaur-control/.ssh/authorized_keys` | Power Guard Jellyfin session check, IP-restricted forced-command SSH |
| **PiHome (`default`)** | `dinolab-hub-auth`, `dinolab-hub-ssh`, `dinolab-prometheus-auth`, `dinolab-authelia-secrets`, `dinolab-authelia-oidc`, `certbot-cloudflare`, `dinolab-tls`, `pihole-tls-cert` | DinoLab Hub auth/SSH/Prometheus credentials, Authelia users & OIDC digests/JWKS, TLS certificates |
