# secure-two-tier-k8s

**Secure Deployment of Two-Tier Architecture on Kubernetes with Secrets**

A Flask + MySQL expense tracker running on a 3-node KIND cluster on one AWS EC2 instance. Credentials live in Kubernetes Secrets, MySQL data on a PersistentVolumeClaim, and Flask has readiness/liveness probes plus a Horizontal Pod Autoscaler.

![Expense Tracker running on the cluster](docs/images/07-expense-tracker-app.png)

## Use case and objectives

A fintech startup needs a PoC on AWS that shows scalability, high availability and security at low cost.

| Objective | Implementation |
| --- | --- |
| Cost-effectiveness | KIND on a single EC2 instance instead of EKS |
| Rapid deployment | `deploy.sh` for the first deploy; GitHub Actions workflow for build, push and rollout |
| Security | Credentials in Kubernetes Secrets, MySQL reachable only inside the cluster, non-root Flask container |
| Scalability and monitoring | HPA (2 to 5 pods at 60% CPU), readiness and liveness probes on both tiers |
| Persistence | MySQL data on a 2 Gi PVC |

## Architecture

```mermaid
flowchart TB
  U["Browser<br/>http://EC2_PUBLIC_IP:30007"]
  DH["Docker Hub<br/>DOCKERHUB_USER/flask-two-tier"]
  subgraph EC2["AWS EC2 - t2.medium - Ubuntu - Docker"]
    subgraph KIND["KIND cluster two-tier-cluster - 1 control-plane + 2 workers"]
      subgraph NF["Namespace flask-app"]
        FS["Service flask-service<br/>NodePort 30007 to 5000"]
        FD["Deployment flask-deployment<br/>2 Flask pods, readiness + liveness"]
        FSEC["Secret flask-db-secret"]
        HPA["HPA flask-hpa<br/>2 to 5 pods at 60% CPU"]
        FS --> FD
        FSEC -. env .-> FD
        HPA -. scales .-> FD
      end
      subgraph NM["Namespace mysql-db"]
        MS["Service mysql-service<br/>ClusterIP 3306"]
        MD["Deployment mysql-deployment<br/>1 MySQL pod"]
        MSEC["Secret mysql-secret"]
        PVC[("PVC mysql-pvc<br/>2 Gi")]
        MS --> MD
        MSEC -. env .-> MD
        PVC --- MD
      end
      FD -->|"3306"| MS
    end
  end
  U -->|"NodePort 30007"| FS
  DH -. pull image .-> FD
```

Host port 30007 is mapped from EC2 into the KIND control-plane container; the NodePort Service spreads requests over the Flask pods. Flask reaches MySQL through `mysql-service` on 3306. (PNG copy: [docs/diagrams/architecture.png](docs/diagrams/architecture.png))

## Repository layout

```
two-tier-app/            Flask app: app.py, templates/, Dockerfile, requirements.txt
k8s-manifests/
  kind-config.yaml       1 control-plane + 2 workers, host ports 80, 443, 30007
  namespaces/            flask-app.yaml, mysql-db.yaml
  mysql-db/              secret, pvc, deployment, service
  flask-app/             secret, deployment, service, hpa
.github/workflows/       ci-cd.yml (build, push, deploy over SSH)
deploy.sh                applies every manifest in the right order
docs/
  images/                screenshots from the real run
  diagrams/              Mermaid sources and PNG exports
```

Application endpoints: `/` UI, `/add`, `/delete/<id>`, `/api/transactions`, `/healthz` (liveness), `/ready` (readiness, checks MySQL), `/burn?seconds=N` (CPU load for the HPA demo).

## Step-by-step

### 1. EC2 instance

Ubuntu, t2.medium (2 vCPU, 4 GB). Security group inbound: SSH 22 and Custom TCP 30007. Keep 3306 closed.

```bash
ssh -i secure-two-tier-k8s.pem ubuntu@<EC2_PUBLIC_IP>
```

### 2. Install Docker, kubectl and KIND

```bash
sudo apt update && sudo apt upgrade -y
sudo apt install -y docker.io git
sudo systemctl enable --now docker
sudo usermod -aG docker $USER && newgrp docker      # note: $USER in capitals

curl -LO "https://dl.k8s.io/release/$(curl -L -s https://dl.k8s.io/release/stable.txt)/bin/linux/amd64/kubectl"
chmod +x kubectl && sudo mv kubectl /usr/local/bin/

curl -Lo ./kind https://kind.sigs.k8s.io/dl/latest/kind-linux-amd64
chmod +x ./kind && sudo mv ./kind /usr/local/bin/kind
```

![kubectl and KIND versions](docs/images/01-tool-versions.png)

### 3. Clone and create the cluster

```bash
git clone https://github.com/shahid0777442/secure-two-tier-k8s.git
cd secure-two-tier-k8s
kind create cluster --name two-tier-cluster --config k8s-manifests/kind-config.yaml
kubectl get nodes
docker ps --format '{{.Names}}\t{{.Ports}}' | grep control-plane
```

![KIND cluster with 3 Ready nodes and mapped ports](docs/images/02-kind-cluster.png)

### 4. Build and push the Flask image

Run the build inside `two-tier-app/`, where the Dockerfile and `requirements.txt` are.

```bash
cd two-tier-app
docker build -t <dockerhub-username>/flask-two-tier:latest .
docker login
docker push <dockerhub-username>/flask-two-tier:latest
cd ..
```

![docker build and push](docs/images/03-docker-build-push.png)

### 5. Secrets

`secret.yaml` files hold **demo values for the PoC**. For real use create the secrets from the CLI and do not commit passwords:

```bash
kubectl apply -f k8s-manifests/namespaces/

kubectl -n mysql-db create secret generic mysql-secret \
  --from-literal=MYSQL_ROOT_PASSWORD='<strong-root-pw>' \
  --from-literal=MYSQL_DATABASE=expenses_db \
  --from-literal=MYSQL_USER=expense_user \
  --from-literal=MYSQL_PASSWORD='<strong-app-pw>'

kubectl -n flask-app create secret generic flask-db-secret \
  --from-literal=MYSQL_DATABASE=expenses_db \
  --from-literal=MYSQL_USER=expense_user \
  --from-literal=MYSQL_PASSWORD='<strong-app-pw>'
```

If you do this, remove the two `secret.yaml` lines from `deploy.sh`. The app password must match in both namespaces.

### 6. metrics-server (required by the HPA on KIND)

```bash
kubectl apply -f https://github.com/kubernetes-sigs/metrics-server/releases/latest/download/components.yaml
kubectl -n kube-system patch deployment metrics-server --type=json \
  -p='[{"op":"add","path":"/spec/template/spec/containers/0/args/-","value":"--kubelet-insecure-tls"}]'
```

### 7. Deploy

```bash
chmod +x deploy.sh
./deploy.sh <dockerhub-username>
```

```mermaid
flowchart LR
  A["1 Namespaces"] --> B["2 MySQL Secret + PVC"] --> C["3 MySQL Deployment + Service"] --> D{{"4 Wait: MySQL rolled out"}}
  D --> E["5 Flask Secret"] --> F["6 Flask Deployment + Service"] --> G["7 HPA"] --> H{{"8 Wait: Flask rolled out"}} --> I(["Open :30007"])
```

![deploy.sh output](docs/images/04-deploy-script.png)

### 8. Open the app

```
http://<EC2_PUBLIC_IP>:30007
```

## Verification

![pods, services, HPA and PVC](docs/images/05-pods-services-hpa-pvc.png)

| Check | Result |
| --- | --- |
| Pods | 2 Flask pods and 1 MySQL pod `1/1 Running`, 0 restarts |
| Flask service | NodePort `5000:30007/TCP` |
| MySQL service | ClusterIP 3306, no external IP |
| Storage | `mysql-pvc` Bound, 2Gi, RWO, StorageClass `standard` |
| Autoscaler | `flask-hpa` shows `1%/60%`, min 2, max 5 |
| Application | opens on the EC2 public IP; 3 expenses saved, total 21500.00 |

The badge in the header shows which pod served the request:

![Browser address bar and serving pod](docs/images/06-browser-header-pod-name.png)

![Full page](docs/images/07b-expense-tracker-full-page.png)

### Still to run

These checks were not part of the captured session:

```bash
# MySQL persistence: restart the pod and confirm the expenses are still there
kubectl -n mysql-db rollout restart deploy/mysql-deployment

# HPA scale-up: generate load, then watch replicas grow
kubectl get hpa -n flask-app -w
for i in $(seq 1 4); do (while true; do curl -s "http://localhost:30007/burn?seconds=5" >/dev/null; done) & done
# stop the load with: kill $(jobs -p)
```

## CI/CD with GitHub Actions

```mermaid
flowchart LR
  A["Developer<br/>git push to main"] --> B["GitHub Actions<br/>build-and-push"] --> C["Docker Hub<br/>latest + commit SHA"] --> D["GitHub Actions<br/>deploy over SSH"] --> E["EC2 + KIND<br/>kubectl set image"] --> F(["Rolling update<br/>rollout status"])
```

Add the repository secrets `DOCKERHUB_USERNAME`, `DOCKERHUB_TOKEN`, `EC2_HOST` and `EC2_SSH_KEY`. Do the first deployment by hand (steps 3 to 7). The workflow has not been run yet.

## Security design

| Control | Implementation | Gap for production |
| --- | --- | --- |
| Credentials | `mysql-secret` and `flask-db-secret` injected with `envFrom` | Secrets are only base64; use Sealed Secrets, External Secrets or AWS Secrets Manager |
| Network exposure | MySQL is ClusterIP; security group opens only 22 and 30007 | Add NetworkPolicies |
| App identity | Flask uses a dedicated `expense_user`, not root | Restrict privileges to `expenses_db` |
| Containers | Flask runs as non-root `appuser` under gunicorn | Pin image digests, scan in CI |
| Resources | Requests and limits on both tiers | LimitRange and ResourceQuota |
| Data | PVC with `Recreate` strategy | Backups; RDS or a MySQL operator |
| Transport | Plain HTTP on 30007 | TLS through an Ingress |

## Issues faced and fixes

| # | Symptom | Cause | Fix |
| --- | --- | --- | --- |
| 1 | `usermod` printed usage | Typed `$User`; variable is `$USER` | `sudo usermod -aG docker $USER` |
| 2 | `open kind-config.yml: no such file`, then kubectl `localhost:8080 refused` | Wrong file name and folder; no cluster existed | `--config k8s-manifests/kind-config.yaml` from the project root |
| 3 | `node(s) already exist for a cluster` | First create had already worked | `kind delete cluster`, then create again |
| 4 | SSH dropped during `Joining worker nodes` | Idle SSH session reset | Reconnect, recreate the cluster; use `tmux` |
| 5 | `unzip: cannot find ... .zip` | Zip never copied to EC2 | `git clone` the repo instead |
| 6 | `COPY failed: requirements.txt: file does not exist` | `docker build` run from the wrong folder | Build inside `two-tier-app/` |
| 7 | HPA `<unknown>/60%` right after deploy | metrics-server had no data yet | Wait; it then shows `1%/60%` |
| 8 | `flask-pod` in `InvalidImageName` | Stray `pod.yaml` kept the `<dockerhub-username>` placeholder | `kubectl delete pod flask-pod -n flask-app` (Deployments already run the app) |

![InvalidImageName on the stray pod](docs/images/08-issue-invalid-image-name.png)

## Cleanup

```bash
kind delete cluster --name two-tier-cluster
```

Then terminate the EC2 instance to stop charges.

## Production notes

This is a PoC. For production use EKS, RDS or a MySQL operator, an external secrets manager, TLS through an Ingress, and NetworkPolicies.
