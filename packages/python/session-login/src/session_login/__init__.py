"""Server-side sessions shared by both BFFs, kept in the database through `session-core` (ADR-0006).

`SESSION_BACKEND=db` (the default) selects them; `memory` keeps `auth-core`'s in-process sessions,
in local development only.
"""
