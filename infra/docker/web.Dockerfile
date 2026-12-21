# syntax=docker/dockerfile:1.7
#
# Shared Dockerfile for both Vite SPAs (web-customer, web-internal). It lives here,
# not next to each app, because the build is identical and the apps differ only by
# the APP build arg; the Python services each have their own Dockerfile instead.
# Build context = REPO ROOT.
#
#   docker build -f infra/docker/web.Dockerfile \
#     --build-arg APP=web-customer \
#     --build-arg VITE_API_BASE_URL=http://localhost:8000 \
#     --build-arg VITE_AUTH_PROVIDER=okta \
#     --build-arg VITE_OKTA_ISSUER=... --build-arg VITE_OKTA_CLIENT_ID=... \
#     [--build-arg VITE_SIGNIN_TRANSPORT=okta_js] \
#     --build-arg VITE_STAFF_APP_URL=https://<staff-app-origin> \
#     -t mckesson/web-customer:local .
#
# web-internal also needs --build-arg VITE_CUSTOMER_APP_URL=https://<customer-app-origin>
# (where staff sign in and land after sign-out). The build fails without it.
#
# IMPORTANT: Vite inlines VITE_* values at BUILD time. Changing an API URL or
# Okta client ID means rebuilding the image, not editing a ConfigMap.
# (infra/docker/web.Dockerfile.dockerignore scopes the context.)

FROM node:22-alpine AS build

ARG APP
ENV CI=true

RUN corepack enable && corepack prepare pnpm@10.8.0 --activate

WORKDIR /repo

# Layer 1: download every dependency using ONLY the lockfile (pnpm's recommended
# Docker pattern). This layer is reused until pnpm-lock.yaml (or the workspace
# definition) changes, so editing app code does not re-download packages.
COPY pnpm-lock.yaml pnpm-workspace.yaml ./
RUN pnpm fetch

# VITE_* are declared after the fetch layer on purpose: changing an API URL or
# Okta client ID must not invalidate the dependency download above.
ARG VITE_API_BASE_URL=http://localhost:8000
ARG VITE_AUTH_PROVIDER=okta
ARG VITE_OKTA_ISSUER=
ARG VITE_OKTA_CLIENT_ID=
# Customer sign-in transport: "gateway" (default) or "okta_js" (okta-auth-js in the browser;
# must match bff-customer's SIGNIN_TRANSPORT). .env files are not in the build context.
ARG VITE_SIGNIN_TRANSPORT=gateway
# Each app's link to the other: the staff app sends staff to the customer app's
# email screen; the customer app only hands staff off to the staff app's origin.
ARG VITE_CUSTOMER_APP_URL=
ARG VITE_STAFF_APP_URL=
# web-internal only: shows the Test console menu entry (dev and QA builds set true; production leaves it empty).
ARG VITE_WF_CONSOLE=
ENV VITE_API_BASE_URL=${VITE_API_BASE_URL} \
    VITE_AUTH_PROVIDER=${VITE_AUTH_PROVIDER} \
    VITE_OKTA_ISSUER=${VITE_OKTA_ISSUER} \
    VITE_OKTA_CLIENT_ID=${VITE_OKTA_CLIENT_ID} \
    VITE_SIGNIN_TRANSPORT=${VITE_SIGNIN_TRANSPORT} \
    VITE_CUSTOMER_APP_URL=${VITE_CUSTOMER_APP_URL} \
    VITE_STAFF_APP_URL=${VITE_STAFF_APP_URL} \
    VITE_WF_CONSOLE=${VITE_WF_CONSOLE}

# The staff app cannot start without the customer app's URL; fail the build
# here rather than ship an image that renders a blank page.
RUN if [ "$APP" = "web-internal" ] && [ -z "$VITE_CUSTOMER_APP_URL" ]; then \
      echo "VITE_CUSTOMER_APP_URL is required to build web-internal" >&2; exit 1; \
    fi

# Layer 2: sources, then an offline install from the store fetched above.
COPY . .

# "..." suffix = the app plus the workspace packages it depends on
# (@mckesson/api-types, @mckesson/auth), which are built in dependency order.
RUN pnpm install --frozen-lockfile --offline --filter "@mckesson/${APP}..." \
 && pnpm --filter "@mckesson/${APP}..." build

# Design documents, served without sign-in at /docs/ (web-internal only). Off unless the environment's values file
# turns it on (webInternal.designDocs): dev and QA only, never production (deploy.yml refuses it there).
ARG INCLUDE_DESIGN_DOCS=false
RUN if [ "$INCLUDE_DESIGN_DOCS" = true ] && [ "$APP" = web-internal ]; then \
      mkdir -p "apps/${APP}/dist/docs" && cp designdocs/wf/WF_V2_Flow.html "apps/${APP}/dist/docs/WF_V2_Flow.html"; \
    fi


FROM nginxinc/nginx-unprivileged:1.27-alpine AS runtime
ARG APP
COPY infra/docker/nginx-spa.conf /etc/nginx/conf.d/default.conf
COPY --from=build /repo/apps/${APP}/dist /usr/share/nginx/html
EXPOSE 8080
