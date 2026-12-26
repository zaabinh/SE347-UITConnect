"""Frontend inventory must prove real, mounted API consumption."""

from collections import Counter
from graphlib import TopologicalSorter
import json
from pathlib import Path
import shutil

import pytest

from app.factory import create_app
from scripts.api_baseline import ROOT
from scripts.render_api_contract import frontend_import_graph, has_frontend_invocation, validate_frontend_inventory


@pytest.fixture(scope='module')
def schema():
    return create_app().openapi()


@pytest.fixture
def inventory_root(tmp_path):
    for directory in ('app', 'features', 'shared'):
        shutil.copytree(ROOT / 'frontend' / directory, tmp_path / 'frontend' / directory)
    target = tmp_path / 'backend/tests/frontend_api_inventory.json'
    target.parent.mkdir(parents=True)
    shutil.copy2(ROOT / 'backend/tests/frontend_api_inventory.json', target)
    return tmp_path


def rewrite_inventory(root: Path, change):
    path = root / 'backend/tests/frontend_api_inventory.json'
    inventory = json.loads(path.read_text(encoding='utf-8'))
    change(inventory['operations'])
    path.write_text(json.dumps(inventory, ensure_ascii=False), encoding='utf-8')


def test_side_effect_imports_are_included_in_boundary_checks(tmp_path):
    source = 'frontend/shared/setup.ts'
    target = 'frontend/features/auth/components/private.tsx'
    for name in (source, target, 'frontend/shared/styles.css'):
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch()
    (tmp_path / source).write_text(
        "import './styles.css';\nimport '@/features/auth/components/private';\n", encoding='utf-8',
    )
    (tmp_path / target).write_text('import "../../../shared/setup"', encoding='utf-8')
    _, edges = frontend_import_graph(tmp_path)
    assert edges == {source: {target}, target: {source}}


def test_frontend_imports_respect_feature_boundaries():
    sources, edges = frontend_import_graph()
    # Include re-exports and dynamic imports, even on screens without an API call.
    assert set(TopologicalSorter(edges).static_order()) == set(sources)
    for source, targets in edges.items():
        _, layer, owner, *_ = source.split('/')
        for target in targets:
            _, dependency, feature, *rest = target.split('/')
            edge = f'{source} -> {target}'
            if layer == 'shared':
                assert dependency == 'shared', edge
            if layer == 'features':
                assert dependency != 'app', edge
            if dependency == 'features' and (layer != 'features' or owner != feature):
                # Other features can use top-level exports. Only routes can mount screens.
                assert len(rest) == 1 or (layer == 'app' and rest[0] == 'screens'), edge


def test_inventory_covers_every_operation_with_truthful_status(schema):
    rows = validate_frontend_inventory(schema)
    assert len(rows) == 64
    assert {row['operation_id'] for row in rows if row['status'] == 'Planned'} == {
        'auth_google_callback', 'auth_google_login', 'auth_verify_email', 'auth_resend_verification',
    }
    assert Counter(row['status'] for row in rows) == {
        'Integrated': 48, 'Planned': 4, 'No Consumer': 12,
    }


@pytest.mark.parametrize(('source', 'expected'), [
    ('const request = next ? bookmarkPost(id) : unbookmarkPost(id);', True),
    ('bookmarkPost <string> (id);', True),
    ('function bookmarkPost(id): Promise<void> {}', False),
    ('bookmarkPost(id): Promise<void>;', False),
    ('/* bookmarkPost(id) */ "bookmarkPost(id)"; // bookmarkPost(id)', False),
    ('const text = `bookmarkPost(id)`;', False),
])
def test_invocation_detection_distinguishes_ternaries_from_declarations(source, expected):
    assert has_frontend_invocation(source, 'bookmarkPost') == expected


@pytest.mark.parametrize('change', [
    lambda rows: rows.pop(),
    lambda rows: rows.append(rows[0]),
])
def test_inventory_rejects_missing_or_duplicate_operations(schema, inventory_root, change):
    rewrite_inventory(inventory_root, change)
    with pytest.raises(AssertionError, match='cover every live operation exactly once'):
        validate_frontend_inventory(schema, inventory_root)


def test_inventory_rejects_stale_consumer_reference(schema, inventory_root):
    def change(rows):
        row = next(item for item in rows if item['status'] == 'Integrated')
        row['consumers'][0]['symbol'] = 'missingConsumerCall'

    rewrite_inventory(inventory_root, change)
    with pytest.raises(AssertionError, match='Stale frontend reference'):
        validate_frontend_inventory(schema, inventory_root)


def test_unused_client_declaration_cannot_be_labeled_integrated(schema, inventory_root):
    def change(rows):
        row = next(item for item in rows if item['operation_id'] == 'recommendations_list_collaborative')
        row['status'] = 'Integrated'
        row['consumers'] = list(row['clients'])

    rewrite_inventory(inventory_root, change)
    with pytest.raises(AssertionError, match='Import/declaration alone is not an invocation'):
        validate_frontend_inventory(schema, inventory_root)
