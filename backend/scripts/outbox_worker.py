"""[OUTBOX 2/7] The worker process. Run independently of the API: python -m scripts.outbox_worker.

This file only owns the process: options, the polling loop, signals and logging setup.
Everything about claiming and delivering events is in app/db/outbox.py.
"""

import argparse
import json
import logging
import signal
from threading import Event

from app.db.outbox import OutboxRepository, dispatch_one, utcnow
from app.db.session import SessionLocal, engine


def print_status() -> bool:
    """Print the queue counts as JSON and return whether the queue is healthy. Read-only."""
    with SessionLocal() as db:
        health = OutboxRepository(db).health(utcnow())
    print(json.dumps(health))
    return health['healthy']


def main():
    """Run forever, or once with --once, or only report the queue with --status."""
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--once', action='store_true', help='Dispatch at most one event, then exit.')
    mode.add_argument('--status', action='store_true',
                      help='Print queue counts without sending; exit 1 if events failed or are overdue.')
    args = parser.parse_args()
    # Without this, Python hides INFO logs and successful deliveries would be invisible.
    logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(message)s')
    if args.status:
        try:
            healthy = print_status()
        finally:
            engine.dispose()
        if not healthy:
            raise SystemExit(1)
        return
    # Graceful shutdown: a signal only sets this flag. The current event is finished first,
    # then the loop condition ends the process. `docker stop` sends SIGTERM.
    stopped = Event()
    for name in ('SIGINT', 'SIGTERM'):
        signal.signal(getattr(signal, name), lambda *_: stopped.set())
    try:
        while not stopped.is_set():
            try:
                worked = dispatch_one(SessionLocal)
            except Exception as exc:
                # Delivery errors are handled in dispatch_one; this is usually the database.
                # SQL/HTTP exceptions can contain credentials or reset links: log the class only.
                logging.error('Outbox dispatch failed (%s); retrying without exposing private payloads.',
                              type(exc).__name__)
                if args.once:
                    # `from None` keeps the original exception out of the traceback.
                    raise SystemExit(1) from None
                worked = False
            if args.once:
                break
            if not worked:
                # Queue empty: poll again in 5s. On Linux/Docker a signal ends wait() at once;
                # on Windows, Ctrl+C can take up to 5s.
                # After a delivery there is no pause, so a backlog drains at full speed.
                stopped.wait(5)
    finally:
        engine.dispose()


if __name__ == '__main__':
    main()
