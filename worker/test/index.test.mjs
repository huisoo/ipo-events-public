/* Worker 라우팅·D1 로직 테스트 — 실제 D1 대신 같은 SQL 문장을 흉내 내는 가짜 DB
 *
 *   cd worker && node --test test/index.test.mjs
 *
 * 확인 항목
 *   · /health · CORS(preflight·허용/차단 origin)
 *   · /subscribe: 새 구독 저장 + 환영 푸시 1회, 재구독은 저장만, 잘못된 입력 거절
 *   · /send: Bearer 인증, 대상 선택(내 청약 ∩ 종목 / 전체 종목 / 마감 리마인드),
 *            실제 본문이 브라우저 쪽에서 풀리는지, 410 구독 자동 삭제, dryRun
 *   · /unsubscribe
 *   · /threads/token: Bearer 인증, 첫 저장 → 다시 읽기, 갱신(upsert), 잘못된 입력 거절
 */

import test from 'node:test';
import assert from 'node:assert/strict';

import worker from '../src/index.js';
import { makeSubscriber, browserDecrypt, makeVapid } from './helpers.mjs';

/* ── 가짜 D1 ─────────────────────────────── */
class FakeDB {
  constructor() { this.rows = new Map(); this.seq = 0; this.threads = null; }
  prepare(sql) {
    const q = sql.replace(/\s+/g, ' ').trim();
    const db = this;
    return {
      bind(...args) {
        return {
          first: async () => db.first(q, args),
          run: async () => db.run(q, args),
          all: async () => db.all(q, args)
        };
      },
      first: async () => db.first(q, []),
      run: async () => db.run(q, []),
      all: async () => db.all(q, [])
    };
  }
  first(q, a) {
    if (q.startsWith('SELECT * FROM subscriptions WHERE endpoint = ?')) {
      return this.rows.get(a[0]) || null;
    }
    if (q.startsWith('SELECT COUNT(*) AS n FROM subscriptions')) {
      return { n: this.rows.size };
    }
    if (q.startsWith('SELECT * FROM threads_config WHERE id = 1')) {
      return this.threads;
    }
    throw new Error('FakeDB.first: ' + q);
  }
  run(q, a) {
    if (q.startsWith('INSERT INTO subscriptions')) {
      const [endpoint, p256dh, auth, ml, mc, al, watched, ua, created, updated] = a;
      const id = ++this.seq;
      this.rows.set(endpoint, {
        id, endpoint, p256dh, auth,
        pref_my_listing: ml, pref_my_closing: mc, pref_all_listing: al,
        watched, ua, created_at: created, updated_at: updated,
        last_sent_at: null, fail_count: 0
      });
      return { meta: { last_row_id: id } };
    }
    if (q.startsWith('UPDATE subscriptions SET p256dh')) {
      const [p256dh, auth, ml, mc, al, watched, ua, updated, endpoint] = a;
      const row = this.rows.get(endpoint);
      Object.assign(row, {
        p256dh, auth, pref_my_listing: ml, pref_my_closing: mc, pref_all_listing: al,
        watched, ua, updated_at: updated, fail_count: 0
      });
      return { meta: {} };
    }
    if (q.startsWith('UPDATE subscriptions SET fail_count = fail_count + 1')) {
      const row = this.rows.get(a[0]);
      if (row) row.fail_count += 1;
      return { meta: {} };
    }
    if (q.startsWith('UPDATE subscriptions SET last_sent_at')) {
      const row = this.rows.get(a[1]);
      if (row) { row.last_sent_at = a[0]; row.fail_count = 0; }
      return { meta: {} };
    }
    if (q.startsWith('DELETE FROM subscriptions WHERE endpoint = ?')) {
      this.rows.delete(a[0]);
      return { meta: {} };
    }
    if (q.startsWith('INSERT INTO threads_config')) {
      this.threads = { id: 1, user_id: a[0], access_token: a[1], refreshed_at: a[2] };
      return { meta: { last_row_id: 1 } };
    }
    if (q.startsWith('UPDATE threads_config SET user_id')) {
      this.threads = Object.assign({}, this.threads, {
        user_id: a[0], access_token: a[1], refreshed_at: a[2]
      });
      return { meta: {} };
    }
    throw new Error('FakeDB.run: ' + q);
  }
  all(q) {
    if (q.startsWith('SELECT * FROM subscriptions LIMIT 5000')) {
      return { results: Array.from(this.rows.values()) };
    }
    throw new Error('FakeDB.all: ' + q);
  }
}

/* ── 가짜 푸시 서비스 ─────────────────────── */
function installFetch(pushHandler) {
  const calls = [];
  const real = globalThis.fetch;
  globalThis.fetch = async (url, init) => {
    calls.push({ url: String(url), init });
    return pushHandler(String(url), init, calls.length - 1);
  };
  return { calls, restore: () => { globalThis.fetch = real; } };
}

async function setup(opts) {
  const vapid = await makeVapid();
  const env = {
    DB: new FakeDB(),
    PUSH_API_KEY: 'test-key',
    VAPID_PUBLIC_KEY: vapid.publicKey,
    VAPID_PRIVATE_KEY: vapid.privateKey,
    VAPID_SUBJECT: 'mailto:test@example.com',
    ALLOWED_ORIGINS: 'https://ipo.mydon.kr'
  };
  const subs = [];
  const n = opts && opts.subscribers ? opts.subscribers : 0;
  for (let i = 0; i < n; i++) subs.push(await makeSubscriber());
  const fetchStub = installFetch((opts && opts.pushHandler) || (() => new Response('', { status: 201 })));
  const call = (path, init) => worker.fetch(new Request('https://push.mydon.kr' + path, init), env);
  const post = (path, body, headers) => call(path, {
    method: 'POST',
    headers: Object.assign({ 'Content-Type': 'application/json', 'Origin': 'https://ipo.mydon.kr' }, headers || {}),
    body: JSON.stringify(body)
  });
  return { env, vapid, subs, fetchStub, call, post };
}

const LISTING_ITEMS = [
  { name: '데스틴파워', slug: 'deseutinpawo', price: '확정 6,000원', brokers: '한국투자증권' },
  { name: '엠디에스코리아', slug: 'emdieseukoria', price: '확정 9,500원', brokers: '미래에셋증권' }
];

test('GET /health — 구독 수를 돌려준다', async () => {
  const { call, post, fetchStub, subs } = await setup({ subscribers: 2 });
  try {
    for (const s of subs) {
      await post('/subscribe', { subscription: { endpoint: s.endpoint, keys: s.keys } });
    }
    const res = await call('/health');
    const body = await res.json();
    assert.equal(res.status, 200);
    assert.equal(body.ok, true);
    assert.equal(body.subs, 2);
  } finally { fetchStub.restore(); }
});

test('CORS — 허용 origin 만 반사하고 preflight 를 204 로 답한다', async () => {
  const { call, fetchStub } = await setup();
  try {
    const ok = await call('/health', { headers: { Origin: 'https://ipo.mydon.kr' } });
    assert.equal(ok.headers.get('Access-Control-Allow-Origin'), 'https://ipo.mydon.kr');
    const bad = await call('/health', { headers: { Origin: 'https://evil.example' } });
    assert.equal(bad.headers.get('Access-Control-Allow-Origin'), null);
    const pre = await call('/subscribe', { method: 'OPTIONS', headers: { Origin: 'https://ipo.mydon.kr' } });
    assert.equal(pre.status, 204);
    assert.match(pre.headers.get('Access-Control-Allow-Headers'), /Authorization/);
    const preBlocked = await call('/subscribe', { method: 'OPTIONS', headers: { Origin: 'https://evil.example' } });
    assert.equal(preBlocked.status, 403);
  } finally { fetchStub.restore(); }
});

test('/subscribe — 새 구독 저장 + 환영 푸시 1회(브라우저에서 풀림)', async () => {
  const { post, env, fetchStub, subs } = await setup({ subscribers: 1 });
  try {
    const s = subs[0];
    const res = await post('/subscribe', {
      subscription: { endpoint: s.endpoint, keys: s.keys },
      prefs: { myListing: true, myClosing: false, allListing: false },
      watched: ['deseutinpawo', '../bad', 'deseutinpawo'],
      sendWelcome: true
    });
    const body = await res.json();
    assert.equal(res.status, 200);
    assert.equal(body.ok, true);
    assert.equal(body.isNew, true);
    assert.equal(body.watched, 1, '중복·잘못된 slug 는 걸러진다');
    assert.equal(body.welcome.sent, true);

    const row = env.DB.rows.get(s.endpoint);
    assert.equal(row.pref_my_listing, 1);
    assert.equal(row.pref_my_closing, 0);
    assert.equal(row.pref_all_listing, 0);
    assert.equal(row.watched, JSON.stringify(['deseutinpawo']));

    assert.equal(fetchStub.calls.length, 1);
    const push = await browserDecrypt(s, fetchStub.calls[0].init.body);
    assert.equal(push.json.title, '마이돈 공모주 알림이 켜졌어요!');
  } finally { fetchStub.restore(); }
});

test('/subscribe — 재구독은 새 행 없이 prefs·watched 만 갱신하고 환영 푸시를 다시 보내지 않는다', async () => {
  const { post, env, fetchStub, subs } = await setup({ subscribers: 1 });
  try {
    const s = subs[0];
    await post('/subscribe', { subscription: { endpoint: s.endpoint, keys: s.keys }, sendWelcome: true });
    const second = await post('/subscribe', {
      subscription: { endpoint: s.endpoint, keys: s.keys },
      prefs: { allListing: true },
      watched: ['emdieseukoria'],
      sendWelcome: true
    });
    const body = await second.json();
    assert.equal(body.isNew, false);
    assert.equal(body.welcome, null);
    assert.equal(env.DB.rows.size, 1);
    const row = env.DB.rows.get(s.endpoint);
    assert.equal(row.pref_all_listing, 1);
    assert.equal(row.watched, JSON.stringify(['emdieseukoria']));
    assert.equal(fetchStub.calls.length, 1, '첫 구독의 환영 푸시만');
  } finally { fetchStub.restore(); }
});

test('/subscribe — http·모르는 푸시 호스트·키 누락을 거절한다', async () => {
  const { post, fetchStub, subs } = await setup({ subscribers: 1 });
  try {
    const s = subs[0];
    const http = await post('/subscribe', { subscription: { endpoint: s.endpoint.replace('https:', 'http:'), keys: s.keys } });
    assert.equal(http.status, 400);
    const badHost = await post('/subscribe', { subscription: { endpoint: 'https://evil.example/push', keys: s.keys } });
    assert.equal(badHost.status, 400);
    const noKeys = await post('/subscribe', { subscription: { endpoint: s.endpoint } });
    assert.equal(noKeys.status, 400);
    const notJson = await post('/subscribe', {});
    // {} 는 키가 없어 400
    assert.equal(notJson.status, 400);
    assert.equal(fetchStub.calls.length, 0);
  } finally { fetchStub.restore(); }
});

test('/send — Bearer 키가 없으면 401', async () => {
  const { post, fetchStub } = await setup();
  try {
    const res = await post('/send', { kind: 'listing', items: LISTING_ITEMS });
    assert.equal(res.status, 401);
    const wrong = await post('/send', { kind: 'listing', items: LISTING_ITEMS }, { Authorization: 'Bearer nope' });
    assert.equal(wrong.status, 401);
    assert.equal(fetchStub.calls.length, 0);
  } finally { fetchStub.restore(); }
});

test('/send listing — 내 청약 구독은 개인 알림, 전체 구독은 전체 알림, 나머지는 건너뛴다', async () => {
  const { post, fetchStub, subs } = await setup({ subscribers: 3 });
  const [mine, all, none] = subs;
  try {
    await post('/subscribe', {
      subscription: { endpoint: mine.endpoint, keys: mine.keys },
      watched: ['deseutinpawo'], prefs: { myListing: true, myClosing: true, allListing: false }
    });
    await post('/subscribe', {
      subscription: { endpoint: all.endpoint, keys: all.keys },
      watched: [], prefs: { myListing: true, myClosing: true, allListing: true }
    });
    await post('/subscribe', {
      subscription: { endpoint: none.endpoint, keys: none.keys },
      watched: ['not-today'], prefs: { myListing: true, myClosing: true, allListing: false }
    });
    fetchStub.calls.length = 0;

    const res = await post('/send',
      { kind: 'listing', date: '2026-12-22', items: LISTING_ITEMS },
      { Authorization: 'Bearer test-key' });
    const body = await res.json();
    assert.equal(res.status, 200);
    assert.equal(body.targets, 2);
    assert.equal(body.sent, 2);
    assert.equal(body.failed, 0);
    assert.equal(fetchStub.calls.length, 2);

    const personalCall = fetchStub.calls.find(c => c.url === mine.endpoint);
    const allCall = fetchStub.calls.find(c => c.url === all.endpoint);
    assert.ok(personalCall && allCall);
    assert.equal(fetchStub.calls.find(c => c.url === none.endpoint), undefined);

    const personal = (await browserDecrypt(mine, personalCall.init.body)).json;
    assert.equal(personal.title, '🔔 내 청약 종목 상장일이에요');
    assert.match(personal.body, /데스틴파워/);
    assert.match(personal.body, /08:40/);
    assert.equal(personal.url, '/ipo/deseutinpawo/');
    assert.equal(personal.tag, 'ipo-listing');

    const allMsg = (await browserDecrypt(all, allCall.init.body)).json;
    assert.match(allMsg.title, /오늘 상장 2종목/);
    assert.match(allMsg.body, /데스틴파워 · 엠디에스코리아/);
    assert.equal(allMsg.url, '/?tab=today');
  } finally { fetchStub.restore(); }
});

test('/send closing — 마감 리마인드는 체크한 종목에만, 문구에 16:00 마감이 들어간다', async () => {
  const { post, fetchStub, subs } = await setup({ subscribers: 2 });
  const [mine, other] = subs;
  try {
    await post('/subscribe', { subscription: { endpoint: mine.endpoint, keys: mine.keys }, watched: ['deseutinpawo'] });
    await post('/subscribe', {
      subscription: { endpoint: other.endpoint, keys: other.keys },
      watched: [], prefs: { myListing: true, myClosing: true, allListing: true }
    });
    fetchStub.calls.length = 0;

    const res = await post('/send',
      { kind: 'closing', date: '2026-12-14', items: [LISTING_ITEMS[0]] },
      { Authorization: 'Bearer test-key' });
    const body = await res.json();
    assert.equal(body.targets, 1, '전체 종목 구독이라도 마감 알림은 체크 종목에만');
    assert.equal(body.sent, 1);
    const msg = (await browserDecrypt(mine, fetchStub.calls[0].init.body)).json;
    assert.equal(msg.title, '⏰ 오늘 16:00 청약 마감');
    assert.match(msg.body, /16:00까지/);
    assert.equal(msg.url, '/ipo/deseutinpawo/');
  } finally { fetchStub.restore(); }
});

test('/send — 410/404 구독은 그 행을 지우고 removed 로 센다', async () => {
  let goneEndpoint = '';
  const { post, env, fetchStub, subs } = await setup({
    subscribers: 2,
    pushHandler: (url) => url === goneEndpoint
      ? new Response('gone', { status: 410 })
      : new Response('', { status: 201 })
  });
  goneEndpoint = subs[1].endpoint;
  try {
    for (const s of subs) {
      await post('/subscribe', { subscription: { endpoint: s.endpoint, keys: s.keys }, watched: ['deseutinpawo'] });
    }
    fetchStub.calls.length = 0;
    const res = await post('/send', { kind: 'listing', items: [LISTING_ITEMS[0]] }, { Authorization: 'Bearer test-key' });
    const body = await res.json();
    assert.equal(body.sent, 1);
    assert.equal(body.failed, 1);
    assert.equal(body.removed, 1);
    assert.equal(env.DB.rows.has(subs[1].endpoint), false);
    assert.equal(env.DB.rows.has(subs[0].endpoint), true);
  } finally { fetchStub.restore(); }
});

test('/send dryRun — 실제로 보내지 않고 대상·문구만 돌려준다', async () => {
  const { post, fetchStub, subs } = await setup({ subscribers: 1 });
  try {
    const s = subs[0];
    await post('/subscribe', { subscription: { endpoint: s.endpoint, keys: s.keys }, watched: ['deseutinpawo'] });
    fetchStub.calls.length = 0;
    const res = await post('/send', { kind: 'listing', items: [LISTING_ITEMS[0]], dryRun: true }, { Authorization: 'Bearer test-key' });
    const body = await res.json();
    assert.equal(body.dryRun, true);
    assert.equal(body.targets, 1);
    assert.equal(body.sample[0].endpointHost, 'fcm.googleapis.com');
    assert.equal(fetchStub.calls.length, 0);
  } finally { fetchStub.restore(); }
});

test('/send — 오늘 종목이 없으면 발송 없이 0건으로 답한다', async () => {
  const { post, fetchStub } = await setup({ subscribers: 1 });
  try {
    const res = await post('/send', { kind: 'closing', items: [] }, { Authorization: 'Bearer test-key' });
    const body = await res.json();
    assert.equal(body.total, 0);
    assert.equal(fetchStub.calls.length, 0);
  } finally { fetchStub.restore(); }
});

test('/send test — 준 payload 를 모든 구독에 보낸다(배포 후 확인용)', async () => {
  const { post, fetchStub, subs } = await setup({ subscribers: 2 });
  try {
    for (const s of subs) {
      await post('/subscribe', { subscription: { endpoint: s.endpoint, keys: s.keys }, watched: [] });
    }
    fetchStub.calls.length = 0;
    const payload = { title: '확인', body: '테스트 발송', url: '/' };
    const res = await post('/send', { kind: 'test', payload }, { Authorization: 'Bearer test-key' });
    const body = await res.json();
    assert.equal(body.targets, 2);
    assert.equal(fetchStub.calls.length, 2);
    const msg = (await browserDecrypt(subs[0], fetchStub.calls[0].init.body)).json;
    assert.deepEqual(msg, payload);
  } finally { fetchStub.restore(); }
});

test('/unsubscribe — 그 endpoint 행만 지운다', async () => {
  const { post, env, fetchStub, subs } = await setup({ subscribers: 2 });
  try {
    for (const s of subs) {
      await post('/subscribe', { subscription: { endpoint: s.endpoint, keys: s.keys }, watched: [] });
    }
    const res = await post('/unsubscribe', { subscription: { endpoint: subs[0].endpoint } });
    assert.equal(res.status, 200);
    assert.equal(env.DB.rows.has(subs[0].endpoint), false);
    assert.equal(env.DB.rows.has(subs[1].endpoint), true);
    const bad = await post('/unsubscribe', {});
    assert.equal(bad.status, 400);
  } finally { fetchStub.restore(); }
});

/* ── 스레드 토큰 ─────────────────────────── */
const AUTH = { 'Authorization': 'Bearer test-key' };
const TOKEN = 'THQWxyzLongLivedAccessToken1234567890';

test('/threads/token — Bearer 키가 없으면 401 (읽기·쓰기 모두)', async () => {
  const { call, post, fetchStub } = await setup();
  try {
    const read = await call('/threads/token');
    assert.equal(read.status, 401);
    const write = await post('/threads/token', { user_id: '12345', access_token: TOKEN });
    assert.equal(write.status, 401);
  } finally { fetchStub.restore(); }
});

test('/threads/token — 토큰이 없으면 configured:false 로 답한다', async () => {
  const { call, fetchStub } = await setup();
  try {
    const res = await call('/threads/token', { headers: AUTH });
    const body = await res.json();
    assert.equal(res.status, 200);
    assert.equal(body.ok, true);
    assert.equal(body.configured, false);
  } finally { fetchStub.restore(); }
});

test('/threads/token — 저장한 토큰을 그대로 돌려주고, 다시 저장하면 갱신된다', async () => {
  const { call, post, env, fetchStub } = await setup();
  try {
    const saved = await post('/threads/token', {
      user_id: '17841400000', access_token: TOKEN, refreshed_at: '2026-12-12T08:30:00+09:00'
    }, AUTH);
    assert.equal(saved.status, 200);
    assert.equal(env.DB.threads.access_token, TOKEN);

    let body = await (await call('/threads/token', { headers: AUTH })).json();
    assert.equal(body.configured, true);
    assert.equal(body.user_id, '17841400000');
    assert.equal(body.access_token, TOKEN);
    assert.equal(body.refreshed_at, '2026-12-12T08:30:00+09:00');

    const next = 'NEWTokenAfterRefresh0987654321abcd';
    const again = await post('/threads/token', {
      user_id: '17841400000', access_token: next, refreshed_at: '2026-12-19T08:30:00+09:00'
    }, AUTH);
    assert.equal(again.status, 200);
    body = await (await call('/threads/token', { headers: AUTH })).json();
    assert.equal(body.access_token, next, '한 행을 갱신한다(새 행을 만들지 않는다)');
    assert.equal(body.refreshed_at, '2026-12-19T08:30:00+09:00');
  } finally { fetchStub.restore(); }
});

test('/threads/token — 숫자가 아닌 user_id·짧은 토큰·잘못된 날짜는 400', async () => {
  const { call, post, env, fetchStub } = await setup();
  try {
    const noUser = await post('/threads/token', { access_token: TOKEN }, AUTH);
    assert.equal(noUser.status, 400);
    const badUser = await post('/threads/token', { user_id: 'abc', access_token: TOKEN }, AUTH);
    assert.equal(badUser.status, 400);
    const shortToken = await post('/threads/token', { user_id: '12345', access_token: 'short' }, AUTH);
    assert.equal(shortToken.status, 400);
    const badDate = await post('/threads/token', {
      user_id: '12345', access_token: TOKEN, refreshed_at: '어제'
    }, AUTH);
    assert.equal(badDate.status, 400);
    assert.equal(env.DB.threads, null, '거절하면 아무것도 저장하지 않는다');
  } finally { fetchStub.restore(); }
});

test('/threads/token — GET 은 원래 /health·/send 동작을 건드리지 않는다', async () => {
  const { call, fetchStub } = await setup();
  try {
    assert.equal((await call('/health')).status, 200);
    assert.equal((await call('/threads/token/extra', { headers: AUTH })).status, 404);
  } finally { fetchStub.restore(); }
});

test('알 수 없는 경로는 404', async () => {
  const { call, fetchStub } = await setup();
  try {
    const res = await call('/nope');
    assert.equal(res.status, 404);
  } finally { fetchStub.restore(); }
});
