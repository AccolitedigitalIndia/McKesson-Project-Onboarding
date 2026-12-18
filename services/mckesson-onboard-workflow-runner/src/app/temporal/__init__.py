"""Temporal side of the runner (ADR-0010, spike on branch ``wf-engine/temporal-spike``).

One workflow per onboarding will decide *when* things run (evaluation, sends, timers, retries, hold
and cancel); PostgreSQL stays the system of record. Signals and activity arguments carry ids only:
no customer data enters Temporal history.

Phase 0 has only the groundwork: the client, a worker and a hello workflow that prove the wiring.
"""
