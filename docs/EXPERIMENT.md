# Phase-2 real experiment — local setup (macOS)

Everything runs inside a local `kind` cluster; no cloud account needed. On an
Apple-silicon Mac, give Docker Desktop ≥8 GB RAM / 4 CPUs (Settings → Resources).

## 0. Tools

```bash
brew install kind kubectl helm k6 git
# Docker Desktop installed and running
```

## 1. Cluster + namespaces

```bash
cat > cluster-kind.yaml <<'YAML'
kind: Cluster
apiVersion: kind.x-k8s.io/v1alpha4
nodes: [ {role: control-plane}, {role: worker}, {role: worker} ]
YAML
kind create cluster --name chaosagent --config cluster-kind.yaml
kubectl create ns boutique dsb monitoring chaos-mesh
```

## 2. Observability

```bash
helm repo add prometheus-community https://prometheus-community.github.io/helm-charts
helm repo add open-telemetry https://open-telemetry.github.io/opentelemetry-helm-charts
helm repo update
helm install kps prometheus-community/kube-prometheus-stack -n monitoring --wait
helm install otel open-telemetry/opentelemetry-collector -n monitoring \
  --set mode=deployment --set image.repository=otel/opentelemetry-collector-contrib --wait
kubectl -n monitoring port-forward svc/kps-kube-prometheus-stack-prometheus 9090:9090 &
```

## 3. Chaos Mesh

```bash
helm repo add chaos-mesh https://charts.chaos-mesh.org && helm repo update
helm install chaos-mesh chaos-mesh/chaos-mesh -n chaos-mesh \
  --set chaosDaemon.runtime=containerd \
  --set chaosDaemon.socketPath=/run/containerd/containerd.sock --wait
kubectl get crd | grep chaos-mesh.org   # podchaos/networkchaos/stresschaos/iochaos
```

## 4. Testbed(s)

Online Boutique (Apache-2.0):
```bash
git clone https://github.com/GoogleCloudPlatform/microservices-demo ob
kubectl -n boutique apply -f ob/release/kubernetes-manifests.yaml
kubectl -n boutique rollout status deploy/frontend --timeout=300s
kubectl -n boutique port-forward svc/frontend 8080:80 &
```
DeathStarBench (Apache-2.0, needs more RAM):
```bash
git clone https://github.com/delimitrou/DeathStarBench dsb
helm install social-network dsb/socialNetwork/helm-chart/socialnetwork -n dsb --wait
kubectl -n dsb port-forward svc/nginx-thrift 8081:8080 &
```

## 5. Optional — healthcare testbed (FHIR/IoMT, no PHI)

Makes Invariant I5 a real safety case. HAPI FHIR + Postgres + Mosquitto + a CDS
service, seeded with Synthea synthetic patients; mark the FHIR/Postgres tier
`protected` in `agents/policy.yaml` (`protected_labels`). Full steps in the
project runbook doc.

## 6. Real workload trace

```bash
python3 datasets/fetch_azure.py --out datasets/azure       # CC-BY-4.0; see DATASET.md
python3 -I datasets/prep_trace.py --azure-invocations <invocations_per_function_md.*.csv> \
  --out datasets/azure/intensity.csv
python3 -I workloads/gen_k6.py datasets/azure/intensity.csv 300 workloads/surge.js
TARGET_URL=http://localhost:8080/ k6 run workloads/surge.js   # smoke-test the surge
```

## 7. Run the baselines

```bash
./run_real.sh boutique 20 40        # B1..B5, 20 reps, 40 cycles, namespace boutique
```
Each cycle: scrape Prometheus → orchestrator proposes a fault → critic gates →
Chaos Mesh applies → detect SLO breach → remediation agent proposes → critic
gates → scale/mitigate → measure TTD/TTR/p95/p99. Results land in
`results/real/<baseline>/`.

Adjust the PromQL metric names in `agents/telemetry.py` to match your exporter
(histogram `request_duration_seconds_bucket`, counter `requests_total`), and the
SLO thresholds in `agents/run.py` to your app.

## 8. Analyse

```bash
python3 analysis/analyze.py --results results/real --label REAL
python3 analysis/make_figures.py --results results/real --label REAL
```
Transcribe `results/real/analysis/` into the manuscript (see `docs/EVIDENCE.md`).
