#!/usr/bin/env bash
# Unified DinoLab GitOps, ExternalSecrets, Certificates, DinoFlow & PiHome status overview.
set -euo pipefail

python3 - <<'PY'
import json
import subprocess
import sys
import urllib.error
import urllib.request
from datetime import datetime, timezone

GREEN = "\033[32m"
YELLOW = "\033[33m"
RED = "\033[31m"
CYAN = "\033[36m"
BOLD = "\033[1m"
DIM = "\033[2m"
RESET = "\033[0m"

if not sys.stdout.isatty():
    GREEN = YELLOW = RED = CYAN = BOLD = DIM = RESET = ""


def badge(level):
    if level == "OK":
        return f"{GREEN}[OK]  {RESET}"
    if level == "WARN":
        return f"{YELLOW}[WARN]{RESET}"
    return f"{RED}[FAIL]{RESET}"


def kget(*args):
    out = subprocess.check_output(
        ["kubectl", *args, "-o", "json"],
        stderr=subprocess.DEVNULL,
        text=True,
        timeout=15,
    )
    return json.loads(out)


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def http_check(url, expect_json=False, follow_redirects=True):
    opener = (
        urllib.request.build_opener()
        if follow_redirects
        else urllib.request.build_opener(NoRedirect())
    )
    req = urllib.request.Request(url, headers={"User-Agent": "DinoLab-SyncStatus/1.0"})
    try:
        with opener.open(req, timeout=5) as resp:
            body = resp.read(32768).decode("utf-8", errors="replace")
            return resp.status, (json.loads(body) if expect_json else body)
    except urllib.error.HTTPError as exc:
        body = exc.read(4096).decode("utf-8", errors="replace")
        return exc.code, body
    except Exception as exc:
        return None, str(exc)


warnings = []
failures = []

print(f"{BOLD}{CYAN}=== DINOLAB GLOBAL SYNC & HEALTH STATUS ==={RESET}")
print(f"{DIM}Checked at {datetime.now().astimezone().strftime('%Y-%m-%d %H:%M:%S %Z')}{RESET}\n")

# ---------------------------------------------------------------------------
# 1. Argo CD Applications
# ---------------------------------------------------------------------------
print(f"{BOLD}1. Argo CD Applications (Dinosaur NAS){RESET}")
try:
    apps = kget("get", "applications.argoproj.io", "-n", "argocd").get("items", [])
    apps.sort(key=lambda a: a["metadata"]["name"])
    synced = healthy = 0
    for app in apps:
        name = app["metadata"]["name"]
        sync_s = app.get("status", {}).get("sync", {}).get("status", "Unknown")
        health_s = app.get("status", {}).get("health", {}).get("status", "Unknown")
        auto = bool(app.get("spec", {}).get("syncPolicy", {}).get("automated"))
        mode = "auto" if auto else "manual"
        if sync_s == "Synced":
            synced += 1
        if health_s == "Healthy":
            healthy += 1

        if health_s not in ("Healthy", "Progressing"):
            lvl = "FAIL"
            failures.append(f"Argo CD {name}: {health_s}/{sync_s}")
        elif sync_s != "Synced":
            lvl = "WARN"
            warnings.append(f"Argo CD {name}: {sync_s} ({mode} sync)")
        else:
            lvl = "OK"

        print(f"  {badge(lvl)} {name:<24} sync={sync_s:<10} health={health_s:<11} ({mode})")
    print(f"  {DIM}Summary: {synced}/{len(apps)} Synced, {healthy}/{len(apps)} Healthy{RESET}\n")
except Exception as exc:
    failures.append(f"Argo CD query failed: {exc}")
    print(f"  {badge('FAIL')} Unable to query Argo CD applications: {exc}\n")

# ---------------------------------------------------------------------------
# 2. ClusterSecretStore & ExternalSecrets
# ---------------------------------------------------------------------------
print(f"{BOLD}2. Secrets Sync (DinoBao -> ESO v1){RESET}")
try:
    stores = kget("get", "clustersecretstores.external-secrets.io").get("items", [])
    for store in stores:
        sname = store["metadata"]["name"]
        conds = {c["type"]: c for c in store.get("status", {}).get("conditions", [])}
        ready = conds.get("Ready", {}).get("status") == "True"
        reason = conds.get("Ready", {}).get("reason", "Unknown")
        if ready:
            print(f"  {badge('OK')} ClusterSecretStore/{sname:<18} Ready ({reason})")
        else:
            failures.append(f"ClusterSecretStore/{sname}: {reason}")
            print(f"  {badge('FAIL')} ClusterSecretStore/{sname:<18} NotReady ({reason})")

    es_items = kget("get", "externalsecrets.external-secrets.io", "-A").get("items", [])
    es_ready = 0
    bad_es = []
    for item in sorted(es_items, key=lambda x: (x["metadata"]["namespace"], x["metadata"]["name"])):
        ns = item["metadata"]["namespace"]
        name = item["metadata"]["name"]
        conds = {c["type"]: c for c in item.get("status", {}).get("conditions", [])}
        if conds.get("Ready", {}).get("status") == "True":
            es_ready += 1
        else:
            reason = conds.get("Ready", {}).get("reason", "Unknown")
            bad_es.append((f"{ns}/{name}", reason))

    if not bad_es:
        print(f"  {badge('OK')} ExternalSecrets: {es_ready}/{len(es_items)} SecretSynced\n")
    else:
        print(f"  {badge('FAIL')} ExternalSecrets: {es_ready}/{len(es_items)} SecretSynced")
        for full_name, reason in bad_es:
            failures.append(f"ExternalSecret {full_name}: {reason}")
            print(f"      - {full_name} ({reason})")
        print()
except Exception as exc:
    failures.append(f"ExternalSecrets query failed: {exc}")
    print(f"  {badge('FAIL')} Unable to query ExternalSecrets: {exc}\n")

# ---------------------------------------------------------------------------
# 3. TLS Certificates
# ---------------------------------------------------------------------------
print(f"{BOLD}3. TLS Certificates (cert-manager){RESET}")
try:
    certs = kget("get", "certificates.cert-manager.io", "-A").get("items", [])
    now = datetime.now(timezone.utc)
    for item in sorted(certs, key=lambda x: (x["metadata"]["namespace"], x["metadata"]["name"])):
        ns = item["metadata"]["namespace"]
        name = item["metadata"]["name"]
        conds = {c["type"]: c for c in item.get("status", {}).get("conditions", [])}
        ready = conds.get("Ready", {}).get("status") == "True"
        not_after = item.get("status", {}).get("notAfter")
        days = None
        if not_after:
            days = (datetime.fromisoformat(not_after.replace("Z", "+00:00")) - now).days
        if not ready or (days is not None and days < 14):
            lvl = "FAIL" if not ready else "WARN"
            (failures if lvl == "FAIL" else warnings).append(f"Cert {ns}/{name} ready={ready} days={days}")
        else:
            lvl = "OK"
        full_cert = f"{ns}/{name}"
        print(f"  {badge(lvl)} {full_cert:<36} ready={str(ready):<5} expires_in={days}d")
    print()
except Exception as exc:
    warnings.append(f"Certificates query failed: {exc}")
    print(f"  {badge('WARN')} Unable to query Certificates: {exc}\n")

# ---------------------------------------------------------------------------
# 4. Unhealthy Pods (excluding Argo Workflow pods)
# ---------------------------------------------------------------------------
print(f"{BOLD}4. Cluster Pods & DinoFlow{RESET}")
try:
    pods = kget("get", "pods", "-A").get("items", [])
    bad_pods = []
    for p in pods:
        labels = p.get("metadata", {}).get("labels", {})
        if "workflows.argoproj.io/workflow" in labels:
            continue
        phase = p.get("status", {}).get("phase")
        if phase not in ("Running", "Succeeded"):
            bad_pods.append(f"{p['metadata']['namespace']}/{p['metadata']['name']} ({phase})")
    if not bad_pods:
        print(f"  {badge('OK')} All cluster pods healthy")
    else:
        print(f"  {badge('WARN')} Unhealthy pods ({len(bad_pods)}):")
        for bp in bad_pods:
            warnings.append(f"Pod {bp}")
            print(f"      - {bp}")

    wfs = kget("get", "workflows.argoproj.io", "-n", "argo").get("items", [])
    wfs.sort(key=lambda w: w.get("metadata", {}).get("creationTimestamp", ""), reverse=True)
    for wf in wfs[:3]:
        wname = wf["metadata"]["name"]
        phase = wf.get("status", {}).get("phase", "Unknown")
        started = wf.get("status", {}).get("startedAt", "?")
        lvl = "OK" if phase == "Succeeded" else ("WARN" if phase == "Running" else "WARN")
        print(f"  {badge(lvl)} DinoFlow {wname:<26} phase={phase:<10} started={started}")
    print()
except Exception as exc:
    warnings.append(f"Pods/DinoFlow query failed: {exc}")
    print(f"  {badge('WARN')} Unable to query Pods/DinoFlow: {exc}\n")

# ---------------------------------------------------------------------------
# 5. PiHome Control Plane & Vaults
# ---------------------------------------------------------------------------
print(f"{BOLD}5. PiHome Control Plane (192.168.100.33){RESET}")

code, bao = http_check(
    "https://secrets.dinolab.space/v1/sys/health?standbyok=true&sealedcode=200&uninitcode=200",
    expect_json=True,
)
if code == 200 and isinstance(bao, dict):
    sealed = bao.get("sealed")
    init = bao.get("initialized")
    ver = bao.get("version", "?")
    if init and not sealed:
        print(f"  {badge('OK')} {'DinoBao (OpenBao)':<22} v{ver} (unsealed, active)")
    else:
        failures.append(f"DinoBao sealed={sealed} initialized={init}")
        print(f"  {badge('FAIL')} {'DinoBao (OpenBao)':<22} v{ver} (SEALED={sealed}, init={init})")
else:
    failures.append(f"DinoBao unreachable ({code})")
    print(f"  {badge('FAIL')} {'DinoBao (OpenBao)':<22} unreachable ({code})")

code, auth = http_check("https://auth.dinolab.space/api/health", expect_json=True)
if code == 200 and isinstance(auth, dict) and auth.get("status") == "OK":
    print(f"  {badge('OK')} {'Authelia SSO':<22} OK")
else:
    failures.append(f"Authelia unhealthy ({code})")
    print(f"  {badge('FAIL')} {'Authelia SSO':<22} HTTP {code}")

code, hub = http_check("https://dinolab.space/healthz", expect_json=True)
if code == 200 and isinstance(hub, dict) and hub.get("status") == "ok":
    print(f"  {badge('OK')} {'DinoLab Hub':<22} v{hub.get('version', '?')} (ok)")
else:
    failures.append(f"DinoLab Hub unhealthy ({code})")
    print(f"  {badge('FAIL')} {'DinoLab Hub':<22} HTTP {code}")

code, _ = http_check("https://vault.dinolab.space/alive")
if code == 200:
    print(f"  {badge('OK')} {'DinoVault':<22} alive (HTTP 200)")
else:
    failures.append(f"DinoVault unhealthy ({code})")
    print(f"  {badge('FAIL')} {'DinoVault':<22} HTTP {code}")

code, _ = http_check("https://users.dinolab.space/", follow_redirects=False)
if code in (302, 401):
    print(f"  {badge('OK')} {'LLDAP Directory':<22} SSO protected (HTTP {code})")
else:
    warnings.append(f"LLDAP unexpected HTTP {code}")
    print(f"  {badge('WARN')} {'LLDAP Directory':<22} HTTP {code}")

# ---------------------------------------------------------------------------
# Summary
# ---------------------------------------------------------------------------
print()
if not failures and not warnings:
    print(f"{GREEN}{BOLD}VERDICT: ALL SYNCED & HEALTHY{RESET}")
elif not failures:
    print(f"{YELLOW}{BOLD}VERDICT: HEALTHY WITH {len(warnings)} NOTICE(S){RESET}")
    for w in warnings:
        print(f"  {YELLOW}!{RESET} {w}")
else:
    print(f"{RED}{BOLD}VERDICT: {len(failures)} ISSUE(S), {len(warnings)} NOTICE(S){RESET}")
    for f in failures:
        print(f"  {RED}✗{RESET} {f}")
    for w in warnings:
        print(f"  {YELLOW}!{RESET} {w}")
PY
