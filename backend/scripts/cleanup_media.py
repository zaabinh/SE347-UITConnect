"""List due R2 cleanup work, or run a bounded batch with --apply."""

import argparse

from app.db.session import SessionLocal
from app.modules.media.application import cleanup_media, _now
from app.modules.media.policy import MediaError
from app.modules.media.repository import MediaRepository


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--apply', action='store_true')
    args = parser.parse_args()
    with SessionLocal() as db:
        ids = MediaRepository(db).due(_now(), 100)
    print(f'Due in this batch: {len(ids)}')
    if not args.apply:
        return
    failures = 0
    for media_id in ids:
        try:
            with SessionLocal() as db:
                cleanup_media(db, media_id)
        except MediaError:
            failures += 1
    if failures:
        raise SystemExit(f'R2 cleanup failed for {failures} item(s). Retry on the next run.')


if __name__ == '__main__':
    main()
