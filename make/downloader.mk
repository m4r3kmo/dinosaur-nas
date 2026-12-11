# ---------------------------------------------------------------------------
# Dinosaur Downloader
# ---------------------------------------------------------------------------

DOWNLOADER_NAMESPACE := media
DOWNLOADER_RELEASE := dinosaur-downloader
DOWNLOADER_IMAGE := localhost/dinosaur-downloader:$(DOWNLOADER_VERSION)
DOWNLOADER_CONTEXT := ./services/downloader
DOWNLOADER_CHART := ./apps/downloader
DOWNLOADER_LOCAL_PORT ?= 18085

.PHONY: help-downloader
.PHONY: lint-downloader template-downloader
.PHONY: build-downloader import-downloader
.PHONY: deploy-downloader deploy-downloader-graceful update-downloader
.PHONY: deploy-downloader-test deploy-downloader-test-graceful
.PHONY: restart-downloader status-downloader
.PHONY: logs-downloader port-forward-downloader
.PHONY: check-downloader-idle check-downloader-image
.PHONY: check-downloader-new-version

# ---------------------------------------------------------------------------
# Help
# ---------------------------------------------------------------------------

help-downloader:
	@echo ""
	@echo "Dinosaur Downloader:"
	@echo "  make build-downloader        - Build container image"
	@echo "  make import-downloader       - Import image into K3s"
	@echo "  make lint-downloader         - Validate Helm chart"
	@echo "  make template-downloader     - Render Helm templates"
	@echo "  make deploy-downloader       - Deploy Downloader"
	@echo "  make deploy-downloader-graceful - Scale to 0 cleanly, deploy from main, resume"
	@echo "  make deploy-downloader-test-graceful - Scale to 0 cleanly, deploy test branch, resume"
	@echo "  make update-downloader       - Build, import and deploy"
	@echo "  make restart-downloader      - Restart Downloader"
	@echo "  make status-downloader       - Check deployment status"
	@echo "  make logs-downloader         - Follow application logs"
	@echo "  make port-forward-downloader - Access web interface"

# ---------------------------------------------------------------------------
# Container image
# ---------------------------------------------------------------------------

build-downloader:
	podman build \
		--tag "$(DOWNLOADER_IMAGE)" \
		--build-arg DOWNLOADER_VERSION="$(DOWNLOADER_VERSION)" \
		--file "$(DOWNLOADER_CONTEXT)/Dockerfile" \
		"$(DOWNLOADER_CONTEXT)"

import-downloader:
	@set -eu; \
	archive=$$(mktemp /tmp/dinosaur-downloader.XXXXXX.tar); \
	trap 'rm -f "$$archive"' EXIT; \
	podman save \
		--format oci-archive \
		--output "$$archive" \
		"$(DOWNLOADER_IMAGE)"; \
	sudo k3s ctr -n k8s.io images import "$$archive"
	$(MAKE) check-downloader-image

check-downloader-image:
	sudo k3s ctr -n k8s.io images list -q \
		| grep -Fx "$(DOWNLOADER_IMAGE)"

# ---------------------------------------------------------------------------
# Helm
# ---------------------------------------------------------------------------

lint-downloader:
	helm lint "$(DOWNLOADER_CHART)"

template-downloader:
	@helm template "$(DOWNLOADER_RELEASE)" \
		"$(DOWNLOADER_CHART)" \
		--namespace "$(DOWNLOADER_NAMESPACE)" \
		--set-string image.tag="$(DOWNLOADER_VERSION)"

deploy-downloader: storage-verify lint-downloader check-downloader-image check-downloader-idle
	git fetch origin main
	@set -eu; \
	revision=$$(git rev-parse FETCH_HEAD); \
	git diff --quiet "$$revision" -- apps/downloader services/downloader versions.mk || { \
		echo "ERROR: Downloader configuration or source differs from GitHub main."; \
		exit 1; \
	}; \
	manifest=$$(helm template "$(DOWNLOADER_RELEASE)" \
		"$(DOWNLOADER_CHART)" \
		--namespace "$(DOWNLOADER_NAMESPACE)" \
		--show-only templates/deployment.yaml); \
	image=$$(printf '%s\n' "$$manifest" | kubectl create \
		--dry-run=client -f - \
		-o jsonpath='{.spec.template.spec.containers[0].image}'); \
	test "$$image" = "$(DOWNLOADER_IMAGE)" || { \
		echo "ERROR: Downloader image version mismatch."; \
		exit 1; \
	}; \
	$(ARGOCD) app sync "$(DOWNLOADER_RELEASE)" --revision "$$revision"
	$(ARGOCD) app wait "$(DOWNLOADER_RELEASE)" --sync --health --timeout 300

# ---------------------------------------------------------------------------
# Update protection
# ---------------------------------------------------------------------------

check-downloader-idle:
	@set -eu; \
	replicas=$$(kubectl -n "$(DOWNLOADER_NAMESPACE)" get deployment "$(DOWNLOADER_RELEASE)" --ignore-not-found -o jsonpath='{.spec.replicas}'); \
	if [ -z "$$replicas" ] || [ "$$replicas" = "0" ]; then \
		echo "Downloader is not running"; \
	else \
		kubectl -n "$(DOWNLOADER_NAMESPACE)" exec deployment/"$(DOWNLOADER_RELEASE)" -- python -c 'import sqlite3,sys; db=sqlite3.connect("file:/state/downloads.db?mode=ro",uri=True); paused=db.execute("SELECT value FROM queue_settings WHERE key=?",("queue_paused",)).fetchone() if db.execute("SELECT 1 FROM sqlite_master WHERE type=? AND name=?",("table","queue_settings")).fetchone() else None; is_paused=bool(paused and paused[0]=="1"); active=db.execute("SELECT COUNT(*) FROM downloads WHERE status IN (?,?) OR (status=? AND import_status IN (?,?))",("running","pausing","completed","pending","scan_pending")).fetchone()[0]; queued=db.execute("SELECT COUNT(*) FROM downloads WHERE status=?",("queued",)).fetchone()[0]; sys.exit(f"Update blocked: {active} active transfers or pending imports") if active else (print(f"Downloader queue is paused and idle ({queued} queued held)") if is_paused else (sys.exit(f"Update blocked: {queued} queued jobs") if queued else print("Downloader is idle")))'; \
	fi

check-downloader-new-version:
	@set -eu; \
	current=$$(kubectl -n "$(DOWNLOADER_NAMESPACE)" get deployment "$(DOWNLOADER_RELEASE)" --ignore-not-found -o jsonpath='{.spec.template.spec.containers[0].image}'); \
	if [ "$$current" = "$(DOWNLOADER_IMAGE)" ]; then \
		echo "Image version is already deployed."; \
		echo "Increase DOWNLOADER_VERSION in versions.mk first."; \
		exit 1; \
	fi

# ---------------------------------------------------------------------------
# Lifecycle management
# ---------------------------------------------------------------------------

update-downloader:
	$(MAKE) check-downloader-new-version
	$(MAKE) check-downloader-idle
	$(MAKE) build-downloader
	$(MAKE) import-downloader
	$(MAKE) deploy-downloader

restart-downloader: check-downloader-idle
	kubectl -n "$(DOWNLOADER_NAMESPACE)" rollout restart \
		deployment/"$(DOWNLOADER_RELEASE)"
	kubectl -n "$(DOWNLOADER_NAMESPACE)" rollout status \
		deployment/"$(DOWNLOADER_RELEASE)" \
		--timeout=180s

status-downloader:
	kubectl -n "$(DOWNLOADER_NAMESPACE)" \
		get deployment,pods,svc \
		-l app="$(DOWNLOADER_RELEASE)" -o wide
	kubectl -n "$(DOWNLOADER_NAMESPACE)" \
		get pvc dinosaur-downloader-state dinosaur-media-pvc

logs-downloader:
	kubectl -n "$(DOWNLOADER_NAMESPACE)" logs \
		deployment/"$(DOWNLOADER_RELEASE)" \
		--tail=100 -f

port-forward-downloader:
	kubectl -n "$(DOWNLOADER_NAMESPACE)" port-forward \
		svc/"$(DOWNLOADER_RELEASE)" \
		$(DOWNLOADER_LOCAL_PORT):8085 \
		--address 127.0.0.1

deploy-downloader-graceful:
	kubectl -n "$(DOWNLOADER_NAMESPACE)" scale deployment/"$(DOWNLOADER_RELEASE)" --replicas=0
	kubectl -n "$(DOWNLOADER_NAMESPACE)" rollout status deployment/"$(DOWNLOADER_RELEASE)" --timeout=60s
	$(MAKE) deploy-downloader

deploy-downloader-test-graceful:
	kubectl -n "$(DOWNLOADER_NAMESPACE)" scale deployment/"$(DOWNLOADER_RELEASE)" --replicas=0
	kubectl -n "$(DOWNLOADER_NAMESPACE)" rollout status deployment/"$(DOWNLOADER_RELEASE)" --timeout=60s
	$(MAKE) deploy-downloader-test

# ---------------------------------------------------------------------------
# Feature branch test deployment
# ---------------------------------------------------------------------------

deploy-downloader-test: storage-verify lint-downloader check-downloader-image check-downloader-idle
	@set -eu; \
	branch=$$(git branch --show-current); \
	case "$$branch" in \
		feature/*) ;; \
		*) echo "ERROR: Test deployment requires a feature branch."; exit 1 ;; \
	esac; \
	case "$(DOWNLOADER_VERSION)" in \
		*-test|*-test.*) ;; \
		*) echo "ERROR: Test image version required."; exit 1 ;; \
	esac; \
	test -z "$$(git status --porcelain -- apps/downloader services/downloader versions.mk)" || { \
		echo "ERROR: Commit downloader changes first."; exit 1; \
	}; \
	git fetch origin "$$branch"; \
	revision=$$(git rev-parse FETCH_HEAD); \
	test "$$revision" = "$$(git rev-parse HEAD)" || { \
		echo "ERROR: Push feature branch first."; exit 1; \
	}; \
	kubectl -n argocd get application "$(DOWNLOADER_RELEASE)" -o json | \
		python3 -c 'import json,sys; p=json.load(sys.stdin)["spec"].get("syncPolicy") or {}; a=p.get("automated"); sys.exit("ERROR: Automated sync is enabled") if a is not None and a.get("enabled") is not False else None'; \
	manifest=$$(helm template "$(DOWNLOADER_RELEASE)" \
		"$(DOWNLOADER_CHART)" \
		--namespace "$(DOWNLOADER_NAMESPACE)" \
		--show-only templates/deployment.yaml); \
	image=$$(printf '%s\n' "$$manifest" | kubectl create \
		--dry-run=client -f - \
		-o jsonpath='{.spec.template.spec.containers[0].image}'); \
	test "$$image" = "$(DOWNLOADER_IMAGE)" || { \
		echo "ERROR: Test image version mismatch."; exit 1; \
	}; \
	echo "Deploying test revision $$revision"; \
	$(ARGOCD) app sync "$(DOWNLOADER_RELEASE)" --revision "$$revision"
	$(ARGOCD) app wait "$(DOWNLOADER_RELEASE)" --operation --health --timeout 300
	kubectl -n "$(DOWNLOADER_NAMESPACE)" rollout status \
		deployment/"$(DOWNLOADER_RELEASE)" --timeout=180s
