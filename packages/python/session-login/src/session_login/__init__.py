"""Server-side sessions shared by both BFFs, kept in the database through `session-core` (ADR-0006).

Selected by `SESSION_BACKEND=db`; the default (`memory`) keeps `auth-core`'s in-process sessions.
"""
