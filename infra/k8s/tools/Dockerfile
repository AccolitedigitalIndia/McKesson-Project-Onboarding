# syntax=docker/dockerfile:1.7
#
# "Toolbox" image: everything needed to create/manage the local kind cluster,
# so the only thing a developer or tester installs is Docker Desktop.
# Run it through infra/k8s/compose.yaml (see the infra/k8s/k8s and infra/k8s/k8s.cmd wrappers).
#
# It talks to YOUR Docker Desktop through the mounted Docker socket; the kind
# nodes are created there, not inside this container. The container itself is
# short-lived (--rm) and is never part of the cluster.
FROM alpine:3.20

# Set automatically by BuildKit: amd64 (Intel/AMD) or arm64 (Apple Silicon).
ARG TARGETARCH
# kind v0.24 creates Kubernetes v1.31 nodes; keep kubectl within one minor version.
ARG KIND_VERSION=v0.24.0
ARG KUBECTL_VERSION=v1.31.0

RUN apk add --no-cache bash curl coreutils gzip ca-certificates docker-cli docker-cli-buildx

# Separate steps so a failure names the tool. kind is fetched straight from its
# GitHub release (kind.sigs.k8s.io only redirects there, and is blocked on some
# corporate networks). Retries cover flaky proxies. -S keeps curl's error text.
RUN curl -fSL --retry 3 --retry-delay 2 --retry-all-errors -o /usr/local/bin/kind \
      "https://github.com/kubernetes-sigs/kind/releases/download/${KIND_VERSION}/kind-linux-${TARGETARCH}" \
 && chmod +x /usr/local/bin/kind && kind version

RUN curl -fSL --retry 3 --retry-delay 2 --retry-all-errors -o /usr/local/bin/kubectl \
      "https://dl.k8s.io/release/${KUBECTL_VERSION}/bin/linux/${TARGETARCH}/kubectl" \
 && chmod +x /usr/local/bin/kubectl && kubectl version --client

# Entry point strips Windows CRLF line endings before running the script, so a
# checkout with core.autocrlf=true still works. Created here (not COPY'd) so the
# build context's line endings can't break it either.
RUN printf '%s\n' \
      '#!/usr/bin/env bash' \
      'exec bash <(tr -d "\r" < /repo/infra/k8s/tools/k8s.sh) "$@"' \
      > /usr/local/bin/k8s-entry \
 && chmod +x /usr/local/bin/k8s-entry

WORKDIR /repo
ENTRYPOINT ["/usr/local/bin/k8s-entry"]
