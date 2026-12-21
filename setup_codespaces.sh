#!/usr/bin/env bash
# One-command environment for the ChaosAgent cluster experiments.
# Target: GitHub Codespaces (16 GB machine, Docker-in-Docker) OR any Ubuntu VM with
# Docker and >=16 GB RAM. NOT Google Colab (no Docker daemon -> kind/k3d/Chaos Mesh
# cannot run there).
#
#   bash setup_codespaces.sh
#
# Stands up: 3-node k3d cluster + Online Boutique + Chaos Mesh + Istio (for I3
# remediation) + k6 + Ollama (for the LLM agent). Then port-forwards the frontend.
set -euo pipefail
log(){ echo -e "\n=== $* ==="; }

command -v docker >/dev/null || { echo "ERROR: Docker not available. Use Codespaces or an Ubuntu VM, not Colab."; exit 1; }

log "Install CLIs (k3d, kubectl, helm, k6, istioctl)"
curl -s https://raw.githubusercontent.com/k3d-io/k3d/main/install.sh | bash
curl -sLO "https://dl.k8s.io/release/$(curl -sL https://dl.k8s.io/release/stable.txt)/bin/linux/amd64/kubectl"
chmod +x kubectl && sudo mv kubectl /usr/local/bin/
curl -s https://raw.githubusercontent.com/helm/helm/main/scripts/get-helm-3 | bash
sudo gpg -k >/dev/null 2>&1 || true
sudo apt-get update -y && sudo apt-get install -y gnupg
curl -s https://dl.k6.io/key.gpg | sudo gpg --dearmor -o /usr/share/keyrings/k6-archive-keyring.gpg
echo "deb [signed-by=/usr/share/keyrings/k6-archive-keyring.gpg] https://dl.k6.io/deb stable main" | sudo tee /etc/apt/sources.list.d/k6.list
sudo apt-get update -y && sudo apt-get install -y k6
curl -sL https://istio.io/downloadIstio | ISTIO_VERSION=1.23.0 sh - && sudo mv istio-*/bin/istioctl /usr/local/bin/

log "Create 3-node k3d cluster"
k3d cluster create ca --agents 2 --wait
kubectl cluster-info

log "Install metrics-server (for HPA / TOCTOU test)"
kubectl apply -f https://github.com/kubernetes-sigs/metrics-server/releases/latest/download/components.yaml
kubectl -n kube-system patch deployment metrics-server --type=json \
  -p='[{"op":"add","path":"/spec/template/spec/containers/0/args/-","value":"--kubelet-insecure-tls"}]' || true

log "Install Istio (for I3 circuit-breaker/timeout remediation)"
istioctl install --set profile=demo -y

log "Deploy Online Boutique into namespace 'boutique' (istio-injected)"
kubectl create namespace boutique --dry-run=client -o yaml | kubectl apply -f -
kubectl label namespace boutique istio-injection=enabled --overwrite
kubectl -n boutique apply -f https://raw.githubusercontent.com/GoogleCloudPlatform/microservices-demo/main/release/kubernetes-manifests.yaml
kubectl -n boutique rollout status deployment/frontend --timeout=300s

log "Install Chaos Mesh"
helm repo add chaos-mesh https://charts.chaos-mesh.org && helm repo update
helm install chaos-mesh chaos-mesh/chaos-mesh -n chaos-mesh --create-namespace \
  --set chaosDaemon.runtime=containerd --set chaosDaemon.socketPath=/run/k3s/containerd/containerd.sock --wait || \
  echo "WARN: adjust chaosDaemon socketPath for your runtime if the daemon fails to start."

log "Install Ollama + pull a small open model (for the LLM agent, E1)"
curl -fsSL https://ollama.com/install.sh | sh || echo "WARN: install Ollama manually if this fails."
(ollama serve &>/tmp/ollama.log &) ; sleep 5 ; ollama pull llama3.1:8b || echo "WARN: pull a model when ready."

log "Python env"
python3 -m venv .venv && . .venv/bin/activate && pip install -U pip -r requirements.txt

cat <<'EONEXT'

=== SETUP COMPLETE ===
In a second terminal, port-forward the frontend:
    kubectl -n boutique port-forward svc/frontend 8080:80
Then run the experiments:
    . .venv/bin/activate
    bash experiment/run_all_n20.sh
EONEXT
