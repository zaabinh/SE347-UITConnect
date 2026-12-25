const assert = require('node:assert/strict');
const { test, beforeEach, afterEach, mock } = require('node:test');
const fs = require('node:fs');
const path = require('node:path');
const Module = require('node:module');
const ts = require('typescript');

const root = path.resolve(__dirname, '..');

function compile(file, mocks) {
  const { outputText } = ts.transpileModule(fs.readFileSync(path.resolve(root, file), 'utf8'), {
    compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2020 },
  });
  const mod = { exports: {} };
  const nativeRequire = Module.createRequire(path.resolve(root, file));
  new Function('require', 'module', 'exports', outputText)((name) => mocks[name] ?? nativeRequire(name), mod, mod.exports);
  return mod.exports;
}

function token(sub, exp = 9_999_999_999) {
  return `h.${Buffer.from(JSON.stringify({ sub, exp })).toString('base64url')}.s`;
}

let session, authListeners, windowListeners, documentListeners, sockets, refresh, client, random;

class FakeSocket {
  constructor(url) { this.url = url; this.readyState = 0; this.sent = []; sockets.push(this); }
  send(text) { this.sent.push(JSON.parse(text)); }
  close() { this.readyState = 3; this.closedByClient = true; }
  open() { this.readyState = 1; this.onopen(); }
  receive(type, topic = null, data = {}) { this.onmessage({ data: JSON.stringify({ v: 1, id: 'id', type, topic, data }) }); }
  ready() { this.open(); this.receive('ready'); }
  drop(code) { this.readyState = 3; this.onclose({ code }); }
}

const setToken = (value) => { session = value; authListeners.forEach((listener) => listener()); };
const last = () => sockets.at(-1);
const flush = async () => { for (let i = 0; i < 10; i += 1) await Promise.resolve(); };

beforeEach(() => {
  mock.timers.enable({ apis: ['setTimeout'] });
  random = mock.method(Math, 'random', () => 1);
  session = token('alice');
  authListeners = []; windowListeners = {}; documentListeners = {}; sockets = [];
  refresh = mock.fn(async () => session);
  global.WebSocket = FakeSocket;
  global.window = { addEventListener: (name, fn) => { windowListeners[name] = fn; } };
  global.document = { visibilityState: 'visible', addEventListener: (name, fn) => { documentListeners[name] = fn; } };
  client = compile('shared/realtime/client.ts', {
    '@/shared/api/axios': {
      API_BASE_URL: 'https://api.example.test/api/v1',
      getAccessToken: () => session,
      onAuthChange: (listener) => authListeners.push(listener),
      refreshAccessToken: () => refresh(),
    },
  });
});

afterEach(() => { mock.timers.reset(); mock.restoreAll(); });

function listen(topic = client.USER_TOPIC) {
  const events = [];
  const stop = client.subscribeRealtime(topic, (event) => events.push(event.type));
  return { events, stop };
}

test('one connection authenticates in a message, subscribes, then asks for a REST sync', () => {
  const user = listen();
  const post = listen('post:42');
  assert.equal(sockets.length, 1);
  assert.equal(last().url, 'wss://api.example.test/api/v1/ws');
  assert.ok(!last().url.includes(session));
  last().open();
  assert.deepEqual(last().sent, [{ type: 'auth', token: session }]);
  last().receive('ready');
  assert.deepEqual(last().sent.at(-1), { type: 'subscribe', topic: 'post:42' });
  assert.deepEqual(user.events, ['sync']);
  assert.deepEqual(post.events, []);
  last().receive('subscribed', 'post:42');
  last().receive('comment.created', 'post:42');
  last().receive('notification.created');
  last().receive('heartbeat');
  assert.deepEqual(post.events, ['sync', 'comment.created']);
  assert.deepEqual(user.events, ['sync', 'notification.created']);
});

test('backoff doubles up to 30 seconds and resets only after a stable connection', () => {
  listen();
  for (const delay of [1000, 2000, 4000, 8000, 16000, 30000, 30000]) {
    const count = sockets.length;
    last().ready();
    last().drop(1006);
    mock.timers.tick(delay - 1);
    assert.equal(sockets.length, count, `Reconnected before ${delay}ms`);
    mock.timers.tick(1);
    assert.equal(sockets.length, count + 1);
  }
  last().ready();
  mock.timers.tick(30000);
  last().drop(1013);
  const count = sockets.length;
  mock.timers.tick(1000);
  assert.equal(sockets.length, count + 1);
});

test('mounting another listener does not bypass a pending backoff', () => {
  listen();
  last().drop(1006);
  listen('post:1');
  assert.equal(sockets.length, 1);
});

test('a silent connection is replaced and coming online retries at once', () => {
  listen();
  last().ready();
  mock.timers.tick(59_000);
  last().receive('heartbeat');
  mock.timers.tick(59_999);
  assert.ok(!last().closedByClient);
  mock.timers.tick(1);
  assert.ok(last().closedByClient);
  windowListeners.online();
  assert.equal(sockets.length, 2);
});

test('fatal closes stop, an expired token refreshes once', async () => {
  listen();
  last().ready();
  last().drop(4403);
  mock.timers.tick(120_000);
  assert.equal(sockets.length, 1);

  setToken(token('bob'));
  last().open();
  last().drop(4401);
  await flush();
  assert.equal(refresh.mock.callCount(), 1);
  assert.equal(sockets.length, 3);
  last().open();
  last().drop(4401);
  await flush();
  mock.timers.tick(120_000);
  assert.equal(refresh.mock.callCount(), 1);
  assert.equal(sockets.length, 3);
});

test('a renewed token is sent on the open connection without reconnecting', () => {
  listen();
  last().ready();
  setToken(token('alice', 9_999_999_998));
  assert.equal(sockets.length, 1);
  assert.deepEqual(last().sent.at(-1), { type: 'auth', token: session });
});

test('switching accounts resets listeners and ignores the previous connection', () => {
  const user = listen();
  last().ready();
  const previous = last();
  session = token('bob');
  windowListeners.storage({ key: 'access_token' });
  assert.ok(previous.closedByClient);
  assert.deepEqual(user.events, ['sync', 'reset']);
  previous.receive('notification.created');
  previous.onclose({ code: 1000 });
  assert.deepEqual(user.events, ['sync', 'reset']);
  assert.equal(sockets.length, 2);
  last().open();
  assert.equal(last().sent[0].token, session);

  setToken(null);
  assert.ok(last().closedByClient);
  mock.timers.tick(120_000);
  assert.equal(sockets.length, 2);
});

test('expiring sessions refresh once across tabs', () => {
  session = token('alice', 100);
  listen();
  last().ready();
  last().receive('auth.expiring', null, { expires_at: 100 });
  mock.timers.tick(20_000);
  assert.equal(refresh.mock.callCount(), 1);
  last().receive('auth.expiring', null, { expires_at: 100 });
  session = token('alice', 4000);
  mock.timers.tick(20_000);
  assert.equal(refresh.mock.callCount(), 1);
  assert.deepEqual(last().sent.at(-1), { type: 'auth', token: session });
});

test('navigation keeps the connection, leaving every screen closes it', () => {
  const first = listen('post:1');
  last().ready();
  first.stop();
  assert.deepEqual(last().sent.at(-1), { type: 'unsubscribe', topic: 'post:1' });
  mock.timers.tick(4000);
  const second = listen('post:2');
  mock.timers.tick(10_000);
  assert.ok(!last().closedByClient);
  assert.deepEqual(last().sent.at(-1), { type: 'subscribe', topic: 'post:2' });
  second.stop();
  second.stop();
  mock.timers.tick(5000);
  assert.ok(last().closedByClient);
  assert.equal(sockets.length, 1);
});

test('server resync and returning to the tab sync every listener', () => {
  const user = listen();
  const post = listen('post:1');
  last().ready();
  last().receive('resync');
  mock.timers.tick(2000);
  assert.deepEqual(user.events, ['sync', 'sync']);
  assert.deepEqual(post.events, ['sync']);
  documentListeners.visibilitychange();
  assert.deepEqual(post.events, ['sync', 'sync']);
});

test('refresher merges bursts, runs one request at a time and retries failures', async () => {
  let finish;
  const load = mock.fn(() => new Promise((resolve, reject) => { finish = { resolve, reject }; }));
  const refresher = client.createRefresher(load, 500);
  for (let i = 0; i < 20; i += 1) refresher.request();
  mock.timers.tick(500);
  assert.equal(load.mock.callCount(), 1);
  refresher.request();
  mock.timers.tick(5000);
  assert.equal(load.mock.callCount(), 1, 'Overlapping requests');
  finish.resolve();
  await flush();
  mock.timers.tick(500);
  assert.equal(load.mock.callCount(), 2);
  finish.reject(new Error('offline'));
  await flush();
  mock.timers.tick(2000);
  assert.equal(load.mock.callCount(), 3);
  finish.reject(new Error('offline'));
  await flush();
  refresher.dispose();
  mock.timers.tick(60_000);
  assert.equal(load.mock.callCount(), 3);
});
