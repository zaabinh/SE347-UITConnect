"""One application use case owns the session transaction, including auth reads."""

from sqlalchemy.orm import Session
import logging

logger = logging.getLogger(__name__)


class UnitOfWork:
    def __init__(self, session: Session):
        self.session = session

    def __enter__(self):
        if self.session.info.get('unit_of_work'):
            raise RuntimeError('Nested units of work must share the outer transaction.')
        self.session.info['unit_of_work'] = self
        self._after_commit = []
        return self

    def after_commit(self, callback):
        """Schedule a best-effort side effect only after the DB commit succeeds."""
        self._after_commit.append(callback)

    def __exit__(self, exc_type, exc, traceback):
        try:
            if exc_type is not None:
                self.session.rollback()
            else:
                try:
                    self.session.commit()
                except BaseException:
                    self.session.rollback()
                    raise
                for callback in self._after_commit:
                    try:
                        callback()
                    except Exception:
                        logger.exception('Post-commit callback failed.')
        finally:
            self.session.info.pop('unit_of_work', None)
        return False
