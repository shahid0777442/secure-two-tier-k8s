#!/usr/bin/env bash
# Usage: ./deploy.sh <dockerhub-username>
# Applies all manifests in the right order (run from the project root).
set -euo pipefail

DH_USER="${1:?Usage: ./deploy.sh <dockerhub-username>}"
M=k8s-manifests

kubectl apply -f $M/namespaces/

kubectl apply -f $M/mysql-db/secret.yaml
kubectl apply -f $M/mysql-db/pvc.yaml
kubectl apply -f $M/mysql-db/deployment.yaml
kubectl apply -f $M/mysql-db/service.yaml
kubectl -n mysql-db rollout status deploy/mysql-deployment --timeout=300s

kubectl apply -f $M/flask-app/secret.yaml
sed "s|<dockerhub-username>|${DH_USER}|g" $M/flask-app/deployment.yaml | kubectl apply -f -
kubectl apply -f $M/flask-app/service.yaml
kubectl apply -f $M/flask-app/hpa.yaml
kubectl -n flask-app rollout status deploy/flask-deployment --timeout=300s

echo
kubectl get pods,svc,hpa,pvc -A | grep -E 'flask-app|mysql-db' || true
echo
echo "Open: http://<EC2_PUBLIC_IP>:30007"
