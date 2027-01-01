const assert = require('node:assert/strict');
const { test } = require('node:test');
const fs = require('node:fs');
const path = require('node:path');
const Module = require('node:module');
const ts = require('typescript');
const axios = require('axios');

const root = path.resolve(__dirname, '..');
const contract = JSON.parse(fs.readFileSync(path.resolve(root, '../backend/tests/api_v1_contract.json'), 'utf8'));
process.env.NEXT_PUBLIC_API_URL = 'https://api.example.test/ignored-path';
global.window = {};
global.localStorage = new class {
  values = new Map();
  getItem(key) { return this.values.get(key) ?? null; }
  setItem(key, value) { this.values.set(key, String(value)); }
  removeItem(key) { this.values.delete(key); }
  clear() { this.values.clear(); }
}();

// Compile the production clients in memory, retaining their real Axios interceptors.
function loader(mocks = {}) {
  const cache = new Map();
  function load(file) {
    if (cache.has(file)) return cache.get(file).exports;
    const mod = { exports: {} };
    cache.set(file, mod);
    const compiled = ts.transpileModule(fs.readFileSync(file, 'utf8'), {
      compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2020, jsx: ts.JsxEmit.ReactJSX, esModuleInterop: true },
      fileName: file,
    }).outputText;
    const nativeRequire = Module.createRequire(file);
    function requireSource(name) {
      if (name in mocks) return mocks[name];
      if (name.startsWith('@/')) {
        const target = path.resolve(root, name.slice(2));
        if (mocks.__components && fs.existsSync(`${target}.tsx`)) {
          return { __esModule: true, default: () => null };
        }
        return load(fs.existsSync(`${target}.ts`) ? `${target}.ts` : `${target}.tsx`);
      }
      return nativeRequire(name);
    }
    new Function('require', 'module', 'exports', compiled)(requireSource, mod, mod.exports);
    return mod.exports;
  }
  return (file) => load(path.resolve(root, file));
}

const load = loader();
const auth = load('shared/api/axios.ts');
const authApi = load('features/auth/api.ts');
const tags = load('features/tags/api.ts');
const posts = load('features/posts/api.ts');
const feed = load('features/feed/api.ts');
const profile = load('features/users/api.ts');
const notifications = load('features/notifications/api.ts');
const admin = load('features/admin/api.ts');
const media = load('features/media/api.ts');
const tokens = { access_token: 'access-old', refresh_token: 'refresh-token', token_type: 'bearer', expires_in: 3600 };
const identity = { id: 'user-id', username: 'student', email: 'student@example.test', profile_completed: true };
const requests = [];
let reply;

function endpoint(config) {
  const fullPath = `/api/v1${config.url}`;
  const entry = contract.endpoints.find((entry) => entry.method === config.method.toUpperCase()
    && new RegExp(`^${entry.path.replace(/\{[^}]+\}/g, '[^/]+')}$`).test(fullPath));
  assert.ok(entry, `Request is absent from frozen contract: ${config.method} ${fullPath}`);
  assert.equal(config.baseURL, 'https://api.example.test/api/v1');
  assert.ok(!config.url.endsWith('/'), 'No trailing slash redirects');
  return entry;
}

function reset() {
  localStorage.clear();
  auth.saveAuthSession(tokens, identity);
  requests.length = 0;
  reply = undefined;
  auth.api.defaults.adapter = async (config) => {
    const entry = endpoint(config);
    requests.push(config);
    const result = reply ? await reply(config, entry) : { data: entry.status === 204 ? '' : identity };
    return { status: entry.status, statusText: '', headers: {}, config, ...result };
  };
}

function body(request = requests.at(-1)) {
  return request.data === undefined ? undefined : JSON.parse(request.data);
}

function problem(config, status = 401) {
  const data = { type: 'about:blank', title: 'Unauthorized', status, detail: 'Session expired.', instance: config.url, code: 'unauthorized', request_id: 'request-1' };
  return new axios.AxiosError(data.detail, 'ERR_BAD_REQUEST', config, undefined,
    { status, data, headers: { 'content-type': 'application/problem+json' }, config });
}

test('Google callback exchanges a one-time code through public auth v1', async () => {
  reset();
  const result = { ...tokens, next_path: '/complete-profile' };
  reply = () => ({ data: result });
  assert.deepEqual(await authApi.exchangeGoogleCallback('c'.repeat(32)), result);
  assert.equal(requests[0].method, 'post');
  assert.equal(requests[0].url, '/auth/google/exchange');
  assert.deepEqual(body(requests[0]), { code: 'c'.repeat(32) });
  assert.equal(requests[0].headers.get('Authorization'), undefined);
  assert.equal(requests.length, 1);
});
test('profile completion uses v1 PUT, preserves its payload and stores the returned identity', async () => {
  reset();
  const payload = { username: 'student', full_name: 'Student Name', bio: null, interest_tags: ['python'] };
  const result = await profile.completeProfile(payload);
  assert.equal(requests.length, 1);
  assert.equal(requests[0].method, 'put');
  assert.equal(requests[0].url, '/users/me/profile-completion');
  assert.deepEqual(body(), payload);
  assert.deepEqual(result, identity);
  assert.deepEqual(auth.getStoredUser(), identity);
});

test('post, tag and feed clients send frozen paths, methods, bodies and preserve share IDs', async () => {
  reset();
  const cases = [
    [() => feed.getFeed({ page: 2, pageSize: 7, mode: 'following' }), 'get', '/feed'],
    [() => posts.getPost(42), 'get', '/posts/42'],
    [() => posts.createPost({ title: 'Title', content: 'Body', tags: ['api'] }), 'post', '/posts', { title: 'Title', content: 'Body', tags: ['api'] }],
    [() => posts.updatePost(42, { cover_image: null }), 'patch', '/posts/42', { cover_image: null }],
    [() => posts.deletePost(42), 'delete', '/posts/42'],
    [() => posts.getComments(42), 'get', '/posts/42/comments'],
    [() => posts.createComment(42, { content: 'Reply', parent_id: 3 }), 'post', '/posts/42/comments', { content: 'Reply', parent_id: 3 }],
    [() => posts.reportPost(42, { reason: 'spam' }), 'post', '/posts/42/reports', { reason: 'spam', details: null }],
    [() => posts.reportComment(42, 3, { reason: 'other', details: 'Explanation' }), 'post', '/posts/42/comments/3/reports', { reason: 'other', details: 'Explanation' }],
    [() => tags.getTags(), 'get', '/tags'],
    [() => feed.getTrendingTags(), 'get', '/tags/trending'],
    [() => feed.getSimilarPosts(42), 'get', '/recommendations/posts/42/similar'],
    [() => feed.getCollaborativeRecommendations(), 'get', '/recommendations/collaborative'],
    [() => feed.getProfileBasedRecommendations(), 'get', '/recommendations/profile'],
    [() => feed.getUserProfileSummary(), 'get', '/recommendations/profile-summary'],
    [() => feed.getProfileAnalysis(), 'get', '/recommendations/profile-analysis'],
  ];
  for (const [call, method, url, payload] of cases) {
    const count = requests.length;
    await call();
    assert.equal(requests.length, count + 1, 'Reads have no implicit view event');
    assert.equal(requests.at(-1).method, method);
    assert.equal(requests.at(-1).url, url);
    assert.equal(requests.at(-1).headers.get('Authorization'), 'Bearer access-old');
    if (payload) assert.deepEqual(body(), payload);
  }
  assert.deepEqual(requests[0].params, { page: 2, page_size: 7, search: undefined, tag: undefined, mode: 'following', sort: 'latest' });
  await posts.recordPostView(42);
  assert.equal(requests.at(-1).url, '/posts/42/views');
  assert.equal(requests.at(-1).method, 'post');
  reply = () => ({ data: { post_id: 99, original_post_id: 42 } });
  assert.deepEqual(await posts.sharePost(42), { post_id: 99, original_post_id: 42 });
  assert.deepEqual(await posts.sharePostWithEdit(42, { caption: 'Caption' }), { post_id: 99, original_post_id: 42 });
  assert.equal(requests.at(-1).url, '/posts/42/shares');
  assert.deepEqual(body(), { caption: 'Caption' });
});

test('memberships send desired state idempotently and accept empty 204 responses', async () => {
  reset();
  for (const [add, remove, resource] of [[posts.likePost, posts.unlikePost, 'likes'], [posts.bookmarkPost, posts.unbookmarkPost, 'bookmarks']]) {
    for (const desired of [true, true, false, false]) {
      const call = desired ? add : remove;
      assert.equal(await call(42), undefined);
      assert.equal(requests.at(-1).method, desired ? 'put' : 'delete');
      assert.equal(requests.at(-1).url, `/posts/42/${resource}/me`);
    }
  }
  await profile.followUser('user-id');
  assert.equal(requests.at(-1).method, 'put');
  assert.equal(requests.at(-1).url, '/users/user-id/followers/me');
  assert.equal(await profile.unfollowUser('user-id'), undefined);
  assert.equal(requests.at(-1).method, 'delete');
  assert.equal(requests.at(-1).url, '/users/user-id/followers/me');
  assert.equal(await notifications.deleteReadNotification(7), undefined);
  assert.equal(await posts.deletePost(42), undefined);
  await authApi.logout();
  assert.equal(requests.at(-1).url, '/auth/logout');
  assert.equal(localStorage.getItem('access_token'), null);
});

test('profile, notification and moderation clients preserve omitted PATCH fields', async () => {
  reset();
  for (const [call, method, url] of [
    [() => profile.getMyProfile(), 'get', '/users/me'],
    [() => profile.getUserProfile('student name'), 'get', '/users/by-username/student%20name'],
    [() => profile.getUserPosts('student'), 'get', '/users/by-username/student/posts'],
    [() => profile.getUserComments('student'), 'get', '/users/by-username/student/comments'],
    [() => profile.getUserBookmarks(), 'get', '/users/me/bookmarks'],
    [() => notifications.getMyNotifications(true), 'get', '/notifications'],
    [() => notifications.markNotificationRead(7), 'put', '/notifications/7/read'],
    [() => admin.getAdminOverview(), 'get', '/admin/analytics/overview'],
    [() => admin.getAdminUsers({}), 'get', '/admin/users'],
    [() => admin.getAdminReports({}), 'get', '/admin/reports'],
    [() => admin.getPendingPosts({}), 'get', '/admin/posts/pending'],
  ]) {
    await call();
    assert.equal(requests.at(-1).method, method);
    assert.equal(requests.at(-1).url, url);
  }
  await profile.updateMyProfile({ bio: null });
  assert.equal(requests.at(-2).method, 'patch');
  assert.equal(requests.at(-2).url, '/users/me');
  assert.deepEqual(body(requests.at(-2)), { bio: null });
  assert.equal(requests.at(-1).url, '/auth/me', 'Identity stays separate from rich profile');
  await admin.banUser('user-id', 'spam');
  assert.equal(requests.at(-1).method, 'put');
  assert.deepEqual(body(), { reason: 'spam' });
  await admin.unbanUser('user-id', 'appeal');
  assert.equal(requests.at(-1).method, 'delete');
  assert.equal(requests.at(-1).url, '/admin/users/user-id/ban');
  assert.deepEqual(requests.at(-1).params, { reason: 'appeal' });
  await admin.approvePost(42);
  assert.equal(requests.at(-1).method, 'put');
  assert.equal(requests.at(-1).url, '/admin/posts/42/moderation');
  assert.deepEqual(body(), { status: 'active' });
  await admin.rejectPost(42, 'off topic');
  assert.deepEqual(body(), { status: 'rejected', reason: 'off topic' });
  await admin.moderateReport(3, { status: 'resolved', action: 'hide_post', notes: 'spam' });
  assert.equal(requests.at(-1).method, 'put');
  assert.equal(requests.at(-1).url, '/admin/reports/3/moderation');
  assert.deepEqual(body(), { status: 'resolved', action: 'hide_post', notes: 'spam' });
});

test('auth forms use the original anonymous POST resources and payloads', async () => {
  reset();
  const { username, email } = identity;
  const password = 'fixture';
  const registration = { username, email, full_name: 'Test Student', password };
  for (const [call, resource, payload] of [
    [() => authApi.login(username, password), 'login', { identifier: username, password }],
    [() => authApi.register(registration), 'register', registration],
    [() => authApi.requestPasswordReset(email), 'forgot-password', { email }],
    [() => authApi.resetPassword('fixture', password), 'reset-password', { token: 'fixture', password }],
  ]) {
    await call();
    const request = requests.at(-1);
    assert.equal(request.method, 'post');
    assert.equal(request.url, `/auth/${resource}`);
    assert.deepEqual(body(), payload);
    assert.equal(request.headers.get('Authorization'), undefined);
  }
});

test('anonymous auth requests carry no bearer and never trigger token refresh', async () => {
  reset();
  for (const name of ['login', 'register', 'refresh', 'logout', 'forgot-password', 'reset-password', 'verify-email', 'resend-verification', 'google/exchange']) {
    reply = (config) => { throw problem(config); };
    const before = requests.length;
    await assert.rejects(auth.api.post(`/auth/${name}`, { token: 'invalid' }));
    assert.equal(requests.length, before + 1);
    assert.equal(requests.at(-1).headers.get('Authorization'), undefined);
    assert.equal(auth.getAccessToken(), 'access-old', 'Invalid login does not destroy an existing session');
  }
  reply = undefined;
  assert.equal((await auth.api.post('/auth/forgot-password', { email: identity.email })).status, 202);
  await auth.api.put('/users/me/profile-completion', { username: 'student', full_name: 'Student' });
  assert.equal(requests.at(-1).headers.get('Authorization'), 'Bearer access-old');
});

test('private 401 retries once with rotated tokens; failed refresh clears session', async () => {
  reset();
  reply = (config) => {
    if (config.url === '/auth/refresh') {
      assert.equal(config.headers.get('Authorization'), undefined);
      assert.deepEqual(body(config), { refresh_token: 'refresh-token' });
      return { data: { ...tokens, access_token: 'access-new' } };
    }
    if (config.headers.get('Authorization') === 'Bearer access-old') throw problem(config);
    return { data: identity };
  };
  assert.deepEqual(await authApi.fetchCurrentUser(), identity);
  assert.deepEqual(requests.map((r) => r.url), ['/auth/me', '/auth/refresh', '/auth/me']);
  assert.equal(requests.at(-1).headers.get('Authorization'), 'Bearer access-new');
  reset();
  reply = (config) => { throw problem(config); };
  await assert.rejects(authApi.fetchCurrentUser());
  assert.deepEqual(requests.map((r) => r.url), ['/auth/me', '/auth/refresh']);
  assert.equal(auth.getAccessToken(), null);
});

test('RFC 9457 errors retain detail and validation extension', async () => {
  reset();
  const errors = [{ loc: ['body', 'title'], msg: 'Too short', type: 'string_too_short' }];
  reply = (config) => {
    const error = problem(config, 422);
    error.response.data.errors = errors;
    error.response.data.detail = 'Request validation failed.';
    throw error;
  };
  await assert.rejects(posts.createPost({ title: '', content: '', tags: [] }), (error) => {
    assert.equal(auth.getErrorDetail(error, 'fallback'), 'Request validation failed.');
    assert.deepEqual(error.response.data.errors, errors);
    assert.equal(error.response.headers['content-type'], 'application/problem+json');
    return true;
  });
  assert.equal(requests.length, 1);
});

const { scheduleTagSuggestions } = load('features/tags/suggestions.ts');
const catalogItem = (name, id) => ({ id, name, slug: `tag-${id}` });
const tagDraft = {
  title: 'Tối ưu Redis Cache với Python',
  content: 'Ví dụ học máy với Node.js và C++',
  catalog: ['Redis', 'Python', 'node.js', 'học máy', 'C++', 'C', 'SQL', 'redis', 'Kafka'].map(catalogItem),
  selected: [' c++ ', 'C++'],
  interests: ['kafka', 'redis'],
};

test('editor suggests existing whole terms in English and Vietnamese without sending a draft', (t) => {
  reset();
  t.mock.timers.enable({ apis: ['setTimeout'] });
  let result;
  const update = (next) => { result = next; };
  scheduleTagSuggestions(tagDraft, update);
  assert.equal(result.source, 'loading');
  t.mock.timers.tick(700);
  assert.deepEqual(result, { source: 'keywords', tags: ['redis', 'python', 'học máy', 'node.js'] });
  scheduleTagSuggestions({ ...tagDraft, title: 'HOC MAY', content: 'TypeScript and MySQL' }, update);
  t.mock.timers.tick(700);
  assert.deepEqual(result.tags, ['học máy']);
  scheduleTagSuggestions({ ...tagDraft, title: '  ', content: ' ' }, update);
  assert.deepEqual(result, { source: 'interests', tags: ['redis', 'kafka'] });
  scheduleTagSuggestions({ ...tagDraft, catalog: [] }, update);
  assert.deepEqual(result.tags, []);
  assert.equal(requests.length, 0);
});

test('cold starts use only available interests and longer drafts never attach unrelated interests', (t) => {
  t.mock.timers.enable({ apis: ['setTimeout'] });
  let result;
  const schedule = (overrides) => scheduleTagSuggestions(
    { ...tagDraft, title: '', content: '', ...overrides }, (next) => { result = next; }
  );
  for (const interests of [[], ['removed', 'C++']]) {
    schedule({ interests });
    assert.deepEqual(result, { source: 'interests', tags: [] });
  }
  schedule({ title: 'Unrelated title' });
  t.mock.timers.tick(700);
  assert.deepEqual(result, { source: 'keywords', tags: [] });
  schedule({ title: 'SQL Python Redis Kafka C Node.js học máy', selected: [' redis ', 'c'] });
  t.mock.timers.tick(700);
  assert.equal(result.tags.length, 5);
  assert.ok(!result.tags.includes('redis') && !result.tags.includes('c'));
});

test('refreshing the catalog removes deleted matches and makes an approved request selectable', (t) => {
  t.mock.timers.enable({ apis: ['setTimeout'] });
  let result;
  const rank = (catalog, selected) => {
    scheduleTagSuggestions({ ...tagDraft, title: 'Redis and Rust', catalog, selected }, (next) => { result = next; });
    t.mock.timers.tick(700);
    return result.tags;
  };
  const approved = [catalogItem('rust', 11)];
  assert.deepEqual(rank(tagDraft.catalog.slice(0, 1), ['rust']), ['redis']);
  assert.deepEqual(rank(approved, ['RUST']), []);
  assert.deepEqual(rank(approved, []), ['rust']);
});

test('editor debounces, aborts obsolete requests and accepts current server identities over stale catalogs', async (t) => {
  t.mock.timers.enable({ apis: ['setTimeout'] });
  const pending = [];
  const client = (query, signal) => new Promise((resolve) => pending.push({ query, signal, resolve }));
  let result;
  const schedule = (draft) => scheduleTagSuggestions(draft, (next) => { result = next; }, client);
  const cancel = schedule(tagDraft);
  t.mock.timers.tick(699);
  cancel();
  t.mock.timers.tick(1);
  assert.equal(pending.length, 0);

  const abort = schedule({ ...tagDraft, title: 'a'.repeat(300), content: '💡'.repeat(2000) });
  t.mock.timers.tick(700);
  assert.deepEqual(pending[0].query, {
    title: 'a'.repeat(255), content: '💡'.repeat(1500), selected_tags: ['c++'], limit: 5,
  });
  abort();
  assert.equal(pending[0].signal.aborted, true);
  const unmount = schedule(tagDraft);
  t.mock.timers.tick(700);
  pending[1].resolve([
    catalogItem('renamed selection', 4), catalogItem('c++', 40), { ...catalogItem('alias', 41), slug: 'tag-4' },
    catalogItem('Redis', 0), catalogItem(' redis ', 77), catalogItem('duplicate id', 0),
    { ...catalogItem('duplicate slug', 78), slug: 'tag-0' },
    { ...catalogItem('just approved', 99), reason: 'title' }, ...['SQL', 'Python', 'Kafka', 'node.js', 'học máy'].map((name, i) => catalogItem(name, 20 + i)),
  ]);
  await new Promise(setImmediate);
  pending[0].resolve([catalogItem('c', 5)]);
  await new Promise(setImmediate);
  assert.deepEqual(result, { source: 'remote', tags: ['redis', 'just approved', 'sql', 'python', 'kafka'] });
  unmount();
});

test('a timeout or failed suggestion request falls back to keywords, an empty response stays empty', async (t) => {
  t.mock.timers.enable({ apis: ['setTimeout'] });
  let result;
  const update = (next) => { result = next; };
  let delayed;
  scheduleTagSuggestions(tagDraft, update, (_, signal) => new Promise((resolve) => { delayed = { signal, resolve }; }));
  t.mock.timers.tick(700);
  t.mock.timers.tick(3000);
  assert.equal(delayed.signal.aborted, true);
  delayed.resolve([catalogItem('Kafka', 8)]);
  await new Promise(setImmediate);
  assert.deepEqual(result, { source: 'fallback', tags: ['redis', 'python', 'học máy', 'node.js'] });
  for (const error of [new Error('offline'), ...[401, 403, 429, 500, 503].map((status) => problem({}, status))]) {
    scheduleTagSuggestions(tagDraft, update, async () => { throw error; });
    t.mock.timers.tick(700);
    await new Promise(setImmediate);
    assert.deepEqual(result, { source: 'fallback', tags: ['redis', 'python', 'học máy', 'node.js'] });
  }
  scheduleTagSuggestions(tagDraft, update, async () => []);
  t.mock.timers.tick(700);
  await new Promise(setImmediate);
  assert.deepEqual(result, { source: 'remote', tags: [] });
});

function postEditorHarness(mocks = {}) {
  return componentHarness('features/posts/components/PostEditor.tsx', [], {
    'next/image': { __esModule: true, default: () => null },
    ...mocks,
  });
}

test('drafts are private to each account and survive failed requests and cancelled deletion', async (t) => {
  reset();
  t.mock.timers.enable({ apis: ['setTimeout'] });
  for (const mode of ['create', 'edit']) {
    const editor = postEditorHarness();
    const draftKey = mode === 'create' ? 'create' : 'edit-42';
    const props = { mode, draftKey, userId: identity.id, initialValue: postFixture };
    const key = `uitconnect:post-draft:${identity.id}:${draftKey}`;
    let finish;
    const action = () => new Promise((resolve) => { finish = resolve; });
    const render = () => editor.render({ ...props, onSubmit: action, onDelete: mode === 'edit' ? action : undefined });
    const title = (tree) => findProps(tree, (p) => p.id === 'post-title');
    const button = (label) => findProps(render(), (p) => p.children === label);
    const modal = () => findProps(render(), (p) => p.onConfirm);
    const submit = () => {
      if (mode === 'create') return button('editorPublish').onClick();
      button('editorDeletePost').onClick();
      return modal().onConfirm();
    };
    title(render()).onChange({ target: { value: 'Private draft' } });
    t.mock.timers.tick(500);
    assert.equal(title(postEditorHarness().render(props)).value, 'Private draft');
    assert.equal(title(postEditorHarness().render({ ...props, userId: 'other' })).value, postFixture.title);
    if (mode === 'edit') {
      button('editorDeletePost').onClick();
      modal().onCancel();
      assert.equal(JSON.parse(localStorage.getItem(key)).title, 'Private draft');
    }
    title(render()).onChange({ target: { value: 'Last change' } });
    const failed = submit();
    assert.equal(JSON.parse(localStorage.getItem(key)).title, 'Last change');
    finish(false);
    await failed;
    assert.equal(JSON.parse(localStorage.getItem(key)).title, 'Last change');
    title(render()).onChange({ target: { value: 'Final title' } });
    const success = submit();
    finish(true);
    await success;
    t.mock.timers.tick(1000);
    assert.equal(localStorage.getItem(key), null);
  }
});

test('comment actions lock while pending, report failure and reload the visible count after deletion', async () => {
  reset();
  const counts = [];
  const notices = [];
  const root = { id: 1, user_id: identity.id, author: identity, status: 'active', content: 'Root', replies: [] };
  const child = { ...root, id: 2, parent_id: 1, content: 'Reply' };
  let deleted = false;
  reply = () => ({ data: [{ ...root, status: deleted ? 'deleted' : 'active', replies: [child] }] });
  const section = componentHarness('features/posts/components/CommentSection.tsx', []);
  const render = () => section.render({ postId: 42, currentUser: identity, onCountChange: (n) => counts.push(n) });
  render();
  section.effects[0]();
  await new Promise(setImmediate);
  const item = componentHarness('features/posts/components/CommentItem.tsx', [], {
    '@/shared/ui/Toast': { useToast: () => ({ pushToast: (message) => notices.push(message) }) },
  });
  const comment = () => item.render(findProps(render(), (p) => p.comment?.id === 1));
  const button = (key) => findProps(comment(), (p) => p.children === key || p.children?.[0] === key);
  assert.deepEqual(counts, [2]);
  const list = reply;
  reply = (config) => { throw problem(config, 503); };
  const pending = button('postLike').onClick();
  assert.ok(button('commentEdit').disabled && button('commentDelete').disabled && button('postLike').disabled);
  await pending;
  assert.equal(button('postLike').disabled, false);
  button('commentEdit').onClick();
  await button('postSave').onClick();
  assert.ok(button('postSave'));
  await button('commentDelete').onClick();
  assert.deepEqual(notices, Array(3).fill('commentActionFailed'));
  reply = (config) => {
    if (config.method === 'delete') {
      deleted = true;
      return { data: '' };
    }
    return list();
  };
  await button('commentDelete').onClick();
  assert.deepEqual(counts, [2, 1]);
  assert.ok(button('commentDeleted'));
  assert.equal(findProps(comment(), (p) => p.onClick), undefined);
  assert.ok(findProps(comment(), (p) => p.comment?.id === 2 && p.onDeleted));
});

test('a refreshed comment shows the new content and likes without discarding an open editor', () => {
  reset();
  const item = componentHarness('features/posts/components/CommentItem.tsx', []);
  const comment = { id: 1, postId: 42, authorId: identity.id, status: 'active', content: 'Before', author: {}, replies: [], likesCount: 0, isLiked: false };
  const render = (changes = {}) => {
    const props = { comment: { ...comment, ...changes }, postId: 42, currentUser: identity };
    item.render(props);
    item.effects.forEach((run) => run());
    return item.render(props);
  };
  const updated = { content: 'After', likesCount: 3, isLiked: true };
  assert.ok(findProps(render(), (p) => p.children === 'Before'));
  assert.ok(findProps(render(updated), (p) => p.children === 'After'));
  assert.ok(findProps(render(updated), (p) => p['aria-pressed'] === true && p.children.includes(3)));
  findProps(render(updated), (p) => p.children === 'commentEdit').onClick();
  findProps(render(updated), (p) => p['aria-label'] === 'commentEdit').onChange({ target: { value: 'Draft' } });
  assert.equal(findProps(render({ content: 'Other tab' }), (p) => p['aria-label'] === 'commentEdit').value, 'Draft');
});

test('editor permits manual entry during a catalog failure and refreshes stale results without losing picks', async (t) => {
  reset();
  const editor = postEditorHarness();
  const picker = () => {
    const node = findElement(editor.render({ mode: 'create' }), (p) => p.onAdd);
    return node.type(node.props);
  };
  const input = () => findProps(picker(), (p) => p.id === 'post-tag');
  const choice = (label) => findProps(picker(), (p) => p.label === label);
  const listeners = new Map();
  global.window.addEventListener = (event, fn) => listeners.set(event, fn);
  global.window.removeEventListener = (event) => listeners.delete(event);
  t.after(() => {
    delete global.window.addEventListener;
    delete global.window.removeEventListener;
  });
  reply = () => { throw problem({}, 503); };
  picker();
  const cleanup = editor.effects.at(-1)();
  await new Promise(setImmediate);
  assert.ok(findProps(picker(), (p) => p.role === 'alert'));
  input().onChange({ target: { value: ' Rust ' } });
  const enter = (isComposing) => input().onKeyDown({ key: 'Enter', nativeEvent: { isComposing }, preventDefault() {} });
  enter(true);
  assert.equal(input().value, ' Rust ');
  enter(false);
  assert.equal(input().value, '');
  const selected = () => findProps(picker(), (p) => p['aria-label'] === 'editorRemoveTag #rust');
  assert.ok(selected());
  reply = () => ({ data: [catalogItem('Python', 1)] });
  findProps(picker(), (p) => p.children === 'retry').onClick();
  await new Promise(setImmediate);
  assert.equal(requests.at(-1).timeout, 5000);
  assert.ok(choice('python'));
  assert.ok(findProps(picker(), (p) => p.children?.includes?.('editorNeedsApproval')));
  let finish;
  reply = () => new Promise((resolve) => { finish = resolve; });
  listeners.get('focus')();
  await new Promise(setImmediate);
  assert.equal(choice('python'), undefined);
  const stale = requests.at(-1);
  reply = () => ({ data: [catalogItem('Rust', 2)] });
  listeners.get('focus')();
  assert.equal(stale.signal.aborted, true);
  finish({ data: [catalogItem('Python', 1)] });
  await new Promise(setImmediate);
  assert.equal(choice('python'), undefined);
  assert.equal(choice('rust'), undefined);
  assert.equal(findProps(picker(), (p) => p.children?.includes?.('editorNeedsApproval')), undefined);
  selected().onClick();
  assert.ok(choice('rust'));
  cleanup();
  assert.equal(listeners.size, 0);
});

const aiDraft = {
  title: 'Bản nháp AI', content: 'Đoạn một\n\nĐoạn hai', prompt_version: 'draft.v1',
  suggested_tags: [{ id: 1, name: 'Python', slug: 'python' }, { id: 2, name: 'redis', slug: 'redis' }],
};

function aiPanel(props = {}) {
  const harness = componentHarness('features/ai/AiDraftPanel.tsx', [], {
    '@/shared/i18n': { useI18n: () => ({ t: (key) => key, locale: 'vi' }) },
    '@/shared/ui/Button': { __esModule: true, default: () => null },
  });
  const used = [];
  const render = () => harness.render({ replacesText: false, onUse: (draft) => used.push(draft), ...props });
  const find = (predicate) => findProps(render(), predicate);
  const type = (id, value) => find((p) => p.id === id).onChange({ target: { value } });
  return {
    harness, used, find, type,
    submit: () => find((p) => p.onSubmit).onSubmit({ preventDefault() {} }),
    button: (label) => find((p) => p.children === label && p.onClick),
    submitButton: () => find((p) => p.type === 'submit'),
    alert: () => find((p) => p.role === 'alert')?.children,
  };
}

test('AI draft sends trimmed input to the frozen endpoint and waits for the user to accept it', async () => {
  reset();
  reply = () => ({ data: aiDraft });
  const panel = aiPanel();
  assert.equal(panel.submitButton().disabled, true);
  panel.type('ai-draft-topic', ' abc  ');
  assert.equal(panel.submitButton().disabled, true);
  await panel.submit();
  assert.equal(requests.length, 0);
  panel.type('ai-draft-topic', '  Học Python ');
  panel.type('ai-draft-points', ' Ý một \n\n  Ý hai\n');
  panel.type('ai-draft-tone', 'friendly');
  await panel.submit();
  assert.equal(requests.length, 1);
  assert.equal(requests[0].method, 'post');
  assert.equal(requests[0].url, '/ai/drafts');
  assert.equal(requests[0].headers.get('Authorization'), 'Bearer access-old');
  assert.ok(requests[0].timeout > 20000, 'CoreAPI may take 20 seconds');
  assert.deepEqual(body(), { topic: 'Học Python', key_points: ['Ý một', 'Ý hai'], tone: 'friendly', language: 'vi' });
  assert.deepEqual(panel.used, []);
  panel.button('aiDraftUse').onClick();
  assert.deepEqual(panel.used, [aiDraft]);
  assert.equal(panel.button('aiDraftUse'), undefined);

  panel.type('ai-draft-language', 'en');
  await panel.submit();
  assert.equal(body().language, 'en');
  panel.button('aiDraftDiscard').onClick();
  assert.equal(panel.used.length, 1);
});

test('AI draft limits count key points like the API and never send an invalid request', async () => {
  reset();
  reply = () => ({ data: aiDraft });
  const panel = aiPanel();
  panel.type('ai-draft-topic', '😀😀😀');
  assert.equal(panel.submitButton().disabled, true, 'Three code points, six UTF-16 units');
  panel.type('ai-draft-topic', 'Chủ đề');
  for (const [points, invalid] of [
    [Array(8).fill('x'.repeat(300)).join('\n'), false], [Array(9).fill('x').join('\n'), true], ['x'.repeat(301), true], ['\n \n', false],
  ]) {
    panel.type('ai-draft-points', points);
    assert.equal(panel.submitButton().disabled, invalid);
    assert.equal(panel.find((p) => p.id === 'ai-draft-points')['aria-invalid'], invalid);
  }
  panel.type('ai-draft-points', 'x'.repeat(301));
  await panel.submit();
  assert.equal(requests.length, 0);
});

test('AI draft explains quota, blocked content and outages by problem code and keeps the previous draft', async () => {
  reset();
  const panel = aiPanel({ replacesText: true });
  panel.type('ai-draft-topic', 'Chủ đề');
  reply = () => ({ data: aiDraft });
  await panel.submit();
  const fail = (status, code, headers = {}) => {
    reply = (config) => {
      const error = problem(config, status);
      error.response.data.code = code;
      error.response.headers = headers;
      throw error;
    };
  };
  for (const [status, code, message] of [
    [422, 'AI_CONTENT_BLOCKED', 'aiDraftBlocked'], [422, 'VALIDATION_ERROR', 'aiDraftInvalid'],
    [503, 'AI_UNAVAILABLE', 'aiDraftUnavailable'], [500, 'INTERNAL_ERROR', 'aiDraftUnavailable'],
    [429, 'AI_QUOTA_EXCEEDED', 'aiDraftQuota'],
  ]) {
    fail(status, code);
    await panel.submit();
    assert.deepEqual([panel.alert()].flat().filter(Boolean), [message]);
    assert.ok(panel.button('aiDraftReplace'));
  }
  fail(429, 'AI_QUOTA_EXCEEDED', { 'retry-after': '3600' });
  await panel.submit();
  assert.match(panel.alert().join(''), /^aiDraftQuota aiDraftResetAt \d{2}:\d{2}\.$/);
  reply = () => { throw new axios.AxiosError('Network Error', 'ERR_NETWORK'); };
  await panel.submit();
  assert.deepEqual([panel.alert()].flat().filter(Boolean), ['aiDraftUnavailable']);
  reply = () => ({ data: aiDraft });
  await panel.submit();
  assert.equal(panel.alert(), undefined);
});

test('AI draft sends one request at a time and ignores answers after cancel or unmount', async () => {
  reset();
  let finish;
  reply = () => new Promise((resolve) => { finish = resolve; });
  const panel = aiPanel();
  panel.type('ai-draft-topic', 'Chủ đề');
  const first = panel.submit();
  await new Promise(setImmediate);
  await panel.submit();
  assert.equal(requests.length, 1);
  panel.button('cancel').onClick();
  assert.equal(requests[0].signal.aborted, true);
  finish({ data: aiDraft });
  await first;
  assert.equal(panel.button('aiDraftUse'), undefined);
  assert.equal(panel.alert(), undefined);
  assert.equal(panel.button('cancel'), undefined);

  const second = panel.submit();
  await new Promise(setImmediate);
  assert.ok(panel.button('cancel'));
  panel.harness.effects[0]()();
  assert.equal(requests[1].signal.aborted, true);
  finish({ data: aiDraft });
  await second;
});

test('AI draft appears only on new posts and autosaves chosen text, image and tags', async (t) => {
  reset();
  t.mock.timers.enable({ apis: ['setTimeout'] });
  const props = { mode: 'create', userId: identity.id, draftKey: 'create',
    initialValue: { title: '', content: ' ', tags: ['redis'], image: 'cover.png' },
    onSubmit: async (draft) => { submitted = draft; return true; } };
  const key = `uitconnect:post-draft:${identity.id}:create`;
  const panel = (editor, mode) => findProps(editor.render({ ...props, mode }), (p) => p.onUse);
  let submitted;
  assert.equal(panel(postEditorHarness(), 'create'), undefined, 'Hidden by default');
  process.env.NEXT_PUBLIC_AI_DRAFT_ENABLED = 'true';
  t.after(() => { delete process.env.NEXT_PUBLIC_AI_DRAFT_ENABLED; });
  assert.equal(panel(postEditorHarness(), 'edit'), undefined);
  const editor = postEditorHarness();
  assert.equal(panel(editor, 'create').replacesText, false);
  panel(editor, 'create').onUse(aiDraft);
  assert.equal(panel(editor, 'create').replacesText, true);
  t.mock.timers.tick(500);
  const expected = { title: aiDraft.title, content: aiDraft.content, tags: ['redis', 'python'], image: 'cover.png' };
  assert.deepEqual(JSON.parse(localStorage.getItem(key)), expected);
  assert.equal(findProps(postEditorHarness().render(props), (p) => p.id === 'post-title').value, aiDraft.title);
  await findProps(editor.render(props), (p) => p.children === 'editorPublish').onClick();
  assert.deepEqual(submitted, expected);
  assert.equal(localStorage.getItem(key), null);
});

const aiReview = {
  summary: 'Bài rao bán đề thi', truncated: false, prompt_version: 'moderation.v1',
  flags: [
    { category: 'other', quote: 'bán đề thi', explanation: 'Mua bán đề thi' },
    { category: 'hate_speech', quote: null, explanation: 'Cần đọc kỹ' },
  ],
};

function moderationPanel() {
  const harness = componentHarness('features/ai/AiModerationPanel.tsx', [], {
    '@/shared/i18n': { useI18n: () => ({ t: (key) => key, locale: 'vi' }) },
  });
  const find = (predicate) => findProps(harness.render({ postId: 42 }), predicate);
  return {
    harness, find,
    review: () => find((p) => p.type === 'button').onClick(),
    text: () => JSON.stringify(harness.render({ postId: 42 })),
    alert: () => [find((p) => p.role === 'alert')?.children].flat().filter(Boolean),
  };
}

test('AI moderation shows labels, quotes and a link to the post but never decides', async () => {
  reset();
  reply = () => ({ data: aiReview });
  const panel = moderationPanel();
  assert.equal(requests.length, 0, 'Nothing is sent until the admin asks');
  await panel.review();
  assert.equal(requests.length, 1);
  assert.equal(requests[0].method, 'post');
  assert.equal(requests[0].url, '/ai/posts/42/moderation-suggestions');
  assert.ok(requests[0].timeout > 20000, 'CoreAPI may take 20 seconds');
  assert.deepEqual(body(), { language: 'vi' });
  for (const text of ['Bài rao bán đề thi', 'reportOther', 'bán đề thi', 'reportHate', 'aiModerationDecide']) {
    assert.ok(panel.text().includes(text), text);
  }
  assert.equal(panel.find((p) => p.href).href, '/post/42');
  assert.doesNotMatch(panel.text(), /aiModerationNoFlags|aiModerationTruncated/);
  reply = () => ({ data: { ...aiReview, flags: [], truncated: true } });
  await panel.review();
  assert.match(panel.text(), /aiModerationNoFlags/);
  assert.match(panel.text(), /aiModerationTruncated/);
});

test('AI moderation explains failures by problem code and drops outdated advice', async () => {
  reset();
  const panel = moderationPanel();
  const fail = (status, code, headers = {}) => {
    reply = (config) => {
      const error = problem(config, status);
      error.response.data.code = code;
      error.response.headers = headers;
      throw error;
    };
  };
  for (const [status, code, message] of [
    [422, 'AI_CONTENT_BLOCKED', 'aiModerationBlocked'], [409, 'AI_CONTEXT_CHANGED', 'aiModerationChanged'],
    [409, 'POST_ALREADY_MODERATED', 'aiModerationNotPending'], [404, 'NOT_FOUND', 'aiModerationNotPending'],
    [503, 'AI_UNAVAILABLE', 'aiModerationUnavailable'], [500, 'INTERNAL_ERROR', 'aiModerationUnavailable'],
    [429, 'AI_QUOTA_EXCEEDED', 'aiDraftQuota'],
  ]) {
    reply = () => ({ data: aiReview });
    await panel.review();
    assert.deepEqual(panel.alert(), []);
    fail(status, code);
    await panel.review();
    assert.deepEqual(panel.alert(), [message]);
    assert.doesNotMatch(panel.text(), /Bài rao bán đề thi/);
  }
  fail(429, 'AI_QUOTA_EXCEEDED', { 'retry-after': '3600' });
  await panel.review();
  assert.match(panel.alert().join(''), /^aiDraftQuota aiDraftResetAt \d{2}:\d{2}\.$/);
});

test('AI moderation sends one request at a time and stops when the row disappears', async () => {
  reset();
  let finish;
  reply = () => new Promise((resolve) => { finish = resolve; });
  const panel = moderationPanel();
  const first = panel.review();
  await new Promise(setImmediate);
  await panel.review();
  assert.equal(requests.length, 1);
  panel.harness.render({ postId: 42 });
  panel.harness.effects[0]()();
  assert.equal(requests[0].signal.aborted, true);
  finish({ data: aiReview });
  await first;
  assert.doesNotMatch(panel.text(), /Bài rao bán đề thi/);
});

test('create and edit submit only chosen tags and preserve requests for moderation', async () => {
  reset();
  const post = { ...postFixture, user_id: identity.id, tags: ['redis'], requested_new_tags: ['proposed'] };
  reply = ({ url }) => ({ data: url === '/auth/me' ? identity : post });
  const page = componentHarness('features/posts/screens/EditPostPage.tsx', []);
  page.render();
  const cleanup = page.effects[0]();
  await new Promise(setImmediate);
  const edit = findProps(page.render(), (p) => p.mode === 'edit');
  assert.deepEqual(edit.initialValue.tags, ['redis', 'proposed']);
  cleanup();

  for (const props of [{ mode: 'create', initialValue: postFixture }, edit]) {
    const editor = postEditorHarness();
    let submitted;
    const render = () => editor.render({ ...props, onSubmit: (draft) => { submitted = draft; } });
    const choices = () => findProps(render(), (p) => p.onAdd);
    assert.deepEqual(choices().selected, props.initialValue.tags);
    choices().onAdd('Python');
    choices().onAdd('python');
    choices().onAdd('new-request');
    choices().onRemove('python');
    findProps(render(), (p) => p.children === (props.mode === 'edit' ? 'profileSaveChanges' : 'editorPublish')).onClick();
    assert.deepEqual(submitted.tags, [...props.initialValue.tags, 'new-request']);
    assert.equal(submitted.title, props.initialValue.title);
    assert.equal(submitted.content, props.initialValue.content);
  }
});

test('R2 cover changes participate in account-scoped autosave and removal', async (t) => {
  reset();
  t.mock.timers.enable({ apis: ['setTimeout'] });
  const id = '33333333-3333-4333-8333-333333333333';
  const discarded = [];
  const mocks = { '@/features/media/api': {
    ...media, uploadPostCover: async () => id,
    discardCover: async (mediaId) => { discarded.push(mediaId); },
  } };
  const props = { mode: 'create', userId: identity.id, draftKey: 'create', initialValue: postFixture };
  const key = `uitconnect:post-draft:${identity.id}:create`;
  const editor = postEditorHarness(mocks);
  const input = () => findProps(editor.render(props), (p) => p.type === 'file');
  await input().onChange({ target: { files: [new File(['png'], 'cover.png', { type: 'image/png' })] } });
  t.mock.timers.tick(500);
  assert.equal(JSON.parse(localStorage.getItem(key)).coverMediaId, id);
  assert.equal(findProps(postEditorHarness(mocks).render(props), (p) => p.mediaId === id).mediaId, id);
  assert.equal(findProps(postEditorHarness(mocks).render({ ...props, userId: 'other' }), (p) => p.mediaId === id), undefined);
  findProps(editor.render(props), (p) => p.children === 'editorRemoveCover').onClick();
  t.mock.timers.tick(500);
  assert.equal(JSON.parse(localStorage.getItem(key)).coverMediaId, null);
  assert.deepEqual(discarded, [id]);
});

test('AI draft and R2 cover coexist through autosave, failed publish and successful publish', async (t) => {
  reset();
  t.mock.timers.enable({ apis: ['setTimeout'] });
  process.env.NEXT_PUBLIC_AI_DRAFT_ENABLED = 'true';
  t.after(() => { delete process.env.NEXT_PUBLIC_AI_DRAFT_ENABLED; });
  const id = '33333333-3333-4333-8333-333333333333';
  let finishUpload;
  const mocks = { '@/features/media/api': {
    ...media,
    uploadPostCover: () => new Promise((resolve) => { finishUpload = resolve; }),
    discardCover: async () => assert.fail('The selected cover must not be discarded by AI or publishing'),
  } };
  const navigations = [];
  const screen = componentHarness('features/posts/screens/CreatePostPage.tsx', [], {
    '@/features/auth/useAuthGuard': { useAuthGuard: () => ({ isCheckingAuth: false, userId: identity.id }) },
    'next/navigation': { useRouter: () => ({ push: (url) => navigations.push(url) }) },
  });
  const createProps = findProps(screen.render(), (p) => p.mode === 'create');
  const props = { ...createProps, initialValue: { title: '', content: '', tags: ['redis'], image: '' } };
  const key = `uitconnect:post-draft:${identity.id}:create`;
  const editor = postEditorHarness(mocks);
  const render = () => editor.render(props);
  const upload = findProps(render(), (p) => p.type === 'file').onChange({
    target: { files: [new File(['png'], 'cover.png', { type: 'image/png' })] },
  });
  // Accept AI text while cover verification is still pending.
  findProps(render(), (p) => p.onUse).onUse(aiDraft);
  finishUpload(id);
  await upload;
  t.mock.timers.tick(500);
  const expected = { title: aiDraft.title, content: aiDraft.content, tags: ['redis', 'python'], image: '', coverMediaId: id };
  assert.deepEqual(JSON.parse(localStorage.getItem(key)), expected);
  const recovered = postEditorHarness(mocks).render(props);
  assert.equal(findProps(recovered, (p) => p.id === 'post-title').value, aiDraft.title);
  assert.equal(findProps(recovered, (p) => p.mediaId === id).mediaId, id);

  reply = (request) => { throw problem(request, 503); };
  await findProps(render(), (p) => p.children === 'editorPublish').onClick();
  assert.deepEqual(JSON.parse(localStorage.getItem(key)), expected);
  assert.deepEqual(navigations, []);

  reply = () => ({ data: { id: 42, status: 'pending' } });
  await findProps(render(), (p) => p.children === 'editorPublish').onClick();
  assert.deepEqual(body(), {
    title: aiDraft.title, content: aiDraft.content, cover_media_id: id, tags: ['redis', 'python'],
  });
  assert.deepEqual(navigations, ['/post/42']);
  assert.equal(localStorage.getItem(key), null);
});

test('post cover sends only raw bytes to R2 and waits for verification before attaching', async (t) => {
  reset();
  const id = '33333333-3333-4333-8333-333333333333';
  const url = 'https://example.r2.cloudflarestorage.com/temporary/cover';
  const file = new File(['png'], 'Screenshot 2026-12-27 at 10.30.45.png', { type: 'image/png' });
  const put = t.mock.method(global, 'fetch', async () => ({ ok: true }));
  let verifying = false;
  let completed = 0;
  reply = (request, entry) => {
    if (entry.operation_id === 'media_create_upload_intent') {
      assert.deepEqual(body(request), { purpose: 'post_cover', filename: 'cover.png', content_type: file.type, size_bytes: file.size });
      return { data: { media_id: id, upload: { url, headers: { 'Content-Type': file.type }, max_size_bytes: 5242880, expires_at: new Date(Date.now() + 300000).toISOString() } } };
    }
    assert.equal(request.url, `/media/${id}/completion`);
    assert.equal(verifying, true);
    return ++completed === 1
      ? { status: 202, data: { media_id: id, status: 'verifying', retry_after_seconds: 1 } }
      : { data: { media_id: id, status: 'ready' } };
  };
  const cover = await media.uploadPostCover(file, () => { verifying = true; });
  assert.equal(cover, id);
  assert.equal(completed, 2);
  assert.equal(put.mock.callCount(), 1);
  const [target, options] = put.mock.calls[0].arguments;
  assert.equal(target, url);
  assert.equal(options.method, 'PUT');
  assert.equal(options.body, file);
  assert.equal(options.credentials, 'omit');
  assert.deepEqual(options.headers, { 'Content-Type': file.type });
  reply = undefined;
  await posts.createPost({ title: 'Cover test', content: 'Body', tags: [], cover_media_id: cover });
  assert.equal(body().cover_media_id, id);
  assert.equal(body().cover_image, undefined);
});

function mockCoverVerification(t, complete, ttl = 300000) {
  reset();
  t.mock.timers.enable({ apis: ['setTimeout', 'Date'], now: Date.now() });
  const put = t.mock.method(global, 'fetch', async () => ({ ok: true }));
  let intents = 0;
  reply = (request, entry) => {
    if (entry.operation_id === 'media_create_upload_intent') {
      assert.equal(body(request).filename, 'cover.jpg');
      const id = `33333333-3333-4333-8333-33333333333${++intents}`;
      return { data: { media_id: id, upload: {
        url: `https://example.r2.cloudflarestorage.com/temporary/${id}`,
        headers: { 'Content-Type': 'image/jpeg' }, max_size_bytes: 5242880,
        expires_at: new Date(Date.now() + ttl).toISOString(),
      } } };
    }
    if (request.method === 'delete') return { data: {} };
    assert.equal(request.method, 'put');
    return complete(request, request.url.split('/')[2]);
  };
  const file = new File(['jpg'], 'phone.12.34.jpeg', { type: 'image/jpeg' });
  return { put, upload: () => media.uploadPostCover(file, () => {}) };
}

function mediaProblem(request, code, status = 503) {
  const error = problem(request, status);
  error.response.data.code = code;
  return error;
}

test('three simultaneous covers retry busy completion on the same IDs without reupload or deletion', async (t) => {
  const attempts = new Map();
  const { put, upload } = mockCoverVerification(t, (request, id) => {
    attempts.set(id, (attempts.get(id) || 0) + 1);
    if (attempts.get(id) < Number(id.at(-1))) throw mediaProblem(request, 'MEDIA_VERIFICATION_BUSY');
    return { data: { media_id: id, status: 'ready' } };
  });
  const result = Promise.all([upload(), upload(), upload()]);
  await new Promise(setImmediate);
  t.mock.timers.tick(2999);
  await new Promise(setImmediate);
  assert.deepEqual([...attempts.values()], [1, 1, 1]);
  t.mock.timers.tick(1);
  await new Promise(setImmediate);
  assert.deepEqual([...attempts.values()], [1, 2, 2]);
  t.mock.timers.tick(3000);
  assert.deepEqual(await result, [...attempts.keys()]);
  assert.deepEqual([...attempts.values()], [1, 2, 3]);
  assert.equal(put.mock.callCount(), 3);
  assert.equal(requests.some((request) => request.method === 'delete'), false);
});

for (const [code, ttl, retries, expected] of [
  ['MEDIA_VERIFICATION_BUSY', 300000, 15, 'coverBusy'],
  ['MEDIA_VERIFICATION_BUSY', 6000, 1, 'coverExpired'],
  ['MEDIA_STORAGE_UNAVAILABLE', 300000, 0, 'coverStorageUnavailable'],
]) {
  test(`cover stops after ${retries} retries for ${code} with ${ttl} ms left`, async (t) => {
    const { put, upload } = mockCoverVerification(t, (request) => { throw mediaProblem(request, code); }, ttl);
    const failed = assert.rejects(upload(), (error) => media.coverErrorKey(error) === expected);
    for (let i = 0; i < retries; i++) {
      await new Promise(setImmediate);
      assert.equal(requests.at(-1).method, 'put');
      t.mock.timers.tick(3000);
    }
    await failed;
    assert.equal(put.mock.callCount(), 1);
    assert.deepEqual(requests.map((request) => request.method), ['post', ...Array(retries + 1).fill('put'), 'delete']);
  });
}

function translationsFor(locale) {
  const { LanguageProvider } = loader({
    react: { ...require('react'), useEffect() {}, useMemo: (fn) => fn(), useState: () => [locale, () => {}] },
  })('shared/i18n.tsx');
  return LanguageProvider({ children: null }).props.value;
}

test('post editor explains invalid images and local file limits in Vietnamese and English', async (t) => {
  mockCoverVerification(t, (request) => { throw mediaProblem(request, 'MEDIA_INVALID_IMAGE', 422); });
  for (const [locale, pixels, side] of [['vi', '8 triệu pixel', '4.096'], ['en', '8 million pixels', '4,096']]) {
    const translations = translationsFor(locale);
    const editor = postEditorHarness({ '@/shared/i18n': { useI18n: () => translations } });
    const select = async (file) => {
      await findProps(editor.render(), (p) => p.type === 'file').onChange({ target: { files: [file] } });
      return findProps(editor.render(), (p) => p.role === 'alert').children;
    };
    const text = await select(new File(['jpg'], 'phone.jpg', { type: 'image/jpeg' }));
    for (const hint of [pixels, side, '5 MiB']) assert.ok(text.includes(hint));
    assert.equal(await select(new File(['gif'], 'x.gif', { type: 'image/gif' })), translations.t('coverUnsupported'));
    assert.equal(await select(new File([new Uint8Array(5242881)], 'x.png', { type: 'image/png' })), translations.t('coverTooLarge'));
  }
});

test('image upload sends authenticated multipart file and returns server URL', async () => {
  reset();
  reply = () => ({ data: { url: 'https://api.example.test/uploads/image.png' } });
  const file = new File(['png'], 'image.png', { type: 'image/png' });
  assert.equal(await media.uploadImage(file), 'https://api.example.test/uploads/image.png');
  const request = requests.at(-1);
  assert.equal(request.method, 'post');
  assert.equal(request.url, '/media/images');
  assert.equal(request.headers.get('Authorization'), 'Bearer access-old');
  assert.ok(request.data instanceof FormData);
  assert.equal(request.data.get('file').name, 'image.png');
  assert.notEqual(request.headers.get('Content-Type'), 'application/json');
  await assert.rejects(media.uploadImage(new File(['gif'], 'image.gif', { type: 'image/gif' })), /JPEG or PNG/);
  await assert.rejects(media.uploadImage(new File([new Uint8Array(5 * 1024 * 1024 + 1)], 'large.png', { type: 'image/png' })), /5 MiB/);
  assert.equal(requests.length, 1);
});

// Stands in for the browser's decoder and canvas, which Node does not have.
async function withCanvas({ width, height, blob = (type) => new Blob(['small'], { type }), decode }, run) {
  const calls = {};
  global.createImageBitmap = async (file, options) => {
    if (decode) return decode();
    calls.options = options;
    return { width, height, close() { calls.closed = true; } };
  };
  global.document = {
    createElement: () => (calls.canvas = {
      getContext: () => ({ drawImage: (_bitmap, ...box) => { calls.box = box; } }),
      toBlob(done, type) { calls.type = type; done(blob(type)); },
    }),
  };
  try {
    await run(calls);
  } finally {
    delete global.createImageBitmap;
    delete global.document;
  }
}

test('avatars are shrunk to 512 px before the size check, keeping proportions, orientation and type', async () => {
  reset();
  reply = () => ({ data: { url: 'https://api.example.test/uploads/image.png' } });
  for (const [width, height, box, type] of [
    [4000, 3000, [0, 0, 512, 384], 'image/jpeg'], [3000, 4000, [0, 0, 384, 512], 'image/png'],
  ]) {
    await withCanvas({ width, height }, async (calls) => {
      // Over 5 MiB on purpose: the shrunk copy is what must fit.
      await media.uploadImage(new File([new Uint8Array(5242881)], 'phone', { type }));
      const sent = requests.at(-1).data.get('file');
      assert.equal(await sent.text(), 'small');
      assert.equal(sent.type, type);
      assert.equal(calls.type, type);
      assert.deepEqual(calls.box, box);
      assert.deepEqual([calls.canvas.width, calls.canvas.height], box.slice(2));
      assert.equal(calls.options.imageOrientation, 'from-image');
      assert.ok(calls.closed);
    });
  }
});

test('avatar shrinking falls back to the original file, and covers are never resized', async () => {
  reset();
  reply = () => ({ data: { url: 'https://api.example.test/uploads/image.png' } });
  const file = new File(['original'], 'image.png', { type: 'image/png' });
  for (const browser of [
    { width: 512, height: 100 },
    { width: 4000, height: 3000, blob: () => null },
    { width: 4000, height: 3000, blob: () => new Blob(['other'], { type: 'image/webp' }) },
    { decode() { throw new Error('cannot decode'); } },
  ]) {
    await withCanvas(browser, async () => {
      await media.uploadImage(file);
      assert.equal(await requests.at(-1).data.get('file').text(), 'original');
    });
  }
  await withCanvas({ width: 4000, height: 3000 }, async (calls) => {
    reply = () => { throw new Error('stop after the intent'); };
    await assert.rejects(media.uploadPostCover(file, () => {}));
    assert.equal(JSON.parse(requests.at(-1).data).size_bytes, file.size);
    assert.equal(calls.canvas, undefined);
  });
});

test('all avatar screens translate upload errors', async () => {
  const file = new File(['x'], 'x.png', { type: 'image/png' });
  const failure = (code) => new axios.AxiosError('failed', 'ERR', {}, {}, { data: { code, detail: 'English detail' } });
  const screens = {
    'features/media/AvatarPicker.tsx': 'coverBusy',
    'features/users/screens/EditProfilePage.tsx': 'coverStorageUnavailable',
    'features/users/screens/CompleteProfilePage.tsx': 'coverInvalid',
  };
  const codes = { coverBusy: 'MEDIA_VERIFICATION_BUSY', coverStorageUnavailable: 'MEDIA_STORAGE_UNAVAILABLE', coverInvalid: 'MEDIA_INVALID_IMAGE' };
  for (const [screen, key] of Object.entries(screens)) {
    const source = fs.readFileSync(path.resolve(root, screen), 'utf8');
    assert.match(source, /t\(coverErrorKey\(error\)\)/, screen);
    assert.doesNotMatch(source, /profileUploadFailed/, screen);
    assert.equal(media.coverErrorKey(failure(codes[key])), key);
  }
  // The avatar endpoint answers 400 when the content is not the declared type.
  assert.equal(media.coverErrorKey(failure('BAD_REQUEST')), 'coverMismatch');
  const picker = componentHarness('features/media/AvatarPicker.tsx', [], {
    '@/features/media/api': { ...media, uploadImage: async () => { throw failure('MEDIA_VERIFICATION_BUSY'); } },
  });
  const props = { value: '', onChange() {} };
  await findProps(picker.render(props), (p) => p.type === 'file').onChange({ target: { files: [file] } });
  assert.ok(JSON.stringify(picker.render(props)).includes('coverBusy'));
});

function componentHarness(file, initialState, additionalMocks = {}) {
  const states = [...initialState];
  let index = 0;
  let effects = [];
  const hooks = {
    Suspense: require('react').Suspense,
    useState(value) {
      const slot = index++;
      if (!(slot in states)) states[slot] = typeof value === 'function' ? value() : value;
      return [states[slot], (next) => { states[slot] = typeof next === 'function' ? next(states[slot]) : next; }];
    },
    useRef(value) {
      const slot = index++;
      return states[slot] ??= { current: value };
    },
    memo: (fn) => fn,
    useMemo: (fn) => fn(),
    useCallback: (fn) => fn,
    useEffect: (fn) => effects.push(fn),
    startTransition: (fn) => fn(),
  };
  const component = loader({
    __components: true,
    react: hooks,
    'next/link': { __esModule: true, default: () => null },
    'next/navigation': { useRouter: () => ({}), usePathname: () => '/feed', useSearchParams: () => new URLSearchParams(), useParams: () => ({ id: '42' }) },
    '@/shared/api/axios': auth,
    '@/features/auth/api': authApi,
    '@/features/posts/api': posts,
    '@/features/feed/api': feed,
    '@/features/tags/api': tags,
    '@/features/users/api': profile,
    '@/features/notifications/api': notifications,
    '@/shared/i18n': { useI18n: () => ({ t: (key) => key }) },
    '@/features/auth/useAuthGuard': { useAuthGuard: () => ({ isCheckingAuth: false }) },
    '@/features/navigation/useResponsiveSidebar': { useResponsiveSidebar: () => ({}) },
    '@/shared/ui/Toast': { useToast: () => ({ pushToast() {} }) },
    ...additionalMocks,
  })(file).default;
  return {
    render(props = {}) {
      index = 0;
      effects = [];
      return component(props);
    },
    get effects() { return effects; },
  };
}

function findProps(node, predicate) {
  return findElement(node, predicate)?.props;
}

function findElement(node, predicate) {
  if (!node || typeof node !== 'object') return;
  if (node.props && predicate(node.props)) return node;
  const children = Array.isArray(node) ? node : node.props?.children;
  for (const child of [children].flat(Infinity)) {
    const found = findElement(child, predicate);
    if (found) return found;
  }
}

const postFixture = { id: 42, authorId: 'author', title: 'Title', content: 'Body', tags: [], image: '', createdAt: '2026-01-01T00:00:00Z', likes: 1, comments: 0, shares: 0, views: 0, trendingScore: 0 };
const authorFixture = { id: 'author', username: 'author', name: 'Author' };

function paginatedFeed(t, getFeed, actions = {}) {
  const harness = componentHarness('features/feed/components/PostList.tsx', [], {
    '@/features/feed/api': { getFeed },
    '@/features/tags/api': { getTags: async () => [] },
    '@/features/posts/api': { ...posts, ...actions },
  });
  let intersect;
  const original = global.IntersectionObserver;
  global.IntersectionObserver = class {
    constructor(callback) { intersect = () => callback([{ isIntersecting: true }]); }
    observe() {}
    disconnect() {}
  };
  t.after(() => { global.IntersectionObserver = original; });
  return {
    start(searchQuery = '', initialFeedMode = 'for-you') {
      const tree = harness.render({ searchQuery, feedMode: initialFeedMode });
      findProps(tree, (props) => props.ref && props.className === 'h-6').ref.current = {};
      return harness.effects[0]();
    },
    render: harness.render,
    async scroll() {
      harness.render();
      intersect = null;
      harness.effects[1]();
      intersect?.();
      intersect?.();
      await new Promise(setImmediate);
    },
  };
}

function feedPage(page, firstId, count) {
  return {
    meta: { page, total_pages: 2, total: 25, page_size: 16 },
    items: Array.from({ length: count }, (_, i) => ({
      ...postFixture, id: firstId + i, user_id: 'author', author: authorFixture,
      is_liked: i === 0, is_bookmarked: i === 0,
    })),
  };
}

test('For You preserves bilingual ranking even when titles do not contain the query', async (t) => {
  const calls = [];
  const feed = paginatedFeed(t, async (params) => {
    calls.push(params);
    const result = feedPage(1, 10, 2);
    result.items[1].title = 'Artificial intelligence';
    result.items.reverse();
    return result;
  });
  feed.start('trí tuệ nhân tạo');
  await new Promise(setImmediate);
  assert.equal(calls[0].search, 'trí tuệ nhân tạo');
  assert.equal(calls[0].mode, 'for-you');
  assert.equal(calls[0].sort, 'latest');
  assert.equal(findProps(feed.render(), (props) => !!props.post).post.title, 'Artificial intelligence');
});

test('feed scrolls through 16 + 9 cards once and stops at the last page', async (t) => {
  const pages = [];
  const feed = paginatedFeed(t, async ({ page, pageSize }) => {
    pages.push(page);
    assert.equal(pageSize, 16);
    return page === 1 ? feedPage(1, 1, 16) : feedPage(2, 17, 9);
  });
  feed.start();
  await new Promise(setImmediate);
  for (let i = 0; i < 9; i++) await feed.scroll();
  const ids = [];
  findProps(feed.render(), (props) => {
    if (props.post) ids.push(props.post.id);
  });
  assert.deepEqual(ids, Array.from({ length: 25 }, (_, i) => i + 1));
  assert.deepEqual(pages, [1, 2]);
  for (const id of [1, 17]) {
    const card = findProps(feed.render(), (props) => props.post?.id === id);
    assert.ok(card.liked && card.bookmarked);
  }
});

test('feed keeps cards on failure, retries the same page and ignores stale results', async (t) => {
  const calls = [];
  let resolveOld;
  const feed = paginatedFeed(t, async ({ page, search }) => {
    calls.push([page, search]);
    if (search) return { items: feedPage(1, 100, 4).items, meta: { page: 1, total_pages: 1, total: 4 } };
    if (page === 1) return feedPage(1, 1, 16);
    if (calls.length === 2) throw new Error('offline');
    return new Promise((resolve) => { resolveOld = resolve; });
  });
  const stop = feed.start();
  await new Promise(setImmediate);
  for (let i = 0; i < 5; i++) await feed.scroll();
  assert.ok(findProps(feed.render(), (props) => props.post?.id === 16));
  findProps(feed.render(), (props) => props.children === 'retry').onClick();
  stop();
  feed.start('python');
  await new Promise(setImmediate);
  resolveOld(feedPage(2, 17, 9));
  await new Promise(setImmediate);
  await feed.scroll();
  assert.deepEqual(calls, [[1, ''], [2, ''], [2, ''], [1, 'python']]);
  assert.ok(findProps(feed.render(), (props) => props.post?.id === 100));
  assert.equal(findProps(feed.render(), (props) => props.post?.id === 17), undefined);
});

test('Trending uses server scores and rank after liking and restores an unlike on failure', async (t) => {
  let liked = false;
  const feed = paginatedFeed(t, async ({ mode, search }) => {
    assert.equal(mode, 'trending');
    assert.equal(search, 'python');
    const page = feedPage(1, 1, 2);
    page.meta.total_pages = 1;
    Object.assign(page.items[1], { is_liked: liked, likes_count: Number(liked), trending_score: Number(liked) });
    if (liked) page.items.reverse();
    return page;
  }, {
    likePost: async () => { liked = true; },
    unlikePost: async () => { throw new Error('offline'); },
  });
  feed.start('python', 'trending');
  await new Promise(setImmediate);
  const card = () => findProps(feed.render(), (props) => props.post?.id === 2);
  const liking = card().onLikeToggle(2);
  assert.equal(card().post.trendingScore, 0);
  await liking;
  await new Promise(setImmediate);
  assert.equal(findProps(feed.render(), (props) => !!props.post).post.id, 2);
  assert.equal(card().post.trendingScore, 1);
  await assert.rejects(card().onLikeToggle(2), /offline/);
  assert.ok(card().liked);
  assert.equal(card().post.likes, 1);
  assert.equal(card().post.trendingScore, 1);
});

test('Trending deduplicates overlapping pages and retries a failed refresh of both pages', async (t) => {
  const calls = [];
  const feed = paginatedFeed(t, async ({ page, pageSize }) => {
    calls.push([page, pageSize]);
    if (pageSize === 16) return page === 1 ? feedPage(1, 1, 16) : feedPage(2, 16, 10);
    if (calls.length === 3) throw new Error('offline');
    const result = feedPage(1, 1, 25);
    result.items.reverse();
    result.meta.total_pages = 1;
    return result;
  }, { likePost: async () => {} });
  feed.start('', 'trending');
  await new Promise(setImmediate);
  for (let i = 0; i < 9; i++) await feed.scroll();
  const ids = () => {
    const result = [];
    findProps(feed.render(), (props) => { if (props.post) result.push(props.post.id); });
    return result;
  };
  const expected = Array.from({ length: 25 }, (_, i) => i + 1);
  assert.deepEqual(ids(), expected);
  await findProps(feed.render(), (props) => props.post?.id === 25).onLikeToggle(25);
  await new Promise(setImmediate);
  assert.deepEqual(ids(), expected);
  findProps(feed.render(), (props) => props.children === 'retry').onClick();
  await new Promise(setImmediate);
  assert.deepEqual(ids(), expected.reverse());
  assert.deepEqual(calls, [[1, 16], [2, 16], [1, 32], [1, 32]]);
});

test('quick publish distinguishes pending moderation from active posts', async () => {
  for (const [status, locale, expected] of [
    ['pending', 'en', 'Post submitted for moderation.'],
    ['pending', 'vi', 'Bài viết đã được gửi và đang chờ duyệt.'],
    ['active', 'en', 'Post published successfully.'],
  ]) {
    reset();
    const messages = [];
    const translations = translationsFor(locale);
    const harness = componentHarness('features/feed/components/QuickComposer.tsx', [], {
      'next/navigation': { useRouter: () => ({ replace() {} }) },
      '@/shared/i18n': { useI18n: () => translations },
      '@/shared/ui/Toast': { useToast: () => ({ pushToast: (message) => messages.push(message) }) },
    });
    reply = () => ({ data: { ...postFixture, author: authorFixture, status } });
    findProps(harness.render({ suggestedTags: [] }), (props) => props.children === translations.t('feedQuickContentPlaceholder')).onClick();
    const content = findProps(harness.render({ suggestedTags: [] }), (props) => props.placeholder === translations.t('feedQuickContentPlaceholder'));
    content.onChange({ target: { value: 'Test post' } });
    const publish = findProps(harness.render({ suggestedTags: [] }), (props) => props.children?.includes?.(translations.t('feedPublish')));
    await publish.onClick();
    assert.deepEqual(messages, [expected]);
  }
});

const { feedUrl, parseFeedSearch, resolveFeedSearch } = load('features/feed/filters.ts');
const catalog = [
  { id: 1, name: 'Python', slug: 'python' },
  { id: 2, name: 'Học máy', slug: 'machine-learning' },
  { id: 3, name: 'C++', slug: 'cpp' },
];

test('hashtag search uses a catalog slug and keeps plain terms, C# and URL fragments', () => {
  for (const [raw, expected] of [
    ['#PYTHON', { tag: catalog[0], search: '' }],
    ['#python redis', { tag: catalog[0], search: 'redis' }],
    ['redis  #machine-learning cache', { tag: catalog[1], search: 'redis cache' }],
    ['#C++', { tag: catalog[2], search: '' }],
    ['C# guide doc#intro', { search: 'C# guide doc#intro' }],
  ]) assert.deepEqual(resolveFeedSearch(raw, null, catalog), expected);
  assert.deepEqual(resolveFeedSearch('redis', 'python', catalog), { tag: catalog[0], search: 'redis' });
  assert.equal(parseFeedSearch('#python #redis').error, 'feedMultipleTags');
  assert.equal(parseFeedSearch('#').error, 'feedInvalidTag');
  assert.equal(resolveFeedSearch('#unknown', null, catalog).error, 'feedUnknownTag');
  assert.equal(resolveFeedSearch('', 'unknown', catalog).error, 'feedUnknownTag');
  assert.equal(resolveFeedSearch('#python', 'cpp', catalog).error, 'feedMultipleTags');
});

test('an explicit tag and a hashtag conflict only after resolving their catalog identities', () => {
  const vietnamese = { id: 4, name: 'DữLiệu', slug: 'data' };
  const tags = [...catalog, vietnamese];
  for (const [text, slug, tag] of [
    ['#C++ guide', ' CPP ', catalog[2]],
    ['#cpp guide', 'cpp', catalog[2]],
    ['#DỮLIỆU guide'.normalize('NFD'), 'data', vietnamese],
    ['#Machine-Learning guide', 'machine-learning', catalog[1]],
  ]) assert.deepEqual(resolveFeedSearch(text, slug, tags), { tag, search: 'guide' });
  assert.equal(resolveFeedSearch('#C++', 'Python', tags).error, 'feedMultipleTags');
  assert.equal(resolveFeedSearch('#C++', 'deleted', tags).error, 'feedUnknownTag');
  assert.equal(resolveFeedSearch('#deleted', 'cpp', tags).error, 'feedUnknownTag');
  assert.equal(resolveFeedSearch('', 'C++', tags).error, 'feedUnknownTag');
});

test('feed debounce waits for composition, keeps newer edits and cancels work on history navigation', (t) => {
  t.mock.timers.enable({ apis: ['setTimeout'] });
  const previous = global.window;
  const location = new URL('https://example.test/feed?keep=1#section');
  const updates = [];
  global.window = {
    location, setTimeout, clearTimeout,
    history: { replaceState(_state, _title, url) { updates.push(url); location.href = new URL(url, location).href; } },
  };
  t.after(() => { global.window = previous; });
  const feed = componentHarness('features/feed/screens/FeedPage.tsx', [], {
    'next/navigation': {
      useParams: () => ({}), useRouter: () => ({}), useSearchParams: () => location.searchParams,
    },
    '@/features/tags/useTagCatalog': { useTagCatalog: () => ({ tags: catalog }) },
  });
  const input = () => {
    const content = feed.render().props.children;
    return findProps(content.type(content.props), (p) => p.onSearchChange);
  };
  const type = (value, composing = false) => {
    input().onSearchChange(value, composing);
    input();
    return feed.effects[1]();
  };
  const cancel = type('old');
  t.mock.timers.tick(349);
  cancel();
  type('tìm', true);
  t.mock.timers.tick(700);
  assert.deepEqual(updates, []);
  type('#C++ tìm');
  t.mock.timers.tick(350);
  assert.deepEqual(updates, ['/feed?keep=1&tag=cpp&q=t%C3%ACm#section']);
  // The previous URL effect runs after the user has continued typing.
  type('tìm kiếm');
  feed.effects[0]();
  assert.equal(input().searchQuery, 'tìm kiếm');
  t.mock.timers.tick(350);
  assert.equal(location.searchParams.get('q'), 'tìm kiếm');
  type('obsolete');
  location.href = 'https://example.test/feed?q=restored';
  t.mock.timers.tick(350);
  assert.equal(updates.length, 2);
  input();
  feed.effects[0]();
  assert.equal(input().searchQuery, 'restored');
});

test('changing tab, selecting and clearing a tag preserves other parameters and encodes input', () => {
  const params = 'tab=following&q=redis&sort=latest&extra=1&extra=2';
  const selected = feedUrl(params, { tag: 'machine-learning' });
  assert.equal(selected, '/feed?' + params + '&tag=machine-learning');
  assert.equal(feedUrl(selected.split('?')[1], { tag: null }), '/feed?' + params);
  assert.equal(feedUrl('tag=python&q=cache', { tab: 'trending' }), '/feed?tag=python&q=cache&tab=trending');
  assert.equal(feedUrl('tag=python&tab=trending', { tab: 'for-you' }), '/feed?tag=python');
  assert.equal(feedUrl('tag=python', { tag: null }), '/feed');
  assert.equal(feedUrl('', { q: 'C# & C++' }), '/feed?q=C%23+%26+C%2B%2B');
});

test('post detail resolves display names from the catalog and does not guess missing slugs', () => {
  const { tagHref } = load('features/tags/useTagCatalog.ts');
  assert.equal(tagHref('a/b #?'), '/tags/a%2Fb%20%23%3F');
  const detail = componentHarness('features/posts/components/PostDetail.tsx', [catalog, false, false], {
    'next/image': { __esModule: true, default: () => null },
    '@/features/posts/components/PostActions': { PurePostActions: () => null },
  });
  const tree = detail.render({ author: authorFixture, post: { ...postFixture, tags: ['Học máy', 'deleted'] } });
  assert.equal(findProps(tree, (p) => p.label === 'Học máy').href, '/tags/machine-learning');
  assert.equal(findProps(tree, (p) => p.label === 'deleted').href, undefined);
});

test('tag page uses the existing feed client, ignores blocked slugs and resets the first page', async () => {
  reset();
  const list = componentHarness('features/feed/components/PostList.tsx', []);
  list.render({ tagPage: true, blocked: true });
  list.effects[0]();
  assert.equal(requests.length, 0);
  const result = list.render({ tagPage: true, activeTag: catalog[1], catalog });
  assert.equal(findProps(result, (p) => p.suggestedTags), undefined);
  assert.ok(findProps(list.render({ catalog }), (p) => p.suggestedTags));
  list.render({ tagPage: true, activeTag: catalog[1], catalog });
  reply = () => ({ data: { items: [] } });
  const cleanup = list.effects[0]();
  await new Promise(setImmediate);
  assert.equal(requests.length, 1);
  assert.equal(requests[0].url, '/feed');
  assert.equal(requests[0].params.tag, 'machine-learning');
  assert.equal(requests[0].params.page, 1);
  cleanup();
});

test('clicking the active tag again clears the feed filter', () => {
  const params = new URLSearchParams('tab=trending&tag=python');
  const pushed = [];
  const page = componentHarness('features/feed/screens/FeedPage.tsx', [], {
    'next/navigation': {
      useParams: () => ({}), useRouter: () => ({ push: (url) => pushed.push(url) }), useSearchParams: () => params,
    },
    '@/features/tags/useTagCatalog': { ...load('features/tags/useTagCatalog.ts'), useTagCatalog: () => ({ tags: catalog }) },
  });
  const content = page.render().props.children;
  const list = findProps(content.type(content.props), (p) => p.onSelectTag);
  assert.equal(list.activeTag, catalog[0]);
  list.onSelectTag('C++');
  list.onSelectTag('Python');
  assert.deepEqual(pushed, ['/feed?tab=trending&tag=cpp', '/feed?tab=trending']);
});

test('suggested tags rank by loaded posts and skip listed or unknown tags', () => {
  const { suggestTags } = load('features/feed/components/TagsPanel.tsx');
  assert.deepEqual(
    suggestTags(['redis', 'python', 'rust', 'redis', 'python', 'deleted', 'python'], ['python', 'redis', 'rust'], ['python']),
    ['redis', 'rust'],
  );
});

test('sidebar highlights only the open feed', () => {
  for (const [query, label] of [['', 'sidebarForYou'], ['tab=following', 'sidebarFollowing'], ['tab=trending&tag=cpp', 'sidebarTrending']]) {
    const sidebar = componentHarness('features/navigation/Sidebar.tsx', [], {
      'next/navigation': { usePathname: () => '/feed', useSearchParams: () => new URLSearchParams(query) },
    });
    const tree = sidebar.render();
    for (const title of ['sidebarForYou', 'sidebarFollowing', 'sidebarTrending']) {
      assert.equal(findProps(tree, (p) => p.title === title)['aria-current'], title === label ? 'page' : undefined);
    }
  }
});

test('post popup keeps the current page and its filters in the URL', (t) => {
  const previous = global.window;
  const location = new URL('https://example.test/tags/python?sort=latest');
  const urls = [];
  const record = (_state, _title, url) => { urls.push(url); location.href = new URL(url, location).href; };
  global.window = { location, history: { pushState: record, replaceState: record } };
  t.after(() => { global.window = previous; });
  const state = [[postFixture], { author: authorFixture }, false];
  const props = { tagPage: true, activeTag: catalog[0], catalog };
  const list = componentHarness('features/feed/components/PostList.tsx', state);
  findProps(list.render(props), (p) => p.onOpen).onOpen(42);
  const direct = componentHarness('features/feed/components/PostList.tsx', state);
  findProps(direct.render({ ...props, openPostId: 42 }), (p) => p.postId === 42).onClose();
  assert.deepEqual(urls, ['/tags/python?sort=latest&post=42', '/tags/python?sort=latest']);
});

test('feed callbacks send the new liked and bookmarked states', async () => {
  reset();
  for (const initiallySelected of [false, true]) {
    const state = [ [postFixture], { author: authorFixture }, false, '', 4, false,
      initiallySelected ? [42] : [], initiallySelected ? [42] : [] ];
    const harness = componentHarness('features/feed/components/PostList.tsx', state);
    let actions = findProps(harness.render(), (props) => props.post?.id === 42 && props.onLikeToggle);
    assert.equal(await actions.onLikeToggle(42), !initiallySelected);
    assert.equal(await actions.onBookmarkToggle(42), !initiallySelected);
    await new Promise(setImmediate);
    assert.deepEqual(requests.slice(-2).map((r) => [r.method, r.url]), [
      [initiallySelected ? 'delete' : 'put', '/posts/42/likes/me'],
      [initiallySelected ? 'delete' : 'put', '/posts/42/bookmarks/me'],
    ]);
    actions = findProps(harness.render(), (props) => props.post?.id === 42 && props.onLikeToggle);
    assert.equal(actions.liked, !initiallySelected);
    assert.equal(actions.bookmarked, !initiallySelected);
  }
});

test('detail callbacks send desired state and record one view per mount', async () => {
  reset();
  for (const initiallySelected of [false, true]) {
    const state = [false, '', postFixture, authorFixture, [], initiallySelected, initiallySelected, { id: 'viewer' }];
    const harness = componentHarness('features/posts/components/PostDetailView.tsx', state);
    const actions = findProps(harness.render({ postId: 42 }), (props) => props.post?.id === 42 && props.onLikeToggle);
    harness.effects[0]();
    harness.render({ postId: 42 });
    harness.effects[0]();
    await new Promise(setImmediate);
    assert.equal(requests.filter((r) => r.url.endsWith('/views')).length, initiallySelected ? 2 : 1);
    await actions.onLikeToggle(42);
    await actions.onBookmarkToggle(42);
    await new Promise(setImmediate);
    assert.deepEqual(requests.slice(-2).map((r) => [r.method, r.url]), [
      [initiallySelected ? 'delete' : 'put', '/posts/42/likes/me'],
      [initiallySelected ? 'delete' : 'put', '/posts/42/bookmarks/me'],
    ]);
  }
});

test('post detail keeps the embedded author and offers retry without mislabelling unrelated posts when optional requests fail', async () => {
  reset();
  const post = { ...postFixture, user_id: authorFixture.id, author: authorFixture };
  reply = ({ url }) => {
    if (url === '/posts/42') return { data: post };
    if (url === '/auth/me') return { data: identity };
    throw new Error('Optional data unavailable');
  };
  const harness = componentHarness('features/posts/components/PostDetailView.tsx', []);
  harness.render({ postId: 42 });
  const cleanup = harness.effects[1]();
  await new Promise(setImmediate);
  const detail = harness.render({ postId: 42 });
  assert.equal(findProps(detail, (props) => props.onLikeToggle).author.id, authorFixture.id);
  assert.equal(findProps(detail, (props) => props.posts), undefined);
  assert.ok(findProps(detail, (props) => props.role === 'alert'));
  assert.ok(findProps(detail, (props) => props.children === 'retry'));
  assert.deepEqual(requests.slice(-2).map(({ url }) => url), [
    '/users/by-username/author', '/recommendations/posts/42/similar',
  ]);
  cleanup();
});

test('follow button accepts unfollow 204 and passes intended state to parent', async () => {
  reset();
  for (const isFollowing of [false, true]) {
    let changed;
    const harness = componentHarness('features/users/FollowButton.tsx', []);
    const button = findProps(harness.render({ userId: 'author', isFollowing, onToggle: (value) => { changed = value; } }), (props) => props.onClick);
    await button.onClick();
    assert.equal(changed, !isFollowing);
    assert.equal(requests.at(-1).method, isFollowing ? 'delete' : 'put');
    assert.equal(requests.at(-1).url, '/users/author/followers/me');
  }
});

test('failed post writes keep the original state and never announce success', async () => {
  reset();
  reply = (config) => { throw problem(config, 503); };
  const messages = [];
  const toasts = { '@/shared/ui/Toast': { useToast: () => ({ pushToast: (text) => messages.push(text) }) } };
  const actions = componentHarness('features/posts/components/PostActions.tsx', [], toasts);
  for (const page of [
    componentHarness('features/feed/components/PostList.tsx', [[postFixture], { author: authorFixture }, false]),
    componentHarness('features/posts/components/PostDetailView.tsx', [false, '', postFixture, authorFixture]),
  ]) {
    const current = () => findProps(page.render(), (props) => props.post?.id === 42 && props.onLikeToggle);
    const like = findProps(actions.render(current()), (p) => p['aria-label'] === 'postLike');
    const save = findProps(actions.render(current()), (p) => p.children?.includes?.('postSave'));
    await like.onClick();
    await save.onClick();
    assert.equal(current().liked, false);
    assert.equal(current().bookmarked, false);
    assert.equal(current().post.likes, 1);
  }
  assert.deepEqual(messages, Array(4).fill('actionFailed'));
  assert.equal(requests.length, 4);
});

test('a transient refresh failure preserves the session for retry', async () => {
  reset();
  reply = (config) => { throw problem(config, config.url === '/auth/refresh' ? 503 : 401); };
  await assert.rejects(authApi.fetchCurrentUser(), (err) => err.response.status === 503);
  assert.equal(auth.getRefreshToken(), tokens.refresh_token);
  assert.equal(auth.getAccessToken(), tokens.access_token);
});

function verifyForm(query) {
  return componentHarness('features/auth/VerifyEmailForm.tsx', [], {
    'next/navigation': { useSearchParams: () => new URLSearchParams(query) },
  });
}

test('a verification link submits its token once and then offers sign-in', async () => {
  reset();
  const form = verifyForm('token=emailed-token-123');
  form.render();
  const [effect] = form.effects;
  effect();
  effect(); // React repeats effects in development.
  await new Promise(setImmediate);
  assert.deepEqual(requests.map((r) => [r.method, r.url, body(r)]), [
    ['post', '/auth/verify-email', { token: 'emailed-token-123' }],
  ]);
  const tree = form.render();
  assert.ok(findProps(tree, (p) => p.children === 'verifyDone'));
  assert.ok(findProps(tree, (p) => p.href === '/login'));
  assert.equal(findProps(tree, (p) => p.onSubmit), undefined);
});

test('an expired link offers a new one; an outage offers a retry of the same link', async () => {
  for (const [status, message, action] of [[400, 'verifyInvalid', 'onSubmit'], [503, 'verifyFailed', 'onClick']]) {
    reset();
    reply = (config) => { throw problem(config, status); };
    const form = verifyForm('token=emailed-token-123');
    form.render();
    form.effects[0]();
    await new Promise(setImmediate);
    const tree = form.render();
    assert.ok(findProps(tree, (p) => p.children === message));
    assert.deepEqual(['onSubmit', 'onClick'].filter((name) => findProps(tree, (p) => p[name])), [action]);
  }
});

test('after registration the page resends to the given address and explains a refusal', async () => {
  reset();
  const form = verifyForm('email=new%40example.test');
  const submit = () => findProps(form.render(), (p) => p.onSubmit).onSubmit({ preventDefault() {} });
  await submit();
  assert.equal(form.effects[0](), undefined);
  assert.deepEqual(requests.map((r) => [r.url, body(r)]), [['/auth/resend-verification', { email: 'new@example.test' }]]);
  assert.ok(findProps(form.render(), (p) => p.children === 'verifyResent'));
  reply = (config) => { throw problem(config, 429); };
  await submit();
  assert.ok(findProps(form.render(), (p) => p.children === 'verifyTooMany'));
  assert.equal(findProps(form.render(), (p) => p.children === 'verifyResent'), undefined);
});

test('an unverified sign-in points to the verification page', async () => {
  reset();
  reply = (config) => {
    const error = problem(config, 403);
    error.response.data.code = 'EMAIL_NOT_VERIFIED';
    throw error;
  };
  const form = componentHarness('features/auth/LoginForm.tsx', ['new@example.test', 'password123']);
  const link = () => findProps(form.render(), (p) => p.href?.startsWith('/verify-email'));
  assert.equal(link(), undefined);
  findProps(form.render(), (p) => p.onSubmit).onSubmit({ preventDefault() {} });
  await new Promise(setImmediate);
  assert.equal(link().href, '/verify-email?email=new%40example.test');
});

test('a tab that waited for another tab to refresh uses the new tokens without a second request', async (t) => {
  reset();
  const original = Object.getOwnPropertyDescriptor(globalThis, 'navigator');
  t.after(() => (original ? Object.defineProperty(globalThis, 'navigator', original) : delete globalThis.navigator));
  let otherTab = () => auth.saveAuthSession({ ...tokens, access_token: 'access-new', refresh_token: 'refresh-new' });
  const locks = { request: async (_name, run) => { otherTab(); return run(); } };
  Object.defineProperty(globalThis, 'navigator', { value: { locks }, configurable: true });
  assert.equal(await auth.refreshAccessToken(), 'access-new');
  assert.equal(requests.length, 0);
  assert.equal(auth.getRefreshToken(), 'refresh-new');
  otherTab = () => auth.clearAuthSession(); // It signed out instead.
  assert.equal(await auth.refreshAccessToken(), null);
  assert.equal(requests.length, 0);
});

test('bookmark navigation targets the signed-in profile and only owners see the saved tab', () => {
  reset();
  const sidebar = componentHarness('features/navigation/Sidebar.tsx', []);
  assert.ok(findProps(sidebar.render(), (p) => p.href === '/profile/student?tab=bookmarks'));
  const tabs = componentHarness('features/users/components/ProfileTabs.tsx', []);
  for (const showBookmarks of [true, false]) {
    assert.equal(tabs.render({ showBookmarks }).props.items.some((item) => item.value === 'bookmarks'), showBookmarks);
  }
});

test('notification failures do not mark read or remove a saved row locally', async () => {
  reset();
  reply = (config) => { throw problem(config, 503); };
  for (const is_read of [false, true]) {
    const row = { id: 9, is_read, title: 'Test notification', created_at: postFixture.createdAt };
    const menu = componentHarness('features/notifications/NotificationMenu.tsx', [[row]]);
    const props = findProps(menu.render({ isNotificationOpen: true }), (p) => is_read ? p['aria-label'] === 'topbarNotificationsDelete' : p.onClick && p.disabled === false);
    await props.onClick();
    const result = menu.render({ isNotificationOpen: true });
    assert.ok(findProps(result, (p) => p.role === 'alert'));
    assert.ok(findProps(result, (p) => p.children === 'retry'));
    assert.equal(Boolean(findProps(result, (p) => p.children === 1)), !is_read);
  }
});

test('landing, feed, cards and dashboard have no sample UI or unbacked actions', () => {
  for (const [page, unsupported] of [
    ['features/landing/screens/LandingPage.tsx', /Testimonials|landing\/components\/(?:Features|FAQ|Footer)/],
    ['features/landing/components/LandingCollage.tsx', /landingCollageApply|Internship|contributors/i],
    ['features/feed/components/QuickComposer.tsx', /feedAiDraft|feedAddMedia|Math\.random/],
    ['features/posts/PostCard.tsx', /Feed wireframe|Post card|AI relevance/i],
    ['features/posts/components/CommentItem.tsx', /Comment liked|setLikes?\(/],
    ['features/admin/screens/DashboardPage.tsx', /StatsCards|ModernTable|AI usage/],
  ]) {
    assert.doesNotMatch(fs.readFileSync(path.resolve(root, page), 'utf8'), unsupported, page);
  }
});

test('post and feed mappers retain author fallbacks, counts and preview length', () => {
  const { mapAuthor, mapPost } = load('features/posts/mappers.ts');
  const author = mapAuthor({ id: 'author', username: null, full_name: '', avatar_url: null, bio: null, role: '' });
  assert.equal(author.username, 'author');
  assert.equal(author.name, 'author');
  assert.equal(author.avatar, '/images/uit.png');
  assert.equal(author.role, 'Student');
  const post = mapPost({ id: 42, user_id: author.id, content: 'x'.repeat(121), cover_image: null, likes_count: 2 });
  assert.equal(post.authorId, author.id);
  assert.equal(post.excerpt, 'x'.repeat(120) + '...');
  assert.equal(post.image, '');
  assert.equal(post.likes, 2);
  assert.equal(post.comments, 0);
});

test('public author type contains exactly the frozen fields and permits null username', () => {
  const source = ts.createSourceFile('types.ts', fs.readFileSync(path.resolve(root, 'features/posts/types.ts'), 'utf8'), ts.ScriptTarget.Latest, true);
  const author = source.statements.find((node) => ts.isTypeAliasDeclaration(node) && node.name.text === 'ApiAuthor');
  assert.deepEqual(author.type.members.map((member) => member.name.text).sort(), [...contract.conventions.public_author_fields].sort());
  const username = author.type.members.find((member) => member.name.text === 'username');
  assert.equal(username.type.getText(source), 'string | null');
});

test('production API consumers use frozen resources without legacy mock imports', () => {
  let checked = 0;
  for (const folder of ['app', 'features', 'shared']) {
    for (const file of fs.readdirSync(path.resolve(root, folder), { recursive: true })) {
      if (!/\.tsx?$/.test(file)) continue;
      const source = ts.createSourceFile(file, fs.readFileSync(path.resolve(root, folder, file), 'utf8'), ts.ScriptTarget.Latest, true);
      function visit(node) {
        if (ts.isJsxOpeningElement(node) && node.tagName.getText(source) === 'button') {
          const props = node.attributes.properties;
          const handled = props.some((p) => ts.isJsxSpreadAttribute(p) || ['onClick', 'onMouseDown'].includes(p.name?.getText(source))
            || (p.name?.getText(source) === 'type' && p.initializer?.text === 'submit'));
          assert.ok(handled, file + ': native button requires a handler or form submit');
        }
        if (ts.isImportDeclaration(node) && ts.isStringLiteral(node.moduleSpecifier)) {
          assert.ok(!/(?:^|\/)(?:mockData|forumStore)(?:\.[jt]sx?)?$/.test(node.moduleSpecifier.text),
            `${file}: production consumers must not import the legacy mock store or seed`);
        }
        if (ts.isCallExpression(node) && ts.isPropertyAccessExpression(node.expression)
            && node.expression.expression.getText(source) === 'api'
            && ['get', 'post', 'put', 'patch', 'delete'].includes(node.expression.name.text)) {
          const argument = node.arguments[0];
          const url = ts.isTemplateExpression(argument)
            ? argument.head.text + argument.templateSpans.map((span) => `{value}${span.literal.text}`).join('')
            : argument.text;
          assert.ok(typeof url === 'string' && url.startsWith('/') && !url.startsWith('/api/'), `${file}: relative resource URL required`);
          const method = node.expression.name.text.toUpperCase();
          assert.ok(contract.endpoints.some((entry) => entry.method === method
            && new RegExp(`^${entry.path.replace(/\{[^}]+\}/g, '[^/]+')}$`).test(`/api/v1${url}`)), `${file}: ${method} ${url} absent from frozen contract`);
          checked++;
        }
        ts.forEachChild(node, visit);
      }
      visit(source);
    }
  }
  assert.ok(checked >= 50, 'Sweep covers clients and direct auth consumers');
});

test('OAuth next target permits local paths and rejects external navigation', () => {
  const { getLocalRedirectPath } = load('features/auth/authRedirect.ts');
  for (const target of ['/feed', '/post/42?tab=comments#reply']) assert.equal(getLocalRedirectPath(target), target);
  for (const target of [null, '', '//evil.test', 'https://evil.test', 'javascript:alert(1)', '/\\evil.test', '\\evil.test', '/%2fevil.test', '/%5cevil.test', '/\nevil.test', '/%']) {
    assert.equal(getLocalRedirectPath(target), '/feed');
  }
});

test('the page after login reuses the signed-in user once, then checks the session again', async () => {
  reset();
  const paths = [];
  const router = { prefetch: (path) => paths.push(`prefetch ${path}`), replace: (path) => paths.push(path) };
  const navigation = { useRouter: () => router, useSearchParams: () => new URLSearchParams() };
  const pings = [];
  const originalFetch = global.fetch;
  const originalWindow = global.window;
  global.fetch = async (url) => { pings.push(String(url)); };
  global.window = { location: { pathname: '/feed' } };
  try {
    const form = componentHarness('features/auth/LoginForm.tsx', ['student', 'password123'], { 'next/navigation': navigation });
    const tree = form.render();
    form.effects.forEach((effect) => effect());
    assert.deepEqual(pings, ['https://api.example.test/health']);
    assert.deepEqual(paths, ['prefetch /feed']);
    reply = (config) => ({ data: config.url === '/auth/login' ? tokens : { ...identity, major: 'SE', role: 'Student', status: 'active' } });
    findProps(tree, (p) => p.onSubmit).onSubmit({ preventDefault() {} });
    await new Promise(setImmediate);
    assert.equal(paths.at(-1), '/feed');
    assert.deepEqual(requests.map((r) => r.url), ['/auth/login', '/auth/me']);

    const effects = [];
    const states = [];
    const guard = loader({
      react: { useState: (value) => [value, (next) => states.push(next)], useEffect: (fn) => effects.push(fn) },
      'next/navigation': navigation,
      '@/shared/api/axios': auth,
      '@/features/auth/api': authApi,
    })('features/auth/useAuthGuard.ts');
    guard.useAuthGuard();
    effects.pop()();
    await new Promise(setImmediate);
    assert.equal(requests.length, 2, 'the feed guard sends no second /auth/me');
    assert.ok(states.includes(false), 'the guard lets the page render');
    guard.useAuthGuard();
    effects.pop()();
    await new Promise(setImmediate);
    assert.equal(requests.at(-1).url, '/auth/me');
    assert.equal(requests.length, 3);
  } finally {
    global.fetch = originalFetch;
    global.window = originalWindow;
  }
});
