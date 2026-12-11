-- 마이돈 공모주 웹 푸시 — D1 스키마
-- 적용: wrangler d1 execute mydon-ipo-push --remote --file=worker/schema.sql
--
-- 구독 1건 = 1행. endpoint 는 브라우저가 만든 푸시 서비스 주소로, 같은 브라우저에서
-- 다시 켜면 같은 값이 오므로 UNIQUE 로 두고 UPSERT 합니다.
-- 개인 식별 정보(이름·전화·이메일)는 저장하지 않습니다.

CREATE TABLE IF NOT EXISTS subscriptions (
  id                INTEGER PRIMARY KEY AUTOINCREMENT,
  endpoint          TEXT    NOT NULL UNIQUE,
  p256dh            TEXT    NOT NULL,           -- 구독 공개키(base64url)
  auth              TEXT    NOT NULL,           -- 구독 auth 시크릿(base64url)
  pref_my_listing   INTEGER NOT NULL DEFAULT 1, -- 내 청약 · 상장일 08:40
  pref_my_closing   INTEGER NOT NULL DEFAULT 1, -- 내 청약 · 마감일 14:00
  pref_all_listing  INTEGER NOT NULL DEFAULT 0, -- 전체 종목 · 상장일 08:40
  watched           TEXT    NOT NULL DEFAULT '[]', -- 체크한 종목 slug JSON 배열
  ua                TEXT    NOT NULL DEFAULT '',
  created_at        TEXT    NOT NULL,
  updated_at        TEXT    NOT NULL,
  last_sent_at      TEXT,
  fail_count        INTEGER NOT NULL DEFAULT 0
);

CREATE INDEX IF NOT EXISTS idx_subs_updated ON subscriptions (updated_at);
