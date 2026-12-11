#!/usr/bin/env node
/* VAPID 키 쌍 생성 — 웹 푸시 구독 요청에 쓰는 P-256 키.
 *
 *   node worker/scripts/gen-vapid.mjs
 *
 * 출력
 *   VAPID_PUBLIC_KEY  : 공개값. wrangler.toml [vars] 와 app.js PUSH_CONFIG.vapid 에 넣는다.
 *   VAPID_PRIVATE_KEY : 비밀값. `npx wrangler secret put VAPID_PRIVATE_KEY` 로만 넣고
 *                       절대 git 에 커밋하지 않는다(출력물을 파일로 저장할 때는 .gitignore 확인).
 *
 * 같은 키를 계속 써야 기존 구독이 살아 있다. 새로 만들면 앱에서 '알림 끄기 → 켜기'로
 * 다시 구독해야 한다(브라우저는 이전 키로 만든 구독을 새 키로 갱신하지 않는다).
 */

import { webcrypto as crypto } from 'node:crypto';

function b64url(bytes) {
  return Buffer.from(bytes).toString('base64')
    .replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');
}

const pair = await crypto.subtle.generateKey(
  { name: 'ECDSA', namedCurve: 'P-256' }, true, ['sign', 'verify']);

const pub = new Uint8Array(await crypto.subtle.exportKey('raw', pair.publicKey));
const jwk = await crypto.subtle.exportKey('jwk', pair.privateKey);

if (pub.length !== 65 || pub[0] !== 4) {
  console.error('공개키 형식이 예상과 다릅니다(비압축 65바이트여야 함):', pub.length);
  process.exit(1);
}

console.log('# VAPID 키 쌍 (P-256) — 비밀키는 커밋하지 마세요');
console.log('');
console.log('VAPID_PUBLIC_KEY=' + b64url(pub));
console.log('VAPID_PRIVATE_KEY=' + jwk.d);
console.log('');
console.log('# 다음 값들을 등록하세요');
console.log('#   1) worker/wrangler.toml  [vars] VAPID_PUBLIC_KEY = "' + b64url(pub) + '"');
console.log('#   2) app.js  PUSH_CONFIG = { api: ..., vapid: "' + b64url(pub) + '" }');
console.log('#   3) cd worker && npx wrangler secret put VAPID_PRIVATE_KEY');
