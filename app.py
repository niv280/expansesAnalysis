#!/usr/bin/env python3
"""Financial Dashboard entry point.

Run from the project root:

    python3 app.py

Environment overrides: ``DASH_HOST``, ``DASH_PORT``, ``DASH_DEBUG=1``.
"""
from dashboard import autofetch, create_app, config

app = create_app()
server = app.server  # exposed for WSGI servers (gunicorn, etc.)

if __name__ == "__main__":
    autofetch.start(app.finance_state)      # daily automatic Fetch (FINANCE_AUTO_FETCH=0 turns it off)
    app.run(host=config.SERVER_HOST, port=config.SERVER_PORT, debug=config.DEBUG)
