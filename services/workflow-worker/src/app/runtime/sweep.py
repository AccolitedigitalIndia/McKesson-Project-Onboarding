"""The daily sweep and stuck detection. Not built.

There is no poller in the worker. Time arrives as events: a ``schedule_event`` action saves a
``runtime.scheduled_event`` and whatever carries it calls ``runtime/scheduled.py`` at its due time.
"""
