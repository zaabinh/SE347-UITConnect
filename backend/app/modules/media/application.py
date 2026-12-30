"""Private post covers, and public avatars uploaded through the API."""

import os
import re
import uuid
from datetime import UTC, datetime, timedelta
from threading import BoundedSemaphore

from app.core.config import settings
from app.core.exceptions import ApplicationError
from app.db.uow import UnitOfWork
from app.modules.auth.service import is_profile_completed
from app.modules.media.models import Media
from app.modules.media.policy import MAX_BYTES, UPLOAD_TTL, MediaError, ReadContext, final_key, read_ttl, upload_key
from app.modules.media.repository import MediaRepository
from app.modules.media.schemas import MediaReadyResponse, MediaVerifyingResponse
from app.modules.media.storage import configured_storage
from app.modules.media.verification import validate_metadata, verify_isolated


UPLOAD_DIR = settings.upload_dir
PUBLIC_API_URL = str(settings.public_api_url).rstrip('/') if settings.public_api_url else ''
MAX_IMAGE_BYTES = 5 * 1024 * 1024
CHUNK_BYTES = 64 * 1024
AVATAR_SLOT_WAIT_SECONDS = 10
# Exactly the names upload_image() creates, so no other key can be requested through /uploads.
AVATAR_NAME = re.compile(r'[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}\.(jpg|png)')


def _avatar_storage():
    """Return R2, or None when development and tests have no R2 values and may use the disk."""
    configured = settings.r2_enabled and any((
        settings.r2_uploads_bucket, settings.r2_media_bucket,
        settings.r2_access_key_id.get_secret_value(), settings.r2_secret_access_key.get_secret_value()))
    if not configured and settings.app_env in {'development', 'test'}:
        return None
    return configured_storage()


def _store_avatar(storage, filename, content_type, file, first):
    """Verify and re-encode an avatar, then save it to R2."""
    # Wait before reading the rest: queued requests then hold 64 KiB each instead of 5 MiB.
    if not _verification_slots.acquire(timeout=AVATAR_SLOT_WAIT_SECONDS):
        raise MediaError('MEDIA_VERIFICATION_BUSY')
    try:
        data = first + file.read(MAX_IMAGE_BYTES + 1 - len(first))
        if len(data) > MAX_IMAGE_BYTES:
            raise MediaError('PAYLOAD_TOO_LARGE')
        image = verify_isolated(data, 'avatar.' + filename.rsplit('.', 1)[1], content_type, len(data),
                                timeout=settings.media_verification_timeout_seconds,
                                memory_mib=settings.media_verification_memory_mib)
    finally:
        _verification_slots.release()
    storage.write_avatar(f'avatars/{filename}', image)


def read_avatar(filename):
    """Return an avatar's bytes from R2. Unknown names and missing files are both 404."""
    try:
        storage = _avatar_storage() if AVATAR_NAME.fullmatch(filename) else None
        if storage is None:
            raise _error('NOT_FOUND')
        return storage.read_avatar(f'avatars/{filename}')
    except MediaError as exc:
        raise _error('NOT_FOUND' if exc.code == 'MEDIA_NOT_UPLOADED' else 'MEDIA_STORAGE_UNAVAILABLE') from None


def upload_image(file, request_base_url):
    """Save an avatar to R2, or to the local disk in development, and return its public address."""
    extensions = {'image/jpeg': 'jpg', 'image/png': 'png'}
    extension = extensions.get(file.content_type)
    if extension is None:
        raise ApplicationError(400, 'Invalid file type. Only JPEG and PNG are accepted.')

    path = None
    created = False
    try:
        first = file.file.read(CHUNK_BYTES)
        signature_matches = (first.startswith(b'\xff\xd8\xff') if extension == 'jpg'
                             else first.startswith(b'\x89PNG\r\n\x1a\n'))
        if not signature_matches:
            raise ApplicationError(400, 'Image content does not match its declared type.')

        filename = f'{uuid.uuid4()}.{extension}'
        base_url = PUBLIC_API_URL or str(request_base_url).rstrip('/')
        result = {'url': f'{base_url}/uploads/{filename}'}
        storage = _avatar_storage()
        if storage:
            _store_avatar(storage, filename, file.content_type, file.file, first)
            return result

        os.makedirs(UPLOAD_DIR, exist_ok=True)
        path = os.path.join(UPLOAD_DIR, filename)
        total = 0
        with open(path, 'xb') as destination:
            created = True
            chunk = first
            while chunk:
                total += len(chunk)
                if total > MAX_IMAGE_BYTES:
                    raise ApplicationError(413, 'Image exceeds the 5 MiB limit.')
                destination.write(chunk)
                chunk = file.file.read(min(CHUNK_BYTES, MAX_IMAGE_BYTES - total + 1))
    except Exception as exc:
        if created:
            try:
                os.remove(path)
            except OSError:
                pass
        if isinstance(exc, ApplicationError):
            raise
        if isinstance(exc, MediaError):
            raise _error(exc.code) from None
        raise ApplicationError(500, 'Unable to save image.') from exc
    return result


_verification_slots = BoundedSemaphore(settings.media_verification_concurrency)
_orphan_retention = timedelta(hours=24)
_upload_buffer = timedelta(seconds=60)


def _now():
    return datetime.now(UTC).replace(tzinfo=None)


def _error(code):
    status = {
        'NOT_FOUND': 404, 'FORBIDDEN': 403, 'MEDIA_UPLOAD_EXPIRED': 410,
        'PAYLOAD_TOO_LARGE': 413, 'MEDIA_TYPE_NOT_ALLOWED': 415,
        'MEDIA_METADATA_MISMATCH': 422, 'MEDIA_INVALID_IMAGE': 422,
        'RATE_LIMITED': 429, 'MEDIA_STORAGE_UNAVAILABLE': 503,
        'MEDIA_VERIFICATION_BUSY': 503,
    }.get(code, 409)
    return ApplicationError(status, 'Media request could not be completed.', code)


def _owned(repo, media_id, owner_id):
    media = repo.find(media_id)
    if not media or media.owner_id != owner_id or media.purpose != 'post_cover':
        raise _error('NOT_FOUND')
    return media


def create_intent(db, user, payload):
    try:
        validate_metadata(payload.filename, payload.content_type, payload.size_bytes)
        storage = configured_storage()
        owner_id, media_id = user.id, str(uuid.uuid4())
        with UnitOfWork(db) as uow:
            uow.lock(f'media-owner:{owner_id}')
            repo = MediaRepository(db)
            now = _now()
            if repo.over_quota(owner_id, now):
                raise _error('RATE_LIMITED')
            key = upload_key(owner_id, media_id)
            expires = now + timedelta(seconds=UPLOAD_TTL)
            # Signing is local. Never persist the URL or the signed query string.
            url = storage.create_upload_url(key, payload.content_type)
            repo.add(Media(
                id=media_id, owner_id=owner_id, purpose=payload.purpose, upload_key=key,
                original_filename=payload.filename, declared_content_type=payload.content_type,
                declared_size_bytes=payload.size_bytes, upload_expires_at=expires,
                cleanup_after=expires + _upload_buffer,
            ))
    except MediaError as exc:
        raise _error(exc.code) from None
    return {'media_id': media_id, 'upload': {
        'url': url, 'headers': {'Content-Type': payload.content_type},
        'expires_at': expires, 'max_size_bytes': MAX_BYTES,
    }}


def _ready(media):
    return MediaReadyResponse(
        media_id=media.id, content_type=media.verified_content_type,
        size_bytes=media.stored_size_bytes, width=media.width, height=media.height,
    )


def _claim_verification(db, media_id, owner_id, token):
    with UnitOfWork(db) as uow:
        uow.lock(f'media:{media_id}')
        repo = MediaRepository(db)
        media = _owned(repo, media_id, owner_id)
        now = _now()
        if media.status == 'ready':
            return _ready(media)
        if media.status == 'verifying' and media.verification_lease_until > now:
            return MediaVerifyingResponse(media_id=media_id)
        if media.status == 'deleted':
            raise _error('NOT_FOUND')
        if media.status == 'rejected':
            raise _error(media.failure_code or 'MEDIA_INVALID_IMAGE')
        if media.status == 'deleting':
            raise _error('MEDIA_STATE_CONFLICT')
        if now >= media.upload_expires_at:
            media.status = 'expired'
            media.verification_token = media.verification_lease_until = None
        elif repo.claim(media_id, token, now):
            return (media.upload_key, media.original_filename, media.declared_content_type,
                    media.declared_size_bytes)
        else:
            return MediaVerifyingResponse(media_id=media_id)
    raise _error('MEDIA_UPLOAD_EXPIRED')


def _finish_verification(db, media_id, owner_id, token, *, image=None, key=None, error=None):
    with UnitOfWork(db) as uow:
        uow.lock(f'media:{media_id}')
        repo = MediaRepository(db)
        media = _owned(repo, media_id, owner_id)
        now = _now()
        if (media.status != 'verifying' or media.verification_token != token
                or media.verification_lease_until <= now):
            raise _error('MEDIA_STATE_CONFLICT')
        media.updated_at = now
        media.verification_token = media.verification_lease_until = None
        user = repo.user(owner_id)
        if not user or user.status.lower() != 'active' or not is_profile_completed(user):
            error = 'FORBIDDEN'
        if error:
            media.failure_code = error
            if error in {'MEDIA_NOT_UPLOADED', 'MEDIA_STORAGE_UNAVAILABLE', 'MEDIA_VERIFICATION_BUSY'}:
                media.status = 'pending' if now < media.upload_expires_at else 'expired'
            else:
                media.status = 'rejected'
        else:
            media.status, media.final_key = 'ready', key
            media.failure_code = None
            media.verified_at, media.verified_content_type = now, image.content_type
            media.verified_input_size_bytes = media.declared_size_bytes
            media.stored_size_bytes, media.sha256 = len(image.data), image.sha256
            media.width, media.height = image.width, image.height
            return _ready(media)
    raise _error(error)


def complete_upload(db, user, media_id):
    owner_id, token = user.id, str(uuid.uuid4())
    claim = _claim_verification(db, media_id, owner_id, token)
    if isinstance(claim, (MediaReadyResponse, MediaVerifyingResponse)):
        return claim
    upload, filename, content_type, size = claim
    # Use only the claimed snapshot outside SQL, even when the session expires on commit.
    if not _verification_slots.acquire(blocking=False):
        return _finish_verification(db, media_id, owner_id, token, error='MEDIA_VERIFICATION_BUSY')
    try:
        storage = configured_storage()
        data = storage.read_upload(upload)
        image = verify_isolated(data, filename, content_type, size,
                                timeout=settings.media_verification_timeout_seconds,
                                memory_mib=settings.media_verification_memory_mib)
        key = final_key(owner_id, media_id, token, image.content_type)
        storage.write_verified(key, image)
    except MediaError as exc:
        return _finish_verification(db, media_id, owner_id, token, error=exc.code)
    finally:
        _verification_slots.release()
    try:
        return _finish_verification(db, media_id, owner_id, token, image=image, key=key)
    except ApplicationError:
        # The per-attempt key was never attached. Do not touch another verifier's object.
        try:
            storage.delete(key, verified=True)
        except MediaError:
            pass
        raise


def access_url(db, user, media_id, post_id=None):
    repo = MediaRepository(db)
    media = repo.find(media_id)
    if not media or media.status in {'deleted', 'deleting'}:
        raise _error('NOT_FOUND')
    privileged = user.id == media.owner_id or user.role.lower() == 'admin'
    if media.status != 'ready' or not media.final_key:
        raise _error('MEDIA_NOT_READY' if privileged else 'NOT_FOUND')
    original = repo.attachment(media_id)
    share = None
    if post_id is not None and (not original or original.id != post_id):
        share = repo.post(post_id)
        if not original or not share or share.original_post_id != original.id:
            raise _error('NOT_FOUND')
    context = ReadContext(
        viewer_id=user.id, viewer_active=user.status.lower() == 'active',
        viewer_is_admin=user.role.lower() == 'admin', profile_completed=is_profile_completed(user),
        media_owner_id=media.owner_id, media_status=media.status,
        post_status=share.status if share else original.status if original else None,
        is_share=share is not None, original_post_status=original.status if original else None,
        share_owner_id=share.user_id if share else None,
    )
    try:
        ttl = read_ttl(context)
        url = configured_storage().create_read_url(media.final_key, ttl)
    except MediaError as exc:
        raise _error(exc.code) from None
    return {'media_id': media_id, 'url': url, 'expires_at': _now() + timedelta(seconds=ttl)}


def delete_media(db, user, media_id):
    with UnitOfWork(db) as uow:
        uow.lock(f'media:{media_id}')
        repo = MediaRepository(db)
        media = _owned(repo, media_id, user.id)
        if media.status == 'deleted':
            return None
        if repo.attachment(media_id):
            raise _error('MEDIA_IN_USE')
        now = _now()
        if media.status == 'verifying' and media.verification_lease_until > now:
            raise _error('MEDIA_VERIFYING')
        media.status = 'deleting'
        media.verification_token = media.verification_lease_until = None
        media.cleanup_after = max(now, media.upload_expires_at + _upload_buffer)
        return {'media_id': media_id}


def set_post_cover(uow, post, payload):
    """Join the post write transaction. Never accept a URL as proof of ownership."""
    fields = payload.model_fields_set
    if not fields.intersection({'cover_image', 'cover_media_id'}):
        return
    if 'cover_image' in fields and 'cover_media_id' in fields:
        raise ApplicationError(422, 'Choose one cover field.', 'VALIDATION_ERROR')
    if payload.cover_image:
        if payload.cover_image != post.cover_image:
            raise ApplicationError(422, 'Upload your cover first and provide cover_media_id.', 'VALIDATION_ERROR')
        return
    media_id = str(payload.cover_media_id) if payload.cover_media_id else None
    if media_id and post.original_post_id is not None:
        raise _error('MEDIA_STATE_CONFLICT')
    repo = MediaRepository(uow.session)
    previous = post.cover_media_id
    for item_id in sorted({previous, media_id} - {None}):
        uow.lock(f'media:{item_id}')
    if media_id:
        media = _owned(repo, media_id, post.user_id)
        if media.status != 'ready' or not media.final_key:
            raise _error('MEDIA_NOT_READY')
        linked = repo.attachment(media_id)
        if linked and linked.id != post.id:
            raise _error('MEDIA_IN_USE')
        if not linked and media.updated_at + _orphan_retention <= _now():
            raise _error('MEDIA_STATE_CONFLICT')
    if previous and previous != media_id:
        _schedule_retention(repo.find(previous), _orphan_retention)
    post.cover_media_id = media_id
    post.cover_image = None


def _schedule_retention(media, retention):
    media.updated_at = _now()
    if not media.cleanup_after:
        media.cleanup_after = media.updated_at + retention


def retain_deleted_cover(uow, post):
    if post.cover_media_id:
        uow.lock(f'media:{post.cover_media_id}')
        _schedule_retention(MediaRepository(uow.session).find(post.cover_media_id), timedelta(days=7))


def cleanup_media(db, media_id):
    """Idempotent cleanup. Commit the deletion decision before calling R2."""
    repo = MediaRepository(db)
    with UnitOfWork(db) as uow:
        uow.lock(f'media:{media_id}')
        media = repo.find(media_id)
        now = _now()
        if not media or not media.cleanup_after or media.cleanup_after > now or media.status == 'deleted':
            return
        safe_after = media.upload_expires_at + _upload_buffer
        if media.status == 'verifying' and media.verification_lease_until:
            safe_after = max(safe_after, media.verification_lease_until)
        if safe_after > now:
            media.cleanup_after = safe_after
            return
        post = repo.attachment(media_id)
        keep_until = None
        if post:
            if post.status == 'deleted':
                keep_until = media.updated_at + timedelta(days=7)
                if keep_until <= now:
                    post.cover_media_id = None
        elif media.status == 'ready':
            keep_until = media.updated_at + _orphan_retention
        deleting = (not post and not keep_until) or (keep_until is not None and keep_until <= now)
        if deleting:
            media.status = 'deleting'
            media.verification_token = media.verification_lease_until = None
        upload, final = media.upload_key, media.final_key
        # Retry after a provider failure or interrupted run.
        media.cleanup_after = now + timedelta(minutes=10)
    storage = configured_storage()
    storage.delete(upload)
    if deleting and final:
        storage.delete(final, verified=True)
    with UnitOfWork(db) as uow:
        uow.lock(f'media:{media_id}')
        media = repo.find(media_id)
        if deleting and media.status == 'deleting':
            media.status, media.deleted_at, media.cleanup_after = 'deleted', _now(), None
        elif not deleting and media.status == 'ready' and media.updated_at <= now:
            media.cleanup_after = keep_until
