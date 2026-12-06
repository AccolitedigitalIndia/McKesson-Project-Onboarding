"""The daily sweep and stuck detection. Not built.

There is no poller in the worker: nothing scans ``next_wake_up``. Timers are acted on when
``POST /onboardings/{id}/wake`` is called (see ``runtime/timers.py``).
"""
