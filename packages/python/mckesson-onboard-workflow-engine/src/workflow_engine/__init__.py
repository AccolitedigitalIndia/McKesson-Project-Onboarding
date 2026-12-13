"""workflow_engine: the workflow controller as a library.

A pure function from the pinned workflow snapshot and the state of one onboarding to a Decision.
No database, no HTTP, no clock: the time and the rule engine are passed in. The worker service
(services/mckesson-onboard-workflow-worker) loads the data, calls evaluate and saves what comes
back.
"""
