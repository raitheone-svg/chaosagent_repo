#!/usr/bin/env bash
# One-shot Phase-2 bring-up on macOS (Apple Silicon) WITHOUT Docker Desktop.
# Uses Colima (free/OSS) as the Docker runtime for kind.
# Run in a NATIVE macOS Terminal (not through the Claude bridge):
#   bash setup_mac.sh
# Needs Homebrew. ~8 GB free RAM and ~15 GB disk for the cluster VM + images.
set -euo pipefail

echo "== 0. prerequisites =="
if ! command -v brew >/dev/null 2>&1; then
  echo "Homebrew not found. Install it first (one line, from https://brew.sh):"
  echo '  /bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"'
  exit 1
fi
echo "installing toolchain (colima docker kind kubectl helm k6)..."
brew install colima docker kind kubectl helm k6 || true

echo "== 1. start Colima (4 CPU / 8 GB / 40 GB) =="
colima status >/dev/null 2>&1 || colima start --cpu 4 --memory 8 --disk 40
docker version >/dev/null

echo "== 2. kind cluster =="
cat > /tmp/kind-chaosagent.yaml <<KINDCFG
kind: Cluster
apiVersion: kind.x-k8s.io/v1alpha4
nodes:
  - role: control-plane
  - role: worker
KINDCFG
kind get clusters 2>/dev/null | grep -q '^chaosagent$' || \
  kind create cluster --name chaosagent --config /tmp/kind-chaosagent.yaml
kubectl config use-context kind-chaosagent
for ns in boutique monitoring chaos-mesh; do kubectl get ns "$ns" >/dev/null 2>&1 || kubectl create ns "$ns"; done

echo "== 3. observability (Prometheus) =="
helm repo add prometheus-community https://prometheus-community.github.io/helm-charts >/dev/null 2>&1 || true
helm repo update >/dev/null
helm status kps -n monitoring >/dev/null 2>&1 || \
  helm install kps prometheus-community/kube-prometheus-stack -n monitoring --wait --timeout 10m

echo "== 4. Chaos Mesh =="
helm repo add chaos-mesh https://charts.chaos-mesh.org >/dev/null 2>&1 || true
helm repo update >/dev/null
helm status chaos-mesh -n chaos-mesh >/dev/null 2>&1 || \
  helm install chaos-mesh chaos-mesh/chaos-mesh -n chaos-mesh \
    --set chaosDaemon.runtime=containerd \
    --set chaosDaemon.socketPath=/run/containerd/containerd.sock --wait --timeout 10m

echo "== 5. testbed: Online Boutique =="
[ -d /tmp/online-boutique ] || git clone --depth 1 https://github.com/GoogleCloudPlatform/microservices-demo /tmp/online-boutique
kubectl -n boutique apply -f /tmp/online-boutique/release/kubernetes-manifests.yaml
kubectl -n boutique rollout status deploy/frontend --timeout=300s

echo "== 6. port-forwards (background) =="
pkill -f "port-forward.*9090:9090" 2>/dev/null || true
pkill -f "port-forward.*8080:80"   2>/dev/null || true
nohup kubectl -n monitoring port-forward svc/kps-kube-prometheus-stack-prometheus 9090:9090 >/tmp/pf-prom.log 2>&1 &
nohup kubectl -n boutique   port-forward svc/frontend 8080:80                       >/tmp/pf-fe.log   2>&1 &
sleep 5

echo "== 7. workload trace (offline-safe synthetic sample; swap for real Azure trace later) =="
python3 datasets/fetch_azure.py --synthetic-sample --out datasets/azure
python3 -I workloads/gen_k6.py datasets/azure/intensity.csv 300 workloads/surge.js

echo
echo "SETUP COMPLETE. Verify:"
echo "  kubectl get pods -A | grep -E 'boutique|monitoring|chaos-mesh'"
echo "  curl -s localhost:9090/-/ready && echo ' prometheus ok'"
echo "Then run the experiment:"
echo "  source .venv/bin/activate && ./run_real.sh boutique 20 40"
