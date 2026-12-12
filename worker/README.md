# 마이돈 공모주 — 웹 푸시 Worker

로그인 없이 동작하는 공모주 웹 푸시 구독·발송 서버입니다.
Cloudflare Workers + D1(서버리스 SQLite) 위에서 돌고, Node 전용 라이브러리 없이
표준 Web Crypto 만으로 VAPID(RFC 8292)와 등록 암호화(RFC 8291, `aes128gcm`)를 구현했습니다.

| 경로 | 하는 일 |
|---|---|
| `GET /health` | 상태·현재 구독 수 |
| `POST /subscribe` | 구독 등록/수정 (`subscription`, `prefs`, `watched`, `sendWelcome`) |
| `POST /unsubscribe` | 구독 해지 (그 endpoint 행 삭제) |
| `POST /send` | ⚠️ `Authorization: Bearer PUSH_API_KEY` — GitHub Actions 가 호출 |
| `GET /threads/token` | ⚠️ Bearer — 스레드 토큰 읽기 (`scripts/post_threads.py`) |
| `POST /threads/token` | ⚠️ Bearer — 스레드 토큰 저장·갱신 |

## 구조

```
worker/
  wrangler.toml        배포 설정 (D1 바인딩 · VAPID 공개키 · push.mydon.kr 라우트)
  schema.sql           D1 테이블 (subscriptions 1행 = 구독 1건 · threads_config 1행 = 스레드 토큰)
  src/index.js         라우팅 · CORS · D1 · 발송 대상 선택
  src/webpush.js       VAPID JWT + aes128gcm 암호화 + 푸시 서비스 호출
  scripts/gen-vapid.mjs  VAPID 키 쌍 생성
  test/                node --test (실제 브라우저 역할로 복호화해 검증)
```

## 처음 한 번 배포하기

> 준비: Node 20+, Cloudflare 계정(mydon.kr 존), `wrangler` 로그인.
> 비밀값은 **절대 git 에 커밋하지 않습니다** — `wrangler secret put` 으로만 넣습니다.
>
> **키는 이미 만들어 두었습니다.** `worker/vapid-keys.txt` (로컬 전용 · `.gitignore` 제외)에
> `VAPID_PUBLIC_KEY` · `VAPID_PRIVATE_KEY` · `PUSH_API_KEY` 가 들어 있습니다.
> 공개키는 이미 `wrangler.toml` 과 `../app.js` 의 `PUSH_CONFIG.vapid` 에 넣어 두었으므로,
> 아래 3)은 건너뛰고 4)의 secret 두 개만 등록하면 됩니다.
> (키를 새로 만들려면 `node scripts/gen-vapid.mjs` — 새 공개키를 `wrangler.toml`·`app.js`
> 두 곳에 다시 넣어야 하고, 기존 구독자는 알림을 꺼다 켜야 합니다.)

```bash
cd worker
npm install                      # wrangler 설치 (devDependency)

# 1) D1 데이터베이스 만들고 database_id 를 wrangler.toml 에 붙여넣기
npx wrangler d1 create mydon-ipo-push
#    → database_id = "..." 를 wrangler.toml 의 [[d1_databases]] 에 넣습니다.

# 2) 테이블 만들기
npx wrangler d1 execute mydon-ipo-push --remote --file=schema.sql

# 3) (이미 생성됨 — 새로 만들 때만) VAPID 키 쌍
node scripts/gen-vapid.mjs

# 4) 비밀값 등록 — worker/vapid-keys.txt 의 값을 붙여넣기
npx wrangler secret put VAPID_PRIVATE_KEY
npx wrangler secret put PUSH_API_KEY          # GitHub Secret 과 같은 값

# 5) 배포 — push.mydon.kr 라우트와 인증서가 함께 붙습니다
npx wrangler deploy

# 6) 확인
curl -s https://push.mydon.kr/health
```

배포 뒤 저장소 설정(GitHub → Settings → Secrets and variables → Actions):

| 종류 | 이름 | 값 |
|---|---|---|
| Secret | `PUSH_API_KEY` | `worker/vapid-keys.txt` 의 `PUSH_API_KEY` (wrangler secret 과 동일) |
| Variable | `PUSH_WORKER_URL` | `https://push.mydon.kr` (workers.dev 주소여도 됨) |

## 동작 규칙

* **미구독 → 구독**: 브라우저가 `pushManager.subscribe()` 로 만든 구독을 `POST /subscribe` 로 저장하고,
  `sendWelcome: true` 이면 확인 푸시 1건을 바로 보냅니다(별도 '테스트 알림' 버튼 없음).
* **체크 종목 동기화**: 사이트에서 `+ 내 청약` 을 누를 때마다 `watched`(slug 배열)를 다시 저장합니다.
  slug 는 `/ipo/{slug}/` 주소와 같은 규칙(`scripts/generate_ipo_pages.py` 의 `slugify`).
* **발송 대상** (`POST /send`)
  * `kind: "listing"` — `pref_my_listing` 이면 `watched ∩ 오늘 상장` 종목에 개인 알림,
    `pref_all_listing` 이면 체크와 무관하게 오늘 상장 전체 알림.
  * `kind: "closing"` — `pref_my_closing` 이고 `watched ∩ 오늘 마감` 인 종목에만.
  * `kind: "test"` — 모든 구독에 `payload` 1건(배포 후 확인용, `workflow_dispatch`).
  * `dryRun: true` — 실제 발송 없이 대상 수·문구만 응답.
* **정리**: 푸시 서비스가 `404`/`410` 을 주면 그 구독을 즉시 삭제하고, 그 밖의 실패는
  10회 누적 시 삭제합니다.
* **보안**: 공개된 `/subscribe` 가 임의 주소로 POST 를 쏘지 못하도록 endpoint 호스트를
  알려진 푸시 서비스(FCM·Mozilla·Apple·WNS)로 제한합니다(`PUSH_HOST_ALLOWLIST` 로 추가 가능).
  CORS 는 `ALLOWED_ORIGINS` 의 origin 만 반사합니다.

## 스레드(Threads) 자동 포스팅 토큰

평일 08:30 KST 에 `scripts/post_threads.py` 가 오늘 청약·상장을 스레드에 한 건 올립니다.
스레드 long-lived 액세스 토큰(60일) 하나만 필요하고, 이 Worker 의 D1 `threads_config`
(id = 1 인 한 행)에 보관합니다. 사이트(브라우저)에는 열지 않고 `PUSH_API_KEY` Bearer 로만
읽고 씁니다.

* **읽기** `GET /threads/token` → `{ok, configured, user_id, access_token, refreshed_at}`
  (저장된 게 없으면 `configured: false`)
* **저장/갱신** `POST /threads/token` `{user_id, access_token, refreshed_at?}`
* 발행 스크립트가 `refreshed_at` 이 7일 이상 지났으면 `refresh_access_token` 으로 갱신한 뒤
  새 토큰을 이 경로로 다시 저장합니다(60일 만료 전에 계속 연장).

처음 한 번, 스레드 앱 대시보드에서 long-lived 토큰과 user id 를 받은 뒤:

```bash
curl -s -X POST https://push.mydon.kr/threads/token \
  -H "Authorization: Bearer $PUSH_API_KEY" \
  -H 'Content-Type: application/json' \
  -d '{"user_id":"<THREADS_USER_ID>","access_token":"<LONG_LIVED_TOKEN>"}'
```

토큰을 넣기 전에도 워크플로는 초록으로 돌고, "건너뜀: 스레드 토큰이 아직 없습니다" 만 남깁니다.

## 테스트

```bash
cd worker
npm test          # = node --test test/
```

`test/webpush.test.mjs` 는 암호화한 본문을 **구독자의 개인키로 실제 복호화**하고
VAPID JWT 서명을 검증합니다. `test/index.test.mjs` 는 가짜 D1·가짜 푸시 서비스로
라우팅·대상 선택·410 삭제·CORS 를 확인합니다.

사이트 쪽 UI 는 저장소 루트에서:

```bash
python3 scripts/test_push_ui.py     # 390px·320px·다크·.ics·동기화 (Playwright)
python3 scripts/test_send_push.py   # 발송기 payload 규칙 (unittest)
```

## VAPID 키를 바꾸면

브라우저는 이전 키로 만든 구독을 새 키로 갱신하지 않습니다. 기존 구독자는
사이트에서 **알림 끄기 → 알림 켜기** 를 해야 새 키로 다시 등록됩니다.
키를 바꾸지 않는 한 구독은 그대로 유지됩니다.
