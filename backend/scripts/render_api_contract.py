"""Render the single Vietnamese API reference from live OpenAPI and reviewed behavior.

Run from backend: python -m scripts.render_api_contract
This is a synchronized documentation renderer, not a second OpenAPI specification.
"""

import json
import re
from collections import Counter
from pathlib import Path

from scripts.check_api_contract import contract_digest, frozen_contract, validate_documentation, validate_implementation

ROOT = Path(__file__).resolve().parents[2]
MODELS = {}


INFRA_FRONTEND_OWNERS = 'Bình + Na'
AUTH_FRONTEND_OWNERS = 'Thiện + Na'
USER_NOT_FOUND_ERROR = '404 NOT_FOUND: username không tồn tại.'
POST_VISIBILITY_ERROR = '404 NOT_FOUND: bài thiếu/deleted; 403 FORBIDDEN: không có quyền xem.'
EXAMPLE_TIMESTAMP = '2026-11-19T12:00:00Z'


def resolve_frontend_import(root, file, specifier):
    if specifier.startswith('@/'):
        base = root / 'frontend' / specifier[2:]
    elif specifier.startswith('.'):
        base = (root / file).parent / specifier
    else:
        return None
    for candidate in (base, Path(str(base) + '.ts'), Path(str(base) + '.tsx'), base / 'index.ts', base / 'index.tsx'):
        if candidate.is_file():
            return candidate.resolve().relative_to(root.resolve()).as_posix()
    return None


def frontend_import_graph(root=ROOT):
    """Resolve local TS imports/re-exports and dynamic imports, without running Next.js.

    Reachability is supporting evidence, not a claim of browser execution. Reviewed
    call sites in frontend_api_inventory.json distinguish live calls from unused helpers.
    """
    sources = {}
    for directory in ('app', 'features', 'shared'):
        for path in (root / 'frontend' / directory).rglob('*'):
            if path.suffix in ('.ts', '.tsx'):
                text = path.read_text(encoding='utf-8')
                text = re.sub(r'/\*.*?\*/', '', text, flags=re.DOTALL)
                text = re.sub(r'(?m)^\s*//[^\n]*', '', text)
                sources[path.relative_to(root).as_posix()] = text
    edges = {}
    for file, text in sources.items():
        imports = re.findall(
            r'\bfrom\s+[\'"]([^\'"]+)[\'"]|\bimport\s*\(\s*[\'"]([^\'"]+)[\'"]\s*\)'
            r'|(?:^|;)\s*import\s*[\'"]([^\'"]+)[\'"]', text, re.MULTILINE,
        )
        targets = set()
        for match in imports:
            specifier = next(part for part in match if part)
            target = resolve_frontend_import(root, file, specifier)
            if target and target.endswith(('.ts', '.tsx')):
                targets.add(target)
        edges[file] = targets
    return sources, edges


def strip_frontend_literals(source):
    parts = []
    position = 0
    while position < len(source):
        start = position
        if source.startswith('//', position):
            end = source.find('\n', position)
            position = len(source) if end < 0 else end
        elif source.startswith('/*', position):
            end = source.find('*/', position + 2)
            position = len(source) if end < 0 else end + 2
        elif source[position] in ('"', "'", '`'):
            position = quoted_literal_end(source, position)
        else:
            parts.append(source[position])
            position += 1
            continue
        parts.append(' ' * (position - start))
    return ''.join(parts)


def quoted_literal_end(source, start):
    position = start + 1
    while position < len(source):
        if source[position] == source[start]:
            return position + 1
        position += 2 if source[position] == '\\' else 1
    return len(source)


def call_end(lexical, position):
    depth = 1
    while position < len(lexical) and depth:
        if lexical[position] == '(':
            depth += 1
        elif lexical[position] == ')':
            depth -= 1
        position += 1
    return None if depth else position


def has_frontend_invocation(source, symbol):
    """Recognize reviewed direct calls, excluding declarations and quoted examples.

    This deliberately does not claim full TS control-flow analysis. Strip literals
    and comments before looking for calls; a function/method declaration or type
    signature cannot establish frontend consumption.
    """
    lexical = strip_frontend_literals(source)
    pattern = r'(?<![\w$])' + re.escape(symbol) + r'\s*(?:<[^;{}()]*>\s*)?\('
    for match in re.finditer(pattern, lexical):
        declaration_prefix = lexical[:match.start()].rstrip().removesuffix('*').rstrip()
        if re.search(r'\bfunction$', declaration_prefix):
            continue
        position = call_end(lexical, match.end())
        if position is None:
            continue
        following = lexical[position:].lstrip()
        line_prefix = lexical[:match.start()].rsplit('\n', 1)[-1]
        if following.startswith('{') or (following.startswith(':') and '?' not in line_prefix):
            continue  # method implementation / TS declaration return annotation
        return True
    return False


def frontend_reaches(edges, start, target):
    pending, visited = [start], set()
    while pending:
        file = pending.pop()
        if file == target:
            return True
        if file not in visited:
            visited.add(file)
            pending.extend(edges.get(file, ()))
    return False


def validate_frontend_row(row, sources, root, pages, edges):
    assert row['status'] in {'Integrated', 'Mocked', 'Planned', 'No Consumer'}, row['operation_id']
    assert row['maintainer'] and row['notes'], row['operation_id']
    assert row['maintainer'] == 'TBD' or row['maintainer_evidence'], 'Named maintainer needs evidence'
    for reference in row['clients'] + row['consumers']:
        file, symbol = reference['file'], reference['symbol']
        # Planned Google references intentionally point to dormant source.
        source = (root / file).read_text(encoding='utf-8') if row['status'] == 'Planned' else sources.get(file, '')
        assert symbol in source, f'Stale frontend reference: {file}: {symbol}'
    active_pages = sorted({page for page in pages for consumer in row['consumers'] if frontend_reaches(edges, page, consumer['file'])})
    if row['status'] == 'Integrated':
        assert row['clients'] and row['consumers'] and active_pages, f'No reachable application flow: {row["operation_id"]}'
        for consumer in row['consumers']:
            symbol = consumer['symbol']
            if re.fullmatch(r'[A-Za-z_$][\w$]*', symbol):
                assert has_frontend_invocation(sources[consumer['file']], symbol), f'Import/declaration alone is not an invocation: {consumer}'
    row['pages'] = active_pages


def validate_frontend_inventory(schema, root=ROOT):
    """Fail on missing/duplicate operations, stale evidence, or unmounted integrations."""
    inventory = json.loads((root / 'backend/tests/frontend_api_inventory.json').read_text(encoding='utf-8'))
    rows = inventory['operations']
    actual = {(method.upper(), path, op['operationId'])
              for path, methods in schema['paths'].items()
              for method, op in methods.items() if method in ('get', 'post', 'put', 'patch', 'delete')}
    recorded = {(row['method'], row['path'], row['operation_id']) for row in rows}
    assert len(rows) == len(recorded) and recorded == actual, 'Frontend inventory must cover every live operation exactly once'
    sources, edges = frontend_import_graph(root)


    pages = [file for file in sources if file.startswith('frontend/app/') and file.endswith('/page.tsx')]
    for row in rows:
        validate_frontend_row(row, sources, root, pages, edges)
    return rows


def source_link(file, symbol=None):
    label = file.removeprefix('frontend/') + (f' :: {symbol}' if symbol else '')
    return f'[{label}](../{file})'


def render_frontend_inventory(schema):
    rows = validate_frontend_inventory(schema)
    counts = Counter(row['status'] for row in rows)
    out = [f'Bao phủ **{len(rows)} operations**: ' + ', '.join(f'**{counts[status]} {status}**' for status in ('Integrated', 'Mocked', 'Planned', 'No Consumer')) + '.\n',
           'Integrated xác nhận call site trong luồng ứng dụng đang được mount/import từ page; không đồng nghĩa đã chạy browser hoặc production smoke. Chỉ có helper chưa được gọi là No Consumer. Planned cần ý định rõ ràng; Google provider sign-in vẫn Deferred, còn callback exchange được tích hợp để nhận one-time code. Mocked nghĩa là luồng thay response API bằng mock; các card mẫu độc lập không biến analytics API thật thành Mocked.\n',
           'Bảng ghi call site và các page tới được qua local import/re-export/dynamic import. Import graph là bằng chứng tĩnh hỗ trợ, không phân tích điều kiện runtime; ghi chú chỉ rõ call gián tiếp qua interceptor, fallback hoặc component chưa mount. API client dùng origin từ NEXT_PUBLIC_API_URL và tự ghép /api/v1. Cập nhật dữ liệu máy backend/tests/frontend_api_inventory.json và chạy renderer; validator kiểm tra coverage, tham chiếu nguồn và page reachability.\n',
           '| Method & Path | Operation ID | Frontend Client | Page / Component | Consumption Status | API Maintainer | Notes |\n|---|---|---|---|---|---|---|\n']
    for row in rows:
        clients = '<br>'.join(source_link(ref['file'], ref['symbol']) for ref in row['clients']) or '—'
        consumers = '<br>'.join(source_link(ref['file'], ref['symbol']) for ref in row['consumers']) or '—'
        if row['pages']:
            consumers += '<br>Pages: ' + '<br>'.join(source_link(page) for page in row['pages'])
        out.append(f'| `{row["method"]} {row["path"]}` | `{row["operation_id"]}` | {clients} | {consumers} | {row["status"]} | {row["maintainer"]} | {row["notes"]} |\n')
    return '\n'.join(out)


def render_maintainers():
    return '''Trách nhiệm dưới đây dựa trên phân công của nhóm trong yêu cầu và issue đang giao trên GitHub; đây là maintainer kỹ thuật, không phải quy trình chữ ký duyệt. Các commit refactor của AI/người tích hợp không tự chứng minh ownership nghiệp vụ. Không suy ra tên thật từ username chưa được xác minh.

| Phạm vi | API Maintainer / phụ trách | Bằng chứng và giới hạn |
|---|---|---|
| System Architecture & DevOps: hạ tầng root/health, deployment, CI/CD và contract governance | Bình (zaabinh) | Phân công nhóm; [#1 API governance](https://github.com/zaabinh/SE347-UITConnect/issues/1), [#2 Infrastructure](https://github.com/zaabinh/SE347-UITConnect/issues/2). Không mặc định Bình là maintainer mọi API. |
| Authentication & User Management: auth, profile-completion, user lookup, profile cá nhân/công khai | Thiện (Thien-create) | Phân công nhóm; [#6 Auth/Resend](https://github.com/zaabinh/SE347-UITConnect/issues/6). Google hiện Deferred. |
| Notifications & Event Flows | Đăng (hmhdang) | Phân công nhóm; [#8 Notification](https://github.com/zaabinh/SE347-UITConnect/issues/8). |
| Posts & Community Interaction (posts, comments, like/bookmark/share/follow, report, upload/object storage); Admin, Moderation & Reporting (users, duyệt bài, report, admin tags, analytics) | Đông (QuangDong-2006) | Phân công nhóm; [#5 R2](https://github.com/zaabinh/SE347-UITConnect/issues/5). Bình phối hợp hạ tầng R2; Ảnh bìa dùng API R2, avatar dùng multipart. |
| Frontend & UI/UX: frontend integration và UI flows | Na (AIVIETNAM-AIO-NguyenNhatAnh) | Phân công nhóm; [#3 Frontend architecture](https://github.com/zaabinh/SE347-UITConnect/issues/3), [#4 API coverage](https://github.com/zaabinh/SE347-UITConnect/issues/4). Đây là frontend responsibility, không gán toàn bộ API backend cho Na. |
| Feed, Search & Recommendation (feed, tags list/trending, recommendations); tag recommendation tương lai | Chiều (hoaichieu-eng) | Phân công nhóm; [#9 Tag suggestion](https://github.com/zaabinh/SE347-UITConnect/issues/9) cùng Na. |
| Feed, Search & Recommendation (cùng Chiều); AI Draft và AI integration | Duy (DuyNgBa) | Phân công nhóm; [#7 AI](https://github.com/zaabinh/SE347-UITConnect/issues/7). |

GitHub PR inventory trả danh sách rỗng khi rà soát; không có PR/review hoặc tag chứng minh revision đã được duyệt làm baseline. Bằng chứng issue thể hiện assignment tại thời điểm kiểm tra, không chứng minh endpoint đã được triển khai hoặc đã release.
'''


def render_compatibility_policy():
    return '''Consistency và backward compatibility là hai kiểm tra độc lập: implementation và tài liệu có thể cùng đổi mà vẫn làm client cũ hỏng. Giữ check hiện có `python -m scripts.check_api_contract --check-docs`; bổ sung baseline OpenAPI thực tế, JSON sắp xếp ổn định và công cụ oasdiff 1.39.0 được pin cùng SHA-256 archive theo platform.

**Trạng thái baseline: approved (15/12/2026).** Bình (zaabinh), owner API governance (#1), duyệt baseline v1 trong [PR #12](https://github.com/zaabinh/SE347-UITConnect/pull/12). Snapshot tại `docs/openapi/approved-v1.json`, metadata tại `docs/openapi/approved-v1.metadata.json`, nguồn commit `fa33563a353ff183d1962e4cfcad368c40eb1005`. Candidate hiện tại là một snapshot riêng, chưa được duyệt; thay đổi tích hợp thêm `POST /api/v1/auth/google/exchange`, `POST /api/v1/auth/change-password`, `GET /api/v1/auth/sessions` và `DELETE /api/v1/auth/sessions/{session_id}`. Tuyệt đối không chép candidate lên approved baseline để làm compatibility check đạt. Cả hai snapshot được sinh bằng FastAPI, không phải OpenAPI viết tay.

Tái tạo từ repository/backend với đúng dependency lock của source:

```sh
python -m scripts.api_baseline --source <full-source-commit-sha>
python -m scripts.api_baseline --verify
python -m scripts.check_api_contract --check-docs --export "${TMPDIR:-/tmp}/uitconnect-openapi.json"
python -m scripts.install_oasdiff
python -m scripts.check_api_compatibility --candidate ../docs/openapi/candidate-v1.json --current "${TMPDIR:-/tmp}/uitconnect-openapi.json"
```

So candidate là kiểm tra chuẩn bị, không phải xác nhận tương thích với bản production đã được duyệt. Công cụ `oasdiff breaking OLD NEW --fail-on WARN` kiểm tra đúng hướng: request client cũ phải còn được backend chấp nhận; response mới phải còn dùng được cho client cũ. Các thay đổi tăng minLength, thêm required request field, xóa operation/response field, đổi kiểu và security là các trường hợp regression cần giữ. Với enum phải xét chiều: **thu hẹp request enum** loại giá trị client cũ đang gửi; **mở rộng response enum** có thể trả giá trị client cũ chưa xử lý — đều có thể breaking. Mở rộng request enum và thu hẹp response enum thường không breaking theo hướng schema này; không đánh đồng mọi enum removal. Thêm capability tương thích có thể qua kiểm tra, nhưng frozen inventory và tài liệu vẫn phải được cập nhật có chủ ý.

**Bootstrap riêng:** nhóm xác nhận snapshot ban đầu trong thay đổi chỉ dành cho baseline, sau khi tái tạo/hash đúng source. Sao candidate và metadata sang `docs/openapi/approved-v1.json` và `approved-v1.metadata.json`, chuyển metadata sang approved với tham chiếu xác nhận có thể kiểm chứng; không trộn thay đổi API breaking vào bước này. Đưa snapshot vào revision được bảo vệ rồi cấu hình repository variable `API_CONTRACT_BASELINE_COMMIT` bằng full 40-character commit SHA. Đây là thiết lập một mốc kỹ thuật đáng tin cậy, không thêm quy trình bắt buộc chữ ký owner/backend/frontend.

CI phải fetch revision bên ngoài PR đó và đọc baseline bằng git show từ SHA đã cấu hình; không đọc trusted baseline chỉ từ file PR vừa sửa. Chưa cấu hình trusted SHA hoặc chưa có approved snapshot → release gate thất bại rõ lý do, không tự chuyển candidate thành approved. `develop` có branch protection. Repository variable `API_CONTRACT_BASELINE_COMMIT` trỏ tới commit chứa approved snapshot; nếu PR được squash khi merge, phải trỏ lại biến này sang commit tương ứng trên `develop`. Kết quả release gate được xác nhận qua run GitHub Actions thực tế, không suy ra từ tài liệu.

Đã chạy cục bộ 20 compatibility regression tests với oasdiff thật: tăng title minLength 5 → 6 bị từ chối dù regenerate tài liệu/fingerprint, thay đổi additive tương thích qua kiểm tra. So current OpenAPI với candidate từ source commit không phát hiện breaking change. Đây không phải xác nhận baseline đã được duyệt. Workflow YAML đã parse; chưa có GitHub Actions run chứng minh release gate trên cloud.

Kiểm chứng cuối đợt API contract finalization sau tích hợp trên nhánh chính: full backend suite **386 passed, 40 warnings trong 339.69s**, exit 0; compatibility suite **20 passed**, inventory regression suite **5 passed**. Frontend contract tests **14/14 passed trong 19.16s**; `npx tsc --noEmit` exit 0. Đây là bằng chứng tự động cục bộ; không thay trạng thái Pending của staging/production/browser/rollback hoặc biến candidate thành approved. Các kết quả theo ngày ở mục 16 là lịch sử kiểm chứng, không bị thay thế bằng kết quả này.

Sau khi có baseline, thay đổi API chính thức đi qua PR với lý do, consumer ảnh hưởng, migration mapping và checklist rollout/rollback, cùng generated OpenAPI, inventory và tài liệu cập nhật. CI giữ cả consistency và compatibility; baseline không được thay chỉ để làm PR breaking đạt. Nếu breaking change có chủ đích, ghi ảnh hưởng và phương án rollout/version riêng trước khi cập nhật mốc tin cậy. Repository/branch protection là cấu hình ngoài source cần kiểm tra riêng; không tuyên bố đã bật chỉ vì có workflow.
'''


def render_deployment_checklist():
    checks = [
        ('A — Local origin/base path', INFRA_FRONTEND_OWNERS, 'Pending', 'frontend/shared/api/axios.ts; docker-compose.yml', 'NEXT_PUBLIC_API_URL là origin http://localhost:8000, client ghép /api/v1. Cần chạy local browser thật; production build bake biến NEXT_PUBLIC vào bundle.'),
        ('A — Staging origin', INFRA_FRONTEND_OWNERS, 'Pending', 'Chưa có staging URL/runtime evidence trong lượt này', 'Xác nhận origin, frontend build environment và backend PUBLIC_API_URL/FRONTEND_URL tại staging.'),
        ('A — Production origin', INFRA_FRONTEND_OWNERS, 'Pending', 'render.yaml: envVars sync:false; frontend/shared/api/axios.ts', 'Đối chiếu deployed frontend build với backend origin thực tế; không dùng URL localhost hoặc ghép /api/v1 hai lần.'),
        ('A — CORS theo environment', 'Bình', 'Pending', 'app/core/config.py; app/factory.py; render.yaml', 'Kiểm tra OPTIONS và request thật từ local/staging/production origin; expose X-Request-ID/Location. Không coi config tồn tại là đã verify live.'),
        ('A — HTTPS/reverse proxy', 'Bình', 'Pending', 'render.yaml; app/core/config.py', 'Xác nhận HTTPS public, header proxy, Location/upload URL và không mixed content trên môi trường thật.'),
        ('B — Register/login', AUTH_FRONTEND_OWNERS, 'Pending', 'auth router; LoginForm/RegisterForm; frontend/tests/api-v1.test.cjs', 'Chạy account thử, kiểm tra profile-completion redirect, lỗi duplicate/password/banned và không lộ secret.'),
        ('B — Access/refresh/logout', AUTH_FRONTEND_OWNERS, 'Pending', 'frontend/shared/api/axios.ts; auth application', 'Kiểm tra hết hạn access, refresh retry một lần, session hết hạn, logout xóa storage; account admin thử riêng.'),
        ('B — Session restore/errors/redirects', AUTH_FRONTEND_OWNERS, 'Pending', 'frontend/features/auth/useAuthGuard.ts; features/users/screens/CompleteProfilePage.tsx', 'Reload protected page, user chưa hoàn thành profile, 401/403 ProblemDetails, frontend redirect và profile-completion v1.'),
        ('B — Google OAuth/callback v1', 'Thiện', 'N/A', 'Auth routes còn đăng ký; RegisterForm nút Google đang comment', 'Google provider sign-in vẫn opt-in/deferred; callback đổi code provider thành one-time code rồi frontend gọi exchange. Local contract coverage không xác nhận Google provider đã cấu hình hoặc chạy trên browser/deployment.'),
        ('C — Xác định frontend đã deploy', INFRA_FRONTEND_OWNERS, 'Pending', 'Mục 17 legacy mapping; chưa có previous deployed frontend artifact', 'API v1 không giữ alias legacy. Nếu frontend production còn gọi route cũ, rollout backend trước sẽ breaking: cần kế hoạch cutover có kiểm soát cùng đợt release, không giả định tương thích.'),
        ('C — DB → backend → smoke → frontend → E2E', INFRA_FRONTEND_OWNERS, 'Pending', 'docker-compose.yml db-init dependency; render.yaml không có preDeployCommand', 'Chạy một migration job riêng, chờ thành công, deploy backend python -m app, smoke backend, deploy frontend đã build đúng origin, rồi E2E. Render phải thực thi migration riêng trước deploy; config hiện không tự đảm bảo bước đó.'),
        ('C — Backend phục vụ frontend trước rollout', 'Bình + Na + maintainer domain liên quan (mục 19)', 'Pending', 'Approved baseline v1 đã có (mục 20); artifacts frontend trước/mới chưa được đối chiếu', 'Chạy smoke với frontend artifact trước và mới; chỉ tiếp tục nếu các request thực tế còn hợp lệ. Dừng rollout nếu thiếu baseline/cutover plan cho legacy routes.'),
        ('D — Migration job độc lập/single runner', 'Bình', 'Pending', 'backend/scripts/migrate.py; docker-compose.yml db-init', 'Không migrate trong startup. Một job chịu trách nhiệm migration, không để từng replica tự chạy; cần xác nhận runtime orchestration Render và khóa tránh hai pipeline triển khai đồng thời.'),
        ('D — Revision/history và SQL connectivity', 'Bình', 'Pending', 'backend/alembic; scripts.migrate status; scripts.db_schema', 'Trên DB đích: kiểm tra current/head và inventory thực tế. /health chỉ liveness, không thay SQL SELECT 1 hoặc query API cần DB.'),
        ('D — Data preservation/expand-contract', 'Bình + maintainer domain liên quan (mục 19)', 'Pending', 'backend/scripts/migration_policy.py; backend/alembic/versions', 'Expand trước, backfill có kiểm chứng, deploy bản tương thích cả schema, chỉ contract khi code cũ không còn chạy; kiểm tra dữ liệu trên DB đích trước/sau.'),
        ('D — Migration failure handling', 'Bình', 'Pending', 'scripts.migrate upgrade; migration policy', 'Migration lỗi: dừng backend/frontend deployment, giữ app cũ nếu schema còn tương thích; xác định revision/catalog thực tế trước retry. Không stamp hoặc down mù để bỏ qua lỗi.'),
        ('E — HTTP integration tự động cục bộ', 'Bình', 'Passed', 'pytest -q tests/test_deployment_smoke.py: 8 passed, 3 warnings, 45.13s; isolated SQLite', 'Đã chạy HTTP register/login/completion, admin tag, pending post → moderation → feed tag, like, refresh/logout và smoke đọc; kiểm tra transport 302/307 không theo redirect hoặc forward bearer, từ chối origin sai. Đây là test app/transport cục bộ, không phải browser hoặc deployed SQL Server.'),
        ('E — Health và database readiness', 'Bình', 'Pending', 'GET /health; scripts.migrate status; DB-backed /api/v1/tags và /api/v1/feed', 'Chạy smoke trên local/staging/production sau deploy; health thành công chưa chứng minh DB truy cập được.'),
        ('E — Auth/current user', AUTH_FRONTEND_OWNERS, 'Pending', 'POST /api/v1/auth/login; GET /api/v1/auth/me; GET /api/v1/users/me', 'Dùng test account/profile hoàn thành; kiểm tra response shape và token handling. Không ghi token/password vào logs hoặc artifacts.'),
        ('E — Create post/feed/tags/interactions', 'Na + Đông + Chiều + Duy', 'Pending', 'posts/feed/tags contract; smoke command của repository', 'Tạo bài có title >=5, trạng thái user thường pending; admin/moderation trước khi kỳ vọng bài ở feed. Like/bookmark PUT/DELETE, comments và report dùng resource thử riêng; không suy ra pending post phải xuất hiện public.'),
        ('E — Browser E2E', 'Na', 'Pending', 'Chưa chạy browser trong checklist này', 'Login → complete profile nếu cần → feed/tag filter → post/detail/comment/like/bookmark → notifications; dashboard mẫu phải có nhãn, không dùng làm bằng chứng analytics.'),
        ('F — Previous backend artifact', 'Bình', 'Pending', 'Chưa có release/image digest và redeploy evidence', 'Lưu previous commit/image digest cùng env; thử redeploy vào environment thử nghiệm trước khi coi rollback sẵn sàng.'),
        ('F — Previous frontend artifact', 'Na + Bình', 'Pending', 'Chưa có previous build ID và restore evidence', 'Giữ build tương ứng NEXT_PUBLIC_API_URL cũ; phục hồi origin/env bằng rebuild nếu cần, không chỉ đổi runtime env của bundle đã bake.'),
        ('F — Schema/config rollback safety', 'Bình + maintainer domain liên quan (mục 19)', 'Pending', 'migration policy expand/contract; env configuration', 'Ưu tiên rollback app trên schema expanded tương thích. Sau destructive/data migration cần recovery riêng; không mặc định alembic downgrade an toàn. Lưu previous env references, không lưu secret trong tài liệu.'),
        ('F — Recovery và post-rollback smoke', INFRA_FRONTEND_OWNERS, 'Pending', 'Quy trình ngay dưới bảng; cần rehearsal evidence', 'Chỉ xác nhận Passed khi đã thử restore artifact và kiểm tra health, SQL, login/current user, feed/tags và chức năng trọng yếu.'),
    ]
    out = ['Checklist này tách bằng chứng mã nguồn khỏi xác minh môi trường. **Pending** không đồng nghĩa Failed; không đánh Passed chỉ vì có config hoặc tests cục bộ. Mỗi environment chưa được kiểm tra giữ Pending. Các test tự động và smoke thực sự đã chạy phải ghi output/CI run hoặc artifact riêng vào Evidence khi cập nhật.\n',
           '| Check | Responsible | Status | Evidence | Notes |\n|---|---|---|---|---|\n']
    for row in checks:
        out.append('| ' + ' | '.join(row) + ' |\n')
    counts = Counter(row[2] for row in checks)
    out.extend([
        '\nTrạng thái deployment checklist: ' + ', '.join(f'**{counts[status]} {status}**' for status in ('Passed', 'Failed', 'Pending', 'N/A')) + '. Đây là trạng thái readiness live, không phải kết quả unit tests.\n',
        '**Smoke triển khai chỉ đọc:** từ backend chạy `python -m scripts.deployment_smoke --origin https://API_ORIGIN` với token test account đã hoàn thành profile trong biến môi trường `SMOKE_ACCESS_TOKEN` (không đưa token lên command line/log). Kiểm tra GET health/auth-me/users-me/tags/feed; không theo redirect để tránh chuyển bearer sang host khác. Chưa chạy với target live trong đợt này. Tests HTTP cục bộ kiểm tra luồng ghi trên DB cô lập; thao tác ghi staging/production cần test account và dữ liệu thử có cleanup riêng.\n',
        '**Recovery có kiểm soát:** dừng rollout/traffic write nếu cần → ghi nhận app version, Alembic revision và catalog thực tế → xác định schema còn chạy được với app trước hay cần forward fix/recovery dữ liệu → restore backend artifact và env tương ứng → smoke health + SQL + auth/current user + feed/tags → restore frontend build đúng API origin → browser smoke → theo dõi log/request_id. Nếu migration đã contract hoặc biến đổi mất dữ liệu, dừng app rollback tự động và thực hiện kế hoạch recovery đã được nhóm xác nhận; không chạy downgrade giả định. Giữ việc khôi phục DB dữ liệu riêng khỏi release application.\n',
    ])
    return '\n'.join(out)

# Explicit behavioral notes were reviewed against routers, application services and policies.
# name, module, behavior, operation-specific failures (shared auth/validation errors are added below).
OPERATIONS = {
    'auth_register': ('Đăng ký tài khoản', 'auth', 'Chuẩn hóa email/username về chữ thường, băm password, tạo tài khoản local Student active với is_verified=false và đưa email xác minh vào Outbox trong cùng Unit of Work. User phải xác minh email trước khi đăng nhập. verification_token luôn null. POST lặp không idempotent.', '400 BAD_REQUEST: email/username đã tồn tại hoặc xung đột đăng ký.'),
    'auth_login': ('Đăng nhập', 'auth', 'identifier là email hoặc username, được trim/lowercase. Tạo AuthSession và cặp access/refresh token; ghi IP và User-Agent nếu có. POST lặp tạo session mới. Không bắt buộc hoàn thành profile để đăng nhập. Tài khoản không tồn tại và password sai nhận cùng một lỗi 401; trạng thái tài khoản chỉ được cho biết khi password đúng.', '401 UNAUTHORIZED: sai thông tin đăng nhập, không có tài khoản hoặc đã deleted; 403 EMAIL_NOT_VERIFIED: password đúng nhưng chưa xác minh email; 403 FORBIDDEN: password đúng nhưng tài khoản banned/inactive.'),
    'auth_google_login': ('Bắt đầu Google OAuth', 'auth', '307 với Location đến Google, scope openid email profile, access_type=offline, prompt=consent. Không có JSON body. Giữ nguyên luồng OAuth hiện hành.', '500 INTERNAL_ERROR: Google OAuth chưa được cấu hình.'),
    'auth_google_callback': ('Nhận Google OAuth callback', 'auth', 'Đổi code với Google, lấy email và tạo user/session nếu cần trong Unit of Work. 307 đến FRONTEND_URL/auth/callback chỉ với short-lived one-time code và next destination; không gửi access/refresh token qua URL. Frontend gửi code đến auth_google_exchange.', '400 BAD_REQUEST: Google không trả email; 403 FORBIDDEN: tài khoản banned/inactive; 404 NOT_FOUND: tài khoản deleted; 500 INTERNAL_ERROR: cấu hình/provider lỗi.'),
    'auth_google_exchange': ('Đổi one-time callback code', 'auth', 'Nhận OAuthExchangeRequest, tiêu thụ short-lived one-time code đúng một lần và trả OAuthExchangeResponse cùng next_path an toàn. Code hết hạn, đã dùng hoặc session không hợp lệ bị từ chối; operation public và rate-limited.', '401 UNAUTHORIZED: code sai, hết hạn hoặc đã dùng; 403 FORBIDDEN: user banned/inactive; 404 NOT_FOUND: session đã bị thu hồi.'),
    'auth_refresh': ('Làm mới access token', 'auth', 'Mỗi refresh token chỉ dùng được một lần: trả access token và refresh token mới, token cũ hết hiệu lực. Client phải lưu refresh token mới và không gửi hai request refresh song song. Dùng lại token cũ sau hơn 30 giây được coi là token bị lộ: session bị thu hồi, mọi thiết bị dùng session đó phải đăng nhập lại; trong 30 giây đầu chỉ bị từ chối. Session không hợp lệ được xóa và commit trước khi trả lỗi.', '401 UNAUTHORIZED: token sai, hết hạn, đã dùng hoặc session đã thu hồi; 403 FORBIDDEN: user banned/inactive.'),
    'auth_logout': ('Đăng xuất session', 'auth', 'Xóa session theo refresh_token. Session đã mất vẫn thành công 204, không body. Access token của session đó bị từ chối ngay ở request kế tiếp.', ''),
    'auth_verify_email': ('Xác minh email', 'auth', 'Nhận token từ liên kết trong email, đặt is_verified=true và xóa token trong cùng transaction. Token hết hạn sau 24 giờ và chỉ dùng được một lần.', '400 BAD_REQUEST: token sai/hết hạn/đã dùng; 404 NOT_FOUND: user mất/deleted; 403 FORBIDDEN: user banned/inactive.'),
    'auth_resend_verification': ('Gửi lại email xác minh', 'auth', 'Nếu tài khoản active và chưa xác minh, thay token cũ và đưa email mới vào Outbox trong cùng Unit of Work. Mọi trường hợp khác nhận cùng thông điệp, không cho biết tài khoản có tồn tại hay không. verification_token luôn null. Tối đa 3 lần mỗi 15 phút cho một địa chỉ email.', ''),
    'auth_forgot_password': ('Yêu cầu đặt lại password', 'auth', '202 nghĩa là đã tiếp nhận, chưa bảo đảm email đã giao. Nếu tài khoản active tồn tại, tạo reset token và email Outbox trong cùng Unit of Work; tài khoản không tồn tại, deleted, banned hoặc inactive nhận cùng response. Không trả reset token cho client. Liên kết mới thay liên kết chưa dùng trước đó. Tối đa 3 lần mỗi 15 phút cho một địa chỉ email.', ''),
    'auth_reset_password': ('Đặt lại password', 'auth', 'Tiêu thụ reset token (30 phút, một lần) bằng một UPDATE có điều kiện, băm password mới và xóa mọi AuthSession của user trong cùng transaction. Hai request đồng thời với cùng token chỉ có một request thành công.', '400 BAD_REQUEST: reset token sai/hết hạn/đã dùng; 404 NOT_FOUND: user mất/deleted; 403 FORBIDDEN: user banned/inactive.'),
    'auth_me': ('Đọc định danh session hiện tại', 'auth', 'Chỉ đọc CurrentUserIdentityResponse: có email/provider/is_verified/profile_completed của chính user. Cho phép user chưa hoàn thành profile. Không có các bộ đếm của hồ sơ đầy đủ.', ''),
    'auth_change_password': ('Đổi password khi đã đăng nhập', 'auth', 'Kiểm tra password hiện tại, băm password mới, hủy liên kết đặt lại chưa dùng và đăng xuất mọi thiết bị khác trong cùng transaction. Session hiện tại vẫn hoạt động.', '400 BAD_REQUEST: password hiện tại sai (không dùng 401 để client không tự refresh và gửi lại); 403 FORBIDDEN: user banned/inactive.'),
    'auth_list_sessions': ('Liệt kê session đang hoạt động', 'auth', 'Các session chưa hết hạn của chính mình, created_at DESC. is_current đánh dấu session của request này. Không trả token.', ''),
    'auth_revoke_session': ('Thu hồi một session', 'auth', 'Đăng xuất một thiết bị của chính mình; access token và refresh token của session đó hết hiệu lực ngay. Có thể thu hồi cả session hiện tại.', '404 NOT_FOUND: session không tồn tại hoặc thuộc user khác.'),
    'users_complete_profile': ('Hoàn thành profile', 'auth', 'Cho phép user đăng nhập chưa hoàn thành profile. Chuẩn hóa username/lowercase, cập nhật full_name; các chuỗi tùy chọn chỉ được gán khi có giá trị truthy và được trim. interest_tags được trim/lowercase/deduplicate; danh sách trống giữ giá trị cũ. Đây là hành vi completion hiện có, không dùng endpoint này để xóa trường; dùng PATCH users/me khi profile đã hoàn thành. Không có notification/session mới.', '400 BAD_REQUEST: username bị user khác sử dụng.'),
    'users_get_by_id': ('Đọc user công khai theo ID', 'auth/users', 'Chỉ đọc PublicUserSummary với đúng sáu trường công khai. Người gọi chỉ cần authenticated; user đích phải active.', '404 NOT_FOUND: user đích thiếu hoặc không active.'),
    'users_get_current': ('Đọc hồ sơ đầy đủ của mình', 'users', 'Chỉ đọc hồ sơ cá nhân cùng email, role, status, created_at và số followers/following/posts. is_current_user=true, is_following=false trong tình huống thông thường.', ''),
    'users_update_current': ('Cập nhật một phần hồ sơ của mình', 'users', 'Chỉ thay các trường thực sự xuất hiện. Trim chuỗi; chuỗi tùy chọn rỗng được lưu null; interest_tags trim/lowercase/deduplicate và [] xóa sở thích. full_name và interest_tags không nhận null. {} hoặc field lạ bị 422. Một transaction, không notification.', ''),
    'users_get_profile': ('Đọc hồ sơ theo username', 'users', 'Chỉ đọc public profile; không có email/provider/status. posts_count chỉ tính active với người xem thường; chủ hồ sơ/admin tính cả pending/rejected, loại deleted. Không tự thêm filter trạng thái user đích ngoài lookup username hiện hành.', USER_NOT_FOUND_ERROR),
    'users_list_posts': ('Liệt kê bài của user', 'users', 'Mảng không phân trang; created_at DESC, id DESC. Loại deleted; chỉ chủ hồ sơ/admin thấy pending/rejected, người khác chỉ active. title có tiền tố trạng thái cho pending/rejected theo hiện trạng. Không có filter/query.', USER_NOT_FOUND_ERROR),
    'users_list_comments': ('Liệt kê bình luận của user', 'users', 'Mảng không phân trang; created_at DESC, id DESC. Chỉ comment active và post chưa deleted; người xem thường chỉ thấy post active hoặc post do chính người xem sở hữu, admin thấy các trạng thái còn lại. Không có filter/query.', USER_NOT_FOUND_ERROR),
    'users_list_bookmarks': ('Liệt kê bookmark của mình', 'users', 'Chỉ bookmark của user hiện tại, không nhận username của người khác. Mảng không phân trang; thời gian bookmark DESC, post.id DESC. Loại post deleted; post không active chỉ hiện cho chủ post hoặc admin.', ''),
    'users_follow': ('Thiết lập đang follow', 'users', 'PUT thiết lập membership của chính người gọi. Lặp trả 200 following=true; chỉ lần tạo membership mới gửi notification follow. Khóa cặp follower/target trong Unit of Work; xử lý duplicate insert do tranh chấp. User đích được tra theo ID, không áp thêm điều kiện active trong service hiện tại.', '400 BAD_REQUEST: tự follow; 404 NOT_FOUND: user đích không tồn tại.'),
    'users_unfollow': ('Thiết lập không follow', 'users', 'DELETE membership của chính người gọi; absent membership vẫn 204 (kể cả ID đích không tồn tại). Không body, không notification. Không cần đọc user đích. Idempotent.', ''),
    'posts_create': ('Tạo bài viết', 'posts', 'Trim title trước validation minLength=5/maxLength=255; title chỉ có khoảng trắng hoặc quá ngắn sau trim bị 422 trước khi ghi DB. Trim content khi ghi; chuẩn hóa tags. Ảnh mới dùng cover_media_id đã ready thuộc tác giả và chưa gắn bài khác. Gửi URL ảnh mới qua cover_image hoặc gửi đồng thời hai trường ảnh sẽ bị từ chối với 422. User thường tạo pending, tag chưa biết được giữ ở requested_new_tags để admin duyệt; admin tạo active và có thể tạo tag. Notification cho admin khi pending hoặc followers khi active, cùng transaction với bài. Trả Location: /api/v1/posts/{id}. POST lặp tạo bài mới.', ''),
    'posts_get_by_id': ('Đọc chi tiết bài viết', 'posts', 'GET chỉ đọc, không tăng views_count và không thêm PostView. Quyền hiển thị V ở mục 2 áp dụng.', '404 NOT_FOUND: bài thiếu/deleted; 403 FORBIDDEN: bài pending/rejected của người khác với user thường.'),
    'posts_record_view': ('Ghi nhận một lượt xem', 'posts', 'Sau khi kiểm tra quyền hiển thị V, thêm một PostView trong Unit of Work; 204 không body. Mỗi POST là một sự kiện mới, không deduplicate theo user và không idempotent. Client gọi riêng sau GET khi thực sự muốn ghi nhận lượt xem.', POST_VISIBILITY_ERROR),
    'posts_update': ('Cập nhật một phần bài viết', 'posts', 'Chỉ tác giả được sửa, kể cả admin cũng không sửa bài người khác qua endpoint này. title được trim trước validation minLength=5/maxLength=255; title rỗng/quá ngắn sau trim bị 422 trước khi ghi DB. Omitted giữ nguyên, cover_media_id=null gỡ ảnh, UUID thay ảnh đã xác minh thuộc tác giả. Không gửi đồng thời hai trường cover. cover_image=null vẫn gỡ ảnh; null của title/content/tags/status và {} bị 422. User thường sửa sẽ đưa bài về pending; status được gửi không trao quyền duyệt. Admin tác giả có thể đặt pending/active/rejected. Đồng bộ tags nếu có, trong cùng transaction. PUT moderation là luồng admin duyệt riêng.', '403 FORBIDDEN: không phải tác giả hoặc không có quyền hiển thị; 404 NOT_FOUND: thiếu/deleted.'),
    'posts_delete': ('Xóa mềm bài viết', 'posts', 'Tác giả hoặc admin đặt status=deleted. User thường không xóa bài đã có comment active; admin được phép; khi xóa bài người khác, tác giả nhận notification và email outbox. Một transaction. Gọi lại khi đã deleted trả 404; không có body thành công.', '400 BAD_REQUEST: user thường xóa bài đã có comment active; 403 FORBIDDEN: không phải tác giả/admin; 404 NOT_FOUND: thiếu/deleted.'),
    'posts_like': ('Thiết lập đã like', 'posts', 'Quyền hiển thị V. PUT membership của chính user; gọi lại vẫn liked=true, không thêm hàng/notification. Lần tạo mới thông báo tác giả nếu khác người gọi. Khóa post trong Unit of Work.', POST_VISIBILITY_ERROR),
    'posts_unlike': ('Thiết lập chưa like', 'posts', 'Quyền hiển thị V. Xóa membership của chính user; absent membership vẫn 204, không body/notification. Khóa post trong Unit of Work, idempotent với bài còn truy cập được.', POST_VISIBILITY_ERROR),
    'posts_bookmark': ('Thiết lập đã bookmark', 'posts', 'Quyền hiển thị V. PUT membership riêng tư của chính user; lặp vẫn bookmarked=true, không thêm hàng; không notification. Khóa post trong Unit of Work.', POST_VISIBILITY_ERROR),
    'posts_unbookmark': ('Thiết lập chưa bookmark', 'posts', 'Quyền hiển thị V. Xóa bookmark của chính user; absent membership vẫn 204. Khóa post trong Unit of Work; không body/notification, idempotent với bài còn truy cập được.', POST_VISIBILITY_ERROR),
    'posts_share': ('Tạo bài chia sẻ', 'posts', 'Quyền hiển thị V. Body có thể bỏ hẳn hoặc null. Tạo PostShare và một bài mới có original_post_id, share_caption, nội dung và tag từ nguồn. Ảnh bìa được tra từ bài gốc khi đọc; user thường pending, admin active. Notification cho tác giả nguồn và followers nếu bài mới active. Location trỏ bài chia sẻ mới. Hai POST giống nhau tạo hai bài khác nhau, không idempotent.', '404 NOT_FOUND: nguồn thiếu/deleted; 403 FORBIDDEN: không có quyền xem.'),
    'posts_create_report': ('Báo cáo bài viết', 'posts/moderation', 'Quyền hiển thị V. Tạo Report pending, trim details, thông báo admin và tác giả nếu khác người gọi. Report và notification cùng Unit of Work. Mỗi user chỉ một report cho cùng post theo kiểm tra hiện tại; không Idempotency-Key.', '409 CONFLICT: đã report bài này; 404 NOT_FOUND: thiếu/deleted; 403 FORBIDDEN: không có quyền xem.'),
    'comments_list': ('Đọc cây bình luận', 'comments', 'Quyền hiển thị V của post. Trả comment active và giữ tổ tiên đã xóa nếu còn reply hiển thị ở bất kỳ cấp nào (status=deleted, content=`[deleted]`, likes_count=0, is_liked=false). Sắp xếp từng nhóm cùng cấp theo created_at ASC, id ASC. Không phân trang/filter; comment active có parent bị ẩn không tự được nâng thành gốc. GET không ghi dữ liệu.', '404 NOT_FOUND: post thiếu/deleted; 403 FORBIDDEN: không có quyền xem post.'),
    'comments_create': ('Tạo bình luận hoặc reply', 'comments', 'Quyền hiển thị V. parent_id=null/bỏ qua tạo gốc; parent_id có giá trị phải là comment active thuộc cùng post. Trim content trước validation minLength=1; nội dung chỉ có khoảng trắng bị 422 và không ghi comment/notification. Thông báo tác giả post và tác giả parent nếu khác người gọi; hai thông báo có thể cùng một người. Một Unit of Work. POST lặp tạo comment mới.', '404 NOT_FOUND: post/parent thiếu hoặc parent không active/khác post; 403 FORBIDDEN: không có quyền xem post.'),
    'comments_update': ('Sửa bình luận', 'comments', 'Chỉ tác giả được sửa comment active, nội dung được trim và validate. Trả về replies theo quy tắc comments_list, số lượt thích và trạng thái thích của người gọi.', '403 FORBIDDEN: không phải tác giả; 404 NOT_FOUND: comment không tồn tại.'),
    'comments_delete': ('Xóa bình luận', 'comments', 'Tác giả hoặc admin xóa mềm comment. Nếu còn reply hiển thị, giữ vị trí trong cây và che nội dung như comments_list.', '403 FORBIDDEN: không có quyền; 404 NOT_FOUND: comment không tồn tại.'),
    'comments_like': ('Like bình luận', 'comments', 'Tạo membership like theo khóa user/comment, thao tác lặp idempotent.', '404 NOT_FOUND: comment không tồn tại.'),
    'comments_unlike': ('Unlike bình luận', 'comments', 'Xóa membership like, thao tác lặp idempotent.', '404 NOT_FOUND: comment không tồn tại.'),
    'comments_create_report': ('Báo cáo bình luận', 'comments/moderation', 'Post phải thỏa quyền hiển thị V, comment phải active và thuộc đúng post. Tạo Report có cả post_id/comment_id; thông báo admin và tác giả comment nếu khác người gọi trong cùng transaction. Không dùng một report của post khác.', '409 CONFLICT: user đã report comment; 404 NOT_FOUND: post/comment thiếu, comment ẩn/khác post; 403 FORBIDDEN: không có quyền xem post.'),
    'feed_list': ('Đọc feed và tìm kiếm', 'feed', 'Chỉ post active. search tìm substring title/content và full_name/username của tác giả (tên không phân biệt hoa thường, dấu), không tìm email; tag được slugify rồi khớp chính xác Tag.slug. mode=following chỉ người đang follow (không tự thêm bài mình); for-you ưu tiên cá nhân hóa theo hành vi hiện tại. Offset pagination. mode=trending hoặc sort=trending ưu tiên nhánh trending bất kể mode còn lại (kể cả following). latest ở nhánh following theo created_at/id DESC; most-liked/most-commented theo số tương tác DESC rồi created_at/id DESC. Nhánh latest for-you lấy tối đa 200 ứng viên mới để xếp theo tag_overlap*4 + follow_bonus(3) + likes*2 + active_comments*2.5 + shares*1.5 + views*.2, tie-break post.id DESC. Feed trending lấy tối đa 300 ứng viên mới, score=(likes*4+active_comments*3+shares*5+views)*exp(-age_hours/72), score/id DESC. total phản ánh cửa sổ có thể phục vụ ở các nhánh 200/300, không phải toàn bộ kho bài.', ''),
    'recommendations_list_trending': ('Gợi ý bài xu hướng', 'feed', 'Chỉ post active trong hours, tag lọc substring tên tag (ILIKE). Tính điểm trên TOÀN BỘ tập đủ điều kiện rồi xếp score DESC, post.id DESC trước khi offset; total là số bài đủ điều kiện. Trọng số giữ nguyên like=4, comment=3, share=2, view=.5 và exponential time decay có sàn .1 (mục 8). trend_rank là vị trí toàn cục (page−1)*page_size+index. Không ghi view; empty/out-of-range trả items=[].', ''),
    'recommendations_list_trending_tags': ('Gợi ý tag xu hướng', 'feed', 'Chỉ post active trong hours. Mỗi post đóng góp like*4 + comment*3 + view vào mỗi tag (không tính share); tổng score DESC, tag.id DESC; giới hạn limit. Trả items và updated_at, không meta/page. Rỗng trả items=[].', ''),
    'recommendations_list_similar': ('Gợi ý bài tương tự', 'feed', 'Chỉ dùng nguồn active; nếu nguồn không tồn tại hoặc không active (kể cả pending của chính tác giả/admin), trả 200 items=[] thay vì 404/403. Không lộ dữ liệu nguồn ẩn. Content-based TF/cosine cho title/content và Jaccard cho tags, giữ trọng số title 20%, content 40%, tag 40%. Loại nguồn; chỉ candidate active; lọc min_similarity và xếp similarity DESC, post.id DESC, tối đa limit. meta.page=1, page_size=total=len(items), total_pages=1 nếu có kết quả, ngược lại 0. Không phải tổng trước limit; không ghi view.', ''),
    'recommendations_list_collaborative': ('Gợi ý cộng tác', 'feed', 'Chỉ post active trong days_back, loại bài mình đã like. Chọn tối đa 500 user ứng viên theo user.id ASC, lấy tối đa 20 người tương tự đạt min_similarity (tie-break user.id DESC). Giữ weights interest tags 25%, liked posts 35%, following 25%, commented posts 15%. Tập bài lấy post có ít nhất một like, không chỉ like của nhóm tương tự; score = tổng like của bài * (số user tương tự đã like / số user tương tự được chọn) * (0.7 nếu người gọi đã xem, ngược lại 1). Bài có score=0 vẫn có thể nằm trong tập kết quả. Xếp score/id DESC rồi offset. total là số candidate đã chấm; similar_user_count response hiện luôn 0 (chưa cung cấp thống kê thật). Không ghi dữ liệu.', ''),
    'recommendations_list_profile': ('Gợi ý theo hồ sơ', 'feed', 'Chỉ post active trong days_back, loại bài đã like; chấm theo profile: direct interest tags 40%, keywords major/career_goal/bio 30%, behavior tags 30%. Lọc min_score, score/post.id DESC trước offset. Không có candidate cap 200/300 của feed; total là số bài đạt lọc. Không ghi dữ liệu.', ''),
    'recommendations_get_profile_summary': ('Tóm tắt hồ sơ cho gợi ý', 'feed', 'Chỉ user hiện tại. profile_strength là số trường có giá trị trong interest_tags/major/academic_year/career_goal/bio chia 5. recommendations_count đếm post active chưa like, chưa áp min_score/days_back. profile_completeness có năm cờ has_interest_tags, has_major, has_academic_year, has_career_goal, has_bio. Không ghi dữ liệu.', ''),
    'recommendations_get_profile_analysis': ('Phân tích hồ sơ cho gợi ý', 'feed', 'Chỉ user hiện tại; cùng profile_summary như endpoint summary và recommendation_message dựa trên thiếu interest_tags/major/career_goal. Nội dung thông điệp là mô tả, không phải mã trạng thái ổn định. Không ghi dữ liệu.', ''),
    'tags_suggest': ('Gợi ý tag cho bản nháp', 'posts', 'Yêu cầu tài khoản active, hoàn tất hồ sơ và đã xác minh email (403 nếu chưa xác minh). Chỉ trả tag hiện có, loại tag đã chọn theo tên hoặc slug. Bản nháp trống trả items rỗng. Ưu tiên từ khóa, bổ sung MiniLM nếu bật SEMANTIC_TAG_SUGGESTIONS_ENABLED. Khi AI trả lời thành công, chỉ giữ tag khớp từ khóa hoặc đạt ngưỡng semantic, có thể trả ít hơn limit hoặc danh sách rỗng. Khi AI lỗi hoặc tắt, dùng từ khóa, sở thích của tài khoản và độ phổ biến. Không lưu bản nháp hoặc tạo tag.', ''),
    'tags_list': ('Danh mục tag cho người dùng', 'posts', 'Mảng TagResponse không phân trang, theo name ASC; không filter/query, không tự tạo tag.', ''),
    'ai_generate_draft': ('Tạo bản nháp bài viết bằng AI', 'ai', 'Trả bản nháp để người dùng tự sửa rồi đăng qua POST /api/v1/posts; không tạo bài, không ghi DB và không lưu nội dung. Mặc định tắt bằng AI_DRAFT_ENABLED. CoreAPI chỉ gửi topic, key_points, tone, language và tối đa 100 tên tag công khai; không gửi thông tin user. suggested_tags chỉ gồm tag đang tồn tại, tối đa 5, có thể rỗng. Chờ tối đa 20 giây theo cấu hình mặc định và không tự retry. Mỗi bản nháp tính một lượt trong ngày UTC. Lỗi có thể đã tốn token vẫn tính lượt, lỗi khi AI Service chưa xử lý thì không (mục 22). POST lặp tạo bản nháp khác và tính lượt mới. Frontend hiển thị title/content như văn bản thường, không render HTML.', '422 AI_CONTENT_BLOCKED: nhà cung cấp AI từ chối nội dung; 429 AI_QUOTA_EXCEEDED: user hết lượt trong ngày, kèm Retry-After tính bằng giây tới 00:00 UTC; 503 AI_UNAVAILABLE: tính năng tắt, quá tải, timeout, hết ngân sách chung, không đếm được quota hoặc AI Service trả kết quả không hợp lệ.'),
    'ai_suggest_post_moderation': ('Nhờ AI xem trước bài chờ duyệt', 'ai', 'Gợi ý cho admin về một bài đang pending. Không có kết luận duyệt hay từ chối, không đổi trạng thái bài, không ghi DB, không thông báo tác giả; admin vẫn quyết định qua PUT /api/v1/admin/posts/{post_id}/moderation. Mặc định tắt bằng AI_MODERATION_ENABLED. CoreAPI chỉ gửi title, tối đa 8000 ký tự đầu của content và tối đa 20 tên tag (gồm tag đang đề nghị); không gửi thông tin tác giả, không gửi ảnh, và bỏ dòng ghi nguồn do hệ thống tạo ở bài share (chỉ khi khớp đúng username hiện tại của tác giả gốc và id bài gốc; mọi dòng khác đều được gửi). truncated=true khi có phần chưa được gửi. quote=null khi đoạn trích không có trong phần đã gửi. flags rỗng nghĩa là AI không thấy dấu hiệu rõ ràng, không phải bài chắc chắn hợp lệ. Sau khi AI trả lời, CoreAPI đọc lại bài và bỏ kết quả nếu bài đã đổi. Chờ tối đa 20 giây theo cấu hình mặc định, không tự retry; cách tính lượt ở mục 22. Frontend hiển thị kết quả như văn bản thường, không render HTML.', '404 NOT_FOUND: bài thiếu/deleted; 409 POST_ALREADY_MODERATED: bài không còn pending; 409 AI_CONTEXT_CHANGED: title, content hoặc tag bị sửa trong lúc chờ AI; 422 AI_CONTENT_BLOCKED: nhà cung cấp AI từ chối đọc bài; 429 AI_QUOTA_EXCEEDED: admin hết lượt trong ngày, kèm Retry-After; 503 AI_UNAVAILABLE: như ai_generate_draft.'),
    'notifications_list': ('Đọc thông báo của mình', 'notifications', 'Chỉ recipient user hiện tại. unread_only=true chỉ chưa đọc, false trả tất cả; created_at DESC, id DESC. Khi có limit hoặc before_id thì sắp theo id DESC; lấy trang kế bằng id nhỏ nhất đã nhận. Không tự đánh dấu đã đọc. Tín hiệu WebSocket chỉ báo client đọc lại REST, xem docs/NOTIFICATION_REALTIME_SPEC.md.', ''),
    'notifications_unread_count': ('Đếm thông báo chưa đọc', 'notifications', 'Chỉ recipient user hiện tại; chỉ đọc.', ''),
    'notifications_preferences_get': ('Đọc lựa chọn thông báo của mình', 'notifications', 'Trả các loại được phép tắt, đã gộp với mặc định (bật). Loại không có trong danh sách luôn được gửi. Chỉ đọc.', ''),
    'notifications_preferences_update': ('Bật/tắt loại thông báo', 'notifications', 'Chỉ đổi các loại được gửi, trả về toàn bộ lựa chọn sau cập nhật. Khóa lựa chọn của user trong Unit of Work; lặp cho cùng kết quả. Khi một loại bị tắt, thông báo mới của loại đó không được tạo và không có tín hiệu notification.created; thông báo cũ giữ nguyên, bật lại không tạo bù.', '422 VALIDATION_ERROR: loại không tồn tại, không được tắt hoặc bị lặp, field lạ, danh sách rỗng; không lưu phần nào.'),
    'notifications_mark_all_read': ('Đánh dấu tất cả đã đọc', 'notifications', 'Chỉ recipient. Cập nhật mọi notification chưa đọc trong một Unit of Work; gọi lặp trả updated_count=0.', ''),
    'notifications_mark_read': ('Đánh dấu thông báo đã đọc', 'notifications', 'Chỉ recipient. Đặt is_read=true trong Unit of Work; PUT lặp giữ true, không thêm notification.', '404 NOT_FOUND: notification thiếu hoặc thuộc recipient khác.'),
    'notifications_delete': ('Xóa thông báo đã đọc', 'notifications', 'Chỉ recipient và notification đã đọc. Xóa hàng trong Unit of Work; 204 không body. Gọi lại sau khi xóa trả 404.', '400 BAD_REQUEST: thông báo chưa đọc; 404 NOT_FOUND: thiếu hoặc thuộc người khác.'),
    'admin_list_users': ('Quản trị danh sách user', 'moderation', 'Offset page/page_size. search substring username/email/full_name, status_filter lọc lowercase status. sort_by là cột được chọn, sort_order ASC/DESC, cùng giá trị phá hòa user.id ASC. Trả AdminUserResponse có email, không password_hash. Không ghi dữ liệu.', ''),
    'admin_ban_user': ('Thiết lập user bị ban', 'moderation', 'Khóa user trong Unit of Work. Không ban chính mình/admin; deleted như không tồn tại. Lần đổi sang banned ghi audit log, notification account_status và email outbox kèm reason (nếu có) cùng transaction. Đã banned trả 200 không ghi audit/notification mới; không tự xóa session.', '400 BAD_REQUEST: tự ban hoặc ban admin; 404 NOT_FOUND: thiếu/deleted.'),
    'admin_unban_user': ('Thiết lập user active', 'moderation', 'Khóa user; deleted như không tồn tại. Lần đổi sang active ghi audit với query reason, notification account_status và email outbox cùng transaction; đã active trả 200 không side effect mới. Có JSON response dù method DELETE.', '404 NOT_FOUND: user thiếu/deleted.'),
    'admin_list_reports': ('Quản trị danh sách report', 'moderation', 'Offset page/page_size; status_filter bằng status, reason so khớp chính xác. created_at DESC, id DESC. Không query sort tùy ý. Không ghi dữ liệu.', ''),
    'admin_moderate_report': ('Thiết lập quyết định report', 'moderation', 'Khóa report và post liên quan; action chỉ khác none khi status=resolved, resolved bắt buộc action cụ thể. Action phải đúng loại target. Có thể ẩn post (rejected), ẩn comment (hidden), ban tác giả; ghi audit, notification tác giả/reporter và email outbox cho tác giả trong cùng transaction. Tác giả chỉ được báo khi bài/bình luận thực sự chuyển sang ẩn; notes không gửi cho user. Report đã rời pending: cùng status và action trả 200 không lặp side effect (notes khác không cập nhật); quyết định khác trả 409. pending→pending vẫn có thể ghi audit/notification; không quảng bá idempotency cho nhánh này.', '400 BAD_REQUEST: cặp status/action sai, action không đúng target, ban bản thân/admin; 404 NOT_FOUND: report/target/user thiếu; 409 REPORT_ALREADY_MODERATED: quyết định terminal khác.'),
    'admin_list_pending_posts': ('Liệt kê bài chờ duyệt', 'moderation', 'Chỉ status=pending; offset page/page_size; created_at DESC, id DESC. requested_new_tags là tag người viết đề nghị. Không ghi dữ liệu.', ''),
    'admin_moderate_post': ('Duyệt hoặc từ chối bài', 'moderation', 'Khóa post (và tags khi approve). Chỉ pending chuyển active/rejected; cùng trạng thái đích trả 200 không side effect; trạng thái terminal khác trả 409. active: tạo/liên kết requested_new_tags, xóa hàng đợi tag, audit approve, thông báo tác giả và followers; rejected: reason bắt buộc (thiếu/rỗng trả 422), xóa requested_new_tags, audit reject kèm reason, thông báo tác giả kèm reason. Cả hai quyết định đưa email cho tác giả vào outbox. Mọi thay đổi cùng Unit of Work.', '404 NOT_FOUND: thiếu/deleted; 409 POST_ALREADY_MODERATED: đã có quyết định khác.'),
    'admin_get_analytics': ('Đọc thống kê quản trị', 'moderation', 'Các số *_today là cửa sổ 24 giờ trượt, *_week là 7 ngày trượt tính theo UTC hiện tại (không phải ngày/tuần lịch). Users/comments/reports đếm theo created_at; posts chỉ active. pending_reports/pending_posts là tổng hiện tại. Chỉ đọc.', ''),
    'admin_list_tags': ('Quản trị danh mục tag', 'moderation', 'Mảng không phân trang, name ASC. Không filter/query. Chỉ đọc.', ''),
    'admin_create_tag': ('Tạo tag', 'moderation', 'Trim/lowercase name, sinh slug từ tên; khóa tags trong Unit of Work. Tên/slug đã có bị 400 theo chính sách hiện tại. POST lặp không idempotent. Không audit/notification riêng trong service tag.', '400 BAD_REQUEST: tag có tên/slug đã tồn tại.'),
    'admin_update_tag': ('Đổi tên tag', 'moderation', 'PATCH name bắt buộc vì đây là trường sửa duy nhất; trim/lowercase và sinh lại slug. Khóa tags trong Unit of Work. Không thêm audit/notification riêng.', '404 NOT_FOUND: tag thiếu; 409 CONFLICT: tên/slug trùng tag khác.'),
    'admin_delete_tag': ('Xóa tag', 'moderation', 'Khóa tags; xóa tag và liên kết PostTag theo cascade trong cùng Unit of Work, 204 không body. Gọi lại trả 404. Không thêm audit/notification riêng.', '404 NOT_FOUND: tag thiếu.'),
    'media_upload_image': ('Upload avatar', 'media', 'Nhận multipart field file bắt buộc. Yêu cầu tài khoản active nhưng không yêu cầu profile đã hoàn thành, để trang complete-profile upload được avatar. Content-Type của file phải image/jpeg hoặc image/png và magic bytes phải khớp (JPEG FF D8 FF; PNG 89 50 4E 47 0D 0A 1A 0A). File tối đa 5 MiB (5,242,880 byte); toàn request tối đa 6 MiB (6,291,456 byte) kể cả multipart, có chặn cả body streaming. Khi có cấu hình R2: kiểm tra và mã hóa lại ảnh theo giới hạn ở mục 11, rồi lưu vào bucket media tại avatars/{uuid4}.jpg hoặc .png. Khi không có cấu hình R2: development và test lưu ảnh gốc dưới UPLOAD_DIR, staging và production trả 503. R2 lỗi thì trả 503, không ghi ra ổ đĩa. Trả URL PUBLIC_API_URL hoặc request base URL + /uploads/{filename}. POST lặp tạo file mới. Không ghi DB nên avatar bị thay hoặc không lưu vẫn còn trong R2.', '400 BAD_REQUEST: MIME không hỗ trợ hoặc signature sai; 413 PAYLOAD_TOO_LARGE: file >5 MiB hoặc request >6 MiB; 422 MEDIA_INVALID_IMAGE: ảnh hỏng hoặc vượt giới hạn pixel; 500 INTERNAL_ERROR: không lưu được ảnh; 503 MEDIA_VERIFICATION_BUSY: chờ khoảng 10 giây vẫn chưa đến lượt kiểm tra hoặc kiểm tra quá thời gian; 503 MEDIA_STORAGE_UNAVAILABLE: thiếu cấu hình hoặc R2 lỗi.'),
    'system_root': ('Thông tin ứng dụng', 'infrastructure', 'Chỉ đọc thông tin tĩnh; không kiểm tra kết nối DB. Không query/body/auth.', ''),
    'media_create_upload_intent': ('Khởi tạo upload ảnh bìa', 'media', 'Cần profile đầy đủ. Mỗi tài khoản tối đa 10 intent trong 10 phút và 3 lượt chờ hoặc đang xác minh. Mỗi POST tạo một intent mới. URL PUT hết hạn sau 300 giây. Gửi raw file với Content-Type đã ký, không gửi JWT đến R2. Response có Cache-Control no-store.', '413 quá 5 MiB. 415 sai tên hoặc loại ảnh. 429 vượt quota. 503 thiếu cấu hình hoặc R2 lỗi.'),
    'media_complete_upload': ('Xác minh ảnh bìa', 'media', 'Chỉ owner. Đọc snapshot giới hạn dung lượng, so khớp khai báo, giải mã và ghi lại ảnh sạch qua key riêng. Gọi lại trả cùng kết quả ready. Nếu đang xử lý, trả 202 MediaVerifyingResponse và Retry-After 2 giây.', '404 nếu khác owner. 409 chưa upload hoặc sai trạng thái. 410 hết hạn. 413 quá lớn. 415 sai loại. 422 ảnh lỗi. 503 tạm thời không xử lý được.'),
    'media_get_access_url': ('Cấp URL đọc ảnh bìa', 'media', 'Kiểm tra quyền mỗi lần cấp URL, Cache-Control private, no-store. Bài active có TTL 300 giây. Bài pending, rejected hoặc ảnh chưa gắn cho phép owner và admin với TTL 60 giây. post_id tùy chọn để kiểm tra cả bài share và bài gốc. Bài đã xóa không được cấp URL mới.', '404 không tồn tại hoặc không được đọc. 409 ảnh chưa ready. 503 lỗi R2.'),
    'media_delete': ('Hủy ảnh chưa sử dụng', 'media', 'Chỉ owner. Đặt trạng thái deleting và trả 202. Job dọn object sau khi URL upload hết hạn cộng 60 giây. Gọi lại khi đã xóa xong trả 204.', '404 nếu thiếu hoặc khác owner. 409 đang xác minh hoặc còn liên kết bài.'),
    'system_health': ('Kiểm tra liveness', 'infrastructure', 'Chỉ trả liveness tĩnh healthy; không phải readiness probe của DB/Outbox/R2. Không query/body/auth.', ''),
}

AUTH = {
    'public': 'Public: không yêu cầu Authorization.',
    'authenticated': 'Bearer access JWT hợp lệ của một session còn hoạt động; user tồn tại, không deleted/banned. Cho phép profile chưa hoàn thành; không yêu cầu role cụ thể.',
    'active_user': 'Bearer access JWT của session còn hoạt động; user active, email đã xác minh, profile đã hoàn thành (policy hiện tại: username không rỗng sau trim). Không yêu cầu role cụ thể.',
    'admin': 'Bearer access JWT của session còn hoạt động; user active, email đã xác minh, profile đã hoàn thành và role=admin (không phân biệt hoa thường).',
}

MEANING = {
    'in_app': 'true để nhận thông báo loại này trong ứng dụng.',
    'selected_tags': 'Tên hoặc slug của các tag đã chọn, loại khỏi gợi ý.',
    'limit': 'Số gợi ý tối đa.',
    'unread_count': 'Số notification chưa đọc của user hiện tại.', 'updated_count': 'Số notification vừa chuyển sang đã đọc.',
    'cover_media_id': 'UUID ảnh bìa đã xác minh. Khi PATCH, bỏ qua để giữ nguyên hoặc gửi null để gỡ.',
    'media_id': 'UUID tài nguyên ảnh bìa.', 'purpose': 'Mục đích post_cover.',
    'filename': 'Tên gốc có một đuôi jpg, jpeg hoặc png.', 'content_type': 'image/jpeg hoặc image/png.',
    'size_bytes': 'Số byte ảnh.', 'width': 'Chiều rộng theo pixel.', 'height': 'Chiều cao theo pixel.',
    'max_size_bytes': 'Giới hạn 5 MiB.', 'method': 'PUT trực tiếp lên R2.', 'upload': 'Thông tin tải file lên R2.',
    'headers': 'Chỉ gửi Content-Type theo chữ ký.', 'expires_at': 'Thời điểm URL hết hạn (UTC).',
    'retry_after_seconds': 'Khoảng chờ trước khi kiểm tra lại trạng thái.',
    'topic': 'Chủ đề bài viết cần soạn nháp.', 'key_points': 'Các ý chính muốn có trong bản nháp.',
    'tone': 'Giọng văn của bản nháp.', 'language': 'Ngôn ngữ của phần văn bản do AI viết.',
    'summary': 'AI tóm tắt trung lập nội dung bài.', 'flags': 'Những chỗ AI đề nghị admin chú ý; có thể rỗng.',
    'category': 'Nhãn nghi vấn, cùng tập giá trị với reason của report.',
    'quote': 'Đoạn trích có trong bài; null nếu AI không trích hoặc trích sai.', 'explanation': 'Lý do AI gắn nhãn.',
    'truncated': 'true nếu AI chỉ được đọc một phần nội dung hoặc tag của bài.',
    'suggested_tags': 'Tag đang tồn tại được gợi ý cho bản nháp; có thể rỗng.',
    'prompt_version': 'Phiên bản prompt đã dùng, để đối chiếu khi đánh giá chất lượng.',
    'id': 'Định danh của tài nguyên trong DTO này.', 'user_id': 'ID user sở hữu/được phân tích; trong notification là recipient.',
    'username': 'Tên đăng nhập/định danh hồ sơ; có thể chưa được đặt với tài khoản OAuth.',
    'email': 'Địa chỉ email của tài khoản; chỉ xuất hiện trong DTO riêng tư/admin.',
    'full_name': 'Tên hiển thị của user.', 'avatar_url': 'URL avatar do ứng dụng lưu; nullable để không có avatar.',
    'bio': 'Giới thiệu cá nhân.', 'major': 'Chuyên ngành học.', 'academic_year': 'Năm học/khóa học dạng chuỗi.',
    'career_goal': 'Mục tiêu nghề nghiệp.', 'interest_tags': 'Danh sách tên tag quan tâm.',
    'role': 'Vai trò user (ví dụ Student, admin); đây là chuỗi, không phải enum đóng trong schema.',
    'status': 'Trạng thái theo loại tài nguyên; xem bảng quy ước bên dưới.',
    'provider': 'Nguồn đăng nhập local/google theo dữ liệu tài khoản.', 'is_verified': 'Email đã được xác minh. Bắt buộc để đăng nhập và dùng các endpoint active_user/admin.',
    'next_path': 'Safe frontend-local redirect destination after Google sign-in.',
    'profile_completed': 'Kết quả policy hoàn thành profile, dùng để điều hướng client.',
    'followers_count': 'Số membership follow trỏ đến user.', 'following_count': 'Số membership user đang follow.',
    'posts_count': 'Số post hiển thị với người gọi, loại deleted.', 'is_following': 'Người gọi đang follow user đích.',
    'is_current_user': 'Hồ sơ thuộc chính người gọi.', 'created_at': 'Thời điểm tạo theo UTC ISO 8601 có hậu tố Z.',
    'updated_at': 'Thời điểm tạo kết quả tính toán theo UTC.', 'title': 'Tiêu đề bài hoặc thông báo tùy DTO.',
    'content': 'Nội dung bài/bình luận; service trim khi ghi.', 'cover_image': 'URL ảnh cũ để hiển thị trong giai đoạn chuyển đổi. Dùng cover_media_id cho ảnh mới.',
    'tags': 'Danh sách tên tag gắn với bài.', 'requested_new_tags': 'Tên tag mới đang đề nghị duyệt, chưa phải tag đã công bố.',
    'original_post_id': 'ID post nguồn của bài chia sẻ; null với post thường.', 'share_caption': 'Lời dẫn của bài chia sẻ.',
    'caption': 'Lời dẫn khi tạo bài chia sẻ; tối đa 2000 ký tự.', 'author': 'PublicUserSummary; không chứa email/provider/status/is_verified/password_hash.',
    'likes_count': 'Số lượt like hiện tại.', 'comments_count': 'Số bình luận được thống kê theo thuật toán hiện tại; không bảo đảm đồng nhất với độ dài cây comment active.',
    'views_count': 'Số sự kiện PostView; chỉ POST views tạo sự kiện.', 'shares_count': 'Số sự kiện PostShare.',
    'trending_score': 'Điểm số nguyên hiển thị theo nhánh thống kê; không phải hot_score float của mọi thuật toán.',
    'is_liked': 'Membership like của người gọi.', 'is_bookmarked': 'Membership bookmark của người gọi.',
    'liked': 'Trạng thái mong muốn đã like=true sau PUT.', 'bookmarked': 'Trạng thái mong muốn bookmark=true sau PUT.',
    'following': 'Trạng thái mong muốn follow=true sau PUT.', 'post_id': 'ID post liên quan; SharePostResponse là bài chia sẻ mới.',
    'parent_id': 'ID comment cha cùng post, null là comment gốc.', 'replies': 'Danh sách CommentResponse con, đệ quy.',
    'post_title': 'Tiêu đề post liên quan đến bình luận.', 'comment_id': 'ID comment đích/liên quan.',
    'report_id': 'ID report liên quan.', 'reporter_id': 'ID user tạo report.', 'reason': 'Lý do report, lý do từ chối bài hoặc lý do ban/unban tùy request. Lý do từ chối và lý do ban được gửi cho user.',
    'details': 'Mô tả bổ sung cho report.', 'reviewed_by': 'ID admin xử lý report; null trước khi xử lý.',
    'reviewed_at': 'Thời điểm xử lý report UTC, null trước khi xử lý.', 'action': 'Hành động moderation; chỉ áp dụng khi resolved.',
    'notes': 'Ghi chú admin được lưu trong audit log; không xuất hiện trong ReportResponse.',
    'actor_id': 'ID user gây ra notification; null với sự kiện hệ thống/ẩn danh.',
    'type': 'Loại notification dạng chuỗi; trong ProblemDetails là URI định danh loại lỗi.',
    'message': 'Thông điệp cho người dùng; client không phân tích chuỗi để quyết định logic.', 'is_read': 'Notification đã được recipient đọc.',
    'items': 'Danh sách tài nguyên con theo thứ tự đã nêu ở endpoint.', 'meta': 'PaginationMeta của tập kết quả.',
    'page': 'Trang offset bắt đầu từ 1.', 'page_size': 'Kích thước trang; similar dùng số item thực trả, có thể 0.',
    'total': 'Tổng trong tập/cửa sổ có thể phục vụ theo endpoint.', 'total_pages': 'ceil(total/page_size) với collection thường; total=0 luôn là 0.',
    'post': 'PostResponse đầy đủ, tác giả dùng PublicUserSummary.', 'trend_rank': 'Xếp hạng toàn cục trong tập trending, bắt đầu 1.',
    'hot_score': 'Điểm xu hướng float có time decay.', 'trending_reason': 'Diễn giải vì sao bài đang trending.',
    'tag_name': 'Tên tag được xếp hạng.', 'post_count': 'Số post active đủ điều kiện chứa tag.', 'trend_score': 'Tổng điểm xu hướng của tag.',
    'similarity_score': 'Điểm tương đồng nội dung.', 'similarity_reason': 'Diễn giải tương đồng nội dung.',
    'cf_score': 'Điểm collaborative filtering.', 'cf_reason': 'Diễn giải gợi ý cộng tác.',
    'similar_user_count': 'Hiện implementation trả 0, chưa phải số user tương tự đo được.',
    'profile_score': 'Điểm phù hợp với profile.', 'recommendation_reason': 'Diễn giải gợi ý theo profile.',
    'profile_summary': 'UserProfileSummary của chính người gọi.', 'recommendation_message': 'Gợi ý hoàn thiện profile dạng thông điệp.',
    'profile_strength': 'Mức đầy đủ profile, từ 0 đến 1 theo năm tiêu chí.',
    'recommendations_count': 'Số bài active chưa được user like, trước khi lọc riêng của recommendation.',
    'profile_completeness': 'Object mở; hiện gồm has_interest_tags, has_major, has_academic_year, has_career_goal, has_bio (boolean).',
    'name': 'Tên tag; service trim/lowercase khi ghi.', 'slug': 'Slug ASCII sinh từ tên tag.',
    'password': 'Password thô chỉ trong request, được băm khi lưu; không có trong response.',
    'identifier': 'Email hoặc username dùng đăng nhập.', 'token': 'Token email verification/reset password theo endpoint.',
    'refresh_token': 'JWT refresh gắn AuthSession; chỉ gửi tới luồng auth thích hợp.',
    'access_token': 'JWT access dùng Authorization: Bearer.', 'token_type': 'Kiểu token, mặc định bearer.',
    'expires_in': 'Thời gian sống access token tính bằng giây, lấy từ cấu hình runtime.',
    'verification_token': 'Trường cũ còn trong DTO, luôn null; token chỉ được gửi qua email.',
    'url': 'URL công khai của ảnh, dạng /uploads/{filename}.', 'file': 'File nhị phân multipart, JPEG/PNG.',
    'detail': 'Mô tả lỗi an toàn cho client.', 'instance': 'Path request tạo lỗi, không kèm query.',
    'code': 'Mã ứng dụng ổn định dùng cho logic client.', 'request_id': 'UUID do server tạo, cũng trả ở X-Request-ID.',
    'errors': 'Danh sách ValidationIssue khi 422; không chứa input/context nhạy cảm.',
    'loc': 'Vị trí trường sai gồm body/query/path và tên trường/chỉ số.', 'msg': 'Thông điệp đã khử input: Field required. hoặc Invalid value.',
    'version': 'Phiên bản thông tin ứng dụng.', 'docs': 'Đường dẫn Swagger UI.', 'openapi_schema': 'Đường dẫn OpenAPI máy đọc.',
    'users_today': 'Số user tạo trong 24 giờ gần nhất.', 'users_week': 'Số user tạo trong 7 ngày gần nhất.',
    'posts_today': 'Số post active tạo trong 24 giờ gần nhất.', 'posts_week': 'Số post active tạo trong 7 ngày gần nhất.',
    'comments_today': 'Số comment tạo trong 24 giờ gần nhất.', 'comments_week': 'Số comment tạo trong 7 ngày gần nhất.',
    'reports_today': 'Số report tạo trong 24 giờ gần nhất.', 'reports_week': 'Số report tạo trong 7 ngày gần nhất.',
    'ip_address': 'IP ghi nhận khi tạo session.', 'user_agent': 'User-Agent ghi nhận khi tạo session.', 'is_current': 'true nếu đây là session của request hiện tại.', 'expires_at': 'Thời điểm UTC session hết hạn.',
    'current_password': 'Password hiện tại.', 'new_password': 'Password mới; xem ràng buộc độ dài.',
    'pending_reports': 'Tổng report pending hiện tại.', 'pending_posts': 'Tổng post pending hiện tại.',
}

PARAM_MEANING = {
    'media_id': 'UUID ảnh bìa do backend cấp.',
    'post_id': 'ID post, phải tồn tại và thỏa quyền hiển thị nếu endpoint yêu cầu.',
    'comment_id': 'ID comment phải thuộc post_id trên path.', 'user_id': 'ID user đích, không phải username.',
    'username': 'Username của profile đích; route by-username tránh xung đột với me/ID.',
    'notification_id': 'ID notification thuộc recipient hiện tại.', 'report_id': 'ID report cần quản trị.',
    'session_id': 'ID session lấy từ auth_list_sessions.', 'tag_id': 'ID tag cần quản trị.', 'code': 'Authorization code do Google gửi callback, bắt buộc.',
    'page': MEANING['page'], 'page_size': 'Số item mỗi trang offset.', 'search': 'Từ khóa; phạm vi tìm kiếm nêu trong hành vi endpoint.',
    'tag': 'Feed: slugify rồi khớp Tag.slug; recommendations/trending: substring tên tag ILIKE.', 'mode': 'Chế độ feed; xem ưu tiên nhánh trong hành vi.',
    'sort': 'Kiểu xếp thứ tự feed.', 'hours': 'Cửa sổ thời gian tính bằng GIỜ, không phải ngày.',
    'limit': 'Số kết quả tối đa, không phải page_size/cursor.', 'min_similarity': 'Ngưỡng điểm tương đồng tối thiểu.',
    'min_score': 'Ngưỡng điểm profile tối thiểu.', 'days_back': 'Cửa sổ tuổi post tính bằng ngày.',
    'before_id': 'Chỉ lấy notification có id nhỏ hơn giá trị này.',
    'unread_only': 'true để chỉ lấy notification chưa đọc.', 'reason': 'Lý do unban hoặc filter reason report chính xác tùy endpoint.',
    'status_filter': 'Trạng thái cần lọc theo tập giá trị cho phép.', 'sort_by': 'Cột sort quản trị user.',
    'sort_order': 'Chiều sort quản trị user; tie-break user.id ASC.',
}

SAMPLE_VALUES = {
    'ip_address': '203.0.113.10', 'user_agent': 'Mozilla/5.0', 'is_current': True,
    'code': 'example-one-time-oauth-code',
    'media_id': '33333333-3333-4333-8333-333333333333', 'cover_media_id': None,
    'filename': 'cover.png', 'content_type': 'image/png', 'size_bytes': 2048, 'max_size_bytes': 5242880,
    'headers': {'Content-Type': 'image/png'}, 'width': 80, 'height': 60, 'retry_after_seconds': 2,
    'topic': 'Kinh nghiệm học môn Công nghệ Web', 'key_points': ['Làm đồ án sớm', 'Học Git từ đầu'],
    'tone': 'friendly', 'language': 'vi', 'prompt_version': 'draft.v1',
    'username': 'uit_student', 'email': 'student@example.com', 'full_name': 'Nguyễn Minh An',
    'user_id': '11111111-1111-4111-8111-111111111111', 'actor_id': '22222222-2222-4222-8222-222222222222',
    'reporter_id': '11111111-1111-4111-8111-111111111111', 'reviewed_by': None,
    'avatar_url': None, 'bio': 'Sinh viên công nghệ thông tin', 'major': 'Software Engineering',
    'academic_year': '2026', 'career_goal': 'Backend developer', 'role': 'Student', 'provider': 'local',
    'summary': 'Bài viết rao bán đề thi cuối kỳ.', 'quote': 'bán đề thi cuối kỳ', 'truncated': False,
    'explanation': 'Có dấu hiệu mua bán đề thi.',
    'title': 'Chia sẻ kinh nghiệm học FastAPI', 'content': 'Nội dung minh họa cho cộng đồng UIT.',
    'cover_image': None, 'tags': ['python'], 'interest_tags': ['python'], 'requested_new_tags': [],
    'password': 'ExamplePass123!', 'identifier': 'student@example.com', 'refresh_token': 'example-refresh-token-value',
    'access_token': 'example-access-jwt-value', 'token': 'example-reset-token-value', 'token_type': 'bearer',
    'expires_in': 1800, 'caption': 'Một bài viết hữu ích.', 'share_caption': None, 'original_post_id': None,
    'parent_id': None, 'replies': [], 'post_id': 42, 'comment_id': None, 'report_id': None,
    'expires_at': '2026-11-26T12:00:00Z', 'created_at': EXAMPLE_TIMESTAMP, 'updated_at': EXAMPLE_TIMESTAMP, 'reviewed_at': None,
    'post_title': 'Chia sẻ kinh nghiệm học FastAPI', 'reason': 'spam', 'details': 'Nội dung có dấu hiệu spam.',
    'action': 'none', 'notes': None, 'name': 'python', 'slug': 'python', 'url': 'http://localhost:8000/uploads/33333333-3333-4333-8333-333333333333.png',
    'message': 'Thao tác thành công.', 'following': True, 'liked': True, 'bookmarked': True,
    'is_verified': True, 'profile_completed': True, 'is_current_user': True, 'is_following': False,
    'is_read': False, 'in_app': True, 'is_liked': False, 'is_bookmarked': False, 'page': 1, 'page_size': 10,
    'total': 1, 'total_pages': 1, 'trend_rank': 1, 'hot_score': 8.0, 'trending_reason': 'Có nhiều tương tác',
    'tag_name': 'python', 'post_count': 1, 'trend_score': 8.0, 'similarity_score': 0.8,
    'similarity_reason': 'Nội dung và tag tương đồng', 'cf_score': 0.6, 'cf_reason': 'Được người có sở thích tương tự quan tâm',
    'similar_user_count': 0, 'profile_score': 0.8, 'recommendation_reason': 'Phù hợp sở thích Python',
    'profile_strength': 1.0, 'recommendations_count': 1,
    'profile_completeness': {'has_interest_tags': True, 'has_major': True, 'has_academic_year': True, 'has_career_goal': True, 'has_bio': True},
    'recommendation_message': 'Profile đầy đủ để nhận gợi ý.', 'verification_token': None,
    'version': '1.0.0', 'docs': '/docs', 'openapi_schema': '/openapi.json', 'file': '<binary PNG bytes>',
    'loc': ['body', 'title'], 'msg': 'Invalid value.',
}


def type_name(value):
    if '$ref' in value:
        return value['$ref'].rsplit('/', 1)[-1]
    if 'anyOf' in value:
        return ' / '.join(type_name(part) for part in value['anyOf'])
    if value.get('type') == 'array':
        item_type = type_name(value['items'])
        return (f'({item_type})' if 'anyOf' in value['items'] else item_type) + '[]'
    return value.get('type', 'object') + (f" ({value['format']})" if 'format' in value else '')


def nullable(value):
    return value.get('type') == 'null' or any(nullable(part) for part in value.get('anyOf', []))


def constraints(value):
    rules = []
    for key in ('minLength', 'maxLength', 'minimum', 'maximum', 'minItems', 'maxItems', 'pattern', 'format', 'enum'):
        if key in value:
            rules.append(f'{key}={json.dumps(value[key], ensure_ascii=False)}')
    if 'default' in value:
        rules.append('mặc định=' + json.dumps(value['default'], ensure_ascii=False))
    for part in value.get('anyOf', []):
        nested = constraints(part)
        if nested != '—':
            rules.append(nested)
    return '; '.join(rules).replace('|', '\\|') or '—'


def object_example(value, schemas, owner, stack):
    result = {key: example(definition, schemas, key, owner, stack) for key, definition in value['properties'].items()}
    if owner in {'UploadTarget', 'MediaAccessUrlResponse'}:
        result.update(url='https://example.invalid/private-media', expires_at=EXAMPLE_TIMESTAMP)
    if owner == 'CreatePostRequest':
        result.pop('cover_image')
        result['cover_media_id'] = SAMPLE_VALUES['media_id']
    if owner == 'ProblemDetails':
        return problem_example()
    if owner == 'ValidationIssue':
        result['type'] = 'string_too_short'
    if owner == 'PostResponse':
        result['status'] = 'active'
    if owner == 'TagSuggestion':
        return {'id': 12, 'name': 'redis', 'slug': 'redis', 'reason': 'semantic_match'}
    if owner == 'TagSuggestionRequest':
        return {'title': 'Tối ưu Redis Cache trong FastAPI', 'content': 'Bài viết về Redis',
                'selected_tags': ['python'], 'limit': 5}
    if owner == 'AIDraftResponse':
        result['suggested_tags'] = [{'id': 42, 'name': 'python', 'slug': 'python'}]
    if owner == 'AIModerationFlag':
        result['category'] = 'other'
    if owner == 'AIModerationSuggestionResponse':
        result['prompt_version'] = 'moderation.v1'
        result['flags'] = [example({'$ref': '#/components/schemas/AIModerationFlag'}, schemas)]
    if owner == 'UpdatePostRequest':
        return {'title': 'Tiêu đề bài viết đã cập nhật', 'cover_image': None}
    if owner == 'UpdateProfileRequest':
        return {'full_name': 'Nguyễn Minh An', 'bio': None, 'interest_tags': ['python']}
    if owner == 'ModeratePostRequest':
        result['status'] = 'active'
    if owner in {'ModerateReportRequest', 'ReportResponse'}:
        result['status'] = 'pending'
    if owner == 'AdminPostModerationResponse':
        result['status'] = 'pending'
    if owner == 'SharePostResponse':
        result.update(post_id=43, original_post_id=42)
    if owner == 'NotificationResponse':
        result.update(type='post_like', title='Your post was liked', message='uit_student liked your post.')
    if owner == 'HealthResponse':
        result.update(status='healthy', message='Student Forum API is running')
    if owner == 'RootResponse':
        result['message'] = 'Welcome to Student Forum API'
    if owner == 'PaginationMeta':
        result.update(page=1, page_size=10, total=1, total_pages=1)
    if owner == 'SimilarPostListResponse':
        result['meta'].update(page_size=1)
    return result


def example(value, schemas, field='', owner='', stack=()):
    if '$ref' in value:
        name = value['$ref'].rsplit('/', 1)[-1]
        return example(schemas[name], schemas, owner=name, stack=stack + (name,))
    if 'anyOf' in value:
        if field in SAMPLE_VALUES and SAMPLE_VALUES[field] is None and nullable(value):
            return None
        part = next(part for part in value['anyOf'] if part.get('type') != 'null')
        return example(part, schemas, field, owner, stack)
    if 'properties' in value:
        return object_example(value, schemas, owner, stack)
    return scalar_example(value, schemas, field, stack)


def scalar_example(value, schemas, field, stack):
    if 'const' in value:
        return value['const']
    if field in SAMPLE_VALUES:
        return SAMPLE_VALUES[field]
    if value.get('enum'):
        return value['enum'][0]
    kind = value.get('type')
    if kind == 'array':
        if field == 'items':
            return [example(value['items'], schemas, stack=stack)]
        return []
    if kind == 'boolean':
        return False
    if kind in ('integer', 'number'):
        return 42 if field == 'id' else value.get('minimum', 0)
    if kind == 'object':
        return {}
    if kind == 'null':
        return None
    if field == 'id':
        return '11111111-1111-4111-8111-111111111111'
    if field == 'status':
        return 'active'
    return 'Giá trị minh họa'


def problem_example(status=422, code='VALIDATION_ERROR', path='/api/v1/posts', detail='Request validation failed.'):
    result = {'type': 'about:blank', 'title': {422: 'Unprocessable Entity', 409: 'Conflict', 401: 'Unauthorized', 404: 'Not Found'}.get(status, 'Bad Request'), 'status': status,
              'detail': detail, 'instance': path, 'code': code, 'request_id': '44444444-4444-4444-8444-444444444444'}
    if status == 422:
        result['errors'] = [{'loc': ['body', 'title'], 'msg': 'Invalid value.', 'type': 'string_too_short'}]
    return result


def block(value):
    return '```json\n' + json.dumps(value, ensure_ascii=False, indent=2) + '\n```\n'


def validate_example(value_schema, value):
    from pydantic import TypeAdapter
    if '$ref' in value_schema:
        TypeAdapter(MODELS[value_schema['$ref'].rsplit('/', 1)[-1]]).validate_python(value)
    elif 'anyOf' in value_schema:
        if value is not None:
            validate_example(next(part for part in value_schema['anyOf'] if part.get('type') != 'null'), value)
    elif value_schema.get('type') == 'array':
        for item in value:
            validate_example(value_schema['items'], item)


def meaning(name, field):
    if field == 'url' and name in {'UploadTarget', 'MediaAccessUrlResponse'}:
        return 'URL ngắn hạn được ký cho một object R2. Không lưu vào DB hoặc log.'
    if name == 'AIDraftResponse' and field in ('title', 'content'):
        return 'Văn bản do AI sinh, chưa lưu; user cần kiểm tra và sửa trước khi đăng.'
    if name == 'ProblemDetails' and field == 'title':
        return 'Tên HTTP status ngắn do server sinh; không phải tiêu đề post.'
    if name == 'ProblemDetails' and field == 'status':
        return 'HTTP status số, trùng response status.'
    if name == 'ProblemDetails' and field == 'type':
        return 'URI loại problem, hiện about:blank.'
    if name == 'ValidationIssue' and field == 'type':
        return 'Loại lỗi validation máy đọc, ví dụ missing/string_too_short.'
    if field == 'id':
        entity = 'user' if 'User' in name and 'Post' not in name and 'Comment' not in name else 'tài nguyên'
        return f'ID {entity}; user là string, post/comment/report/notification/tag là integer.'
    if name == 'TagSuggestion' and field == 'reason':
        return 'Tín hiệu dùng để gợi ý tag.'
    return MEANING[field]


def section_of(identifier):
    if identifier.startswith('system_'):
        return 1
    if identifier.startswith('auth_'):
        return 4
    if identifier.startswith('users_'):
        return 5
    if identifier.startswith('comments_'):
        return 7
    if identifier in ('tags_list', 'tags_suggest') or identifier.startswith(('feed_', 'recommendations_')):
        return 8
    if identifier.startswith('posts_'):
        return 6
    if identifier.startswith('notifications_'):
        return 9
    if identifier.startswith('admin_'):
        return 10
    if identifier.startswith('ai_'):
        return 22
    return 11


def render_endpoint_parameters(parts, operation):
    params = operation.get('parameters', [])
    if params:
        parts += ['| Vị trí | Trường | Kiểu | Bắt buộc | Ràng buộc / mặc định | Ý nghĩa |\n|---|---|---|---|---|---|\n']
        for param in params:
            parts.append(f'| {param["in"]} | `{param["name"]}` | `{type_name(param["schema"])}` | {"Có" if param.get("required") else "Không"} | {constraints(param["schema"])} | {PARAM_MEANING[param["name"]]} |\n')
        parts.append('\n')
    else:
        parts.append('Không có path/query parameter.\n')


def render_endpoint_body(parts, identifier, request, schema):
    content_type, content = next(iter(request['content'].items()))
    body_schema = content['schema']
    parts.append(f'Body {"bắt buộc" if request.get("required") else "không bắt buộc"}: `{type_name(body_schema)}`; toàn bộ field/type/nullability/validation ở mục 12.\n')
    if content_type == 'multipart/form-data':
        parts.append('Ví dụ request (binary, không phải JSON):\n\n```http\nPOST /api/v1/media/images HTTP/1.1\nAuthorization: Bearer <access_token>\nContent-Type: multipart/form-data; boundary=UITBoundary\n\n--UITBoundary\nContent-Disposition: form-data; name="file"; filename="example.png"\nContent-Type: image/png\n\n<binary PNG bytes>\n--UITBoundary--\n```\n')
    else:
        request_sample = example(body_schema, schema['components']['schemas'])
        if identifier == 'admin_moderate_report':
            request_sample = {'status': 'resolved', 'action': 'hide_post', 'notes': 'Đã xác nhận nội dung vi phạm.'}
        if identifier == 'admin_moderate_post':
            request_sample = {'status': 'rejected', 'reason': 'Bài viết chưa đúng chủ đề của diễn đàn.'}
        validate_example(body_schema, request_sample)
        parts.append('Ví dụ JSON request:\n\n' + block(request_sample))


def render_endpoint_request(parts, identifier, method, path, operation, schema):
    if identifier in {'auth_login', 'auth_google_callback'}:
        parts.append('Header `User-Agent` tùy chọn và IP từ request được ghi vào AuthSession; không cần client tự gửi IP trong JSON.\n')
    render_endpoint_parameters(parts, operation)
    params = operation.get('parameters', [])
    request = operation.get('requestBody')
    if request:
        render_endpoint_body(parts, identifier, request, schema)
    else:
        concrete = path
        for param in params:
            if param['in'] == 'path':
                concrete = concrete.replace('{' + param['name'] + '}', {'username': 'uit_student', 'user_id': '11111111-1111-4111-8111-111111111111', 'session_id': '33333333-3333-4333-8333-333333333333', 'media_id': SAMPLE_VALUES['media_id']}.get(param['name'], '42'))
        query = '&'.join(param['name'] + '=' + str(param['schema'].get('default', 'example-google-code')).lower() for param in params if param['in'] == 'query' and (param.get('required') or param['schema'].get('default') is not None))
        parts.append(f'Ví dụ request: `{method} {concrete}{"?" + query if query else ""}`; body không gửi.\n')


def customize_response_example(identifier, sample):
    if identifier == 'posts_create':
        sample['status'] = 'pending'
    if identifier == 'auth_register':
        sample['message'] = 'Registration successful. Check your email to verify your account.'
    if identifier == 'auth_verify_email':
        sample['message'] = 'Email verified successfully.'
    if identifier == 'auth_resend_verification':
        sample['message'] = 'If the account requires verification, a new email has been queued.'
    if identifier == 'auth_change_password':
        sample['message'] = 'Password changed. Other devices have been signed out.'
    if identifier == 'auth_forgot_password':
        sample['message'] = 'If the email exists, a password reset email has been queued.'
    if identifier == 'auth_reset_password':
        sample['message'] = 'Password has been reset successfully.'
    if identifier == 'admin_ban_user':
        sample['status'] = 'banned'
    if identifier == 'admin_moderate_post':
        sample['status'] = 'active'
    if identifier == 'admin_moderate_report':
        sample.update(status='resolved', reviewed_by='22222222-2222-4222-8222-222222222222', reviewed_at=EXAMPLE_TIMESTAMP)
    if identifier == 'comments_create_report':
        sample['comment_id'] = 42
    if identifier == 'notifications_mark_read':
        sample['is_read'] = True
    if identifier == 'users_follow':
        sample['message'] = 'Followed user successfully.'
    if identifier == 'posts_update':
        sample.update(title='Tiêu đề bài viết đã cập nhật', status='pending')
    if identifier == 'users_update_current':
        sample['bio'] = None


RATE_LIMITED = {
    'auth_register', 'auth_login', 'auth_google_callback', 'auth_google_exchange', 'auth_refresh', 'auth_logout', 'auth_verify_email',
    'auth_resend_verification', 'auth_forgot_password', 'auth_reset_password', 'auth_change_password',
}


def render_endpoint_errors(parts, item, identifier, method, module, failures, params, request):
    shared_errors = '422 VALIDATION_ERROR khi path/query/body không hợp lệ; 500 INTERNAL_ERROR khi có lỗi không dự kiến.' if params or request else '500 INTERNAL_ERROR khi có lỗi không dự kiến.'
    if item['security'] != 'public':
        shared_errors = '401 UNAUTHORIZED khi thiếu/sai/hết hạn access token, session đã bị thu hồi hoặc user đã deleted; 403 FORBIDDEN khi user banned' + ('/inactive/chưa xác minh email/chưa hoàn thành profile' if item['security'] in ('active_user', 'admin') else '') + ('/không phải admin' if item['security'] == 'admin' else '') + '. ' + shared_errors
    if identifier in RATE_LIMITED:
        shared_errors += ' 429 RATE_LIMITED kèm `Retry-After` khi vượt giới hạn (mục 4).'
    if item['security'] == 'admin' or method in ('POST', 'PUT', 'PATCH', 'DELETE') and module != 'media':
        shared_errors += ' 409 CONCURRENT_MODIFICATION nếu không lấy được khóa aggregate sau 10 giây; retry theo ngữ nghĩa thao tác.' if identifier not in ('auth_verify_email', 'auth_resend_verification', 'auth_logout', 'auth_login', 'auth_register', 'auth_forgot_password', 'auth_refresh', 'auth_reset_password', 'auth_google_exchange', 'auth_change_password', 'auth_revoke_session', 'users_update_current', 'users_complete_profile', 'notifications_mark_read', 'notifications_delete', 'ai_generate_draft', 'ai_suggest_post_moderation', 'tags_suggest') and not identifier.startswith('admin_list') and identifier != 'admin_get_analytics' else ''
    parts.append('**Lỗi:** ' + shared_errors + (' ' + failures if failures else '') + ' Dùng `ProblemDetails` và mẫu mục 13; mã/điều kiện ở đây bổ sung cho lỗi validation/xác thực chung. Các status dự phòng khai báo OpenAPI không có nghĩa mọi nhánh đều phát sinh chúng.\n')


def request_content_type(request):
    if request == 'multipart:file':
        return '`Content-Type: multipart/form-data; boundary=...`.'
    if request:
        return '`Content-Type: application/json` nếu có body JSON.'
    return 'Không có request body.'


def render_endpoint(item, operation, schema):
    identifier = item['operation_id']
    name, module, behavior, failures = OPERATIONS[identifier]
    method, path, success = item['method'], item['path'], item['status']
    parts = [f'### `{method} {path}` — {name}\n',
             f'**Định danh:** operation_id `{identifier}`; module `{module}`. {name}.\n',
             f'**Xác thực và quyền:** {AUTH[item["security"]]} Quyền sở hữu/đối tượng cụ thể được nêu trong hành vi dưới đây.\n',
             '**Request:** `Accept: application/json` khi nhận JSON. ' + ('`Authorization: Bearer <access_token>` bắt buộc. ' if item['security'] != 'public' else '') +
             request_content_type(item['request']) + '\n']
    render_endpoint_request(parts, identifier, method, path, operation, schema)
    params = operation.get('parameters', [])
    request = operation.get('requestBody')
    response = operation['responses'][str(success)]
    if item['response']:
        response_schema = response['content']['application/json']['schema']
        sample = example(response_schema, schema['components']['schemas'])
        customize_response_example(identifier, sample)
        validate_example(response_schema, sample)
        parts.append(f'**Response:** `{success}`, `application/json`, `{item["response"]}`; mỗi field được định nghĩa ở mục 12. Mọi response có `X-Request-ID` do server tạo.\n\n' + block(sample))
    elif success == 307:
        parts.append('**Response:** `307 Temporary Redirect`, không có DTO/body JSON; `Location` chứa URL đích được mô tả trong hành vi. Browser theo redirect; không gọi axios với kỳ vọng JSON. `X-Request-ID` có trên response.\n')
        destination = ('https://accounts.google.com/o/oauth2/v2/auth?client_id=example-client&redirect_uri=http%3A%2F%2Flocalhost%3A8000%2Fapi%2Fv1%2Fauth%2Fgoogle%2Fcallback&response_type=code&scope=openid+email+profile&access_type=offline&prompt=consent'
                       if identifier == 'auth_google_login' else 'http://localhost:3000/auth/callback?code=example-one-time-code')
        parts.append('Ví dụ response (giá trị URL/token minh họa):\n\n```http\nHTTP/1.1 307 Temporary Redirect\nLocation: ' + destination + '\nX-Request-ID: 44444444-4444-4444-8444-444444444444\n```\n')
    else:
        parts.append(f'**Response:** `{success} No Content`, body rỗng, không gửi JSON `null`/`{{}}`; `X-Request-ID` có trên response.\n')
    render_endpoint_errors(parts, item, identifier, method, module, failures, params, request)
    parts.append('**Hành vi, side effect và retry:** ' + behavior + '\n')
    return '\n'.join(parts)


def render_summary_section(out, endpoints):
    out.append('| Method | Endpoint | Description | Authentication | Request DTO | Response DTO | Status |\n|---|---|---|---|---|---|---|\n')
    for item in sorted(endpoints, key=lambda item: (item['path'], item['method'])):
        request = item['request'] or 'Không có'
        response = item['response'] or ('Redirect + Location' if item['status'] == 307 else 'Không body')
        out.append(f'| `{item["method"]}` | `{item["path"]}` | {OPERATIONS[item["operation_id"]][0]} | {item["security"]} | `{request}` | `{response}` | {item["status"]} |\n')
    out.append('\nNhãn auth trong bảng được định nghĩa chính xác ở mục 14; public DTO không có nghĩa endpoint không cần đăng nhập. Chi tiết mỗi operation nằm ở mục 1, 4–11.\n')


def render_schema(out, name, definition):
    out.append(f'### `{name}`\n')
    if name == 'AIDraftRequest':
        out.append('topic và từng key_points được trim trước khi kiểm tra; mỗi key_points dài 1–300 ký tự sau trim.\n')
    if name == 'CreateCommentRequest':
        out.append('content được strip trước minLength=1; chuỗi chỉ có khoảng trắng bị 422 trước mọi ghi DB.\n')
    if name == 'CreatePostRequest':
        out.append('title được strip trước minLength=5/maxLength=255; title quá ngắn sau trim bị 422 trước mọi ghi DB. content được trim khi service ghi nhưng không có minLength riêng.\n')
    if name == 'UpdatePostRequest':
        out.append('Ràng buộc ngoài JSON Schema: ít nhất một key. cover_image và cover_media_id nullable; title/content/tags/status omittable nhưng không nhận explicit null. Extra field bị từ chối. title được strip trước minLength=5/maxLength=255.\n')
    if name == 'UpdateProfileRequest':
        out.append('Ràng buộc ngoài JSON Schema: ít nhất một key; full_name/interest_tags không nullable; extra field bị từ chối.\n')
    if definition.get('additionalProperties') is False:
        out.append('`additionalProperties=false`: không chấp nhận field lạ.\n')
    out.append('| Field | Kiểu | Bắt buộc | Nullable | Ràng buộc / mặc định | Ý nghĩa |\n|---|---|---|---|---|---|\n')
    for field, field_schema in definition.get('properties', {}).items():
        constraint = constraints(field_schema)
        if name == 'UpdatePostRequest' and field not in {'cover_image', 'cover_media_id'}:
            constraint += '; explicit null → 422'
        out.append(f'| `{field}` | `{type_name(field_schema)}` | {"Có" if field in definition.get("required", []) else "Không"} | {"Có" if nullable(field_schema) else "Không"} | {constraint} | {meaning(name, field)} |\n')
    out.append('\n')


def render_schemas_section(out, schemas):
    out.append('Bảng sau được sinh từ components.schemas của OpenAPI. **Bắt buộc** nghĩa là key nằm trong required của JSON Schema, độc lập với **Nullable**. Trường response có default vẫn thường xuất hiện vì router không exclude_defaults; các ví dụ thể hiện đủ representation. `—` là không có ràng buộc bổ sung công bố ở schema, không tự suy ra max length từ cột DB. Trường response status/role là string trừ khi có enum/pattern rõ ràng.\n\nQuy ước status: user active/banned/deleted; post pending/active/rejected/deleted (post response nullable theo DTO lịch sử); comment active/hidden/deleted; report pending/reviewed/dismissed/resolved. Các trường đếm/scores là kiểu hiện có trong schema, không tự thêm minimum/maximum nếu DTO chưa khai báo. Các field refs liên kết tới định nghĩa DTO ngay trong phần này.\n\n`UtcDateTime` là kiểu Python dùng chung, xuất thành `string (date-time)` trong OpenAPI; nullable datetime vẫn null khi chưa có sự kiện. `PublicUserSummary` chỉ có id, username, full_name, avatar_url, bio, role.\n')
    for name, definition in sorted(schemas.items()):
        render_schema(out, name, definition)


def render_authorization_section(out, endpoints):
    out.append('| Nhãn | Endpoint/operation | Quyền bắt buộc |\n|---|---|---|\n')
    for security in AUTH:
        operations = ', '.join('`' + item['operation_id'] + '`' for item in endpoints if item['security'] == security)
        out.append(f'| {security} | {operations} | {AUTH[security]} |\n')
    out.append('\nOwnership bổ sung: users/me và bookmarks chỉ chính mình; notification chỉ recipient; post update chỉ tác giả; post delete tác giả/admin; membership me chỉ người gọi; post visibility V áp dụng interaction/comment; similar chỉ dùng nguồn active và trả rỗng nếu không đủ điều kiện. Profile công khai/author DTO không có email; auth/me/current profile chỉ chính mình; AdminUserResponse có email dành riêng admin. Role kiểm tra server-side, client ẩn nút không thay quyền.\n\nget_current_user không yêu cầu status=active cho mọi trường hợp ngoài banned/deleted; active_user mới bắt buộc active và completed profile. Không dùng is_verified làm gate hiện tại. Profile completion phải có Bearer nhưng không bắt user đã hoàn thành profile để gọi chính nó.\n')


def render_verification_section(out):
    out.append('Nguồn sự thật: `app.factory.create_app().openapi()` và route đăng ký thực tế; `/openapi.json` dùng cùng schema. Không mở DB để export OpenAPI. Frozen migration inventory: `backend/tests/api_v1_contract.json` (58 legacy business → 71 v1 business, cộng 2 endpoint AI, 4 endpoint auth và 2 endpoint tùy chọn thông báo mới); hạ tầng thêm 2, tổng 81. FastAPI/Pydantic dùng dependencies đã pin của backend; tránh export bằng môi trường Python khác version.\n\nTừ thư mục backend, dùng interpreter `.venv/Scripts/python.exe` trên Windows (hoặc `.venv/bin/python` trên POSIX) tương ứng cài requirements:\n\n```powershell\npython -m scripts.check_api_contract --export "$env:TEMP\\uitconnect-openapi-v1.json"\npython -m scripts.render_api_contract\npython -m scripts.check_api_contract --check-docs\npython -m pytest -q\n```\n\nTừ frontend:\n\n```powershell\nnpm run test:contract\nnpx tsc --noEmit\nnpm run lint\nnpm run build\n```\n\ncheck_api_contract kiểm tra OpenAPI 3.1, ref DTO, không trùng route/operation_id, namespace/mapping, success status, request/response DTO, auth, problem content type và field public. --check-docs kiểm tra coverage tất cả operation_id/method-path/schema/field cùng SHA-256 trên contract projection (parameters, body, response, security, components). Marker ở đầu tài liệu phải khớp; không sửa marker thủ công để bỏ qua drift. Renderer dùng schema trực tiếp cho bảng/constraints và behavior đã review trong cùng script, tự kiểm tra inventory/field coverage và ví dụ bằng Pydantic trước khi ghi tài liệu. Khi thay business rule cần review phần ghi chú behavior nữa; fingerprint không chứng minh tính đúng của câu văn. Tài liệu này là output duy nhất, không tạo thêm API reference thủ công.\n\nKiểm tra tích hợp cần SQL Server/migration/provider/email thật phải chạy trong môi trường có hạ tầng đó; unit/contract tests không tự chứng minh provider redirect registration, email delivery, live R2 (chưa triển khai) hoặc production persistence. Lệnh và kết quả thực tế của release phải được báo cáo từ lần chạy thật, không suy ra chỉ từ tài liệu.\n')
    out.append('**Kết quả kiểm chứng đợt chuẩn hóa (19/11/2026):** bộ backend kết hợp chạy bằng môi trường pin đạt **354 passed, 39 warnings** (195.95 giây), gồm kiểm tra contract/nghiệp vụ và bộ HTTP security độc lập. Frontend đạt **13 contract tests**, TypeScript `tsc --noEmit`, lint (4 cảnh báo có từ trước) và Next production build **18 pages**. SQL Server thật đã kiểm tra baseline/adoption, expand-backfill-contract, Outbox, HTTP/private DTO, GET chỉ đọc, share atomic, concurrent likes/reports và migration/app locks; database thử nghiệm được xóa sau kiểm tra. Docker production image đã build và chạy entrypoint mặc định `python -m app`, HTTP health/OpenAPI 62 operations đạt; `docker compose config --quiet` đạt. Schema Linux container và môi trường pin local có cùng fingerprint. Đây là kết quả của đợt chạy cụ thể, không phải bảo đảm mọi môi trường. Browser E2E, cloud deployment, Google provider registration thực tế và email delivery thực tế chưa được kiểm tra; R2 vẫn chưa triển khai.\n')


def legacy_mapping_note(old, targets):
    if len(targets) > 1:
        note = 'Bỏ toggle; PUT đặt có, DELETE đặt không; retry idempotent.'
    elif old.endswith('/approve'):
        note = 'Gộp moderation, body {"status":"active"}; terminal trùng 200/khác 409.'
    elif old.endswith('/reject'):
        note = 'Gộp moderation, body {"status":"rejected","reason":"..."}; terminal trùng 200/khác 409.'
    elif '/bookmarks' in old:
        note = 'Chỉ dữ liệu chính mình, không nhận username của người khác.'
    elif 'complete-profile' in old:
        note = 'Chuyển module/path và POST→PUT; authenticated, cho profile chưa hoàn thành.'
    elif old.startswith('GET /auth/users'):
        note = 'PublicUserSummary không còn email/provider/status/is_verified.'
    elif old == 'GET /api/posts/{post_id}':
        note = 'GET read-only; ghi view qua POST /api/v1/posts/{post_id}/views.'
    elif old == 'POST /upload/image':
        note = 'Upload phải active/completed user; MIME+magic+5 MiB/6 MiB; 201; filesystem transitional.'
    elif old.endswith('/forgot-password'):
        note = '202 queued Outbox, không trả token.'
    elif old.endswith('/logout') or old.startswith('DELETE '):
        note = 'Success không body 204 (trừ unban có representation).'
    else:
        note = 'Chuyển prefix/path/method theo bảng; DTO/error/status chuẩn hóa ở contract chi tiết.'
    return note


def render_legacy_mapping_section(out, frozen):
    legacy = {}
    for item in frozen['endpoints']:
        for old in item['legacy']:
            legacy.setdefault(old, []).append(item)
    assert len(legacy) == frozen['legacy_endpoint_count'] == 58
    out.append('Đủ **58 method/path legacy duy nhất** từ inventory router đã đăng ký. Cột v1 có thể chứa hai method khi tách toggle; hai legacy approve/reject cùng trỏ một operation. Không có route alias cũ được giữ lại.\n\n| Legacy method/path | v1 method/path | Migration/semantics |\n|---|---|---|\n')
    for old, targets in sorted(legacy.items()):
        mapped = '<br>'.join(f'`{item["method"]} {item["path"]}`' for item in targets)
        note = legacy_mapping_note(old, targets)
        out.append(f'| `{old}` | {mapped} | {note} |\n')
    out.append('\nOperation mới `POST /api/v1/posts/{post_id}/views` thay side effect cũ của GET, không làm mất capability. Phép đếm: 58 + 2 do tách hai toggle + 1 do tách view − 1 do gộp approve/reject = **60 business**. Tính cả `GET /` và `GET /health` giữ nguyên: **60 tổng legacy → 62 tổng v1**; chỉ tính nghiệp vụ: **58 → 60**. Các operation thêm sau migration không có route legacy tương ứng. AI-01 thêm `POST /api/v1/ai/drafts`: **61 business, 63 tổng v1**. Đợt CRUD bình luận thêm 4 operation, realtime thêm `GET /api/v1/notifications/unread-count` và `PUT /api/v1/notifications/read-all`: **67 business, 69 tổng v1**. Upload ảnh bìa R2 thêm 4 operation: **71 business, 73 tổng v1**. Đợt auth AU-03 thêm 4 operation: **75 business, 77 tổng v1**. AI xem trước bài chờ duyệt thêm `POST /api/v1/ai/posts/{post_id}/moderation-suggestions`. TG-01 thêm `POST /api/v1/tags/suggestions`: **77 business, 79 tổng v1**. Tùy chọn thông báo (#45) thêm `GET` và `PATCH /api/v1/notifications/preferences`: **79 business, 81 tổng v1**. Các capability legacy còn lại được giữ; thay đổi ownership/schema bảo vệ dữ liệu riêng tư là thay đổi có chủ ý, không alias.\n')


def validate_field_meanings(schemas):
    for name, definition in schemas.items():
        for field in definition.get('properties', {}):
            assert field in MEANING, (name, field)


def render(schema):
    frozen = frozen_contract()
    endpoints = frozen['endpoints'] + [
        {'method': 'GET', 'path': '/', 'operation_id': 'system_root', 'request': None, 'response': 'RootResponse', 'status': 200, 'security': 'public'},
        {'method': 'GET', 'path': '/health', 'operation_id': 'system_health', 'request': None, 'response': 'HealthResponse', 'status': 200, 'security': 'public'},
    ]
    assert set(OPERATIONS) == {item['operation_id'] for item in endpoints}
    schemas = schema['components']['schemas']
    validate_field_meanings(schemas)
    headings = {
        1: 'Tổng quan (Overview)', 2: 'Tiêu chuẩn thiết kế API (API Design Standards)', 3: 'Tóm tắt endpoint (API Endpoint Summary)',
        4: 'Hợp đồng API xác thực (Authentication API Contracts)', 5: 'Hợp đồng API user và hồ sơ (Users & Profiles API Contracts)',
        6: 'Hợp đồng API bài viết và tương tác (Posts & Interactions API Contracts)', 7: 'Hợp đồng API bình luận (Comments API Contracts)',
        8: 'Hợp đồng API feed, tìm kiếm và gợi ý (Feed, Search & Recommendations API Contracts)', 9: 'Hợp đồng API thông báo (Notifications API Contracts)',
        10: 'Hợp đồng API quản trị và kiểm duyệt (Admin & Moderation API Contracts)', 11: 'Hợp đồng API media (Media API Contracts)', 12: 'DTO dùng chung và kiểu dữ liệu (Shared DTOs and Data Types)',
        13: 'Mã lỗi (Error Codes)', 14: 'Ma trận xác thực và phân quyền (Authentication and Authorization Matrix)',
        15: 'Chính sách tương thích và phiên bản API (API Compatibility and Versioning Policy)', 16: 'Kiểm chứng hợp đồng API (API Contract Verification)', 17: 'Ánh xạ endpoint legacy sang v1 (Legacy-to-v1 Endpoint Mapping)',
        18: 'Inventory frontend sử dụng API (Frontend API Consumption Inventory)',
        19: 'Phân công bảo trì API (API Maintainers)',
        20: 'Baseline OpenAPI và kiểm soát thay đổi tương thích',
        21: 'Checklist tương thích triển khai (Deployment Compatibility Checklist)',
        22: 'Hợp đồng API AI (AI API Contracts)',
    }
    out = ['# UITConnect V2 — REST API Contract v1\n', f'<!-- OPENAPI_CONTRACT_SHA256: {contract_digest(schema)} -->\n',
           '> Tài liệu REST API có thẩm quyền duy nhất, viết theo router đã đăng ký, DTO và application/domain service. OpenAPI 3.1 được sinh từ ứng dụng tại `/openapi.json`; không có bản OpenAPI viết tay cạnh tranh. Giá trị ID/token trong ví dụ chỉ minh họa, không phải credential dùng được.\n']
    section_text = {
        18: render_frontend_inventory(schema),
        19: render_maintainers(),
        20: render_compatibility_policy(),
        21: render_deployment_checklist(),
        22: 'Có AI Draft và AI xem trước bài chờ duyệt (chỉ admin). Discussion Assistant chưa triển khai. CoreAPI là nơi duy nhất gọi AI Service; frontend không gọi AI Service hoặc Gemini. Quota mặc định mỗi ngày UTC: 5 bản nháp mỗi user (`AI_DRAFT_DAILY_LIMIT`), 20 lần xem trước mỗi admin (`AI_MODERATION_DAILY_LIMIT`) và 50 lượt chung cho cả hai tính năng (`AI_GLOBAL_DAILY_LIMIT`).\n\n| Kết quả gọi AI | Tính lượt |\n|---|---|\n| Có kết quả hợp lệ, kể cả khi bị bỏ vì `AI_CONTEXT_CHANGED` | Có |\n| Timeout hoặc mất kết nối sau khi đã gửi, AI Service trả 5xx khác 503, kết quả không hợp lệ, `AI_CONTENT_BLOCKED` | Có, vì có thể đã tốn token |\n| Không kết nối được AI Service, AI Service trả 429 (bận), 503 (chưa sẵn sàng) hoặc từ chối request trước khi sinh nội dung | Không, hoàn lại cả lượt của user và lượt chung |\n| CoreAPI chưa gửi request: input sai, tính năng tắt, hết slot, đang cooldown | Không |\n\nỞ staging/production bộ đếm nằm trong Redis và dùng chung cho mọi instance. Thiếu `REDIS_URL` hoặc Redis lỗi thì endpoint trả 503, kể cả khi đã bật `AI_DRAFT_ENABLED` hoặc `AI_MODERATION_ENABLED`. Ở development/test bộ đếm nằm trong bộ nhớ của một process. Giai đoạn thử nghiệm chỉ dùng dữ liệu giả, không bật cho người dùng thật.\n',
        1: 'UITConnect V2 dùng Modular Monolith: FastAPI/Pydantic v2 → application service → domain/repository → SQLAlchemy/SQL Server, Unit of Work và Transactional Outbox. Central router chỉ ghép module; router không sở hữu commit. Unified entrypoint vẫn là `python -m app`.\n\nBase URL local: `http://localhost:8000`; API nghiệp vụ: `{BASE_URL}/api/v1`. Frontend dùng cấu hình API origin tương ứng. Có **79 endpoint nghiệp vụ**, **81 REST operations** nếu tính `GET /` và `GET /health`. Swagger `/docs`, ReDoc `/redoc`, OpenAPI `/openapi.json` và static `/uploads/{filename}` là hạ tầng do framework phục vụ, không được tính thành operation REST trong bảng OpenAPI. Không có alias endpoint cũ hoặc route business ngoài `/api/v1`.\n\nRequest/response thường là `application/json`; avatar dùng `multipart/form-data`, ảnh bìa dùng PUT binary tới R2; lỗi là `application/problem+json`; redirect OAuth là 307; 204 không có body. Bearer access JWT được gửi qua `Authorization`; refresh token trong JSON chỉ dùng cho refresh/logout. Google callback chỉ mang one-time code; frontend đổi code tại `/api/v1/auth/google/exchange`, không có token trong URL.\n\nHai endpoint hạ tầng cũng có contract dưới đây.\n',
        2: 'Paths chữ thường, plural resource, kebab-case, không trailing slash. Method/path sai không tự chuyển sang alias v1; trailing slash không thuộc hợp đồng. `operation_id` duy nhất, khai báo rõ theo `{domain}_{operation}`. GET chỉ đọc; POST tạo tài nguyên/sự kiện; PUT đặt trạng thái đích; PATCH sửa một phần; DELETE bỏ tài nguyên/membership.\n\nSuccess: 200 đọc/cập nhật có representation, 201 tạo, 202 đã tiếp nhận async, 204 không body; OAuth 307. Error chuẩn: 400 quy tắc nghiệp vụ, 401 xác thực, 403 quyền, 404 thiếu, 409 xung đột, 413 upload lớn, 422 validation, 429 bị giới hạn nếu tầng triển khai áp dụng, 500 lỗi nội bộ. 503 do endpoint AI hoặc endpoint media trả khi dịch vụ phía sau tạm thời không dùng được. Các endpoint auth có rate limit (mục 4), tạo upload intent có quota theo tài khoản (mục 11) và endpoint AI có quota theo ngày (mục 22); auth và AI trả 429 kèm Retry-After, upload trả 429 khi vượt giới hạn. Các endpoint khác chưa có rate limiter. 405 cho method không được hỗ trợ.\n\n**Quyền hiển thị V của post:** deleted/không tồn tại → 404; active → được đọc/tương tác bởi active user; pending/rejected → chỉ tác giả hoặc admin, người khác 403. Kiểm tra này cũng áp dụng views/like/bookmark/share/report/comment. Similar chỉ lấy nguồn active và trả rỗng nếu không active (mục 8). Quyền sửa post vẫn chỉ tác giả; quyền xóa tác giả/admin và giới hạn comment ở mục 6.\n\n**PATCH:** omitted giữ nguyên; explicit null chỉ cho trường nullable về nghiệp vụ (UpdatePostRequest cho cover_image và cover_media_id; UpdateProfileRequest các chuỗi tùy chọn, không full_name/interest_tags). Empty patch và field lạ bị 422. OpenAPI biểu diễn các field omittable độc lập với nullable; field không nullable có thể bỏ qua nhưng không thể gửi null. AuthRequest cũng extra=forbid. Các request khác giữ extra policy Pydantic hiện tại (ignore nếu không khai báo forbid); không hứa reject field lạ ở mọi POST.\n\n**Pagination:** offset `(page−1)*page_size`, không cursor. Meta có page/page_size/total/total_pages; total=0 → total_pages=0. Trang vượt cuối → items=[] và meta.total giữ tổng đúng của tập/cửa sổ; invalid page/page_size → 422, không clamp request. Feed/recommendations thường page=1/page_size=10, max 50; admin page=1/page_size=20, max 100. Mảng/tree cũ tiếp tục là mảng/tree, không bọc meta. Các cap ứng viên được ghi rõ từng endpoint; dữ liệu mới/tương tác có thể làm thứ hạng đổi giữa hai request, không có snapshot pagination. Tie-break ID bảo đảm thứ tự khi điểm/cột chính bằng nhau.\n\n**Ngày giờ:** `UtcDateTime` là datetime ISO 8601 UTC, ví dụ `2026-11-19T12:00:00Z`; SQL datetime naive được hiểu là UTC. ID user là string, các ID post/comment/tag/report/notification là integer, không ngầm hứa path integer phải >0 (hiện chỉ ràng buộc kiểu). Query là scalar, không có filter/sort tùy ý ngoài danh sách từng endpoint.\n\n**Idempotency/concurrency:** PUT/DELETE like/bookmark/follow đặt membership đích; lặp không nhân notification. Terminal moderation trùng quyết định không lặp audit/notification; khác quyết định 409. POST tạo bài/share/comment/view/upload không có Idempotency-Key; caller không tự retry mù sau timeout. SQL Server UnitOfWork dùng transaction-owned `sp_getapplock` theo aggregate, chờ 10 giây; thất bại trả 409 CONCURRENT_MODIFICATION. Không có migration schema mới chỉ để hỗ trợ API v1. DB write, audit/notification và outbox tương ứng chia sẻ transaction; rollback khi lỗi. Outbox worker giao email sau commit, không bảo đảm email đã được nhận khi response về.\n\n**Headers:** server tạo UUID mới cho mỗi HTTP request ở `X-Request-ID`, không tin/copy ID do client cung cấp. CORS expose X-Request-ID và Location. 401 thêm `WWW-Authenticate: Bearer`. Create/share post trả Location; không hứa Location cho các POST khác.\n',
        4: 'Tài khoản local phải xác minh email trước khi đăng nhập. Luồng: register → worker Outbox gửi liên kết `FRONTEND_URL/verify-email?token=...` → frontend gọi verify-email → login. Email chỉ được gửi khi Outbox worker đang chạy; response thành công của register, resend-verification và forgot-password nghĩa là đã xếp hàng, không phải đã giao. `require_active_verified_user` kiểm tra user active, email đã xác minh và profile đã hoàn thành. Profile completion nằm ở mục Users tại `PUT /api/v1/users/me/profile-completion`.\n\n**Session và token:** mỗi lần đăng nhập tạo một AuthSession. Access token mang ID của session (`sid`) và bị từ chối ngay khi session bị thu hồi, đăng xuất hoặc hết hạn; access token cũ không có `sid` nhận 401 và client cần refresh. Refresh token chỉ dùng một lần. DB chỉ lưu SHA-256 của refresh token, token xác minh, reset token và one-time code.\n\n**Rate limit** (cửa sổ mặc định 60 giây, cấu hình bằng `AUTH_RATE_LIMIT_WINDOW_SECONDS`):\n\n| Phạm vi | Giới hạn mặc định | Áp dụng |\n|---|---|---|\n| Mỗi địa chỉ IP, từng endpoint | 100 (`AUTH_RATE_LIMIT_IP_REQUESTS`) | Mọi endpoint auth public, trừ google/login |\n| Mỗi tài khoản | 10 (`AUTH_RATE_LIMIT_REQUESTS`) | login, change-password; tính cả lần thành công |\n| Mỗi địa chỉ email | 3 lần trong 15 phút | forgot-password, resend-verification |\n\nBộ đếm dùng chung qua Redis khi có `REDIS_URL`. Khi không có hoặc Redis lỗi, mỗi process tự đếm trong bộ nhớ nên giới hạn thực tế nhân với số instance. Backend không tin `X-Forwarded-For`; sau proxy nhiều user có thể chung một IP, vì vậy giới hạn theo IP được đặt rộng.\n\n**Google OAuth (chưa bật):** chưa có `state`/PKCE và chưa kiểm tra liên kết tài khoản, vì vậy không cấu hình `GOOGLE_CLIENT_ID` ở production cho tới khi hoàn thành #13. Google callback mặc định là `http://localhost:8000/api/v1/auth/google/callback` (hoặc origin công khai tương ứng). Callback redirect chỉ mang one-time code có hạn 5 phút; frontend đổi code bằng `POST /api/v1/auth/google/exchange` và nhận token qua JSON.\n',
        5: '`GET /api/v1/auth/me` trả định danh auth (`CurrentUserIdentityResponse`); `GET /api/v1/users/me` trả hồ sơ cùng counters (`CurrentUserProfileResponse`). Hai DTO khác nhau có chủ ý. Profile public và summary không để lộ email/provider/status/is_verified/password_hash. Bookmarks chỉ đọc của mình; không có API liệt kê followers/following hoặc đổi username qua PATCH thông thường.\n',
        7: 'Reply dùng CreateCommentRequest.parent_id trên chính endpoint tạo comment. Chỉ comment active mới cho phép trả lời, sửa, xóa, thích, bỏ thích hoặc báo cáo.\n',
        8: 'Search hiện là query `search` của feed, không có resource `/api/v1/search` độc lập. Tag thường và tag trending nằm cùng phần khám phá. Điểm không phải confidence xác suất, các mô tả range trong tên/description không thêm validation ngoài bảng DTO.\n\nRecommendation trending giữ công thức `likes*4 + comments*3 + shares*2 + views*.5`, nhân `clamp(exp(-age_hours/24), .1, 1)` (tuổi âm dùng decay=1). Feed trending dùng công thức riêng `likes*4 + active_comments*3 + shares*5 + views` nhân `exp(-max(age_hours,0)/72)`; tag trending dùng likes*4 + comments*3 + views, không share/time decay. Không hợp nhất các thuật toán khác nhau dưới cùng một công thức. Các lý do gợi ý là thông điệp có thể thay đổi, không dùng làm code nghiệp vụ.\n',
        9: 'Recipient ownership được kiểm tra ở server. Notification của người khác được xem như không tồn tại (404). REST dưới đây không định nghĩa giao thức WebSocket; limit và before_id là tùy chọn, không truyền thì trả toàn bộ như trước.\n',
        10: 'Toàn bộ operation ở đây yêu cầu role admin và active/completed profile. Ban/unban và moderation dùng application/domain policy, audit/notification trong cùng Unit of Work khi có thay đổi. Tags không tự phát sinh audit log nếu service chưa triển khai.\n',
        11: 'Ảnh bìa dùng R2 riêng tư. Client tạo intent, PUT trực tiếp vào bucket tạm và gọi completion. Backend kiểm tra JPEG/PNG một frame, tối đa 5 MiB, 4096 px mỗi chiều, 8 triệu pixel, rồi mã hóa lại vào bucket media. Gắn cover_media_id khi tạo hoặc sửa bài. Cấp URL đọc theo quyền và không lưu URL có chữ ký. Không tự chuyển về ổ đĩa khi R2 lỗi.\n\nAvatar dùng API multipart `POST /api/v1/media/images`, cùng bộ kiểm tra ảnh và cùng bucket media với ảnh bìa, dưới prefix `avatars/`. `GET` và `HEAD /uploads/{filename}` không cần đăng nhập: trả file cũ trên ổ đĩa nếu còn, nếu không thì đọc avatar từ R2. Chỉ nhận tên dạng uuid4.jpg hoặc uuid4.png nên không đọc được ảnh bìa. Ảnh có Cache-Control `public, max-age=31536000, immutable`. Tên sai hoặc thiếu ảnh trả 404, R2 lỗi trả 503 và không được cache. Ai có địa chỉ đều xem được avatar.\n',
        13: 'Tất cả lỗi HTTP được handler chuẩn hóa về RFC 9457 `application/problem+json`. type/title/status luôn có; implementation hiện luôn thêm detail/instance/code/request_id; errors chỉ có khi validation. Lỗi >=500 chỉ trả `Internal server error.`; stack trace/SQL/credential chỉ ở log server, không trong payload. Validation bỏ input/context và chỉ trả vị trí, loại, thông điệp khử nhạy cảm.\n\n| Code | HTTP | Điều kiện |\n|---|---|---|\n| `BAD_REQUEST` | 400 | Quy tắc nghiệp vụ không hợp lệ: duplicate register/tag create, reset token sai, tự follow/ban, xóa bài có comment, xóa notification chưa đọc, cặp status/action moderation sai, MIME/signature ảnh sai. |\n| `UNAUTHORIZED` | 401 | Thiếu/sai/hết hạn JWT, sai thông tin đăng nhập, session đã thu hồi, refresh token sai/đã dùng; kèm WWW-Authenticate: Bearer. |\n| `EMAIL_NOT_VERIFIED` | 403 | Đăng nhập đúng password nhưng chưa xác minh email. |\n| `FORBIDDEN` | 403 | Banned/inactive, chưa hoàn thành profile, thiếu role/ownership/visibility. |\n| `NOT_FOUND` | 404 | Resource thiếu/deleted, notification không thuộc recipient, parent/comment sai post; login với tài khoản thiếu dùng 401. |\n| `CONFLICT` | 409 | Report trùng, update tag trùng hoặc xung đột nghiệp vụ không có code riêng. |\n| `CONCURRENT_MODIFICATION` | 409 | Không lấy được SQL Server aggregate lock trong thời gian chờ; cân nhắc retry theo tính idempotent. |\n| `POST_ALREADY_MODERATED` | 409 | Post đã có trạng thái terminal khác quyết định yêu cầu, hoặc không còn pending khi nhờ AI xem trước. |\n| `REPORT_ALREADY_MODERATED` | 409 | Report đã rời pending và status/action khác quyết định cũ. |\n| `AI_CONTEXT_CHANGED` | 409 | Bài bị sửa trong lúc chờ AI nên kết quả bị bỏ; có thể thử lại. |\n| `PAYLOAD_TOO_LARGE` | 413 | File ảnh >5 MiB hoặc request multipart >6 MiB. |\n| `VALIDATION_ERROR` | 422 | Sai kiểu, thiếu field, giới hạn/pattern/enum sai, empty PATCH, null/extra bị cấm. |\n| `AI_CONTENT_BLOCKED` | 422 | Nhà cung cấp AI từ chối nội dung được gửi; không có `errors`. |\n| `RATE_LIMITED` | 429 | Vượt giới hạn của các endpoint auth (mục 4, kèm `Retry-After`) hoặc quota tạo upload intent ảnh bìa. |\n| `AI_QUOTA_EXCEEDED` | 429 | User hết lượt AI trong ngày UTC; `Retry-After` là số giây tới lần đặt lại. |\n| `METHOD_NOT_ALLOWED` | 405 | Dùng method chưa đăng ký. |\n| `INTERNAL_ERROR` | 500 | Lỗi không dự kiến, DB/storage/provider/config; detail đã che thông tin nội bộ. |\n| `AI_UNAVAILABLE` | 503 | Chỉ endpoint AI: tính năng tắt, quá tải, timeout, hết ngân sách chung hoặc kết quả không hợp lệ. `detail` bị che như mọi lỗi >=500, client dựa vào `code`. |\n\nSchema OpenAPI dự phòng nhiều status lỗi cho mỗi business operation; bảng lỗi cụ thể trong mục 4–11 và 22 nêu các nhánh thực sự có ý nghĩa. Không suy ra một endpoint tự có rate limiting chỉ vì OpenAPI khai báo 429. Framework có thể dùng HTTP_n cho status không có ánh xạ nêu trên.\n\nVí dụ lỗi validation, không echo password/nội dung request:\n\n' + block(problem_example()) + '\nVí dụ conflict moderation:\n\n' + block(problem_example(409, 'POST_ALREADY_MODERATED', '/api/v1/admin/posts/42/moderation', 'Post has already been moderated.')) + '\nVí dụ thiếu Bearer token:\n\n' + block(problem_example(401, 'UNAUTHORIZED', '/api/v1/users/me', 'Authentication credentials were not provided.')),
        15: 'URL-based major version `/api/v1`. Thay field đang có, type/nullable/required, method/path, semantics/quyền, success status hoặc loại bỏ operation là breaking change cần cập nhật backend, frontend, frozen map/tests và tài liệu cùng release; khi cần phục vụ external consumers lâu dài phải lên kế hoạch major version thực sự. Thêm field response optional hoặc capability độc lập có thể tương thích nếu consumer bỏ qua field lạ; không tự tạo v2 chỉ vì đổi tên mỹ thuật. Không có compatibility alias được giữ lại trong migration này và không có external consumer nào trong repository cần alias.\n\nĐợt migration này là breaking change có phối hợp: namespace /api/v1; PUT update cũ → PATCH; toggle like/bookmark → PUT/DELETE state; follow POST → PUT; notification read POST → PUT; approve/reject gộp PUT moderation; private bookmarks thành users/me; feed có page/page_size/items/meta; public author loại bỏ dữ liệu riêng tư; lỗi ProblemDetails thay detail-only; create=201, queued reset=202, delete/logout=204; GET post không còn tự ghi view, client gọi POST views riêng. Chi tiết đầy đủ ở mapping mục 17. Đợt migration đó không đổi thuật toán recommendation; refresh rotation và session được bổ sung sau ở AU-03 (mục 4).\n\n**OAuth deployment:** cập nhật Google provider và GOOGLE_REDIRECT_URI trước khi chuyển traffic tới callback v1; callback cũ không còn được đăng ký. Frontend/auth API origin và mọi consumer phải deploy tương thích cùng đợt. Không có DB migration schema mới cho việc đổi contract. Alembic vẫn chạy thành bước riêng; startup không chạy DDL/create_all. Docker Compose, Render và GitHub Actions giữ entrypoint `python -m app`, quy trình migrations không được nhập vào app startup.\n\nCode helper/DTO alias nội bộ không phải HTTP compatibility route. File tag_router cũ không từng được central factory đăng ký nên không phải endpoint public bị loại; danh mục tag hoạt động vẫn được bảo toàn qua tags_list và admin CRUD. Không có independent search/edit-delete-comment giả.\n',
    }
    section_renderers = {
        3: lambda: render_summary_section(out, endpoints),
        12: lambda: render_schemas_section(out, schemas),
        14: lambda: render_authorization_section(out, endpoints),
        16: lambda: render_verification_section(out),
        17: lambda: render_legacy_mapping_section(out, frozen),
    }
    for number, title in headings.items():
        out.append(f'## {number}. {title}\n')
        if number in section_text:
            out.append(section_text[number])
        if number in section_renderers:
            section_renderers[number]()
        if number in (1, 4, 5, 6, 7, 8, 9, 10, 11, 22):
            for item in endpoints:
                if section_of(item['operation_id']) == number:
                    out.append(render_endpoint(item, schema['paths'][item['path']][item['method'].lower()], schema))
    document = '\n'.join(out)
    # Markdown tables cannot contain blank lines between their rows.
    document = re.sub(r'(?m)(^\|[^\n]*\n)\n(?=\|)', r'\1', document)
    return re.sub(r'\n{3,}', '\n\n', document)


def validate_examples(schema):
    """Use the exact runtime Pydantic models, including extra model validators."""
    from pydantic import BaseModel, TypeAdapter
    import app.core.schemas
    import app.modules.ai.schemas
    import app.modules.auth.schemas
    import app.modules.users.schemas
    import app.modules.posts.schemas
    import app.modules.posts.tag_schemas
    import app.modules.comments.schemas
    import app.modules.feed.schemas
    import app.modules.notifications.schemas
    import app.modules.moderation.schemas
    import app.modules.moderation.router
    import app.modules.media.schemas
    modules = [app.core.schemas, app.modules.ai.schemas, app.modules.auth.schemas, app.modules.users.schemas,
               app.modules.posts.schemas, app.modules.posts.tag_schemas, app.modules.comments.schemas,
               app.modules.feed.schemas, app.modules.notifications.schemas, app.modules.moderation.schemas,
               app.modules.moderation.router, app.modules.media.schemas]
    models = {cls.__name__: cls for module in modules for cls in vars(module).values()
              if isinstance(cls, type) and issubclass(cls, BaseModel)}
    MODELS.update(models)
    for name, definition in schema['components']['schemas'].items():
        if name.startswith('Body_'):
            continue  # binary UploadFile is demonstrated as multipart, not JSON.
        assert name in models, name
        value = example(definition, schema['components']['schemas'], owner=name)
        TypeAdapter(models[name]).validate_python(value)


def main():
    from app.factory import create_app
    union_items = {'anyOf': [{'type': 'string'}, {'type': 'integer'}]}
    assert type_name({'type': 'array', 'items': union_items}) == '(string / integer)[]'
    assert type_name({'type': 'array', 'items': {'type': 'array', 'items': union_items}}) == '(string / integer)[][]'
    schema = validate_implementation(create_app())
    validate_examples(schema)
    document = ROOT / 'docs/API_CONTRACT.md'
    rendered = render(schema)
    assert len(re.findall(r'^## \d+\.', rendered, re.MULTILINE)) == 22
    assert len(re.findall(r'^### `(?:GET|POST|PUT|PATCH|DELETE) /', rendered, re.MULTILINE)) == 81
    assert not re.search(r'(?m)^\|[^\n]*\n\n\|', rendered), 'Broken Markdown table'
    for sample in re.findall(r'```json\n(.*?)\n```', rendered, re.DOTALL):
        json.loads(sample)
    document.write_text(rendered, encoding='utf-8')
    validate_documentation(schema, document)
    print(f'Rendered and validated {document}: 81 operations, 58 legacy routes, {len(schema["components"]["schemas"])} DTOs.')


if __name__ == '__main__':
    main()
