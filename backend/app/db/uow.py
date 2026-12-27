"""[OUTBOX 3/7] One application use case owns the session transaction, including auth reads.

The outbox depends on this: the business change and its outbox event share one
`with UnitOfWork(db):`, so a single commit saves both and any error saves neither.
"""

from sqlalchemy.orm import Session
from sqlalchemy import text
from hashlib import sha256
from app.core.exceptions import ApplicationError


class UnitOfWork:
    """Commit when the `with` block succeeds, roll back when it raises."""

    def __init__(self, session: Session):
        self.session = session

    def __enter__(self):
        """Mark the session as owned; enqueue_email() checks this mark."""
        if self.session.info.get('unit_of_work'):
            raise RuntimeError('Nested units of work must share the outer transaction.')
        self.session.info['unit_of_work'] = self
        return self

    def lock(self, resource: str):
        """Serialize a SQL Server aggregate's writes without changing its schema."""
        if self.session.get_bind().dialect.name == 'mssql':
            # The lock belongs to the transaction, so commit or rollback releases it. A negative
            # result means it was not granted, e.g. another transaction held it for 10 seconds.
            result = self.session.execute(text('''
                SET NOCOUNT ON;
                DECLARE @result int;
                EXEC @result=sys.sp_getapplock @Resource=:resource,
                    @LockMode='Exclusive', @LockOwner='Transaction', @LockTimeout=10000;
                SET NOCOUNT OFF;
                SELECT @result;
            '''), {'resource': 'uitconnect:aggregate:' + sha256(resource.encode()).hexdigest()}).scalar_one()
            if result < 0:
                raise ApplicationError(409, 'The resource is being changed; retry the request.', 'CONCURRENT_MODIFICATION')

    def __exit__(self, exc_type, exc, traceback):
        """Finish the transaction and always clear the ownership mark, even if the commit
        fails. The session itself stays open; whoever created it closes it.
        """
        try:
            if exc_type is not None:
                self.session.rollback()
            else:
                try:
                    self.session.commit()
                except BaseException:
                    self.session.rollback()
                    raise
        finally:
            self.session.info.pop('unit_of_work', None)
        # False lets the original exception continue to the caller.
        return False
