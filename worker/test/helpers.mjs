/* 테스트 도우미 — '브라우저 역할'로 푸시 본문을 실제 복호화한다.
 *
 * worker/src/webpush.js 가 만든 aes128gcm 본문을, 구독자의 개인키(p256dh 의 짝)와
 * auth 시크릿만으로 풀어 본다. 이게 풀리면 크롬·사파리도 같은 규격으로 풀 수 있다.
 */

import { webcrypto as crypto } from 'node:crypto';

export function b64url(bytes) {
  return Buffer.from(bytes).toString('base64')
    .replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');
}

export function fromB64url(s) {
  var t = String(s).replace(/-/g, '+').replace(/_/g, '/');
  while (t.length % 4) t += '=';
  return new Uint8Array(Buffer.from(t, 'base64'));
}

function concat() {
  var parts = Array.prototype.slice.call(arguments);
  var len = parts.reduce(function (n, p) { return n + p.length; }, 0);
  var out = new Uint8Array(len);
  var at = 0;
  parts.forEach(function (p) { out.set(p, at); at += p.length; });
  return out;
}

async function hmac(key, data) {
  var k = await crypto.subtle.importKey('raw', key, { name: 'HMAC', hash: 'SHA-256' }, false, ['sign']);
  return new Uint8Array(await crypto.subtle.sign('HMAC', k, data));
}

async function hkdfExpand(prk, info, length) {
  var t = new Uint8Array(0);
  var out = new Uint8Array(0);
  for (var i = 1; out.length < length; i++) {
    t = await hmac(prk, concat(t, info, new Uint8Array([i])));
    out = concat(out, t);
  }
  return out.slice(0, length);
}

/* 구독 하나(브라우저 상태)를 만든다 — PushSubscription 의 p256dh·auth 와 같은 값. */
export async function makeSubscriber() {
  var pair = await crypto.subtle.generateKey({ name: 'ECDH', namedCurve: 'P-256' }, true, ['deriveBits']);
  var pub = new Uint8Array(await crypto.subtle.exportKey('raw', pair.publicKey));
  var auth = crypto.getRandomValues(new Uint8Array(16));
  return {
    endpoint: 'https://fcm.googleapis.com/fcm/send/test-' + b64url(auth),
    keys: { p256dh: b64url(pub), auth: b64url(auth) },
    _private: pair.privateKey,
    _pub: pub,
    _auth: auth
  };
}

export async function browserDecrypt(subscriber, body) {
  var bytes = body instanceof Uint8Array ? body : new Uint8Array(body);
  var salt = bytes.slice(0, 16);
  var view = new DataView(bytes.buffer, bytes.byteOffset);
  var rs = view.getUint32(16);
  var idlen = bytes[20];
  var keyid = bytes.slice(21, 21 + idlen);
  var header = bytes.slice(0, 21 + idlen);
  var cipher = bytes.slice(21 + idlen);

  var asKey = await crypto.subtle.importKey('raw', keyid, { name: 'ECDH', namedCurve: 'P-256' }, false, []);
  var ecdh = new Uint8Array(await crypto.subtle.deriveBits(
    { name: 'ECDH', public: asKey }, subscriber._private, 256));

  var prkKey = await hmac(subscriber._auth, ecdh);
  var keyInfo = concat(
    new TextEncoder().encode('WebPush: info'), new Uint8Array([0]), subscriber._pub, keyid);
  var ikm = await hkdfExpand(prkKey, keyInfo, 32);

  var prk = await hmac(salt, ikm);
  var cek = await hkdfExpand(prk, concat(new TextEncoder().encode('Content-Encoding: aes128gcm'), new Uint8Array([0])), 16);
  var nonce = await hkdfExpand(prk, concat(new TextEncoder().encode('Content-Encoding: nonce'), new Uint8Array([0])), 12);

  var cekKey = await crypto.subtle.importKey('raw', cek, { name: 'AES-GCM' }, false, ['decrypt']);
  var plain = new Uint8Array(await crypto.subtle.decrypt(
    { name: 'AES-GCM', iv: nonce, additionalData: header, tagLength: 128 }, cekKey, cipher));

  /* 마지막 레코드 구분자 0x02 와 0 패딩 제거 */
  var end = plain.length;
  while (end > 0 && plain[end - 1] === 0) end--;
  if (end > 0 && plain[end - 1] === 2) end--;
  return { json: JSON.parse(new TextDecoder().decode(plain.slice(0, end))), recordSize: rs };
}

/* VAPID JWT 검증 — 헤더의 t= 서명을 공개키로 확인하고 aud·exp·sub 를 꺼낸다. */
export async function verifyVapidJwt(authHeader, publicB64url, opts) {
  var m = String(authHeader || '').match(/^vapid\s+t=([^,\s]+)\s*,\s*k=([^,\s]+)$/i);
  if (!m) throw new Error('Authorization 헤더가 vapid t=…, k=… 형식이 아닙니다: ' + authHeader);
  var token = m[1];
  var parts = token.split('.');
  if (parts.length !== 3) throw new Error('JWT 가 3부분이 아닙니다');
  var header = JSON.parse(Buffer.from(fromB64url(parts[0])).toString('utf8'));
  var claims = JSON.parse(Buffer.from(fromB64url(parts[1])).toString('utf8'));
  var sig = fromB64url(parts[2]);
  if (sig.length !== 64) throw new Error('ES256 서명은 64바이트여야 합니다: ' + sig.length);

  var pub = fromB64url((opts && opts.ignoreEmbedded) ? publicB64url : (m[2] || publicB64url));
  var key = await crypto.subtle.importKey(
    'raw', pub, { name: 'ECDSA', namedCurve: 'P-256' }, false, ['verify']);
  var ok = await crypto.subtle.verify(
    { name: 'ECDSA', hash: 'SHA-256' }, key, sig,
    new TextEncoder().encode(parts[0] + '.' + parts[1]));
  if (!ok) throw new Error('VAPID JWT 서명이 맞지 않습니다');
  return { header: header, claims: claims, publicKey: b64url(pub) };
}

/* 서버용 ECDSA 키 쌍(VAPID) */
export async function makeVapid() {
  var pair = await crypto.subtle.generateKey({ name: 'ECDSA', namedCurve: 'P-256' }, true, ['sign', 'verify']);
  var pub = new Uint8Array(await crypto.subtle.exportKey('raw', pair.publicKey));
  var jwk = await crypto.subtle.exportKey('jwk', pair.privateKey);
  return { publicKey: b64url(pub), privateKey: jwk.d };
}
