"""Importing a processor module registers it. List every processor module here.

* `user_lifecycle`: activate, suspend, unsuspend, deactivate and delete in Okta update the OnBoard
  user through the user-service (MPL344-D1).

An email bounce (`system.email.delivery`) is not a processor: the route hands it to
`app.email_bounces` as a background task.
"""

from app.okta_events.processors import user_lifecycle

__all__ = ["user_lifecycle"]
