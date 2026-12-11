# Dinosaur NAS

Self-hosted Kubernetes-based homelab media NAS (`192.168.100.50`) integrated with **PiHome / DinoLab** (`192.168.100.33`, linked as the `pi-home/` submodule) for always-on DNS, Single Sign-On, and guarded power management.

![Dinosaur NAS & DinoLab Infrastructure Diagram](docs/infrastructure-diagram.svg)

For full architecture tables, sequence diagrams (DNS/TLS, Authelia SSO, storage pool, Power Guard, observability, and GitOps), see **[docs/architecture.md](docs/architecture.md)**.

---

## Hardware & Platform

| Component | Specification |
| --- | --- |
| **Motherboard / CPU** | ASUS X99-E WS/USB 3.1 · Intel Xeon E5-2650 v4 |
| **Memory** | 32 GB DDR4 ECC |
| **GPU** | NVIDIA GTX 1050 Ti (NVENC hardware transcoding via NVIDIA Container Toolkit) |
| **Storage Pool** | 240 GB OS SSD + 2x 2 TB WD Red + 1x 4 TB WD Red Plus CMR (`ext4`) pooled via `mergerfs` (`epmfs`, ~7.2 TiB) at `/mnt/storage` (expandable Icy Dock bays) |
| **Network** | Wired Ethernet (`enp15s0`, `192.168.100.50`) · TP-Link Archer TX55E |
| **OS & Cluster** | Debian 13 (trixie) · K3s · Helm · Argo CD |
| **Companion Control Plane** | Raspberry Pi 4B (`192.168.100.33`, `pi-home/` submodule) running Pi-hole, Stubby DoT, Authelia SSO, Certbot, and DinoLab Hub |

---

## Core Services

- **Media & Transfers (`media`):** [Jellyfin (DINOCINEMA)](apps/jellyfin), [DinoCinema Downloader](apps/downloader) (FastShare + Webshare, TMDB/CSFD catalog, auto-retry & Jellyfin import), [Samba SMB](apps/samba), [media-pod-cleanup](apps/media-maintenance).
- **Observability (`monitoring`):** `kube-prometheus-stack` (Prometheus, Alertmanager, Grafana with 8 dashboards), `smartctl-exporter`, `blackbox-exporter`, host NVIDIA GPU & PKI metric timers, and `smartd` scheduled disk self-tests.
- **GitOps & TLS (`argocd`, `cert-manager`):** Argo CD with Authelia OIDC + RBAC, Let's Encrypt DNS-01 (`*.dinolab.space`), and internal CA (`*.dinosaur.lan`).
- **DinoLab Integration:** Restricted SSH (`dinosaur-control`), Power Guard workload protection, and authenticated Prometheus telemetry endpoint — see [infrastructure/dinolab/README.md](infrastructure/dinolab/README.md).

---

## Repository Structure

```text
dinosaur-nas/
├── apps/               # Helm charts managed by Argo CD (downloader, jellyfin, samba, media-maintenance)
├── docs/               # Architecture documentation and Mermaid infrastructure diagrams
├── infrastructure/     # Argo CD, cert-manager, monitoring, NVIDIA, DinoLab, k3s, sysctl, smartd, systemd
├── make/               # Modular Makefile targets (argocd, cert-manager, dinolab, downloader, jellyfin-sso, monitoring)
├── pi-home/            # Git submodule (private) - Raspberry Pi control plane, DNS, Authelia SSO & DinoLab Hub
├── scripts/            # Storage lifecycle, DinoLab bootstrap/Power Guard, backup & bootstrap scripts
├── services/           # Custom application source code (DinoCinema Downloader backend & React frontend)
├── storage/            # mergerfs / fstab examples and Kubernetes PV/PVC Helm chart
├── Makefile            # Top-level operations CLI
└── versions.mk         # Pinned versions for K3s, Helm, drivers, charts, and Downloader
```

---

## Quick Operations

```bash
# Cluster overview
make help
make status

# Storage pool & disk lifecycle
make storage-disks
make storage-check-disk DEV=/dev/disk/by-id/<disk>
make storage-add-disk   DEV=/dev/disk/by-id/<disk>
make storage-remove-disk SLOT=3

# Downloader build, import & graceful deploy
make build-downloader
make import-downloader
make deploy-downloader-graceful

# Argo CD deployment & status
make deploy-argocd
make status-argocd

# Initialize private companion submodule (requires GitHub SSH access)
git submodule update --init
```

---

## Documentation

- [Infrastructure Architecture & Diagrams](docs/architecture.md)
- [DinoLab NAS Integration & Power Guard](infrastructure/dinolab/README.md)
- [Jellyfin (DINOCINEMA) Web Branding](apps/jellyfin/branding/README.md)
