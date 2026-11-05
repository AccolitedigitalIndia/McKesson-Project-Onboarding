# syntax=docker/dockerfile:1.7
#
# "Toolbox" image: everything needed to create/manage the local kind cluster,
# so the only thing a developer or tester installs is Docker Desktop.
# Run it through infra/k8s/local/toolbox.compose.yaml (see the kind-local and
# kind-local.cmd wrappers next to it).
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

# kind and kubectl are verified against the SHA-256 checksums the projects publish
# next to each release binary; the build fails (and nothing is installed) on a
# mismatch. kind is fetched straight from its GitHub release (kind.sigs.k8s.io only
# redirects there, and is blocked on some corporate networks). Retries cover flaky
# proxies; -S keeps curl's error text. Separate steps so a failure names the tool.
RUN set -eux; \
    cd /tmp; \
    base="https://github.com/kubernetes-sigs/kind/releases/download/${KIND_VERSION}"; \
    file="kind-linux-${TARGETARCH}"; \
    curl -fSL --retry 3 --retry-delay 2 --retry-all-errors -o "${file}" "${base}/${file}"; \
    curl -fSL --retry 3 --retry-delay 2 --retry-all-errors -o "${file}.sha256sum" "${base}/${file}.sha256sum"; \
    expected="$(awk '{print $1}' "${file}.sha256sum")"; \
    echo "${expected}  ${file}" | sha256sum -c -; \
    install -m 0755 "${file}" /usr/local/bin/kind; \
    rm -f "${file}" "${file}.sha256sum"; \
    kind version

RUN set -eux; \
    cd /tmp; \
    base="https://dl.k8s.io/release/${KUBECTL_VERSION}/bin/linux/${TARGETARCH}"; \
    curl -fSL --retry 3 --retry-delay 2 --retry-all-errors -o kubectl "${base}/kubectl"; \
    curl -fSL --retry 3 --retry-delay 2 --retry-all-errors -o kubectl.sha256 "${base}/kubectl.sha256"; \
    expected="$(awk '{print $1}' kubectl.sha256)"; \
    echo "${expected}  kubectl" | sha256sum -c -; \
    install -m 0755 kubectl /usr/local/bin/kubectl; \
    rm -f kubectl kubectl.sha256; \
    kubectl version --client

# Entry point strips Windows CRLF line endings before running the script, so a
# checkout with core.autocrlf=true still works. Created here (not COPY'd) so the
# build context's line endings can't break it either.
RUN printf '%s\n' \
      '#!/usr/bin/env bash' \
      'exec bash <(tr -d "\r" < /repo/infra/k8s/local/toolbox/local-cluster.sh) "$@"' \
      > /usr/local/bin/local-cluster-entry \
 && chmod +x /usr/local/bin/local-cluster-entry

WORKDIR /repo
ENTRYPOINT ["/usr/local/bin/local-cluster-entry"]
