# services/

Internal-only backends that sit **behind** a BFF (`apps/bff-customer`, `apps/bff-internal`) — e.g. a future `auth-service`, `notification-service`, `user-service`, `billing-service`. Nothing here is called directly by a browser; a BFF would reach it over internal HTTP/gRPC.

`example-service/` is a reference scaffold only — not wired into any BFF, CI pipeline, or deploy. Copy its layout when a real internal service gets built.
