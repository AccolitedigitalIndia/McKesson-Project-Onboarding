# Runs ./q.sql read-only inside the dev cluster (a one-off pod; the connection string is read from the runner's secret
# inside the cluster and never printed). Used through: az aks command invoke ... --command 'bash run_in_dev.sh' --file <folder with this script and q.sql>
NS=bounteous-mack-onboard-dev
kubectl -n $NS delete pod ctx-sql --ignore-not-found >/dev/null 2>&1
kubectl -n $NS create configmap ctx-sql --from-file=q.sql=./q.sql --dry-run=client -o yaml | kubectl -n $NS apply -f - >/dev/null
cat <<'YAML' | kubectl -n $NS apply -f - >/dev/null
apiVersion: v1
kind: Pod
metadata:
  name: ctx-sql
spec:
  restartPolicy: Never
  containers:
  - name: psql
    image: postgres:18
    env:
    - name: DATABASE_URL
      valueFrom:
        secretKeyRef: {name: workflow-runner-env, key: DATABASE_URL}
    volumeMounts: [{name: q, mountPath: /q}]
    command: ["sh","-c"]
    args:
    - |
      U=$(printf '%s' "$DATABASE_URL" | sed -e 's/+asyncpg//' -e 's/+psycopg//' -e 's/[?&]ssl=[a-z]*//')
      psql "$U" -X -A -t -F '|' -v ON_ERROR_STOP=1 -c "set default_transaction_read_only = on" -f /q/q.sql 2>&1 | sed 's/postgresql[^ ]*/<url>/g'
  volumes: [{name: q, configMap: {name: ctx-sql}}]
YAML
for i in $(seq 1 24); do p=$(kubectl -n $NS get pod ctx-sql -o jsonpath='{.status.phase}'); if [ "$p" = "Succeeded" ] || [ "$p" = "Failed" ]; then break; fi; sleep 5; done
kubectl -n $NS logs ctx-sql
kubectl -n $NS delete pod ctx-sql --ignore-not-found >/dev/null 2>&1
kubectl -n $NS delete configmap ctx-sql --ignore-not-found >/dev/null 2>&1
