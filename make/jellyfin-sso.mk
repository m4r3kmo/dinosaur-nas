JELLYFIN_SSO_VERSION := 5.1.1
JELLYFIN_SSO_IMAGE := localhost/dinolab-jellyfin-sso:$(JELLYFIN_SSO_VERSION)

.PHONY: build-jellyfin-sso import-jellyfin-sso
.PHONY: check-jellyfin-sso-image

build-jellyfin-sso: ## Build Jellyfin SSO plugin image
	podman build \
		-t "$(JELLYFIN_SSO_IMAGE)" \
		services/jellyfin-sso

import-jellyfin-sso: ## Import Jellyfin SSO image into K3s
	@set -eu; \
	archive=$$(mktemp /tmp/jellyfin-sso.XXXXXX.tar); \
	trap 'rm -f "$$archive"' EXIT; \
	podman save --format oci-archive \
		-o "$$archive" "$(JELLYFIN_SSO_IMAGE)"; \
	sudo k3s ctr -n k8s.io images import "$$archive"
	$(MAKE) check-jellyfin-sso-image

check-jellyfin-sso-image: ## Verify SSO image availability
	sudo k3s ctr -n k8s.io images list -q \
		| grep -Fx "$(JELLYFIN_SSO_IMAGE)"

.PHONY: backup-jellyfin

backup-jellyfin: ## Backup Jellyfin persistent configuration
	bash scripts/backup-jellyfin.sh
