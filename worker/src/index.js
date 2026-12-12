/* 마이돈 공모주 — 웹 푸시 구독·발송 Worker (Cloudflare Workers + D1)
 *
 *   GET  /health          상태·구독 수 확인
 *   POST /subscribe       구독 등록/수정 (prefs · watched · sendWelcome)
 *   POST /unsubscribe     구독 해지
 *   POST /send            Bearer PUSH_API_KEY — GitHub Actions 가 호출
 *   GET  /threads/token   Bearer PUSH_API_KEY — 스레드 토큰 읽기 (scripts/post_threads.py)
 *   POST /threads/token   Bearer PUSH_API_KEY — 스레드 토큰 저장·갱신
 *
 * 설계 원칙
 *   · 로그인 없음: 브라우저가 만든 PushSubscription(endpoint·p256dh·auth)만 저장한다.
 *     개인 식별 정보(이름·전화·이메일)는 받지 않는다.
 *   · 구독 1건 = D1 행 1개. endpoint 가 기본키 역할(UNIQUE).
 *   · 만료된 구독(푸시 서비스가 404/410)은 그 자리에서 지운다.
 *   · 발송 대상은 '체크한 종목(watched) ∩ 오늘 이벤트' 또는 '전체 종목(pref_all_listing)'.
 *     종목 slug 는 사이트의 ipo/{slug}/ 주소와 같은 규칙(scripts/send_push.py 가 만든다).
 */

import { sendWebPush } from './webpush.js';

const JSON_HEADERS = {
  'Content-Type': 'application/json; charset=utf-8',
  'Cache-Control': 'no-store'
};

const DEFAULT_ORIGINS = [
  'https://ipo.mydon.kr',
  'https://ops.mydon.kr',
  'https://mydon-ops.pages.dev',
  'http://localhost:8000',
  'http://127.0.0.1:8000'
];

/* 알려진 푸시 서비스만 endpoint 로 받는다 — 공개 /subscribe 로 임의 주소에
 * POST 를 쏘게 만드는 통로(SSRF)가 되지 않도록. 필요하면 PUSH_HOST_ALLOWLIST 로 늘린다. */
const PUSH_HOST_SUFFIXES = [
  'fcm.googleapis.com',
  'android.googleapis.com',
  'push.services.mozilla.com',
  'push.apple.com',
  'notify.windows.com',
  'notify.windowsphone.com',
  'wns.windows.com'
];

const MAX_WATCHED = 200;
const MAX_ENDPOINT = 2048;
const MAX_THREADS_TOKEN = 2048;
const SEND_CONCURRENCY = 8;
const MAX_FAILS = 10;

function json(data, status, extra) {
  return new Response(JSON.stringify(data), {
    status: status || 200,
    headers: Object.assign({}, JSON_HEADERS, extra || {})
  });
}

function originOf(request) {
  return request.headers.get('Origin') || '';
}

function allowedOrigins(env) {
  var raw = (env && env.ALLOWED_ORIGINS) || '';
  var list = raw.split(',').map(function (s) { return s.trim(); }).filter(Boolean);
  return list.length ? list : DEFAULT_ORIGINS;
}

function corsHeaders(env, request) {
  var origin = originOf(request);
  if (!origin) return {};
  if (allowedOrigins(env).indexOf(origin) < 0) return {};
  return {
    'Access-Control-Allow-Origin': origin,
    'Access-Control-Allow-Methods': 'GET, POST, OPTIONS',
    'Access-Control-Allow-Headers': 'Content-Type, Authorization',
    'Access-Control-Max-Age': '86400',
    'Vary': 'Origin'
  };
}

function nowIso() { return new Date().toISOString(); }

/* ── 입력 검증 ─────────────────────────── */
function cleanText(v, max) {
  var s = String(v == null ? '' : v).trim();
  return s.slice(0, max || 200);
}

function hostAllowed(env, endpoint) {
  var host;
  try { host = new URL(endpoint).hostname.toLowerCase(); } catch (e) { return false; }
  var extra = String((env && env.PUSH_HOST_ALLOWLIST) || '')
    .split(',').map(function (s) { return s.trim().toLowerCase(); }).filter(Boolean);
  var list = PUSH_HOST_SUFFIXES.concat(extra);
  return list.some(function (suffix) {
    return host === suffix || host.endsWith('.' + suffix);
  });
}

function parseSubscription(input) {
  if (!input || typeof input !== 'object') return { error: 'subscription 이 없습니다' };
  var endpoint = cleanText(input.endpoint, MAX_ENDPOINT);
  var keys = input.keys || input;
  var p256dh = cleanText(keys && keys.p256dh, 200);
  var auth = cleanText(keys && keys.auth, 100);
  if (!endpoint) return { error: 'endpoint 가 없습니다' };
  if (endpoint.length > MAX_ENDPOINT) return { error: 'endpoint 가 너무 깁니다' };
  var url;
  try { url = new URL(endpoint); } catch (e) { return { error: 'endpoint 형식이 잘못됐습니다' }; }
  if (url.protocol !== 'https:') return { error: 'endpoint 는 https 여야 합니다' };
  if (!p256dh || !auth) return { error: '구독 키(p256dh·auth)가 없습니다' };
  return { endpoint: endpoint, p256dh: p256dh, auth: auth };
}

function parsePrefs(input) {
  var p = (input && typeof input === 'object') ? input : {};
  return {
    myListing: p.myListing === false ? 0 : 1,      /* 기본 ON */
    myClosing: p.myClosing === false ? 0 : 1,      /* 기본 ON */
    allListing: p.allListing === true ? 1 : 0      /* 기본 OFF */
  };
}

function parseWatched(input) {
  if (!Array.isArray(input)) return [];
  var seen = {};
  var out = [];
  input.forEach(function (v) {
    var slug = cleanText(v, 80).toLowerCase();
    if (!slug || !/^[a-z0-9][a-z0-9-]*$/.test(slug) || seen[slug]) return;
    seen[slug] = 1;
    if (out.length < MAX_WATCHED) out.push(slug);
  });
  return out;
}

function rowPrefs(row) {
  return {
    myListing: !!row.pref_my_listing,
    myClosing: !!row.pref_my_closing,
    allListing: !!row.pref_all_listing
  };
}

function rowSubscription(row) {
  return { endpoint: row.endpoint, keys: { p256dh: row.p256dh, auth: row.auth } };
}

function rowWatched(row) {
  try {
    var arr = JSON.parse(row.watched || '[]');
    return Array.isArray(arr) ? arr : [];
  } catch (e) { return []; }
}

/* ── 알림 문구 ─────────────────────────── */
const ICON = '/icons/icon-192.png';

function namesLine(items, limit) {
  var names = items.map(function (it) { return it.name; });
  if (names.length <= limit) return names.join(' · ');
  return names.slice(0, limit).join(' · ') + ' 외 ' + (names.length - limit);
}

function stockUrl(item) {
  return item && item.slug ? '/ipo/' + encodeURIComponent(item.slug) + '/' : '/?tab=today';
}

function buildListingPush(watchedItems, allItems) {
  var personal = watchedItems.length > 0;
  var items = personal ? watchedItems : allItems;
  var n = items.length;
  var title, body;
  if (personal) {
    title = n === 1 ? '🔔 내 청약 종목 상장일이에요' : '🔔 내 청약 ' + n + '종목 상장일이에요';
    body = namesLine(items, 2) + ' · 08:40 장 시작 전에 확인해 보세요';
  } else {
    title = '🔔 오늘 상장 ' + n + '종목';
    body = namesLine(items, 3) + ' · 08:40 시초가 확인';
  }
  return {
    title: title,
    body: body,
    url: n === 1 ? stockUrl(items[0]) : '/?tab=today',
    tag: 'ipo-listing',
    icon: ICON
  };
}

function buildClosingPush(items) {
  var n = items.length;
  return {
    title: n === 1 ? '⏰ 오늘 16:00 청약 마감' : '⏰ 오늘 ' + n + '종목 청약 마감',
    body: namesLine(items, 2) + ' · 16:00까지 청약하세요',
    url: n === 1 ? stockUrl(items[0]) : '/?tab=schedule',
    tag: 'ipo-closing',
    icon: ICON
  };
}

function welcomePayload() {
  return {
    title: '마이돈 공모주 알림이 켜졌어요!',
    body: '체크한 종목의 상장일 08:40 · 마감일 14:00에 알려드릴게요.',
    url: '/?tab=today',
    tag: 'ipo-welcome',
    icon: ICON
  };
}

/* ── D1 ─────────────────────────────────── */
async function findSub(env, endpoint) {
  return env.DB.prepare('SELECT * FROM subscriptions WHERE endpoint = ?')
    .bind(endpoint).first();
}

async function saveSub(env, parsed, prefs, watched, ua) {
  var existing = await findSub(env, parsed.endpoint);
  var stamp = nowIso();
  if (existing) {
    await env.DB.prepare(
      'UPDATE subscriptions SET p256dh = ?, auth = ?, pref_my_listing = ?, pref_my_closing = ?, ' +
      'pref_all_listing = ?, watched = ?, ua = ?, updated_at = ?, fail_count = 0 WHERE endpoint = ?'
    ).bind(parsed.p256dh, parsed.auth, prefs.myListing, prefs.myClosing, prefs.allListing,
      JSON.stringify(watched), ua || existing.ua || '', stamp, parsed.endpoint).run();
    return { isNew: false, id: existing.id };
  }
  var res = await env.DB.prepare(
    'INSERT INTO subscriptions (endpoint, p256dh, auth, pref_my_listing, pref_my_closing, ' +
    'pref_all_listing, watched, ua, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?)'
  ).bind(parsed.endpoint, parsed.p256dh, parsed.auth, prefs.myListing, prefs.myClosing,
    prefs.allListing, JSON.stringify(watched), ua || '', stamp, stamp).run();
  return { isNew: true, id: res.meta ? res.meta.last_row_id : null };
}

async function deleteSub(env, endpoint) {
  await env.DB.prepare('DELETE FROM subscriptions WHERE endpoint = ?').bind(endpoint).run();
}

async function countSubs(env) {
  var row = await env.DB.prepare('SELECT COUNT(*) AS n FROM subscriptions').first();
  return row ? row.n : 0;
}

async function markFail(env, endpoint, failCount) {
  if (failCount + 1 >= MAX_FAILS) {
    await deleteSub(env, endpoint);
    return true;
  }
  await env.DB.prepare('UPDATE subscriptions SET fail_count = fail_count + 1 WHERE endpoint = ?')
    .bind(endpoint).run();
  return false;
}

async function markSent(env, endpoint) {
  await env.DB.prepare(
    'UPDATE subscriptions SET last_sent_at = ?, fail_count = 0 WHERE endpoint = ?'
  ).bind(nowIso(), endpoint).run();
}

async function inChunks(list, size, fn) {
  var out = [];
  for (var i = 0; i < list.length; i += size) {
    var part = await Promise.all(list.slice(i, i + size).map(fn));
    out = out.concat(part);
  }
  return out;
}

/* ── 핸들러 ─────────────────────────────── */
async function handleHealth(env) {
  var n = await countSubs(env);
  return json({ ok: true, subs: n, time: nowIso() });
}

async function handleSubscribe(env, request) {
  var body;
  try { body = await request.json(); } catch (e) { return json({ ok: false, error: 'JSON 본문이 필요합니다' }, 400); }
  var parsed = parseSubscription(body.subscription || body);
  if (parsed.error) return json({ ok: false, error: parsed.error }, 400);
  if (!hostAllowed(env, parsed.endpoint)) {
    return json({ ok: false, error: '지원하지 않는 푸시 서비스입니다' }, 400);
  }
  var max = Number(env.MAX_SUBS || 0);
  if (max > 0) {
    var n = await countSubs(env);
    var existing = await findSub(env, parsed.endpoint);
    if (!existing && n >= max) return json({ ok: false, error: '구독 한도를 넘었습니다' }, 503);
  }

  var prefs = parsePrefs(body.prefs);
  var watched = parseWatched(body.watched);
  var ua = cleanText(request.headers.get('User-Agent'), 160);
  var saved = await saveSub(env, parsed, prefs, watched, ua);

  var welcome = null;
  if (saved.isNew && body.sendWelcome === true) {
    welcome = await sendWebPush(env, rowSubscription({
      endpoint: parsed.endpoint, p256dh: parsed.p256dh, auth: parsed.auth
    }), welcomePayload());
    if (welcome.ok) await markSent(env, parsed.endpoint);
    else if (welcome.gone) await deleteSub(env, parsed.endpoint);
  }

  return json({
    ok: true,
    isNew: saved.isNew,
    prefs: { myListing: !!prefs.myListing, myClosing: !!prefs.myClosing, allListing: !!prefs.allListing },
    watched: watched.length,
    welcome: welcome ? { sent: !!welcome.ok, status: welcome.status, reason: welcome.reason || null } : null
  });
}

async function handleUnsubscribe(env, request) {
  var body;
  try { body = await request.json(); } catch (e) { return json({ ok: false, error: 'JSON 본문이 필요합니다' }, 400); }
  var endpoint = cleanText((body.subscription && body.subscription.endpoint) || body.endpoint, MAX_ENDPOINT);
  if (!endpoint) return json({ ok: false, error: 'endpoint 가 없습니다' }, 400);
  await env.DB.prepare('DELETE FROM subscriptions WHERE endpoint = ?').bind(endpoint).run();
  return json({ ok: true });
}

function bearerOk(env, request) {
  var key = String(env.PUSH_API_KEY || '');
  if (!key) return false;
  var auth = request.headers.get('Authorization') || '';
  var m = auth.match(/^Bearer\s+(.+)$/i);
  return !!m && m[1].trim() === key;
}

/* ── 스레드(Threads) 토큰 — scripts/post_threads.py 가 읽고 갱신한다 ──
 * 액세스 토큰은 60일짜리 long-lived 하나뿐이라 D1 한 행(id = 1)에만 둔다.
 * 읽기·쓰기 모두 PUSH_API_KEY Bearer 가 있어야 한다(브라우저에는 열지 않는다). */
async function handleGetThreadsToken(env, request) {
  if (!bearerOk(env, request)) return json({ ok: false, error: 'unauthorized' }, 401);
  var row = await env.DB.prepare('SELECT * FROM threads_config WHERE id = 1').first();
  if (!row || !row.access_token) return json({ ok: true, configured: false });
  return json({
    ok: true,
    configured: true,
    user_id: row.user_id || '',
    access_token: row.access_token,
    refreshed_at: row.refreshed_at || ''
  });
}

async function handleSetThreadsToken(env, request) {
  if (!bearerOk(env, request)) return json({ ok: false, error: 'unauthorized' }, 401);
  var body;
  try { body = await request.json(); } catch (e) { return json({ ok: false, error: 'JSON 본문이 필요합니다' }, 400); }

  var rawToken = String((body && body.access_token) || '').trim();
  var userId = cleanText(body && body.user_id, 40);
  var refreshedAt = cleanText(body && body.refreshed_at, 40);
  if (!/^\d{5,30}$/.test(userId)) {
    return json({ ok: false, error: 'user_id 는 스레드 사용자 id(숫자 문자열)여야 합니다' }, 400);
  }
  if (rawToken.length < 20 || rawToken.length > MAX_THREADS_TOKEN) {
    return json({ ok: false, error: 'access_token 이 없거나 너무 깁니다' }, 400);
  }
  if (refreshedAt && isNaN(Date.parse(refreshedAt))) {
    return json({ ok: false, error: 'refreshed_at 은 ISO 8601 날짜여야 합니다' }, 400);
  }
  var stamp = refreshedAt || nowIso();

  var existing = await env.DB.prepare('SELECT * FROM threads_config WHERE id = 1').first();
  if (existing) {
    await env.DB.prepare(
      'UPDATE threads_config SET user_id = ?, access_token = ?, refreshed_at = ? WHERE id = 1'
    ).bind(userId, rawToken, stamp).run();
  } else {
    await env.DB.prepare(
      'INSERT INTO threads_config (id, user_id, access_token, refreshed_at) VALUES (1, ?, ?, ?)'
    ).bind(userId, rawToken, stamp).run();
  }
  return json({ ok: true, configured: true, user_id: userId, refreshed_at: stamp });
}

async function handleSend(env, request) {
  if (!bearerOk(env, request)) return json({ ok: false, error: 'unauthorized' }, 401);
  var body;
  try { body = await request.json(); } catch (e) { return json({ ok: false, error: 'JSON 본문이 필요합니다' }, 400); }

  var kind = String(body.kind || '');
  if (['listing', 'closing', 'test'].indexOf(kind) < 0) {
    return json({ ok: false, error: 'kind 는 listing · closing · test 중 하나입니다' }, 400);
  }

  var items = Array.isArray(body.items) ? body.items.slice(0, 100).map(function (it) {
    return {
      name: cleanText(it && it.name, 60),
      slug: cleanText(it && it.slug, 80).toLowerCase(),
      price: cleanText(it && it.price, 40),
      brokers: cleanText(it && it.brokers, 80)
    };
  }).filter(function (it) { return it.name; }) : [];

  if (kind !== 'test' && !items.length) {
    return json({ ok: true, kind: kind, total: 0, sent: 0, skipped: 0, removed: 0, note: 'item 없음 — 발송하지 않음' });
  }

  var bySlug = {};
  items.forEach(function (it) { if (it.slug) bySlug[it.slug] = it; });

  var all = await env.DB.prepare('SELECT * FROM subscriptions LIMIT 5000').all();
  var rows = (all && all.results) || [];
  var dryRun = body.dryRun === true;
  var targets = [];

  rows.forEach(function (row) {
    var prefs = rowPrefs(row);
    var p;
    if (kind === 'test') {
      p = body.payload || {
        title: '마이돈 공모주 알림 테스트',
        body: '이 알림이 보이면 웹 푸시가 정상 동작해요.',
        url: '/?tab=today',
        tag: 'ipo-test',
        icon: ICON
      };
    } else if (kind === 'listing') {
      if (!prefs.myListing && !prefs.allListing) return;
      var watched = rowWatched(row);
      var mine = watched.map(function (s) { return bySlug[s]; }).filter(Boolean);
      if (mine.length && prefs.myListing) {
        p = buildListingPush(mine, items);
      } else if (prefs.allListing) {
        p = buildListingPush([], items);
      } else {
        return;
      }
    } else {
      if (!prefs.myClosing) return;
      var w = rowWatched(row);
      var mineC = w.map(function (s) { return bySlug[s]; }).filter(Boolean);
      if (!mineC.length) return;
      p = buildClosingPush(mineC);
    }
    targets.push({ row: row, payload: p });
  });

  if (dryRun) {
    return json({
      ok: true,
      dryRun: true,
      kind: kind,
      items: items.length,
      subscribers: rows.length,
      targets: targets.length,
      sample: targets.slice(0, 3).map(function (t) {
        return { endpointHost: new URL(t.row.endpoint).hostname, title: t.payload.title, body: t.payload.body };
      })
    });
  }

  var results = await inChunks(targets, SEND_CONCURRENCY, async function (t) {
    var r = await sendWebPush(env, rowSubscription(t.row), t.payload);
    if (r.ok) {
      await markSent(env, t.row.endpoint);
      return { ok: true, status: r.status };
    }
    if (r.gone) {
      await deleteSub(env, t.row.endpoint);
      return { ok: false, status: r.status, removed: true };
    }
    var removed = await markFail(env, t.row.endpoint, Number(t.row.fail_count) || 0);
    return { ok: false, status: r.status, removed: removed, reason: r.reason };
  });

  return json({
    ok: true,
    kind: kind,
    items: items.length,
    subscribers: rows.length,
    targets: targets.length,
    sent: results.filter(function (r) { return r.ok; }).length,
    failed: results.filter(function (r) { return !r.ok; }).length,
    removed: results.filter(function (r) { return r.removed; }).length,
    errors: results.filter(function (r) { return !r.ok && r.reason; }).slice(0, 5).map(function (r) { return r.reason; })
  });
}

export default {
  async fetch(request, env) {
    var url = new URL(request.url);
    var cors = corsHeaders(env, request);

    if (request.method === 'OPTIONS') {
      if (!cors['Access-Control-Allow-Origin']) return new Response(null, { status: 403 });
      return new Response(null, { status: 204, headers: cors });
    }

    var res;
    try {
      if (url.pathname === '/health' && request.method === 'GET') {
        res = await handleHealth(env);
      } else if (url.pathname === '/subscribe' && request.method === 'POST') {
        res = await handleSubscribe(env, request);
      } else if (url.pathname === '/unsubscribe' && request.method === 'POST') {
        res = await handleUnsubscribe(env, request);
      } else if (url.pathname === '/send' && request.method === 'POST') {
        res = await handleSend(env, request);
      } else if (url.pathname === '/threads/token' && request.method === 'GET') {
        res = await handleGetThreadsToken(env, request);
      } else if (url.pathname === '/threads/token' && request.method === 'POST') {
        res = await handleSetThreadsToken(env, request);
      } else {
        res = json({ ok: false, error: 'not found' }, 404);
      }
    } catch (e) {
      res = json({ ok: false, error: 'server error', detail: String(e && e.message || e).slice(0, 200) }, 500);
    }

    var headers = new Headers(res.headers);
    Object.keys(cors).forEach(function (k) { headers.set(k, cors[k]); });
    return new Response(res.body, { status: res.status, headers: headers });
  }
};
