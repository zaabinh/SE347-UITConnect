"""Keep the checked-in Postman catalog aligned with the running API, without credentials."""

import json
from pathlib import Path
import re

from app.factory import create_app


ROOT = Path(__file__).resolve().parents[2]
POSTMAN = ROOT / 'postman'


def collection():
    return json.loads((POSTMAN / 'UITConnect.postman_collection.json').read_text(encoding='utf-8'))


def test_postman_catalog_covers_runtime_operations_and_preserves_auth_and_status():
    document = collection()
    assert document['info']['schema'].endswith('/v2.1.0/collection.json')
    catalog = {item['name']: item for folder in document['item']
               if int(folder['name'][:2]) < 90 for item in folder['item']
               if item['name'] != 'system_openapi (framework document)'}
    operations = {operation['operationId']: (method, path, operation)
                  for path, methods in create_app().openapi()['paths'].items()
                  for method, operation in methods.items() if 'operationId' in operation}
    assert catalog.keys() == operations.keys()
    for identifier, (method, path, operation) in operations.items():
        item = catalog[identifier]
        request = item['request']
        assert request['method'] == method.upper(), identifier
        path = re.sub(r'\{([^}]+)\}', lambda match: '{{' + {
            'user_id': 'target_user_id', 'username': 'target_username',
        }.get(match[1], match[1]) + '}}', path)
        assert request['url'].split('?')[0] == '{{base_url}}' + path, identifier
        public = not operation.get('security')
        assert (request.get('auth', {}).get('type') == 'noauth') == public, identifier
        if identifier.startswith('admin_'):
            assert request['auth']['bearer'][0]['value'] == '{{admin_access_token}}'
        before = '\n'.join(item['event'][0]['script']['exec'])
        status = re.search(r"set\('expected_status', (\d+)\)", before)[1]
        assert status in operation['responses'], identifier
        assert 200 <= int(status) < 400
        content = operation.get('requestBody', {}).get('content', {})
        if 'application/json' in content:
            assert request['body']['mode'] == 'raw'
            json.loads(request['body']['raw'])
        elif 'multipart/form-data' in content:
            assert request['body']['mode'] == 'formdata'
        else:
            assert 'body' not in request


def test_postman_environment_exports_have_no_credentials_ids_or_remote_origins():
    for name in ('Local', 'Staging', 'VPS'):
        environment = json.loads((POSTMAN / 'environments' / f'{name}.postman_environment.json').read_text(encoding='utf-8'))
        values = {entry['key']: entry['value'] for entry in environment['values']}
        assert len(values) == len(environment['values'])
        for key, value in values.items():
            if key in ('base_url', 'frontend_url'):
                assert value == ({'base_url': 'http://localhost:8000',
                                  'frontend_url': 'http://localhost:3000'}[key] if name == 'Local' else '')
            elif key in ('run_catalog', 'run_disabled', 'run_external', 'run_media'):
                assert value == 'false'
            else:
                assert value == '', (name, key)
        assert not {'DATABASE_URL', 'JWT_SECRET_KEY', 'RESEND_API_KEY'} & values.keys()


def test_postman_embedded_response_definitions_match_generated_openapi():
    definitions = create_app().openapi()['components']['schemas']
    definitions = json.loads(json.dumps(definitions).replace('#/components/schemas/', '#/definitions/'))

    def without_annotations(value):
        if isinstance(value, dict):
            return {key: without_annotations(item) for key, item in value.items()
                    if key not in ('examples', 'example', 'contentMediaType')}
        if isinstance(value, list):
            return [without_annotations(item) for item in value]
        return value

    embedded = next(item['value'] for item in collection()['variable']
                    if item['key'] == 'response_definitions')
    assert json.loads(embedded) == without_annotations(definitions)


def test_postman_unsupported_integrations_are_explicitly_opt_in():
    document = collection()
    catalog = {item['name']: item for folder in document['item']
               if int(folder['name'][:2]) < 90 for item in folder['item']}
    for identifier, flag in (
        ('auth_verify_email', 'run_disabled'), ('auth_resend_verification', 'run_disabled'),
        ('auth_google_login', 'run_external'), ('auth_google_callback', 'run_external'),
        ('auth_google_exchange', 'run_external'),
        ('auth_forgot_password', 'run_external'), ('auth_reset_password', 'run_external'),
        ('media_upload_image', 'run_media'),
    ):
        before = '\n'.join(catalog[identifier]['event'][0]['script']['exec'])
        assert flag in before
        assert 'pm.execution.skipRequest()' in before
    assert 'pm.sendRequest' not in json.dumps(document)
