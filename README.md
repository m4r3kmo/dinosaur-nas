# Dinosaur NAS · DinoLab Compute & Media Node

Self-hosted, declarative Kubernetes (K3s) media and compute NAS (`192.168.100.50`) integrated with **PiHome / DinoLab** (`192.168.100.33`, linked as the `pi-home/` submodule) for always-on DNS, Tailscale WireGuard VPN, Single Sign-On & user directory (**Authelia** + **LLDAP**), secrets management (**DinoBao**), password vault (**DinoVault**), and guarded power management (**DinoLab Hub**).

![Dinosaur NAS & DinoLab Infrastructure Architecture](docs/infrastructure-diagram.svg)

For full architecture tables, sequence diagrams (DNS/TLS, Authelia SSO, Tailscale VPN, mergerfs storage pool, Power Guard, DinoBao/ESO secrets, observability, DinoFlow, and GitOps), see **[docs/architecture.md](docs/architecture.md)**.

---

## Hardware & Platform

| Component | Specification |
| --- | --- |
| **Motherboard / CPU** | ASUS X99-E WS/USB 3.1 · Intel Xeon E5-2650 v4 (24 threads) |
| **Memory** | 32 GB DDR4 ECC |
| **GPU** | NVIDIA GTX 1050 Ti (NVENC/NVDEC hardware transcoding via NVIDIA Container Toolkit · CUDA `<13.0` guard) |
| **Storage Pool** | 240 GB OS SSD (`/dev/sda`) + 2× 2 TB WD Red + 1× 4 TB WD Red Plus CMR (`ext4`) pooled via `mergerfs` (`epmfs`, ~7.2 TiB) at `/mnt/storage` (expandable Icy Dock bays) |
| **Network** | Wired Ethernet (`enp15s0`, `192.168.100.50`) · TP-Link Archer TX55E · Remote LAN & SMB access via PiHome Tailscale (`100.102.18.34`) |
| **OS & Cluster** | Debian 13 (`trixie`) · K3s `v1.37.2+k3s1` · Helm · Argo CD `v3.6.3` · Argo Workflows `v4.1.7` |
| **Companion Control Plane** | Raspberry Pi 4B (`192.168.100.33`, `pi-home/` submodule) running Pi-hole, Stubby DoT, Authelia SSO, LLDAP, Certbot, Tailscale, DinoLab Hub `v0.4.17`, DinoVault, and DinoBao |

---

## Deployment, CI/CD & Automation Lifecycle

![DinoLab Deployment, CI/CD & Automation Lifecycle](docs/deployment-pipeline.svg)

### 1. Fully Automated Build → Private GHCR → Argo CD Deploy

Custom container images (`services/downloader` and `services/jellyfin-sso`) are delivered end-to-end without manual builds or image imports on the NAS:

1. **Code Push (`main`):** Changes under `services/downloader/**` or `services/jellyfin-sso/**` trigger `.github/workflows/images.yml` (alongside `.github/workflows/ci.yaml` lint/schema/gitleaks checks).
2. **Build & Push to Private GHCR:** GitHub Actions builds `linux/amd64` images with Buildx GHA cache and publishes immutable `sha-<7chars>` + `:latest` tags to private GHCR (`ghcr.io/m4r3kmo/dinosaur-downloader`, `ghcr.io/m4r3kmo/dinolab-jellyfin-sso`).
3. **Automatic GitOps Tag Bump:** The workflow updates `apps/downloader/values.yaml` / `apps/jellyfin/values.yaml` with the new `sha-<7chars>` tag and pushes a `[skip ci]` commit back to `main`.
4. **Argo CD Auto-Sync:** Argo CD reconciles within ~3 minutes, pulls the private image via `media/ghcr-pull-secret` (synced from DinoBao), and performs a rolling update. Instant rollback is a single `git revert`.

### 2. GitOps Cluster Management (Argo CD)

**13 declarative Applications** live under `infrastructure/argocd/applications/`:

- **6 Auto-Synced Applications** (`prune: false`, `selfHeal: true`):
  `dinosaur-downloader`, `jellyfin`, `samba`, `media-maintenance`, `dinobao-secrets`, `argo-workflows-config`.
- **7 Multi-Source Upstream Helm Charts** (`ServerSideApply=true`, manual Sync gate for safe CRD inspection):
  `argo-workflows`, `external-secrets`, `cert-manager`, `nvidia-device-plugin`, `monitoring` (`kube-prometheus-stack`), `blackbox-exporter`, `smartctl-exporter`.

### 3. Dependency Automation (Mend Renovate)

`renovate.json` tracks upstream Helm charts in Argo CD, Kubernetes manifests (`argo-workflows/`, `external-secrets/`, `infrastructure/`), Dockerfiles, Python/Node packages, and GitHub Actions:
- Managed via the Renovate **Dependency Dashboard** with a 3-day stability period (`minimumReleaseAge`).
- Pins `nvidia/cuda < 13.0.0` to protect Pascal GTX 1050 Ti GPU transcoding.

### 4. Centralized Secrets Management (DinoBao + ESO v1)

No credentials, API keys, or registry tokens are stored in Git:
- Secrets are stored in **DinoBao** (OpenBao `v2.7.3` KV v2 + Raft on PiHome, `https://secrets.dinolab.space`) under `secret/dinosaur/<namespace>/<name>`.
- **External Secrets Operator (`external-secrets.io/v1`)** authenticates via read-only AppRole (`dinosaur-eso`) and synchronizes **15 Kubernetes Secrets** every 5 minutes (`external-secrets/dinobao-sync.yaml`), including OIDC, Cloudflare DNS-01, Webshare/FastShare/TMDB/CZDB, Samba, Grafana, and `media/ghcr-pull-secret`.

### 5. Boot-Triggered Maintenance Pipeline (DinoFlow / Argo Workflows)

Because Dinosaur NAS runs on-demand via DinoLab Hub Wake-on-LAN:
- `dinosaur-boot-pipeline.service` waits for K3s readiness at boot and triggers the `dinolab-maintenance` WorkflowTemplate (`https://workflows.dinolab.space`).
- A **20-hour cooldown gate** prevents redundant runs across rapid reboots.
- Three parallel audits validate **SMART disk health** (`sda–sdd`), **K8s Pods / 15 ExternalSecrets / TLS expiry**, and **PiHome & Vault health** (DinoBao seal state, DinoVault, Hub, Authelia).

---

## Core Services

| Namespace | Services | Access / Details |
| --- | --- | --- |
| `media` | **DinoPlay** ([Jellyfin](apps/jellyfin) + `dinolab-jellyfin-sso`), **DinoCinema** ([Downloader](apps/downloader) `v0.8.6` + Availability & ČSFD CronJobs), **[Samba SMB](apps/samba)**, [media-pod-cleanup](apps/media-maintenance) | `https://jellyfin.dinolab.space`, `https://download.dinolab.space` (`media-access` OIDC), `smb://192.168.100.50/media` (shared `dinosaur-media-pvc`, LAN & Tailscale) |
| `argocd` | **Argo CD** (`v3.6.3`) | `https://argocd.dinolab.space` (Authelia OIDC + RBAC) |
| `argo` | **DinoFlow** (Argo Workflows `v4.1.7`) | `https://workflows.dinolab.space` (Authelia ForwardAuth) |
| `external-secrets` | **External Secrets Operator** (`v2.15.0`) | `ClusterSecretStore/dinobao` → 15 synced secrets |
| `monitoring` | `kube-prometheus-stack`, Grafana (8 dashboards), `smartctl-exporter`, `blackbox-exporter`, host GPU & PKI collectors, `smartd` | `https://grafana.dinolab.space`, `https://prometheus.dinolab.space`, `https://alertmanager.dinolab.space` |
| `cert-manager` | **cert-manager** (`v1.21.3`) | Let's Encrypt DNS-01 (`*.dinolab.space`) + internal `dinosaur-ca` (`*.dinosaur.lan`) |
| `gpu-system` | **NVIDIA Device Plugin** (`v0.20.2`) | Exposes `nvidia.com/gpu: 1` (GTX 1050 Ti) |

---

## Repository Structure

```text
dinosaur-nas/
├── .github/workflows/  # CI validation (ci.yaml) & automated GHCR build + tag bump (images.yml)
├── apps/               # Helm charts managed by Argo CD (downloader, jellyfin, samba, media-maintenance)
├── argo-workflows/     # DinoFlow maintenance DAG, RBAC, IngressRoute & systemd boot trigger
├── docs/               # Cloud-reference SVG diagrams & detailed architecture documentation
├── external-secrets/   # ClusterSecretStore/dinobao & 15 ExternalSecret sync definitions
├── infrastructure/     # Argo CD Applications, cert-manager, monitoring, NVIDIA, DinoLab, k3s, sysctl, smartd, systemd
├── make/               # Modular Makefile targets (argocd, cert-manager, dinolab, downloader, jellyfin-sso, monitoring)
├── pi-home/            # Git submodule (private) — Raspberry Pi 24/7 control plane, VPN, SSO & Vaults
├── scripts/            # Storage lifecycle, DinoLab bootstrap/Power Guard, backup & bootstrap scripts
├── services/           # Custom application source code (DinoCinema Downloader & Jellyfin SSO plugin)
├── storage/            # mergerfs / fstab examples and Kubernetes PV/PVC Helm chart
├── renovate.json       # Mend Renovate configuration (Argo CD Helm, K8s, Docker, CUDA <13 guard)
├── Makefile            # Top-level operations CLI
└── versions.mk         # Pinned versions for K3s, Helm, drivers, charts, and Downloader
```

---

## Quick Operations

```bash
# Cluster, GitOps, Secrets & Workflows overview
make help
make sync-status
make status
kubectl get applications -n argocd
kubectl get externalsecrets -A
kubectl get workflows -n argo

# Trigger DinoFlow maintenance audit manually (bypasses 20h cooldown)
kubectl -n argo create -f - <<'YAML'
apiVersion: argoproj.io/v1alpha1
kind: Workflow
metadata:
  generateName: dinolab-manual-
  namespace: argo
spec:
  workflowTemplateRef:
    name: dinolab-maintenance
  arguments:
    parameters:
      - name: force
        value: "true"
YAML

# Storage pool & disk lifecycle
make storage-disks
make storage-check-disk DEV=/dev/disk/by-id/<disk>
make storage-add-disk   DEV=/dev/disk/by-id/<disk>
make storage-remove-disk SLOT=3

# Initialize or update private companion submodule (requires GitHub SSH access)
git submodule update --init
git submodule update --remote pi-home
```

---

## Documentation

- [Infrastructure Architecture & Detailed Flows](docs/architecture.md)
- [PiHome Control Plane & Edge Documentation](pi-home/README.md)
- [DinoLab NAS Integration & Power Guard](infrastructure/dinolab/README.md)
- [Jellyfin (DinoPlay) Web Branding](apps/jellyfin/branding/README.md)
