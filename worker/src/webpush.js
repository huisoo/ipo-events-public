/* 마이돈 공모주 — Web Push (RFC 8030) 발송 모듈
 *
 * Cloudflare Workers 런타임에는 Node 의 `web-push`·`crypto` 모듈이 없다.
 * 그래서 표준 Web Crypto(SubtleCrypto)만으로 아래 두 가지를 직접 구현한다.
 *
 *   1) VAPID (RFC 8292) — ES256 JWT 를 Authorization 헤더로 붙인다.
 *   2) 페이로드 암호화 (RFC 8291 + RFC 8188 aes128gcm) — 브라우저가 만든
 *      구독(p256dh·auth)으로만 풀 수 있는 한 덩어리로 만든다.
 *
 * 푸시 서비스(구글 FCM·애플·모질라)는 이 두 가지가 규격대로 맞지 않으면
 * 400/403 만 돌려주고 이유를 알려 주지 않는다. 그래서 암호화 부분은
 * worker/test/webpush.test.mjs 에서 '브라우저 역할'로 실제 복호화해 검증한다.
 */

/* ── base64url ───────────────────────────── */
export function b64urlToBytes(s) {
  var t = String(s == null ? '' : s).replace(/-/g, '+').replace(/_/g, '/').replace(/\s+/g, '');
  while (t.length % 4) t += '=';
  var raw = atob(t);
  var out = new Uint8Array(raw.length);
  for (var i = 0; i < raw.length; i++) out[i] = raw.charCodeAt(i);
  return out;
}

export function bytesToB64url(bytes) {
  var s = '';
  for (var i = 0; i < bytes.length; i++) s += String.fromCharCode(bytes[i]);
  return btoa(s).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');
}

function concat() {
  var parts = Array.prototype.slice.call(arguments);
  var len = parts.reduce(function (n, p) { return n + p.length; }, 0);
  var out = new Uint8Array(len);
  var at = 0;
  parts.forEach(function (p) { out.set(p, at); at += p.length; });
  return out;
}

function utf8(s) { return new TextEncoder().encode(s); }

/* ── HMAC-SHA256 · HKDF ──────────────────── */
async function hmac(keyBytes, dataBytes) {
  var key = await crypto.subtle.importKey(
    'raw', keyBytes, { name: 'HMAC', hash: 'SHA-256' }, false, ['sign']);
  return new Uint8Array(await crypto.subtle.sign('HMAC', key, dataBytes));
}

/* HKDF-Expand (RFC 5869) — 길이가 32바이트 이하일 때 한 블록이면 충분하다.
 * Web Crypto 에는 HKDF 가 있지만, Workers·Node 양쪽에서 같은 코드로 돌리기 위해 직접 쓴다. */
async function hkdfExpand(prk, info, length) {
  var t = new Uint8Array(0);
  var out = new Uint8Array(0);
  for (var i = 1; out.length < length; i++) {
    t = await hmac(prk, concat(t, info, new Uint8Array([i])));
    out = concat(out, t);
  }
  return out.slice(0, length);
}

/* ── VAPID ───────────────────────────────── */
/* VAPID 비밀키는 32바이트 d 만 저장한다(비밀키 저장소에 넣기 좋게).
 * ES256 서명에는 JWK 의 x·y 도 필요한데, 공개키(65바이트 비압축점)에서 그대로 꺼내 쓴다. */
async function importVapidPrivate(privateB64url, publicB64url) {
  var pub = b64urlToBytes(publicB64url);
  if (pub.length !== 65 || pub[0] !== 4) {
    throw new Error('VAPID_PUBLIC_KEY 는 65바이트 비압축 P-256 점이어야 합니다');
  }
  var jwk = {
    kty: 'EC',
    crv: 'P-256',
    d: bytesToB64url(b64urlToBytes(privateB64url)),
    x: bytesToB64url(pub.slice(1, 33)),
    y: bytesToB64url(pub.slice(33, 65)),
    ext: true
  };
  return crypto.subtle.importKey(
    'jwk', jwk, { name: 'ECDSA', namedCurve: 'P-256' }, false, ['sign']);
}

/* aud 는 구독 endpoint 의 origin — 푸시 서비스가 자기 주소로 확인한다. */
function endpointOrigin(endpoint) {
  return new URL(endpoint).origin;
}

async function vapidHeaders(env, endpoint, extra) {
  var privateKey = await importVapidPrivate(env.VAPID_PRIVATE_KEY, env.VAPID_PUBLIC_KEY);
  var header = bytesToB64url(utf8(JSON.stringify({ typ: 'JWT', alg: 'ES256' })));
  var claims = bytesToB64url(utf8(JSON.stringify({
    aud: endpointOrigin(endpoint),
    exp: Math.floor(Date.now() / 1000) + 12 * 60 * 60,
    sub: env.VAPID_SUBJECT || 'mailto:huiwater@gmail.com'
  })));
  var signingInput = header + '.' + claims;
  var sig = new Uint8Array(await crypto.subtle.sign(
    { name: 'ECDSA', hash: 'SHA-256' }, privateKey, utf8(signingInput)));
  return Object.assign({
    'Authorization': 'vapid t=' + header + '.' + claims + '.' + bytesToB64url(sig) +
      ', k=' + env.VAPID_PUBLIC_KEY,
    'TTL': '86400',
    'Content-Encoding': 'aes128gcm',
    'Content-Type': 'application/octet-stream'
  }, extra || {});
}

/* ── 페이로드 암호화 (RFC 8291 / RFC 8188 aes128gcm) ───── */
export async function encryptPayload(payloadBytes, uaPublicB64url, authB64url) {
  var uaPublic = b64urlToBytes(uaPublicB64url);
  var authSecret = b64urlToBytes(authB64url);
  if (uaPublic.length !== 65 || uaPublic[0] !== 4) {
    throw new Error('구독 p256dh 키가 올바른 P-256 점이 아닙니다');
  }
  if (authSecret.length !== 16) {
    throw new Error('구독 auth 시크릿은 16바이트여야 합니다');
  }

  /* 서버 임시 ECDH 키 — 구독 1건마다 새로 만든다(키 재사용 금지) */
  var eph = await crypto.subtle.generateKey(
    { name: 'ECDH', namedCurve: 'P-256' }, true, ['deriveBits']);
  var asPublic = new Uint8Array(await crypto.subtle.exportKey('raw', eph.publicKey));
  var uaKey = await crypto.subtle.importKey(
    'raw', uaPublic, { name: 'ECDH', namedCurve: 'P-256' }, false, []);
  var ecdhSecret = new Uint8Array(await crypto.subtle.deriveBits(
    { name: 'ECDH', public: uaKey }, eph.privateKey, 256));

  /* IKM = HKDF(salt=auth, ikm=ecdh, info="WebPush: info\0"·ua·as, L=32) */
  var prkKey = await hmac(authSecret, ecdhSecret);
  var keyInfo = concat(utf8('WebPush: info'), new Uint8Array([0]), uaPublic, asPublic);
  var ikm = await hkdfExpand(prkKey, keyInfo, 32);

  /* aes128gcm 헤더: salt(16) · rs(4, 4096) · idlen(1) · keyid(공개키 65) */
  var salt = crypto.getRandomValues(new Uint8Array(16));
  var header = new Uint8Array(16 + 4 + 1 + 65);
  header.set(salt, 0);
  new DataView(header.buffer).setUint32(16, 4096);
  header[20] = 65;
  header.set(asPublic, 21);

  var prk = await hmac(salt, ikm);
  var cek = await hkdfExpand(prk, concat(utf8('Content-Encoding: aes128gcm'), new Uint8Array([0])), 16);
  var nonce = await hkdfExpand(prk, concat(utf8('Content-Encoding: nonce'), new Uint8Array([0])), 12);

  /* 마지막 레코드 표시 0x02 — 패딩은 쓰지 않는다 */
  var record = concat(payloadBytes, new Uint8Array([2]));
  if (record.length > 4096 - 16) throw new Error('푸시 페이로드가 너무 큽니다(4KB 초과)');

  var cekKey = await crypto.subtle.importKey(
    'raw', cek, { name: 'AES-GCM' }, false, ['encrypt']);
  var cipher = new Uint8Array(await crypto.subtle.encrypt(
    { name: 'AES-GCM', iv: nonce, additionalData: header, tagLength: 128 }, cekKey, record));

  return concat(header, cipher);
}

/* ── 발송 ─────────────────────────────────── */
/* payload 는 객체(JSON) 또는 문자열. 반환은 {status, ok, gone, reason}. */
export async function sendWebPush(env, subscription, payload) {
  var endpoint = subscription && subscription.endpoint;
  if (!endpoint) return { ok: false, status: 0, reason: 'no-endpoint' };
  var keys = (subscription && subscription.keys) || {};
  if (!keys.p256dh || !keys.auth) return { ok: false, status: 0, reason: 'no-keys' };

  var body = typeof payload === 'string' ? utf8(payload) : utf8(JSON.stringify(payload));
  var encrypted = await encryptPayload(body, keys.p256dh, keys.auth);
  var headers = await vapidHeaders(env, endpoint);
  headers['Content-Length'] = String(encrypted.length);

  var res;
  try {
    res = await fetch(endpoint, { method: 'POST', headers: headers, body: encrypted });
  } catch (e) {
    return { ok: false, status: 0, reason: 'network: ' + (e && e.message ? e.message : 'fetch failed') };
  }

  if (res.ok) return { ok: true, status: res.status };
  var text = '';
  try { text = (await res.text()).slice(0, 300); } catch (e) { /* noop */ }
  return {
    ok: false,
    status: res.status,
    gone: res.status === 404 || res.status === 410,
    reason: 'HTTP ' + res.status + (text ? ' ' + text : '')
  };
}
