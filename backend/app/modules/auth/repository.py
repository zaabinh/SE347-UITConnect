"""Auth queries. Methods that take a token look up its digest; the token itself is never stored."""

from sqlalchemy import or_, update

from app.core.security import hash_token

from app.db.repository import Repository
from app.modules.auth.models import (
    AuthCallbackCode, AuthSession, EmailVerificationToken, PasswordResetToken,
)
from app.modules.users.models import User


class AuthRepository(Repository):
    def find_identifier(self, identifier):
        return self.query(User).filter(or_(User.email == identifier, User.username == identifier)).first()

    def registration_conflict(self, email, username):
        return self.query(User).filter(or_(User.email == email, User.username == username)).first()

    def find_email(self, email):
        return self.query(User).filter(User.email == email).first()

    def find_user(self, user_id):
        return self.query(User).filter(User.id == user_id).first()

    def replace_password_hash(self, user_id, old_hash, new_hash):
        """Keep a password that was reset after `old_hash` was read."""
        self.query(User).filter(User.id == user_id, User.password_hash == old_hash).update(
            {User.password_hash: new_hash}, synchronize_session=False)

    def username_taken(self, username, user_id):
        return self.query(User).filter(User.username == username, User.id != user_id).first() is not None

    def find_session(self, token):
        """The session whose current refresh token is `token`."""
        return self.query(AuthSession).filter(AuthSession.refresh_token == hash_token(token)).first()

    def find_callback_code(self, code_hash):
        return self.query(AuthCallbackCode).filter(
            AuthCallbackCode.code_hash == code_hash,
        ).first()

    def consume_callback_code(self, code_hash, now):
        result = self.session.execute(
            update(AuthCallbackCode)
            .where(
                AuthCallbackCode.code_hash == code_hash,
                AuthCallbackCode.used_at.is_(None),
                AuthCallbackCode.expires_at > now,
            )
            .values(used_at=now)
        )
        return result.rowcount == 1

    def rotate_session(self, session_id, user_id, old_token, new_token, expires_at):
        """Replace the refresh token if it is still `old_token`; only one of two requests succeeds."""
        result = self.session.execute(
            update(AuthSession)
            .where(
                AuthSession.id == session_id,
                AuthSession.user_id == user_id,
                AuthSession.refresh_token == hash_token(old_token),
            )
            .values(refresh_token=hash_token(new_token), expires_at=expires_at)
        )
        return result.rowcount == 1

    def find_session_by_id(self, session_id, user_id):
        return self.query(AuthSession).filter(
            AuthSession.id == session_id, AuthSession.user_id == user_id,
        ).first()

    def list_user_sessions(self, user_id, now):
        return self.query(AuthSession).filter(
            AuthSession.user_id == user_id, AuthSession.expires_at > now,
        ).order_by(AuthSession.created_at.desc(), AuthSession.id.desc()).all()

    def consume_reset_token(self, token, now):
        """Mark a valid token as used and return its user ID, or None.

        The conditions are part of the UPDATE, so two simultaneous requests cannot both use it.
        """
        digest = hash_token(token)
        result = self.session.execute(
            update(PasswordResetToken)
            .where(
                PasswordResetToken.token == digest,
                PasswordResetToken.used_at.is_(None),
                PasswordResetToken.expires_at > now,
            )
            .values(used_at=now)
        )
        if result.rowcount != 1:
            return None
        return self.query(PasswordResetToken.user_id).filter(PasswordResetToken.token == digest).scalar()

    def find_verification_token(self, token):
        return self.query(EmailVerificationToken).filter(EmailVerificationToken.token == hash_token(token)).first()

    def delete_user_sessions(self, user_id):
        self.query(AuthSession).filter(AuthSession.user_id == user_id).delete()

    def delete_other_user_sessions(self, user_id, keep_session_id):
        query = self.query(AuthSession).filter(AuthSession.user_id == user_id)
        if keep_session_id:
            query = query.filter(AuthSession.id != keep_session_id)
        query.delete(synchronize_session=False)

    def delete_verification_tokens(self, user_id):
        self.query(EmailVerificationToken).filter(EmailVerificationToken.user_id == user_id).delete()

    def delete_unused_reset_tokens(self, user_id):
        self.query(PasswordResetToken).filter(
            PasswordResetToken.user_id == user_id, PasswordResetToken.used_at.is_(None)
        ).delete()
