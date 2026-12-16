#!/bin/sh
set -eu

export KUBECONFIG=/etc/rancher/k3s/k3s.yaml

# Počkaj kým nabehne K3s API a Argo Workflows CRD (max 2 min)
for _ in $(seq 1 24); do
  if kubectl -n argo get workflowtemplate dinolab-maintenance >/dev/null 2>&1; then
    break
  fi
  sleep 5
done

kubectl -n argo create -f - <<'YAML'
apiVersion: argoproj.io/v1alpha1
kind: Workflow
metadata:
  generateName: dinolab-boot-
  namespace: argo
spec:
  workflowTemplateRef:
    name: dinolab-maintenance
YAML
