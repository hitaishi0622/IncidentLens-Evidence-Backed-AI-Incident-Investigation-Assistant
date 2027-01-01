# Kubernetes demos

These manifests are optional demonstrations, not production deployments. The
API accepts caller-supplied role and identity headers; they are not
authentication. Use only synthetic data on an isolated, trusted cluster. Do not
expose the API to the public internet or to untrusted cluster users. ClusterIP
is not an authentication or network-isolation boundary.

Both overlays use the mock provider, one API replica, no ingress or public load
balancer, and a separately created `incidentlens-db` Secret. The single replica
is intentional: investigation results are held in process memory and are lost
when the API restarts. No AWS IAM permissions are needed by the mock API.

Render either overlay without connecting to a cluster:

```powershell
kubectl kustomize infra\kubernetes\kind
kubectl kustomize infra\kubernetes\eks
```

## Local kind demo

Install Docker, kubectl, and kind. Start a dedicated kind cluster only when
needed. Verify the current context and ensure the `incidentlens` namespace is
not already used by another workload before applying anything:

```powershell
kind create cluster --name incidentlens-demo
kubectl config current-context
docker build -t incidentlens-api:local .
kind load docker-image incidentlens-api:local --name incidentlens-demo
```

With the current context set to `kind-incidentlens-demo`, create the namespace,
demo-only credentials, and database initialization ConfigMap, then apply:

```powershell
kubectl create namespace incidentlens
kubectl -n incidentlens create secret generic incidentlens-db `
  --from-literal=database-url=postgresql+psycopg://incidentlens:incidentlens@postgres:5432/incidentlens `
  --from-literal=postgres-password=incidentlens
kubectl -n incidentlens create configmap incidentlens-postgres-init `
  --from-file=init.sql=infra\postgres\init.sql
kubectl apply -k infra\kubernetes\kind
kubectl -n incidentlens rollout status deployment/postgres
kubectl -n incidentlens rollout status deployment/incidentlens-api
kubectl -n incidentlens port-forward service/incidentlens-api 8000:8000
```

The credentials above are intentionally public demo values. Never reuse them.
In another terminal, access `http://127.0.0.1:8000/health/ready` or `/docs`.
Stop port-forwarding with Ctrl+C. This overlay enables local fixture ingestion;
use `POST /api/v1/evidence/reindex` before expecting evidence-based results.

PostgreSQL uses `emptyDir`: replacing its pod destroys all demo database data.
The ConfigMap initializes only a new database. No PVCs are created. To remove
the demo, first confirm the cluster name and inspect any other workloads; only
then may the owner delete their dedicated kind cluster with
`kind delete cluster --name incidentlens-demo`. This deletes the cluster and
everything in it, not just IncidentLens.

## EKS-oriented overlay

The EKS overlay does not provision a cluster, registry, network, database, IAM
role, ingress, or load balancer. Do not create AWS infrastructure unless a
short-lived demo is explicitly approved and the spending checklist in
`docs/AWS_SPEND_GUARDRAILS.md` is complete.

Before deploying to an existing **isolated** demo cluster:

1. Select the intended AWS account, region, and kubectl context; verify that
   the `incidentlens` namespace is not in use by another workload.
2. Provide an isolated PostgreSQL database with pgvector. Initialize its
   schema from `infra/postgres/init.sql` using appropriate database credentials.
   The database is external to these manifests; do not use production data.
3. Build and publish the API image to a registry accessible to the cluster.
   Create namespace `incidentlens` and a Secret named `incidentlens-db` with
   key `database-url` containing the SQLAlchemy PostgreSQL URL. Use your
   approved secret-management process; do not commit credentials or put them
   in shell history.
4. Apply `infra/kubernetes/eks`, set the `api` container image in deployment
   `incidentlens-api` to the published image, and check rollout and readiness.
   The default `incidentlens-api:local` image is for kind and is not a
   published EKS image.

The EKS overlay sets `APP_ENV=demo`, which disables fixture ingestion and
requires role and identity headers for protected endpoints. Those headers are
spoofable; this setting does not provide authentication. Seed any demo evidence
through a separately controlled process. This overlay has not been validated
against a live EKS cluster.
