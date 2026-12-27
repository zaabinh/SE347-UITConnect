"""Avatar uploads and /uploads over real HTTP, with only the R2 transport substituted."""

from io import BytesIO
from subprocess import TimeoutExpired
from threading import BoundedSemaphore, Timer
from unittest.mock import Mock
from uuid import uuid1, uuid4

import pytest
from botocore.exceptions import ClientError
from fastapi.testclient import TestClient
from PIL import Image
from pydantic import SecretStr

from app import factory
from app.modules.media import application, verification
from app.modules.media.policy import MAX_BYTES, MediaError
from app.modules.media.storage import R2Config, R2Storage
from test_api_security_v1 import assert_problem, auth, http_api  # noqa: F401 - shared HTTP/SQLite fixture
from test_media_primitives import image_bytes

IMAGES = '/api/v1/media/images'
CACHE = 'public, max-age=31536000, immutable'


def configure(monkeypatch, **values):
    monkeypatch.setattr(application, 'settings', application.settings.model_copy(update=values))


@pytest.fixture
def r2(http_api, monkeypatch):
    """An in-memory media bucket. R2 must never be called while a transaction is open."""
    _, db, *_ = http_api
    client = Mock()
    client.objects = {}

    def put(**kwargs):
        assert not db.in_transaction()
        client.objects[kwargs['Bucket'], kwargs['Key']] = kwargs['Body']
        return {}

    def get(**kwargs):
        try:
            return {'Body': BytesIO(client.objects[kwargs['Bucket'], kwargs['Key']])}
        except KeyError:
            raise ClientError({'Error': {'Code': 'NoSuchKey'}}, 'GetObject') from None

    client.put_object.side_effect, client.get_object.side_effect = put, get
    store = R2Storage(R2Config('https://' + 'a' * 32 + '.r2.cloudflarestorage.com',
                               'temporary', 'verified', 'test', 'test'), client=client)
    monkeypatch.setattr(application, 'configured_storage', lambda: store)
    configure(monkeypatch, r2_enabled=True, r2_uploads_bucket='temporary', r2_media_bucket='verified',
              r2_access_key_id=SecretStr('test'), r2_secret_access_key=SecretStr('test'))
    return client


@pytest.fixture
def slots(monkeypatch):
    """One verification slot, as on a small server."""
    semaphore = BoundedSemaphore(1)
    monkeypatch.setattr(application, '_verification_slots', semaphore)
    return semaphore


def upload(http_api, data, mime='image/png', name='../../evil.exe'):
    client, _, owner, *_ = http_api
    return client.post(IMAGES, headers=auth(owner), files={'file': (name, data, mime)})


def path_of(response):
    assert response.status_code == 201, response.text
    assert response.json().keys() == {'url'}
    return response.json()['url'].removeprefix('http://testserver')


def private_photo():
    """A sideways 40x30 phone photo with a private note in its metadata."""
    output = BytesIO()
    with Image.new('RGB', (40, 30), 'red') as image:
        exif = image.getexif()
        exif[0x010E], exif[0x0112] = 'private note', 6
        image.save(output, format='JPEG', exif=exif)
    assert b'private note' in output.getvalue()
    return output.getvalue()


def test_png_round_trip_without_metadata_or_disk(http_api, r2):
    client, *_, folder = http_api
    path = path_of(upload(http_api, image_bytes()))
    (bucket, key), stored = r2.objects.popitem()
    assert (bucket, key) == ('verified', 'avatars/' + path.removeprefix('/uploads/')) and key.endswith('.png')
    assert b'must disappear' not in stored
    r2.objects[bucket, key] = stored
    put = r2.put_object.call_args.kwargs
    assert put['ContentType'] == 'image/png' and put['CacheControl'] == CACHE
    # No Authorization header: <img> tags cannot send one.
    response = client.get(path)
    assert response.status_code == 200 and response.content == stored
    assert response.headers['content-type'] == 'image/png'
    assert response.headers['x-content-type-options'] == 'nosniff'
    assert response.headers['cache-control'] == CACHE
    head = client.head(path)
    assert head.status_code == 200 and head.content == b''
    for name in ('content-type', 'content-length', 'cache-control', 'x-content-type-options'):
        assert head.headers[name] == response.headers[name]
    assert not folder.exists()


def test_jpeg_is_turned_upright_and_loses_private_metadata(http_api, r2):
    client, *_ = http_api
    path = path_of(upload(http_api, private_photo(), 'image/jpeg'))
    response = client.get(path)
    assert path.endswith('.jpg') and response.headers['content-type'] == 'image/jpeg'
    assert b'private note' not in response.content
    with Image.open(BytesIO(response.content)) as image:
        assert image.size == (30, 40) and not image.getexif()


def test_user_without_a_completed_profile_can_upload(http_api, r2):
    _, db, owner, *_ = http_api
    owner.username = None
    db.commit()
    path_of(upload(http_api, image_bytes()))


@pytest.mark.parametrize('data,mime,status,code', [
    (b'GIF89a', 'image/gif', 400, 'BAD_REQUEST'),
    (image_bytes(), 'image/jpeg', 400, 'BAD_REQUEST'),
    (b'', 'image/png', 400, 'BAD_REQUEST'),
    (b'\x89PNG\r\n\x1a\nbroken', 'image/png', 422, 'MEDIA_INVALID_IMAGE'),
    (b'\x89PNG\r\n\x1a\n' + b'x' * MAX_BYTES, 'image/png', 413, 'PAYLOAD_TOO_LARGE'),
    (image_bytes((4000, 2001)), 'image/png', 422, 'MEDIA_INVALID_IMAGE'),
], ids=['type', 'signature', 'empty', 'broken', 'over-5-mib', 'over-8-mp'])
def test_rejected_images_are_not_stored(http_api, r2, slots, data, mime, status, code):
    *_, folder = http_api
    assert assert_problem(upload(http_api, data, mime), status)['code'] == code
    assert not r2.objects and not folder.exists()
    assert slots.acquire(blocking=False)


def test_upload_waits_briefly_for_a_busy_verifier(http_api, r2, slots, monkeypatch):
    *_, folder = http_api
    slots.acquire()
    monkeypatch.setattr(application, 'AVATAR_SLOT_WAIT_SECONDS', 0.05)
    response = upload(http_api, image_bytes())
    assert assert_problem(response, 503)['code'] == 'MEDIA_VERIFICATION_BUSY'
    assert not r2.objects and not folder.exists()

    monkeypatch.setattr(application, 'AVATAR_SLOT_WAIT_SECONDS', 10)
    Timer(0.3, slots.release).start()
    path_of(upload(http_api, image_bytes()))
    assert slots.acquire(blocking=False)


def test_decoder_timeout_releases_the_slot(http_api, r2, slots, monkeypatch):
    with monkeypatch.context() as patch:
        patch.setattr(verification.subprocess, 'run', Mock(side_effect=TimeoutExpired('decoder', 15)))
        assert assert_problem(upload(http_api, image_bytes()), 503)['code'] == 'MEDIA_VERIFICATION_BUSY'
    path_of(upload(http_api, image_bytes()))


def test_a_slow_r2_write_does_not_hold_the_slot(http_api, r2, slots):
    save = r2.put_object.side_effect

    def put(**kwargs):
        assert slots.acquire(blocking=False)
        slots.release()
        return save(**kwargs)

    r2.put_object.side_effect = put
    path_of(upload(http_api, image_bytes()))


def test_r2_failure_never_falls_back_to_disk(http_api, r2):
    client, *_, folder = http_api
    path = path_of(upload(http_api, image_bytes()))
    denied = ClientError({'Error': {'Code': 'AccessDenied', 'Message': 'private detail'}}, 'S3')
    r2.put_object.side_effect = r2.get_object.side_effect = denied
    for response in (upload(http_api, image_bytes()), client.get(path)):
        assert assert_problem(response, 503)['code'] == 'MEDIA_STORAGE_UNAVAILABLE'
        assert 'private detail' not in response.text
    assert client.get(path).headers['cache-control'] == 'no-store'
    assert not folder.exists()


@pytest.mark.parametrize('values', [
    {'app_env': 'production'}, {'app_env': 'staging'},
    {'app_env': 'development', 'r2_enabled': True, 'r2_media_bucket': 'only-a-bucket'},
], ids=['production', 'staging', 'incomplete-r2'])
def test_missing_r2_is_an_outage_outside_local_development(http_api, monkeypatch, values):
    client, *_, folder = http_api
    configure(monkeypatch, **values)
    for response in (upload(http_api, image_bytes()), client.get(f'/uploads/{uuid4()}.png')):
        assert assert_problem(response, 503)['code'] == 'MEDIA_STORAGE_UNAVAILABLE'
    assert not folder.exists()


@pytest.mark.parametrize('values', [
    {'app_env': 'development', 'r2_enabled': False},
    {'app_env': 'development', 'r2_enabled': True, 'r2_uploads_bucket': '', 'r2_media_bucket': '',
     'r2_access_key_id': SecretStr(''), 'r2_secret_access_key': SecretStr('')},
], ids=['disabled', 'blank'])
def test_development_without_r2_uses_the_disk(http_api, monkeypatch, tmp_path, values):
    _, _, owner, *_ , folder = http_api
    configure(monkeypatch, **values)
    data = image_bytes()
    path = path_of(upload(http_api, data))
    assert (folder / path.removeprefix('/uploads/')).read_bytes() == data

    monkeypatch.setattr(factory, 'settings', factory.settings.model_copy(update={'upload_dir': str(folder)}))
    with_files = TestClient(factory.create_app())
    response = with_files.get(path)
    assert response.status_code == 200 and response.content == data
    assert response.headers['content-type'] == 'image/png'
    assert response.headers['x-content-type-options'] == 'nosniff' and response.headers['cache-control'] == CACHE
    assert assert_problem(with_files.get(f'/uploads/{uuid4()}.png'), 404)
    with_files.close()


def test_an_existing_local_file_is_served_before_r2(http_api, r2, monkeypatch, tmp_path):
    name = f'{uuid4()}.jpg'
    (tmp_path / name).write_bytes(b'old avatar')
    monkeypatch.setattr(factory, 'settings', factory.settings.model_copy(update={'upload_dir': str(tmp_path)}))
    client = TestClient(factory.create_app())
    assert client.get(f'/uploads/{name}').content == b'old avatar'
    assert client.head(f'/uploads/{name}').headers['content-length'] == '10'
    client.close()
    r2.get_object.assert_not_called()


COVER = f'{uuid4()}/{uuid4()}/{uuid4()}.png'


@pytest.mark.parametrize('name', [
    f'{uuid4()}.png'.upper(), f'{uuid1()}.png', f'{uuid4()}.jpeg', f'{uuid4()}.png.exe', f'{uuid4()}', 'x.png',
    f'{uuid4()}.png%0A', '%00', f'post-covers/{COVER}', f'post-covers%2F{COVER.replace("/", "%2F")}',
    f'..%2Fpost-covers%2F{uuid4()}.png', f'..%5C..%5C{uuid4()}.png', f'pending%2F{uuid4()}%2F{uuid4()}',
    '..%2F.env', 'a' * 5000,
])
def test_bad_names_and_private_covers_are_not_found(http_api, r2, name):
    client, *_ = http_api
    for prefix in ('post-covers', 'pending'):
        r2.objects['verified', f'{prefix}/{COVER}'] = r2.objects['temporary', f'{prefix}/{COVER}'] = b'private'
    response = client.get(f'/uploads/{name}')
    assert_problem(response, 404)
    assert 'max-age' not in response.headers.get('cache-control', '')
    r2.get_object.assert_not_called()


def test_missing_avatar_is_not_found_and_not_cached(http_api, r2):
    client, *_ = http_api
    for response in (client.get(f'/uploads/{uuid4()}.png'), client.head(f'/uploads/{uuid4()}.png')):
        assert response.status_code == 404 and response.headers['cache-control'] == 'no-store'
    assert client.post(f'/uploads/{uuid4()}.png').status_code == 405


def test_avatar_storage_checks_its_prefix_and_caps_reads(http_api, r2):
    storage = application.configured_storage()
    image = Mock(data=b'x', content_type='image/png')
    for key in ('post-covers/a.png', 'pending/a.png', 'avatars/../post-covers/a.png', 'avatars//a.png'):
        with pytest.raises(MediaError, match='MEDIA_INVALID_KEY'):
            storage.read_avatar(key)
        with pytest.raises(MediaError, match='MEDIA_INVALID_KEY'):
            storage.write_avatar(key, image)
    with pytest.raises(MediaError, match='MEDIA_INVALID_KEY'):
        storage.write_verified('avatars/a.png', image)
    with pytest.raises(MediaError, match='MEDIA_INVALID_KEY'):
        storage.create_read_url('avatars/a.png', 60)
    assert not r2.objects

    body = BytesIO(b'x' * (MAX_BYTES + 100_000))
    r2.get_object.side_effect = lambda **kwargs: {'Body': body}
    body.close = Mock()
    with pytest.raises(MediaError, match='PAYLOAD_TOO_LARGE'):
        storage.read_avatar('avatars/a.png')
    assert body.tell() == MAX_BYTES + 1
    body.close.assert_called_once()


def test_uploads_route_stays_out_of_the_public_contract():
    assert not [path for path in factory.create_app().openapi()['paths'] if path.startswith('/uploads')]
