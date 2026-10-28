# syntax=docker/dockerfile:1.7
#
# Shared Dockerfile for both Vite SPAs. Build context = REPO ROOT.
#
#   docker build -f infra/docker/web.Dockerfile \
#     --build-arg APP=web-customer \
#     --build-arg VITE_API_BASE_URL=http://localhost:8000 \
#     --build-arg VITE_AUTH_PROVIDER=okta \
#     --build-arg VITE_OKTA_ISSUER=... --build-arg VITE_OKTA_CLIENT_ID=... \
#     -t mckesson/web-customer:local .
#
# IMPORTANT: Vite inlines VITE_* values at BUILD time. Changing an API URL or
# Okta client ID means rebuilding the image, not editing a ConfigMap.
# (infra/docker/web.Dockerfile.dockerignore scopes the context.)

FROM node:22-alpine AS build

ARG APP
ARG VITE_API_BASE_URL=http://localhost:8000
ARG VITE_AUTH_PROVIDER=okta
ARG VITE_OKTA_ISSUER=
ARG VITE_OKTA_CLIENT_ID=

ENV VITE_API_BASE_URL=${VITE_API_BASE_URL} \
    VITE_AUTH_PROVIDER=${VITE_AUTH_PROVIDER} \
    VITE_OKTA_ISSUER=${VITE_OKTA_ISSUER} \
    VITE_OKTA_CLIENT_ID=${VITE_OKTA_CLIENT_ID} \
    CI=true

RUN corepack enable && corepack prepare pnpm@10.8.0 --activate

WORKDIR /repo
COPY . .

# "..." suffix = the app plus the workspace packages it depends on
# (@lasso/api-types, @lasso/auth), which are built in dependency order.
RUN pnpm install --frozen-lockfile --filter "@lasso/${APP}..." \
 && pnpm --filter "@lasso/${APP}..." build


FROM nginxinc/nginx-unprivileged:1.27-alpine AS runtime
ARG APP
COPY infra/docker/nginx-spa.conf /etc/nginx/conf.d/default.conf
COPY --from=build /repo/apps/${APP}/dist /usr/share/nginx/html
EXPOSE 8080
