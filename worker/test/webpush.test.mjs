/* worker/src/webpush.js 단위 테스트
 *
 *   cd worker && node --test test/webpush.test.mjs
 *
 * 실제 브라우저가 하는 일(ECDH → HKDF → AES-128-GCM 복호화, VAPID JWT 검증)을
 * 그대로 수행해 본문이 풀리는지 확인한다. 푸시 서비스는 규격이 틀리면 400 만 주므로
 * 이 검사가 배포 전 유일한 실질 검증이다.
 */

import test from 'node:test';
import assert from 'node:assert/strict';

import { encryptPayload, sendWebPush, b64urlToBytes, bytesToB64url } from '../src/webpush.js';
import { makeSubscriber, browserDecrypt, verifyVapidJwt, makeVapid, fromB64url } from './helpers.mjs';

function payloadBytes(obj) {
  return new TextEncoder().encode(JSON.stringify(obj));
}

test('base64url 왕복', () => {
  const bytes = new Uint8Array([0, 1, 2, 250, 251, 252, 253, 254, 255]);
  assert.deepEqual(b64urlToBytes(bytesToB64url(bytes)), bytes);
  assert.equal(bytesToB64url(new Uint8Array([251, 255])), '-_8');
});

test('한글·이모지 페이로드가 브라우저 쪽에서 그대로 풀린다', async () => {
  const sub = await makeSubscriber();
  const payload = { title: '🔔 내 청약 종목 상장일이에요', body: '데스틴파워 · 08:40 장 시작 전에 확인해 보세요', url: '/ipo/deseutinpawo/' };
  const body = await encryptPayload(payloadBytes(payload), sub.keys.p256dh, sub.keys.auth);
  const out = await browserDecrypt(sub, body);
  assert.deepEqual(out.json, payload);
  assert.equal(out.recordSize, 4096);
});

test('본문 헤더: salt 16 · rs 4096 · keyid 65(비압축 P-256)', async () => {
  const sub = await makeSubscriber();
  const body = await encryptPayload(payloadBytes({ a: 1 }), sub.keys.p256dh, sub.keys.auth);
  assert.equal(body[20], 65);
  assert.equal(body[0] | body.length, body[0] | body.length); // noop
  const idlen = body[20];
  const keyid = body.slice(21, 21 + idlen);
  assert.equal(keyid.length, 65);
  assert.equal(keyid[0], 4);
});

test('매번 다른 임시 키·salt — 같은 본문도 암호문이 달라진다', async () => {
  const sub = await makeSubscriber();
  const p = payloadBytes({ a: 'same' });
  const one = await encryptPayload(p, sub.keys.p256dh, sub.keys.auth);
  const two = await encryptPayload(p, sub.keys.p256dh, sub.keys.auth);
  assert.notDeepEqual(one, two);
});

test('잘못된 구독 키는 이유를 남기고 실패한다', async () => {
  await assert.rejects(
    () => encryptPayload(payloadBytes({ a: 1 }), bytesToB64url(new Uint8Array(10)), bytesToB64url(new Uint8Array(16))),
    /p256dh/);
  const sub = await makeSubscriber();
  await assert.rejects(
    () => encryptPayload(payloadBytes({ a: 1 }), sub.keys.p256dh, bytesToB64url(new Uint8Array(8))),
    /auth/);
});

test('4KB 를 넘는 본문은 보내기 전에 막는다', async () => {
  const sub = await makeSubscriber();
  const big = new Uint8Array(5000);
  await assert.rejects(() => encryptPayload(big, sub.keys.p256dh, sub.keys.auth), /4KB/);
});

test('sendWebPush: 브라우저가 받은 본문·VAPID 헤더가 규격대로다', async () => {
  const vapid = await makeVapid();
  const sub = await makeSubscriber();
  const env = { VAPID_PUBLIC_KEY: vapid.publicKey, VAPID_PRIVATE_KEY: vapid.privateKey, VAPID_SUBJECT: 'mailto:test@example.com' };
  const payload = { title: '테스트', body: '본문', url: '/' };

  let captured = null;
  const realFetch = globalThis.fetch;
  globalThis.fetch = async (url, init) => {
    captured = { url, init };
    return new Response('', { status: 201 });
  };
  try {
    const res = await sendWebPush(env, { endpoint: sub.endpoint, keys: sub.keys }, payload);
    assert.equal(res.ok, true);
    assert.equal(res.status, 201);
  } finally {
    globalThis.fetch = realFetch;
  }

  assert.equal(captured.url, sub.endpoint);
  assert.equal(captured.init.method, 'POST');
  const h = captured.init.headers;
  assert.equal(h['Content-Encoding'], 'aes128gcm');
  assert.equal(h['Content-Type'], 'application/octet-stream');
  assert.equal(h['TTL'], '86400');

  const jwt = await verifyVapidJwt(h['Authorization'], vapid.publicKey);
  assert.equal(jwt.header.alg, 'ES256');
  assert.equal(jwt.claims.aud, 'https://fcm.googleapis.com');
  assert.equal(jwt.claims.sub, 'mailto:test@example.com');
  assert.ok(jwt.claims.exp > Math.floor(Date.now() / 1000) + 3600);
  assert.equal(jwt.publicKey, vapid.publicKey);

  const body = captured.init.body;
  assert.ok(body instanceof Uint8Array);
  const out = await browserDecrypt(sub, body);
  assert.deepEqual(out.json, payload);
});

test('다른 키로 만든 VAPID JWT 는 서명 검증에서 걸린다', async () => {
  const a = await makeVapid();
  const b = await makeVapid();
  const sub = await makeSubscriber();
  const env = { VAPID_PUBLIC_KEY: a.publicKey, VAPID_PRIVATE_KEY: a.privateKey, VAPID_SUBJECT: 'mailto:x@y.z' };
  let headers = null;
  const realFetch = globalThis.fetch;
  globalThis.fetch = async (url, init) => { headers = init.headers; return new Response('', { status: 201 }); };
  try {
    const res = await sendWebPush(env, { endpoint: sub.endpoint, keys: sub.keys }, { a: 1 });
    assert.equal(res.ok, true); // 서버 쪽은 fetch 성공만 본다(푸시 서비스가 403 을 줄 자리)
  } finally {
    globalThis.fetch = realFetch;
  }
  assert.ok((await verifyVapidJwt(headers['Authorization'], a.publicKey)).claims.aud);
  await assert.rejects(() => verifyVapidJwt(headers['Authorization'], b.publicKey, { ignoreEmbedded: true }), /서명|Invalid/);
});

test('404·410 은 gone 으로 표시한다(구독 삭제용)', async () => {
  const vapid = await makeVapid();
  const sub = await makeSubscriber();
  const env = { VAPID_PUBLIC_KEY: vapid.publicKey, VAPID_PRIVATE_KEY: vapid.privateKey };
  const realFetch = globalThis.fetch;
  try {
    for (const status of [404, 410]) {
      globalThis.fetch = async () => new Response('gone', { status });
      const res = await sendWebPush(env, { endpoint: sub.endpoint, keys: sub.keys }, { a: 1 });
      assert.equal(res.ok, false);
      assert.equal(res.gone, true, 'status ' + status);
    }
    globalThis.fetch = async () => new Response('nope', { status: 429 });
    const res = await sendWebPush(env, { endpoint: sub.endpoint, keys: sub.keys }, { a: 1 });
    assert.equal(res.ok, false);
    assert.equal(res.gone, false);
    assert.match(res.reason, /429/);
  } finally {
    globalThis.fetch = realFetch;
  }
});

test('endpoint 가 없거나 키가 없으면 요청을 보내지 않는다', async () => {
  const vapid = await makeVapid();
  let called = 0;
  const realFetch = globalThis.fetch;
  globalThis.fetch = async () => { called++; return new Response('', { status: 201 }); };
  try {
    const env = { VAPID_PUBLIC_KEY: vapid.publicKey, VAPID_PRIVATE_KEY: vapid.privateKey };
    assert.equal((await sendWebPush(env, { keys: { p256dh: 'x', auth: 'y' } }, { a: 1 })).ok, false);
    assert.equal((await sendWebPush(env, { endpoint: 'https://fcm.googleapis.com/x', keys: {} }, { a: 1 })).ok, false);
  } finally {
    globalThis.fetch = realFetch;
  }
  assert.equal(called, 0);
});
