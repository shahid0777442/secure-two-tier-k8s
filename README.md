# secure-two-tier-k8s

**Secure Deployment of Two-Tier Architecture on Kubernetes with Secrets**

Flask + MySQL expense tracker on KIND (AWS EC2).

Flask web app + MySQL, deployed on a 3-node KIND cluster
running on a single EC2 instance. Credentials live in Kubernetes Secrets, MySQL data
lives on a PersistentVolumeClaim, Flask has readiness/liveness probes and an HPA.

## Project structure

```
two-tier-app/            Flask app (app.py, templates/, Dockerfile, requirements.txt)
k8s-manifests/
  kind-config.yaml       1 control-plane + 2 workers, ports 80/443/30007
  namespaces/            flask-app, mysql-db
  mysql-db/              secret, pvc, deployment, service
  flask-app/             secret, deployment, service, hpa
.github/workflows/       CI/CD (build, push, deploy)
deploy.sh                applies everything in the right order
```

## 1. EC2 instance

- Ubuntu 22.04, **t2.medium** (2 vCPU, 4 GB), name `kind-two-tier-ec2`
- Security group inbound: SSH 22 (your IP only), **30007** (Flask NodePort), optionally 80.
  Do **not** open 3306 - MySQL is ClusterIP-only on purpose.

```bash
ssh -i mykey.pem ubuntu@<EC2_PUBLIC_IP>
```

## 2. Install Docker, kubectl, KIND

```bash
sudo apt update && sudo apt upgrade -y
sudo apt install -y docker.io git
sudo systemctl enable --now docker
sudo usermod -aG docker $USER && newgrp docker

curl -LO "https://dl.k8s.io/release/$(curl -L -s https://dl.k8s.io/release/stable.txt)/bin/linux/amd64/kubectl"
chmod +x kubectl && sudo mv kubectl /usr/local/bin/

curl -Lo ./kind https://kind.sigs.k8s.io/dl/latest/kind-linux-amd64
chmod +x ./kind && sudo mv ./kind /usr/local/bin/kind
```

## 3. Create the cluster

```bash
kind create cluster --name two-tier-cluster --config k8s-manifests/kind-config.yaml
kubectl get nodes
```

## 4. Build and push the Flask image

```bash
cd two-tier-app
docker build -t <dockerhub-username>/flask-two-tier:latest .
docker login
docker push <dockerhub-username>/flask-two-tier:latest
cd ..
```

(No registry? Run `kind load docker-image <user>/flask-two-tier:latest --name two-tier-cluster`
and set `imagePullPolicy: IfNotPresent` in `flask-app/deployment.yaml`.)

## 5. Secrets (recommended: don't keep real passwords in Git)

The `secret.yaml` files contain demo values. For real use, create them from the CLI
instead and skip applying the YAML:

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

If you do this, remove the two `kubectl apply ... secret.yaml` lines from `deploy.sh`.
The app password must be identical in both namespaces.

## 6. metrics-server (needed for HPA on KIND)

```bash
kubectl apply -f https://github.com/kubernetes-sigs/metrics-server/releases/latest/download/components.yaml
kubectl -n kube-system patch deployment metrics-server --type=json \
  -p='[{"op":"add","path":"/spec/template/spec/containers/0/args/-","value":"--kubelet-insecure-tls"}]'
```

## 7. Deploy

```bash
chmod +x deploy.sh
./deploy.sh <dockerhub-username>
```

Or manually:

```bash
kubectl apply -f k8s-manifests/namespaces/
kubectl apply -f k8s-manifests/mysql-db/
sed "s|<dockerhub-username>|YOUR_USER|g" k8s-manifests/flask-app/deployment.yaml | kubectl apply -f -
kubectl apply -f k8s-manifests/flask-app/service.yaml -f k8s-manifests/flask-app/secret.yaml -f k8s-manifests/flask-app/hpa.yaml
```

## 8. Access the app

```
http://<EC2_PUBLIC_IP>:30007
```

The page shows which pod served the request - refresh to see load balancing across replicas.
Alternative: `kubectl -n flask-app port-forward --address 0.0.0.0 svc/flask-service 5000:5000`
(then open port 5000 in the security group).

## 9. Verify features

```bash
kubectl get pods -n flask-app
kubectl get pods -n mysql-db
kubectl get pvc -n mysql-db                  # Bound
kubectl get secret -n mysql-db               # mysql-secret
kubectl describe pod -n flask-app | grep -A3 -E 'Liveness|Readiness'

# Persistence: add expenses, then restart MySQL - data must survive
kubectl -n mysql-db rollout restart deploy/mysql-deployment

# HPA: generate CPU load and watch replicas grow
kubectl get hpa -n flask-app -w
for i in $(seq 1 4); do
  (while true; do curl -s "http://localhost:30007/burn?seconds=5" >/dev/null; done) &
done
# stop the load with: kill $(jobs -p)
```

## 10. CI/CD with GitHub

`.github/workflows/ci-cd.yml` builds and pushes the image on every push to `main`, then
SSHes to the EC2 host and runs `kubectl set image`. Add these repo secrets:
`DOCKERHUB_USERNAME`, `DOCKERHUB_TOKEN`, `EC2_HOST`, `EC2_SSH_KEY`.
The first deployment (steps 3-7) must be done once by hand.

## Troubleshooting

| Symptom | Check |
|---|---|
| Flask pod `Running` but `0/1` Ready | MySQL not up yet or wrong password: `kubectl logs -n flask-app deploy/flask-deployment` |
| `ImagePullBackOff` | Replace `<dockerhub-username>`; image must be public or use an imagePullSecret |
| HPA shows `<unknown>` | metrics-server missing/not patched (step 6) |
| MySQL `Pending` PVC | `kubectl get sc` should list `standard` |
| Can't reach :30007 | EC2 security group must allow 30007 |

## Cleanup

```bash
kind delete cluster --name two-tier-cluster
```
Then terminate the EC2 instance to stop charges.

## Production notes

This is a PoC. For production: use EKS, RDS (or a MySQL operator) instead of a single
MySQL pod, an external secrets manager (AWS Secrets Manager / Sealed Secrets), TLS via an
Ingress, and NetworkPolicies to restrict access to MySQL.
