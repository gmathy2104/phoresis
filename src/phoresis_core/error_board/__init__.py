"""What the errors page shows (/errors/, superusers), computed from ``ErrorLog``.

Ported from ds-hub-django (``base/services/error_dashboard.py``, at its commit of 2026-12-14), without what
this install has no use for: the e-mail digests, the test hub and the "local runs" filter.

* A row's KIND is one of three, and the split is exact, not a guess on the message: a CRASH is the row
  ``ExceptionContextMiddleware`` writes (a page broke, the user read a PHOR- reference); HANDLED is
  ``public_error_text``'s row (the view caught the failure and said so); LOGGED is the rest, code that wrote
  ERROR without breaking a page (a Celery task, a logger call).
* An ERROR is the rows sharing a key (``rows.GROUP_KEY``): their ``error_signature``, or the place that
  logged them when they have none.
* An error's STATUS is read, never stored: open while it has no ``ErrorResolution``, resolved, or "came back"
  when an occurrence is newer than the resolution.
* Every filter is in the address (``filters``). 24 h is the last 24 hours; 7, 30 and 90 days are calendar
  days, today included.

``filters`` reads and writes the address, ``rows`` holds the querysets, ``chart`` the bars and sparklines,
``panel`` the selected error, ``page`` puts the page together and ``actions`` is what its buttons do.
"""
