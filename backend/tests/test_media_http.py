"""Real HTTP, JWT and persistence, with only the R2 transport substituted."""

from datetime import timedelta
from io import BytesIO
from subprocess import TimeoutExpired
from unittest.mock import Mock
from uuid import uuid4

import pytest
from botocore.exceptions import ClientError

from app.modules.media import application
from app.modules.media import verification
from app.modules.media.models import Media
from app.modules.media.policy import MediaError
from app.modules.media.storage import R2Config, R2Storage
from app.modules.posts.models import Post
from test_api_security_v1 import auth, http_api  # noqa: F401
from test_media_primitives import image_bytes

INTENTS = '/api/v1/media/upload-intents'
POSTS = '/api/v1/posts'


@pytest.fixture
def transport(http_api, monkeypatch):
    _, db, *_ = http_api
    client = Mock()
    store = R2Storage(R2Config('https://' + 'a' * 32 + '.r2.cloudflarestorage.com',
                               'temporary', 'verified', 'test', 'test'), client=client)
    monkeypatch.setattr(application, 'configured_storage', lambda: store)
    client.generate_presigned_url.return_value = 'https://example.invalid/private'
    client.data = image_bytes()

    def read(**kwargs):
        assert not db.in_transaction()
        return {'Body': BytesIO(client.data)}

    def write(**kwargs):
        assert not db.in_transaction()
        return {}

    client.head_object.side_effect = lambda **kwargs: {'ContentLength': len(client.data)}
    client.get_object.side_effect = read
    client.put_object.side_effect = write
    return client


def metadata(data, **changes):
    return dict(purpose='post_cover', filename='cover.png', content_type='image/png',
                size_bytes=len(data)) | changes


def intent(http_api, transport, **changes):
    client, _, owner, *_ = http_api
    response = client.post(INTENTS, headers=auth(owner), json=metadata(transport.data, **changes))
    assert response.status_code == 201
    assert response.headers['cache-control'] == 'no-store'
    result = response.json()
    assert result['upload']['method'] == 'PUT'
    assert result['upload']['headers']['Content-Type'] == changes.get('content_type', 'image/png')
    assert result['upload']['max_size_bytes'] == 5242880
    return result['media_id']


def media_url(media_id):
    return f'/api/v1/media/{media_id}'


@pytest.mark.parametrize('fmt,mime,suffix', [('PNG', 'image/png', 'png'), ('JPEG', 'image/jpeg', 'jpg')])
def test_private_cover_round_trip(http_api, transport, fmt, mime, suffix):
    client, db, owner, viewer, admin, _, _, folder = http_api
    author, reader = auth(owner), auth(viewer)
    transport.data = image_bytes(fmt=fmt)
    mid = intent(http_api, transport, filename='cover.' + suffix, content_type=mime)
    path = media_url(mid)
    signed = transport.generate_presigned_url.call_args.kwargs
    assert signed['Params']['Bucket'] == 'temporary' and signed['Params']['Key'].startswith('pending/')
    assert signed['ExpiresIn'] == 300
    assert client.put(path + '/completion', headers=reader).status_code == 404
    post = {'title': 'Private cover', 'content': 'Body', 'cover_media_id': mid}
    assert client.post(POSTS, headers=author, json=post).status_code == 409
    ready = client.put(path + '/completion', headers=author)
    assert ready.status_code == 200 and ready.json()['status'] == 'ready'
    assert client.put(path + '/completion', headers=author).json() == ready.json()
    transport.put_object.assert_called_once()
    put = transport.put_object.call_args.kwargs
    assert put['Bucket'] == 'verified' and put['Key'].startswith('post-covers/')
    assert put['ContentType'] == mime and put['CacheControl'] == 'private, no-store'
    assert b'must disappear' not in put['Body']
    assert db.get(Media, mid).final_key == put['Key']
    assert not folder.exists()
    assert client.post(POSTS, headers=reader, json=post).status_code == 404
    assert client.post(POSTS, headers=author, json=post | {'cover_image': None}).status_code == 422
    created = client.post(POSTS, headers=author, json=post)
    assert created.status_code == 201
    pid = created.json()['id']
    assert created.json()['cover_image'] is None and db.get(Post, pid).cover_media_id == mid
    assert client.post(POSTS, headers=author, json=post).status_code == 409
    assert client.delete(path, headers=author).status_code == 409
    access = path + '/access-url'
    assert client.get(access, headers=reader).status_code == 404
    assert client.get(access, headers=author).status_code == 200
    assert transport.generate_presigned_url.call_args.kwargs['ExpiresIn'] == 60
    assert client.put(f'/api/v1/admin/posts/{pid}/moderation', headers=auth(admin),
                      json={'status': 'active'}).status_code == 200
    visible = client.get(access, headers=reader, params={'post_id': pid})
    assert visible.status_code == 200 and 'no-store' in visible.headers['cache-control']
    assert transport.generate_presigned_url.call_args.kwargs['ExpiresIn'] == 300
    assert client.get(f'{POSTS}/{pid}', headers=reader).json()['cover_media_id'] == mid
    profile = client.get(f'/api/v1/users/by-username/{owner.username}/posts', headers=reader).json()
    assert any(row['cover_media_id'] == mid for row in profile)
    feed = client.get('/api/v1/feed', headers=reader).json()['items']
    assert any(row['cover_media_id'] == mid for row in feed)
    assert client.put(f'{POSTS}/{pid}/bookmarks/me', headers=reader).status_code == 200
    bookmarks = client.get('/api/v1/users/me/bookmarks', headers=reader).json()
    assert any(row['cover_media_id'] == mid for row in bookmarks)
    share = client.post(f'{POSTS}/{pid}/shares', headers=reader, json={}).json()['post_id']
    assert client.get(f'{POSTS}/{share}', headers=reader).json()['cover_media_id'] == mid
    assert client.get(access, headers=reader, params={'post_id': share}).status_code == 200
    edit = client.patch(f'{POSTS}/{pid}', headers=author, json={'content': 'Changed'})
    assert edit.json()['cover_media_id'] == mid
    assert client.get(access, headers=reader, params={'post_id': share}).status_code == 404
    assert client.delete(f'{POSTS}/{pid}', headers=author).status_code == 204
    assert client.get(access, headers=author).status_code == 404
    assert client.get(access, headers=auth(admin), params={'post_id': share}).status_code == 404


def test_replace_and_remove_cover_without_deleting_attached_objects(http_api, transport):
    client, db, owner, _, _, post, *_ = http_api
    headers = auth(owner)
    path = f'{POSTS}/{post.id}'
    first, second = intent(http_api, transport), intent(http_api, transport)
    for mid in (first, second):
        assert client.put(media_url(mid) + '/completion', headers=headers).status_code == 200
        result = client.patch(path, headers=headers, json={'cover_media_id': mid})
        assert result.status_code == 200
        assert result.json()['cover_image'] is None and result.json()['cover_media_id'] == mid
    assert client.patch(path, headers=headers, json={'cover_image': 'https://example.invalid/new'}).status_code == 422
    assert db.get(Post, post.id).cover_media_id == second
    removed = client.patch(path, headers=headers, json={'cover_media_id': None})
    assert removed.status_code == 200 and removed.json()['cover_media_id'] is None
    application.cleanup_media(db, first)
    application.cleanup_media(db, second)
    transport.delete_object.assert_not_called()


def test_tampered_content_expiry_and_quota(http_api, transport):
    client, db, owner, *_ = http_api
    headers = auth(owner)
    for changes, status in [({'filename': '../x.png'}, 415), ({'content_type': 'image/gif'}, 415),
                            ({'size_bytes': 5242881}, 413), ({'owner_id': owner.id}, 422)]:
        assert client.post(INTENTS, headers=headers, json=metadata(transport.data, **changes)).status_code == status
    assert db.query(Media).count() == 0
    wrong = intent(http_api, transport, size_bytes=1)
    assert client.put(media_url(wrong) + '/completion', headers=headers).status_code == 422
    assert db.get(Media, wrong).status == 'rejected'
    expired = intent(http_api, transport)
    db.get(Media, expired).upload_expires_at = application._now() - timedelta(seconds=1)
    db.commit()
    assert client.put(media_url(expired) + '/completion', headers=headers).status_code == 410
    for _ in range(3):
        intent(http_api, transport)
    assert client.post(INTENTS, headers=headers, json=metadata(transport.data)).status_code == 429
    transport.put_object.assert_not_called()


def test_verification_lease_provider_retry_and_cleanup(http_api, transport):
    client, db, owner, viewer, *_ = http_api
    headers = auth(owner)
    mid = intent(http_api, transport)
    path = media_url(mid)
    media = db.get(Media, mid)
    media.status, media.verification_token = 'verifying', str(uuid4())
    media.verification_lease_until = application._now() + timedelta(minutes=1)
    db.commit()
    pending = client.put(path + '/completion', headers=headers)
    assert pending.status_code == 202 and pending.headers['retry-after'] == '2'
    assert client.delete(path, headers=headers).status_code == 409
    media.verification_lease_until = application._now() - timedelta(seconds=1)
    db.commit()
    transport.put_object.side_effect = ClientError({'Error': {'Code': 'AccessDenied'}}, 'PutObject')
    assert client.put(path + '/completion', headers=headers).status_code == 503
    assert db.get(Media, mid).status == 'pending'
    transport.put_object.side_effect = None
    assert client.put(path + '/completion', headers=headers).status_code == 200
    assert client.delete(path, headers=auth(viewer)).status_code == 404
    assert client.delete(path, headers=headers).status_code == 202
    application.cleanup_media(db, mid)
    transport.delete_object.assert_not_called()
    media.upload_expires_at = application._now() - timedelta(minutes=2)
    media.cleanup_after = application._now() - timedelta(seconds=1)
    db.commit()
    application.cleanup_media(db, mid)
    assert {c.kwargs['Bucket'] for c in transport.delete_object.call_args_list} == {'temporary', 'verified'}
    assert client.delete(path, headers=headers).status_code == 204


def test_decoder_timeout_releases_slot_and_allows_retry(http_api, transport, monkeypatch):
    client, db, owner, *_ = http_api
    mid = intent(http_api, transport)
    path = media_url(mid) + '/completion'
    run = Mock(side_effect=TimeoutExpired('decoder', 15))
    with monkeypatch.context() as patch:
        patch.setattr(verification.subprocess, 'run', run)
        response = client.put(path, headers=auth(owner))
    assert response.status_code == 503 and response.json()['code'] == 'MEDIA_VERIFICATION_BUSY'
    assert run.call_args.kwargs['timeout'] == application.settings.media_verification_timeout_seconds
    assert str(application.settings.media_verification_memory_mib) in run.call_args.args[0]
    assert not any(k.startswith('R2_') for k in run.call_args.kwargs['env'])
    assert db.get(Media, mid).status == 'pending'
    transport.put_object.assert_not_called()
    assert client.put(path, headers=auth(owner)).status_code == 200


def test_unavailable_storage_has_no_local_fallback(http_api, monkeypatch):
    client, db, owner, _, _, _, _, directory = http_api
    monkeypatch.setattr(application, 'configured_storage', Mock(side_effect=MediaError('MEDIA_STORAGE_UNAVAILABLE')))
    result = client.post(INTENTS, headers=auth(owner), json=metadata(image_bytes()))
    assert result.status_code == 503 and result.json()['code'] == 'MEDIA_STORAGE_UNAVAILABLE'
    assert db.query(Media).count() == 0 and not directory.exists()
