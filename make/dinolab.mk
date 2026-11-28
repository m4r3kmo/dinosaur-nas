DINOLAB_TELEMETRY_MANIFEST := infrastructure/monitoring/dinolab-telemetry.yaml
DINOLAB_TELEMETRY_NAMESPACE := monitoring
DINOLAB_PROMETHEUS_HOST ?= prometheus.dinolab.space
DINOLAB_NAS_IP ?= 192.168.100.50
DINOLAB_PUBLIC_KEY ?=

.PHONY: help-dinolab
.PHONY: validate-dinolab-telemetry deploy-dinolab-telemetry
.PHONY: status-dinolab-telemetry test-dinolab-telemetry
.PHONY: bootstrap-dinolab validate-dinolab
.PHONY: status-dinolab test-dinolab

help-dinolab:
	@echo ""
	@echo "DinoLab integration:"
	@echo "  make bootstrap-dinolab          - Install restricted SSH configuration"
	@echo "  make validate-dinolab           - Validate DinoLab configuration"
	@echo "  make status-dinolab             - Show integration status"
	@echo "  make test-dinolab               - Run safe integration tests"
	@echo "  make validate-dinolab-telemetry - Validate telemetry manifests"
	@echo "  make deploy-dinolab-telemetry   - Deploy telemetry endpoint"
	@echo "  make status-dinolab-telemetry   - Show telemetry resources"
	@echo "  make test-dinolab-telemetry     - Verify HTTPS and authentication"

validate-dinolab-telemetry:
	kubectl apply --dry-run=server -f "$(DINOLAB_TELEMETRY_MANIFEST)"

deploy-dinolab-telemetry: validate-dinolab-telemetry
	kubectl -n "$(DINOLAB_TELEMETRY_NAMESPACE)" get secret \
		dinolab-hub-auth dinolab-monitoring-tls
	kubectl -n "$(DINOLAB_TELEMETRY_NAMESPACE)" get svc \
		dinosaur-monitoring-prometheus
	kubectl apply -f "$(DINOLAB_TELEMETRY_MANIFEST)"

status-dinolab-telemetry:
	kubectl -n "$(DINOLAB_TELEMETRY_NAMESPACE)" get ingressroute dinolab-telemetry
	kubectl -n "$(DINOLAB_TELEMETRY_NAMESPACE)" get middleware \
		dinolab-hub-auth dinolab-query-path
	kubectl -n "$(DINOLAB_TELEMETRY_NAMESPACE)" get secret \
		dinolab-hub-auth dinolab-monitoring-tls

test-dinolab-telemetry:
	@set -eu; \
	code=$$(curl -sS --noproxy '*' --max-time 10 \
		--resolve "$(DINOLAB_PROMETHEUS_HOST):443:$(DINOLAB_NAS_IP)" \
		-o /dev/null -w '%{http_code}' \
		"https://$(DINOLAB_PROMETHEUS_HOST)/dinolab-api/query?query=vector%281%29"); \
	test "$$code" = "401"; \
	echo "PASS: DinoLab telemetry HTTPS and authentication"

validate-dinolab: validate-dinolab-telemetry
	bash -n scripts/dinolab/bootstrap.sh
	bash -n scripts/dinolab/dinosaur-control
	python3 -c 'import ast,pathlib; ast.parse(pathlib.Path("scripts/dinolab/dinosaur-power-guard").read_text())'
	sudo visudo -cf infrastructure/dinolab/dinosaur-control.sudoers

bootstrap-dinolab: validate-dinolab
	sudo bash scripts/dinolab/bootstrap.sh "$(DINOLAB_PUBLIC_KEY)"

status-dinolab: status-dinolab-telemetry
	getent passwd dinosaur-control
	sudo passwd -S dinosaur-control
	sudo -l -U dinosaur-control
	sudo stat -c '%a %U:%G %n' \
		/usr/local/bin/dinosaur-control \
		/usr/local/sbin/dinosaur-power-guard \
		/etc/sudoers.d/dinosaur-control \
		/home/dinosaur-control \
		/home/dinosaur-control/.ssh \
		/home/dinosaur-control/.ssh/authorized_keys
	systemctl is-active ssh

test-dinolab: test-dinolab-telemetry
	sudo cmp scripts/dinolab/dinosaur-control /usr/local/bin/dinosaur-control
	sudo cmp scripts/dinolab/dinosaur-power-guard /usr/local/sbin/dinosaur-power-guard
	sudo cmp infrastructure/dinolab/dinosaur-control.sudoers /etc/sudoers.d/dinosaur-control
	sudo -u dinosaur-control env SSH_ORIGINAL_COMMAND=status \
		/usr/local/bin/dinosaur-control
	@set -eu; \
	rc=0; \
	sudo -u dinosaur-control env SSH_ORIGINAL_COMMAND=invalid \
		/usr/local/bin/dinosaur-control || rc=$$?; \
	test "$$rc" = 126; \
	echo "PASS: Unauthorized command rejected"
	@set -eu; \
	rc=0; \
	sudo -u dinosaur-control env SSH_ORIGINAL_COMMAND=check \
		/usr/local/bin/dinosaur-control || rc=$$?; \
	case "$$rc" in \
		0) echo "PASS: Power Guard - NAS idle" ;; \
		3) echo "PASS: Power Guard - NAS busy, shutdown blocked" ;; \
		*) echo "FAIL: Power Guard health check"; exit 1 ;; \
	esac
