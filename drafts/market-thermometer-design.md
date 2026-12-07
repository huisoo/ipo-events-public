# 공모주 시장 수급 온도계 — 구현 설계안

> 대상: `ipo.mydon.kr`(`work/ipo-events-public`) 인사이트 탭 **1번 기능 — 데이터 기반 공모주·시장 수급 온도계**
> 작성: 2026-11-30 00:13 KST · 성격: **설계 문서만** (실서비스 코드 수정·푸시 없음)
> 바로 다음 작업에서 이 문서 순서대로 구현하면 되는 수준으로 실제 코드·실데이터에 맞춰 적었습니다.

---

## 0. 한 장 요약

| 항목 | 결정(권장) | 근거 |
|---|---|---|
| 화면 위치 | 인사이트 탭 **최상단**, `최근 7일 한눈에 보기` 카드 **위** | 인사이트 탭의 첫 카드가 "그래서 요즘 분위기 어때?"에 답해야 함 |
| 카드 수 | **1카드** (제목 + 온도 배지 + 지수 칩 2개 + 수치 1줄 + 판정 1줄 + 기준 1줄) | 모바일 컴팩트 톤 유지, 3줄 이상 문단 금지 |
| 지수 소스 | **네이버 금융 모바일 API** `m.stock.naver.com/api/index/{KOSPI\|KOSDAQ}/price?pageSize=7` | 이번에 실제 호출로 검증(§2). 키 불필요·JSON·5거래일 계산 가능 |
| 상장 성적 소스 | **이미 매일 받고 있는 38커뮤니케이션 신규상장 표(`?o=nw`)** — `parse_new_listings()` 결과 재사용 | 추가 수집 0회. 스크립트에 파서·검증 완료된 상태 |
| 저장 위치 | **새 파일 `market.json`** (insights.json·data.json 밖) | 영상 파이프라인(`update_insights`)의 전체 재작성/변경판정과 분리(§5.1) |
| 창 길이 | **14일 기본**, 표본 3건 미만이면 자동으로 30일 | 38 표가 최근 20행(≈4주)만 주므로 14일이 안정적 |
| 스팩 | **통계에서 제외**(이름 `스팩\|리츠` + 공모가 2,000원 보조 판정) | 스팩 시초가는 공모가 근처에서 거의 고정 → 승률 왜곡 |
| 요약 문구 | **템플릿 고정**(Gemini 미사용) | 결정론·쿼터 0·"억지 추측 금지" 원칙에 맞음(§7) |
| 공수 | **약 7시간**(스크립트 2.5h + 테스트 1h + 배선 0.5h + UI 1.5h + 검증 1h + 배포 0.5h) | §10 |

**오늘 데이터로 이 기능이 지금 만들면 실제로 뭐라고 말하는지** (2026-11-27 금 종가 기준):

```
🌡 공모주 시장 온도                                    [따뜻함]
[코스닥 +9.8%] [코스피 +0.9%] 5거래일
최근 14일 상장 5곳 중 3곳이 시초가에서 공모가를 웃돌았어요 · 중앙 +47.0%
시초 매도 3/5 · 첫날 종가 2/5
공모가를 웃도는 상장이 더 많았던 구간이에요.
기준 11/27(금) 종가 · 유캐스트 시초가 확인 전
```

같은 5종목의 **첫날 종가**까지 보면 2/5만 공모가를 웃돌았습니다(중앙 −16.4%). 즉 "시초 매도 3/5, 종가 보유 2/5"라는, 이 카드가 노리는 바로 그 정보가 실데이터에 이미 들어 있습니다(§3.4).

---

## 1. 현황 — 확인한 사실만

### 1.1 저장된 데이터

- `data.json ipo.listing`은 **그날의 상장 1종목**만 담습니다. 지금은 `{"hasListing": false}`이고, 과거 상장 종목의 시초가·종가는 남지 않습니다(§`fetch_listing_price.py`는 조회 즉시 `ipo.listing.openPrice/openChange`를 덮어씀). → **"최근 N일 상장 성적"을 data.json에서 계산할 수 없음**.
- 대신 `scripts/fetch_ipo_feeds.py`의 `parse_new_listings()`(334행)가 38커뮤니케이션 신규상장 표를 이미 `[{name, date, ipoPrice, open, openChange, close}]`로 파싱합니다. 이번에 실제 페이지를 파싱해 **20행(2026-10-23~2026-12-03, 약 4주)** 을 확인했습니다.
  - 시초/공모 등락률이 문자열 그대로 들어옵니다: `"-15.29%"`, `"77.72%"`, `"0%"`.
  - 아직 상장 전·당일 종목은 `open: "-"`, `openChange: "%"`, `close: "예정"`/`"상장"` → **숫자 파싱 실패로 자연 제외**해야 합니다(오늘 유캐스트가 정확히 `{"open":"-","openChange":"%","close":"상장"}`).
  - `nw_listings`는 워크플로(`--sync-data`)에서만 채워지고, 현재는 "상장 예정" 목록(`ipo.upcoming.listing`)에만 쓰이고 **버려집니다**. → 온도계가 이 데이터의 첫 실사용자.
  - 표에 `market`(코스피/코스닥) 컬럼은 없음(상세 페이지에만 있음). 온도계에는 불필요.
- `insights.json`은 `{videos, today, weekly}` 3키만 갖고, `update_insights.update_insights()`가 **딕셔너리를 새로 만들어 통째로 덮어쓰는** 구조입니다(437행 파일의 마지막 `if data != previous` 블록).
- `app.js`는 부팅 시 `data.json`·`feeds.json`·`insights.json` 3개를 병렬 fetch하고, `renderInsights(data)`가 `#weekly-insight`·`#insight-videos`·`#today-insight`를 채웁니다(2051~2160행).
- `index.html` 인사이트 패널(249~257행)은 `최근 7일 한눈에 보기` 카드 → `최근 7일 영상` 목록 순서. 카드 클래스는 `.insight-card`(+`.insight-weekly`가 아래 여백), 색 토큰은 `--card/--line/--bg2/--red/--red-soft/--blue/--blue-soft/--ink*/--green*`이 라이트·다크 양쪽에 정의돼 있습니다(§styles.css 14~60행).
- 상승=빨강(`.chg.up{color:var(--red)}`), 하락=파랑(`.chg.dn{color:var(--blue)}`)이 이 사이트의 관례입니다. 온도 배지도 이 관례를 따라야 숫자 색과 싸우지 않습니다.
- `_headers`는 파일별 캐시 규칙을 명시형으로 관리합니다(`/insights.json` 60초 등). **새 json은 여기에도 한 줄 추가해야** 기본 4시간 캐시에 걸리지 않습니다.
- `sw.js`는 network-first 패스스루라 새 파일 추가 시 수정 불필요. `index.html`은 `styles.css?v=...`, `app.js?v=...` 쿼리로 캐시를 깨므로 배포 때 **버전 문자열 갱신** 필요.
- 테스트는 `scripts/test_update_insights.py` 하나(13케이스, `python3 -m unittest discover -s scripts -p "test_*.py"` → 현재 OK). 순수 함수 단위테스트 스타일이라 새 모듈도 같은 방식으로 붙이면 됩니다.

### 1.2 파이프라인 실행 시각

`.github/workflows/update-ipo-feeds.yml`: 평일 **06:13 / 16:13 KST**(`13 21 * * 1-5`, `13 7 * * 1-5`), `python3 scripts/fetch_ipo_feeds.py --sync-data --insights` → 변경분만 `git add feeds.json data.json banner.png sitemap.xml insights.json` 후 커밋.

- 06:13 = 장 시작 전 → 지수는 **직전 거래일 종가**, 38 표의 당일 상장 종목은 `-`.
- 16:13 = 장 마감(15:30) 후 → 지수·시초가·첫날종가가 **확정치**. 온도계의 기준 시점은 이 실행입니다.
- 같은 표를 06:13에도 읽으므로, 16:13 실행이 실패해도 다음 날 06:13에 자동 복구됩니다.

---

## 2. 지수 소스 검증 결과 (2026-11-30 00:10~00:13 KST, 실제 호출)

| 후보 | 결과 | 판정 |
|---|---|---|
| **`https://m.stock.naver.com/api/index/KOSDAQ/price?pageSize=7`** | **200 · JSON 배열 7행** · 0.45s · `localTradedAt, closePrice, compareToPreviousClosePrice, fluctuationsRatio, openPrice, highPrice, lowPrice` | ✅ **채택(주 소스)** |
| `https://m.stock.naver.com/api/index/KOSPI/basic` | 200 · `marketStatus:"CLOSE"`, `localTradedAt:"2026-11-27T20:15:00+09:00"`, `closePrice:"4,915.68"`, `fluctuationsRatio:"4.34"` | ✅ 보조(장중 여부 확인용, 선택) |
| `polling.finance.naver.com/api/realtime?query=SERVICE_INDEX:KOSPI,KOSDAQ` | 200 · `[{ms:"CLOSE", nv:491568, cv:20447, cr:4.34, ov,hv,lv, cd:"KOSPI"}, {…cd:"KOSDAQ"}]` — **콤마로 두 지수 한 번에** | ⚠️ 최신 1건만(이력 없음), **`nv`가 ×100 스케일**(491568 = 4,915.68) → **폴백** |
| `polling.finance.naver.com/api/realtime?query=INDEX:KOSPI` | 200이지만 `areas: []` (빈 응답) | ❌ `SERVICE_INDEX:` 접두 필요 |
| `query1.finance.yahoo.com/v8/finance/chart/^KS11` | **429 Too Many Requests** (`query2`도 동일) | ❌ 데이터센터 IP에서 차단 위험 — GH Actions 부적합 |
| `data.krx.co.kr/comm/bldAttendant/getJsonData.cmd` (POST, `MDCSTAT00301`/`MDCSTAT00101`) | **빈 본문** | ❌ 키·세션 없이는 불안정 |
| `finance.naver.com/sise/sise_index_day.naver?code=KOSPI` (PC HTML) | **HTTP 410 Gone** | ❌ 폐기된 페이지 |
| `m.stock.naver.com/...` **UA 헤더 없이 파이썬 urllib 기본값** | 200 · 동일 응답 (Referer도 불필요) | ✅ **Actions에서 그대로 사용 가능** |

실제 응답(발췌):

```
GET .../index/KOSDAQ/price?pageSize=7
2026-11-27  708.99   8.13
2026-11-26  655.71   0.78
2026-11-25  650.64  -2.29
2026-11-24  665.88   4.79
2026-11-23  635.45  -1.58
2026-11-20  645.68  -5.71
2026-11-19  684.81   3.32
```

계산 결과: 코스닥 5거래일 **+9.81%**(708.99 / 645.68 − 1), 코스피 **+0.94%**(4,915.68 / 4,869.96 − 1). 값은 `"4,915.68"`처럼 콤마 포함 문자열, 등락률은 `"4.34"` 문자열이므로 **콤마 제거 후 float** 처리.

주의: 지금 데이터는 일간 ±5~8%대 변동이 섞여 있어(코스피 11/25 −6.16%, 11/24 +6.32%) **5거래일 누적**을 쓰는 편이 1일 값보다 카드 문구로 안정적입니다. 1일 값은 칩 보조 표기로만.

---

## 3. 지표 정의

### 3.1 상장 성적 (핵심 신호)

- 대상: 38 표에서 **상장일이 `today − N일` ~ `today`(포함)** 인 종목.
- 제외: ① 스팩·리츠(`이름에 스팩|리츠`, 보조로 `공모가 == 2,000원`), ② `openChange`가 숫자로 파싱되지 않는 행(상장 전·당일 `-`/`예정`/`상장`).
- **승률(시초)** = `openChange > 0` 인 종목 수 / 유효 종목 수. `0%`(보합)는 승리에 넣지 않고 별도 카운트(`flat`)로만 보관.
- **대표 수익률** = `openChange`의 **중앙값**. 평균도 같이 저장하되 화면 대표값은 중앙값.
  - 이유: 오늘 5건에서 평균 +50.7% vs 중앙 +47.0%지만, 표본에 옵토닉스(+158%) 하나만 빠져도 평균은 +23%까지 흔들립니다. 5건짜리 표본에서 평균은 오해를 만듭니다. (평균은 JSON에 남겨 두고, 필요하면 접힘/툴팁에서만.)
- **보조 지표(첫날 종가)** = `close`로 같은 방식(승률·중앙값) 계산. "시초에 팔면 / 종가까지 들고 가면" 비교용.
- 표본 부족: 유효 N < 3이면 14일 통계는 `n=..`로만 남기고 **판정에는 30일 통계를 대신 사용**.

### 3.2 시장 방향

- `fiveDay` = `close[0] / close[5] − 1` (거래일 6행 필요 → `pageSize=7`이면 여유 1행).
- `dayChange` = API `fluctuationsRatio`(전일 대비).
- 코스닥을 대표로, 코스피는 보조 칩. 둘 다 저장.

### 3.3 온도 판정 (결정론, 3단계)

```
점수 = 상장신호 + 지수신호
상장신호: 승률 ≥ 0.6 → +1 · 승률 ≤ 0.4 → −1 · 그 밖 → 0
지수신호: 코스닥 5일 ≥ +2% → +1 · ≤ −2% → −1 · 그 밖 → 0
점수 ≥ +1 → 따뜻함 / 점수 ≤ −1 → 차가움 / 0 → 중립
```

- 표본 부족(N<3)으로 30일로 대체했으면 `basis: "d30"`을 남겨 화면 각주에 "표본 적어 30일 기준"을 표시.
- 지수를 못 받았으면 상장신호만으로 판정하고 `indexOk: false` (창 키 `basis`는 `d14`/`d30` 그대로 — `stats` 조회가 깨지지 않게).
- 오늘 값으로 계산: 승률 0.6(+1) + 코스닥 +9.81%(+1) = **+2 → 따뜻함**.

### 3.4 실제 계산 결과 (검증용 기준값 — 2026-11-30 00:10~00:13 조회)

**14일 창(11/16~11/30), 스팩 제외, 유효 5건**

| 종목 | 상장일 | 공모가 | 시초 | 시초/공모 | 첫날종가 | 종가/공모 |
|---|---|---|---|---|---|---|
| 유캐스트 | 11-30 | 19,000 | – | – | – | – (당일, 미확정) |
| 엠비디 | 11-24 | 7,000 | 5,930 | **−15.29%** | 4,230 | −39.57% |
| 하나에어로다이내믹스 | 11-20 | 5,700 | 10,130 | **+77.72%** | 6,050 | +6.14% |
| 에이엘로봇 | 11-18 | 17,600 | 15,100 | **−14.20%** | 13,320 | −24.32% |
| 옵토닉스 | 11-17 | 12,000 | 31,000 | **+158.33%** | 18,170 | +51.42% |
| 영광와이케이엠씨 | 11-16 | 11,000 | 16,170 | **+47.00%** | 9,200 | −16.36% |

→ 시초 승률 **3/5 (60%)**, 중앙값 **+47.0%**, 평균 +50.7% · 종가 승률 **2/5**, 종가 중앙값 **−16.36%**

**30일 창(10/31~11/30), 스팩 제외, 유효 11건**(아이엠스팩1호만 제외) → 시초 승률 **6/11 (54.5%)**, 중앙값 **+25.59%**, 평균 +35.7% · 종가 승률 **4/11**, 종가 중앙값 **−19.84%**. 이 창에는 **래블업이 정확히 0%(보합)** 라 `flat=1`이 함께 잡힙니다 — 보합 처리 규칙의 실제 예입니다.

> 위 수치는 문서용 추정이 아니라, §5.2 함수 구성을 그대로 임시 프로토타입으로 옴겨 실데이터(38 표·네이버 지수)에 돌려 나온 값입니다(2026-11-30 00:13 KST). 판정도 `warm`(+2점)으로 일치합니다.

> 이 표가 §9 테스트의 기대값(고정 픽스처)이 됩니다. 실제 38 표는 계속 바뀌므로 테스트에는 **문자열 픽스처**를 넣고, 위 숫자는 수동 검증 기준으로만 씁니다.

---

## 4. 데이터 스키마 — `market.json` (신규)

```json
{
  "asOf": "2026-11-27",
  "updatedAt": "2026-11-27T16:14:02+09:00",
  "windowDays": 14,
  "indices": [
    { "code": "KOSDAQ", "name": "코스닥", "asOf": "2026-11-27",
      "close": 708.99, "dayChange": 8.13, "fiveDay": 9.81,
      "history": [ { "date": "2026-11-27", "close": 708.99 }, { "date": "2026-11-26", "close": 655.71 } ] },
    { "code": "KOSPI", "name": "코스피", "asOf": "2026-11-27",
      "close": 4915.68, "dayChange": 4.34, "fiveDay": 0.94,
      "history": [ { "date": "2026-11-27", "close": 4915.68 } ] }
  ],
  "stats": {
    "d14": { "days": 14, "n": 5, "wins": 3, "flat": 0, "winRate": 60,
             "medianOpen": 47.0, "avgOpen": 50.7,
             "closeN": 5, "closeWins": 2, "closeMedian": -16.36, "spacExcluded": 0 },
    "d30": { "days": 30, "n": 11, "wins": 6, "flat": 1, "winRate": 54.5,
             "medianOpen": 25.59, "avgOpen": 35.7,
             "closeN": 11, "closeWins": 4, "closeMedian": -19.84, "spacExcluded": 1 }
  },
  "basis": "d14",
  "indexOk": true,
  "temperature": "warm",
  "line": "최근 14일 상장 5곳 중 3곳이 시초가에서 공모가를 웃돌았어요.",
  "listings": [
    { "name": "엠비디", "date": "2026-11-24", "ipoPrice": 7000, "open": 5930,
      "openChange": -15.29, "close": 4230, "closeChange": -39.57, "spac": false },
    { "name": "하나에어로다이내믹스", "date": "2026-11-20", "ipoPrice": 5700, "open": 10130,
      "openChange": 77.72, "close": 6050, "closeChange": 6.14, "spac": false }
  ],
  "pending": [ { "name": "유캐스트", "date": "2026-11-30" } ],
  "stale": false,
  "source": {
    "indices": "네이버 금융 모바일 지수 시세 (m.stock.naver.com)",
    "listings": "38커뮤니케이션 신규상장 일정 (38.co.kr/html/fund/index.htm?o=nw)"
  }
}
```

필드 규칙

| 필드 | 규칙 |
|---|---|
| `asOf` | 지수의 **마지막 거래일**(`localTradedAt`). 실행일이 아님 → 휴장·주말 자동 안전. 지수를 못 받았으면 **가장 최근 상장일**로 둔다(둘 다 없으면 오늘) |
| `windowDays`/`basis` | 화면 대표 창과, 판정에 실제로 쓴 창(`d14`/`d30` — 항상 `stats` 키 중 하나) |
| `indexOk` | 지수를 이번 실행에서 받았는지. `false`면 판정은 상장 성적만, 화면은 "지수 미확인" 각주 |
| `temperature` | `warm` / `mid` / `cold` — 문구는 **프론트에서 매핑**(JSON에 한국어 배지명 넣지 않음: 톤 수정이 배포 없이 가능) |
| `line` | 판정 문장 1개(템플릿 산출). 프론트가 그대로 `esc()`해서 노출 |
| `pending` | 상장은 했는데 시초가가 아직 없는 종목(오늘 상장). 각주용 |
| `spacExcluded`(stats 안) | 그 창에서 스팩으로 제외된 건수(각주 "스팩 1곳 제외"). 창마다 다르므로 `stats.d14`·`stats.d30` 안에 둔다 |
| `stale` | 38 표를 못 읽어 이전 값을 유지했을 때 `true` |
| `history` | 지수 종가 **최근 10거래일**. API가 하루 실패해도 5일 등락률을 이력으로 계산할 수 있게 |
| `listings` | 상장 이력 **45일 보관**(38 표가 20행≈4주만 주므로 반드시 누적) |

`listings`를 누적하는 이유가 중요합니다: 38 표는 지금 20행(10/23~12/03)이고, 청약이 몰린 달에는 20행이 **3주도 못 덮습니다**. 누적하지 않으면 30일 창이 조용히 짧아집니다.

---

## 5. 수집 파이프라인

### 5.1 왜 `insights.json`이 아니라 `market.json`인가

| 후보 | 장점 | 단점 |
|---|---|---|
| `insights.json`에 `market` 키 추가 | fetch 1회 절약, `renderInsights()`에서 바로 그림 | `update_insights()`가 `{videos,today,weekly}`로 **딕셔너리를 새로 만들어** 덮어씀 → market을 인자로 넣고 보존 로직을 또 넣어야 하고, "변경 없으면 안 씀" 판정이 영상 갱신과 뒤엉킴. `--insights` 플래그와 수명이 묶임 |
| `data.json`에 `market` 추가 | 이미 fetch·캐시·`git add` 대상, `--sync-data` 병합부에서 자연스러움 | 사람이 손으로 쓰는 파일과 AI 브리핑 루틴이 만지는 파일 → 책임 경계 흐림. data.json 병합 실패 시 함께 멈춤 |
| **`market.json` 신규** | 영상 파이프라인과 완전 분리, 단독 실행(`python3 scripts/fetch_market.py`)·단독 테스트 가능, 지수 이력 창을 영상 정리 규칙과 무관하게 유지 | 파일 1개·fetch 1개·`_headers`·workflow `git add` 각 1줄 추가 |

→ **`market.json` 채택.** 추가 비용이 4줄이고, 장 마감 직후 값과 영상 요약 배치(하루 4건 제한·쿼터)의 리듬을 섞지 않는 이점이 큽니다.

### 5.2 새 모듈 `scripts/fetch_market.py`

`fetch_listing_price.py`의 스타일(표준 라이브러리만, UA 지정, 3회 재시도, KST 고정, 예외는 상위로)을 그대로 따릅니다.

```python
#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""공모주 시장 수급 온도계 — market.json 생성기 (API 키 불필요).

  python3 scripts/fetch_market.py              # 지수 + 기존 market.json 상장이력으로 갱신
  python3 scripts/fetch_market.py --dry-run    # 파일을 쓰지 않고 결과만 출력
  python3 scripts/fetch_market.py --no-index   # 지수 호출 없이(테스트/오프라인) 상장 통계만
"""
from __future__ import annotations

import argparse, datetime as dt, json, re, sys, tempfile, time, urllib.request
from pathlib import Path

KST = dt.timezone(dt.timedelta(hours=9))
UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
INDEX_URL = "https://m.stock.naver.com/api/index/{code}/price?pageSize={count}"
INDEX_NAMES = {"KOSDAQ": "코스닥", "KOSPI": "코스피"}
PRIMARY_DAYS = 14           # 화면 대표 창
FALLBACK_DAYS = 30          # 표본 부족 시
MIN_SAMPLE = 3              # 이보다 적으면 판정에 쓰지 않음
HISTORY_KEEP_DAYS = 45      # market.json 에 남기는 상장 이력
INDEX_HISTORY = 10          # 지수 종가 보관 행 수
CLOSE_CONFIRM = dt.time(15, 40)   # 이 시각 전이면 당일 행을 장중값으로 보고 버린다
SPAC = re.compile(r"스팩|리츠")
```

핵심 함수 (시그니처 고정 — 테스트가 이걸 직접 호출):

```python
def parse_num(value) -> float | None:
    """'4,915.68' · '-15.29%' · 17100 → float. '-'·'예정'·'상장'·'' → None."""

def fetch_index_rows(code: str, count: int = INDEX_HISTORY, timeout: int = 20, tries: int = 3) -> list[dict]:
    """[{'date':'2026-11-27','close':708.99,'dayChange':8.13}, ...] 최신순.
    네이버 모바일 지수 시세. 실패는 RuntimeError 로 올린다(호출부가 폴백)."""

def index_block(code: str, rows: list[dict], now: dt.datetime) -> dict | None:
    """행 목록 → market.json indices[] 1건.
    · 당일 행이 있고 now < 15:40 이면 그 행은 장중값 → 버린다(intraday).
    · 6행 미만이면 fiveDay=None."""

def merge_listings(previous: list[dict], fresh: list[dict], today: dt.date) -> tuple[list[dict], int]:
    """38 표 → 누적 이력. 반환 (이력, 새로 들어온 건수)
    · 키: (name, date). 기존 행의 숫자 값은 '새 값이 숫자일 때만' 덮어쓴다(상장 당일 '-' → 16:13에 채움).
    · HISTORY_KEEP_DAYS 밖은 버린다. 첫날종가 대비(closeChange)를 여기서 계산해 저장."""

def window_stats(listings: list[dict], days: int, today: dt.date) -> dict:
    """§3.1 정의 그대로. spacExcluded 도 함께 돌려준다."""

def verdict(d14: dict, d30: dict, kosdaq: dict | None) -> tuple[str, str, str, bool]:
    """→ (temperature, basis, line, index_ok). §3.3 점수식 + §7 문장 템플릿."""

def build_market(previous: dict, nw_listings: list[dict], now: dt.datetime,
                 *, fetch_index=fetch_index_rows) -> dict:
    """전체 조립. 38 표가 비면 previous['listings'] 를 그대로 쓰고 stale=True."""

def write_market(path: str | Path, market: dict) -> bool:
    """내용이 같으면 쓰지 않는다(불필요한 커밋 방지). update_insights 와 같은 tempfile+replace."""
```

`fetch_index`를 **주입 가능한 인자**로 둔 이유: 테스트에서 네트워크 없이 `lambda code: [...]`로 대체하기 위해서입니다(`build_market(..., fetch_index=fake)`).

### 5.3 `fetch_ipo_feeds.py` 배선 (한 블록)

`nw_listings`가 채워진 블록(현재 729~741행) 바로 뒤, `update_insights` 호출 앞에:

```python
    if not args.dry_run:
        try:
            from fetch_market import build_market, write_market
            market_path = os.path.join(here, "market.json")
            try:
                with open(market_path, encoding="utf-8") as saved:
                    previous_market = json.load(saved)
            except (OSError, ValueError):
                previous_market = {}
            market = build_market(previous_market, nw_listings, now)
            if write_market(market_path, market):
                stats = market["stats"][market["basis"]]
                print(f"  · market.json 갱신 — {market['temperature']} "
                      f"({market['basis']}, {stats['n']}건)")
        except Exception as exc:  # 시장 온도계 실패가 피드·일정 갱신을 막지 않게
            print(f"시장 온도계 갱신 실패: {type(exc).__name__}: {exc}", file=sys.stderr)
```

- `--sync-data`가 없으면 `nw_listings`가 비므로 `build_market`이 이력만 유지하고 `stale: true`로 둡니다(안전).
- `--dry-run`에서는 파일을 쓰지 않습니다.
- import는 함수 안에서(스크립트 디렉터리가 `sys.path[0]`이라 `from fetch_market import ...`가 동작 — `update_insights`와 같은 방식).

### 5.4 워크플로·헤더 (각 1줄)

`.github/workflows/update-ipo-feeds.yml`

```diff
-          git add feeds.json data.json banner.png sitemap.xml insights.json
+          git add feeds.json data.json banner.png sitemap.xml insights.json market.json
```

`_headers` (insights.json 항목 아래)

```
# market.json — 평일 06:13·16:13 시장 온도계 수집기가 갱신한다. data.json 과 같은 60초.
/market.json
  Cache-Control: public, max-age=60, must-revalidate
```

`sw.js`·`sitemap.xml`은 수정 불필요. `README.md`에는 `## 공모주 인사이트` 아래에 "### 시장 온도계(`scripts/fetch_market.py`)" 절을 추가해 스키마·소스·실행법을 남기는 것을 권장(짧게).

---

## 6. UI — 모바일 1카드

### 6.1 위치

`index.html` `#panel-insights`의 **맨 위**, `최근 7일 한눈에 보기` 카드보다 먼저. 근거: 인사이트 탭에 들어온 사람의 첫 질문이 "요즘 분위기"이고, 영상 카드는 아래로 밀려도 스크롤로 닿습니다. (오늘 요약 탭에 1줄 추가하는 안은 **하지 않음** — 그 탭은 이미 상장 히어로·공유·인사이트·혜택 배너로 1스크린이 꽉 차 있고, 정체성 희석 위험이 큽니다.)

### 6.2 마크업

```html
<section class="panel" id="panel-insights" role="tabpanel" aria-labelledby="tab-insights" hidden>
  <!-- 시장 온도계 — 영상과 무관하게 지수·상장 성적 숫자만으로 만든다 (market.json) -->
  <section class="insight-card market-card" id="market-card" aria-labelledby="h-market" hidden>
    <div class="insight-heading">
      <h2 id="h-market">공모주 시장 온도</h2>
      <span class="mk-badge" id="mk-badge" hidden></span>
    </div>
    <div id="market-body" aria-live="polite"></div>
  </section>

  <section class="insight-card insight-weekly" aria-labelledby="h-weekly-insight"> … </section>
```

- `hidden`으로 시작 → `market.json`을 못 받거나 오래된 데이터면 **카드 자체를 띄우지 않음**(빈 카드가 남지 않게). fetch 실패는 조용히(콘솔 없이) 넘깁니다.

### 6.3 렌더 결과(권장 밀도)

```
┌────────────────────────────────────────────┐
│ 공모주 시장 온도                    따뜻함 │   ← 제목 16px / 배지 11px
│ [코스닥 +9.8%]  [코스피 +0.9%]  5거래일     │   ← 칩 2개(숫자 색 = 상승 빨강/하락 파랑)
│ 최근 14일 상장 5곳 중 3곳이 시초가에서       │   ← 13px, --ink
│ 공모가를 웃돌았어요 · 중앙 +47.0%            │
│ 시초 매도 3/5 · 첫날 종가 2/5                │   ← 12px, --ink2 (보조)
│ 공모가를 웃도는 상장이 더 많았던 구간이에요. │   ← 13px, --ink (판정 1줄)
│ 기준 11/27(금) 종가 · 유채스트 시초가 확인 전 │   ← 11px, --ink3
└────────────────────────────────────────────┘
```

폭 390px에서 본문 5줄·카드 높이 ≈ 150px. `--ink3` 각주까지 5줄이 상한(그 이상은 "1카드" 원칙 위반).

### 6.4 CSS (styles.css, `.insight-summary` 규칙 뒤에 추가)

```css
/* ── 시장 온도계 (market.json) ─────────────
   상승=빨강·하락=파랑이라는 사이트 관례(.chg)를 배지에도 그대로 쓴다. */
.market-card .mk-badge{
  font-size:11px; font-weight:700; letter-spacing:-.01em; border-radius:6px; padding:2px 8px;
}
.mk-badge.is-warm{background:var(--red-soft); color:var(--red)}
.mk-badge.is-mid{background:var(--bg2); color:var(--ink2)}
.mk-badge.is-cold{background:var(--blue-soft); color:var(--blue-ink)}
.mk-idx{display:flex; align-items:center; gap:6px; flex-wrap:wrap; margin-top:2px}
.mk-chip{
  font-size:12px; font-weight:600; color:var(--ink2); background:var(--bg2);
  border-radius:6px; padding:3px 7px; font-variant-numeric:tabular-nums; white-space:nowrap;
}
.mk-chip b{font-weight:700; color:var(--ink)}
.mk-chip .up{color:var(--red)} .mk-chip .dn{color:var(--blue)}
.mk-chip-n{font-size:11px; font-weight:500; color:var(--ink3)}
.mk-line{margin:8px 0 0; font-size:13px; line-height:1.5; color:var(--ink)}
.mk-sub{margin:4px 0 0; font-size:12px; line-height:1.5; color:var(--ink2)}
.mk-foot{margin:6px 0 0; font-size:11px; line-height:1.45; color:var(--ink3)}
```

다크 모드는 토큰만 갈리므로 추가 규칙 불필요(모든 색이 `:root`/`html[data-theme="dark"]`에 쌍으로 존재). `overflow-wrap:anywhere`는 `.insight-card`에서 이미 상속.

### 6.5 `app.js` — 렌더 (약 45줄)

`renderInsights` 위에 붙이고, 부팅 시 fetch 한 줄 추가:

```js
  /* ── 시장 온도계 (market.json) ─────────────
     영상 파이프라인과 독립. 못 받거나 8일 넘게 낡았으면 카드를 띄우지 않는다. */
  var TEMP_LABEL = { warm: '따뜻함', mid: '중립', cold: '차가움' };
  var TEMP_CLASS = { warm: 'is-warm', mid: 'is-mid', cold: 'is-cold' };

  function pctText(v) {                       /* 9.81 → '+9.8%' */
    if (v == null || isNaN(v)) return '';
    var n = Math.round(v * 10) / 10;
    return (n > 0 ? '+' : '') + n.toFixed(1) + '%';
  }

  function renderMarket(data) {
    var card = $('market-card'), body = $('market-body'), badge = $('mk-badge');
    if (!card || !body || !badge) return;
    var asOf = data && data.asOf;
    var age = asOf ? (todayDay() - parseDay(asOf)) / 86400000 : 1e9;
    if (!data || !data.stats || age > 8) { card.hidden = true; return; }   /* 휴장 8일 초과 = 낡음 */

    var st = data.stats[data.basis] || data.stats.d14 || {};
    var chips = (data.indices || []).map(function (ix) {
      var d = dirOf(pctText(ix.fiveDay));
      return '<span class="mk-chip">' + esc(ix.name) + ' ' +
        '<b class="' + d + '">' + esc(pctText(ix.fiveDay)) + '</b></span>';
    }).join('');
    var main = st.n
      ? '최근 ' + st.days + '일 상장 ' + st.n + '곳 중 ' + st.wins + '곳이 시초가에서 공모가를 웃돌았어요' +
        (st.medianOpen == null ? '' : ' · 중앙 ' + esc(pctText(st.medianOpen)))
      : '최근 상장 종목의 시초가를 아직 확인하지 못했어요.';
    var sub = st.closeN
      ? '시초 매도 ' + st.wins + '/' + st.n + ' · 첫날 종가 ' + st.closeWins + '/' + st.closeN
      : '';
    var foot = '기준 ' + esc(shortDay(asOf)) + ' 종가' +
      (st.spacExcluded ? ' · 스팩 ' + st.spacExcluded + '곳 제외' : '') +
      (data.basis !== 'd14' ? ' · 표본 적어 ' + (st.days || 30) + '일 기준' : '') +
      (data.indexOk === false ? ' · 지수 미확인' : '') +
      (data.pending && data.pending.length ? ' · ' + esc(data.pending[0].name) + ' 시초가 확인 전' : '') +
      (data.stale ? ' · 지난 수집값' : '');

    badge.textContent = TEMP_LABEL[data.temperature] || '';
    badge.className = 'mk-badge ' + (TEMP_CLASS[data.temperature] || 'is-mid');
    badge.hidden = !TEMP_LABEL[data.temperature];
    body.innerHTML =
      (chips ? '<div class="mk-idx">' + chips +
        '<span class="mk-chip-n">5거래일</span></div>' : '') +
      '<p class="mk-line">' + esc(main) + '</p>' +
      (sub ? '<p class="mk-sub">' + esc(sub) + '</p>' : '') +
      (data.line ? '<p class="mk-line">' + esc(data.line) + '</p>' : '') +
      '<p class="mk-foot">' + foot + '</p>';
    card.hidden = false;
  }
```

```js
  fetch('market.json' + stamp)
    .then(function (r) { return r.ok ? r.json() : null; })
    .then(renderMarket)
    .catch(function () { renderMarket(null); });
```

- `dirOf`(158행)는 `"+"`로 시작하면 `up`, `"-"`면 `dn`을 돌려주므로 그대로 재사용.
- 배지 색만으로 정보를 전달하지 않도록 **텍스트(따뜻함/중립/차가움)를 항상 함께** 표기(접근성).
- 기준일은 `shortDay`(11/27(금))로 — `insightDate`는 시각 포함 ISO용이라 날짜 전용에는 `shortDay`가 맞습니다.
- `?tab=insights` 딥링크는 기존 탭 초기화 로직이 처리하므로 추가 작업 없음. **오늘 요약 탭 상단 요약에는 넣지 않음**(§6.1).

### 6.6 캐시 무효화

`index.html`의 `styles.css?v=20261128-channel-links` → `?v=20261201-market-card`, `app.js?v=20261129-live-2h-b` → `?v=20261201-market-card`로 갱신. 새 JSON은 `_headers` 60초 규칙으로 자동.

---

## 7. 한 줄 요약 문구 — 템플릿 vs Gemini

### 7.1 템플릿(권장)

`verdict()`가 `temperature`·`basis`·수치로 문장을 고정 생성합니다. 문장은 **서술**만 하고 권유하지 않습니다(사이트 고지 "투자 권유 아님" 유지).

| 온도 | 문장(고정) |
|---|---|
| warm | `공모가를 웃도는 상장이 더 많았던 구간이에요.` |
| mid | `공모가 위·아래가 비슷하게 갈린 구간이에요.` |
| cold | `공모가를 밑도는 상장이 더 많았던 구간이에요.` |
| 표본 부족 | `상장 표본이 적어 최근 30일 흐름으로 봤어요.` (뒤에 위 문장 연결) |
| 지수 실패 | `지수는 확인하지 못해 상장 성적만 봤어요.` |

지수와 상장 성적이 **엇갈릴 때만** 꼬리 한 마디를 붙이는 v2안(예: 코스닥 +5%인데 승률 40% → `지수는 올랐지만 상장 성적은 갈렸어요.`)은 데이터가 쌓인 뒤 판단. v1은 판정문 **한 문장**으로 끝(그 위 수치 줄·아래 각주 제외).

### 7.2 Gemini 1줄 보강 — 하지 않는 이유

| | 템플릿 | Gemini 1줄 |
|---|---|---|
| 비용 | 0 | 쿼터 공유(영상 요약 배치가 이미 4건/실행 제한), 429 시 실패 |
| 결정성 | 같은 입력 → 같은 문장(테스트 가능) | 매번 표현이 달라짐 |
| 사실성 | 숫자만 인용 → 틀릴 수 없음 | 숫자를 잘못 읽거나 없는 해석을 붙일 위험 |
| 톤 | 사이트 문체(담백 `~요`) 고정 | 프롬프트로도 흔들림 |
| 변경 비용 | 문장 1개 = 배포 1회 | 프롬프트만 바꿔도 됨 |

숫자 카드에 AI 문장을 얹으면 "왜 이 말이 나왔는지" 검증 부담만 늘고, 사용자가 이미 거부한 "억지 추측"의 여지가 생깁니다. **v1은 템플릿 확정**, Gemini는 (a) 숫자와 무관한 해설이 꼭 필요해질 때 (b) 별도 배지("AI 해설")로 분리할 때만 검토.

---

## 8. 주의사항·엣지 케이스 (구현 체크리스트)

1. **휴장·주말**: `asOf`는 API가 준 마지막 거래일. 실행일 기준으로 계산하지 말 것. 화면은 `asOf`가 오늘보다 8일 이상 과거면 카드 숨김(연휴·파이프라인 중단 대비).
2. **장중 실행**: `now.time() < 15:40`이고 최신 행 날짜가 오늘과 같으면 **그 행을 버리고** 직전 거래일 기준으로 계산한다. (16:13 정규 실행은 항상 확정치. 수동 실행·cron 지연 대비.)
3. **시초가 미수집**: 상장 당일 06:13 실행 시 38 표는 `open: "-"`, `close: "상장"` → 유효 표본에서 빼고 `pending[]`에 넣는다. 16:13 실행이 채운다. `pending`은 각주에 한 줄로만(없으면 생략).
4. **스팩·리츠**: `이름`에 `스팩|리츠` → 통계 제외, `spacExcluded` 카운트. 공모가 2,000원은 보조 판정(둘 중 하나면 제외). 화면 각주 "스팩 N곳 제외" — 스팩을 왜 뺐는지 궁금해하는 사람에게 답이 됨.
5. **표본 부족**: 유효 N<3 → 14일 통계는 JSON에만, 판정은 30일. 30일도 N<3 → `temperature: "mid"`, `line: "상장 표본이 아직 적어요."`, 지수 칩만 표시.
6. **보합(0%)**: 승리에 포함하지 않고 `flat`으로 별도 카운트. `flat > 0`이면 화면은 `3/5`(보합 1) 형태 대신 `wins/n`만 (혼동 방지).
7. **평균의 함정**: 대표값은 중앙값. `avgOpen`은 저장만 하고 화면에 쓰지 않는다(옵토닉스 +158% 같은 값이 평균을 왜곡).
8. **38 표 20행 한계**: `listings` 45일 누적 필수. 표에서 사라진 종목도 이력에 남긴다(다만 45일 지나면 정리).
9. **값 갱신 규칙**: 기존 행에 숫자가 있는데 새 행이 `-`면 **덮어쓰지 않는다**(파싱 실패로 확정치를 지우는 사고 방지). 새 행이 숫자면 덮어쓴다(당일 `-` → 16:13 확정).
10. **38 표 자체 실패**: `stale: true`로 이전 `listings`·`stats` 유지, 지수만 갱신. 카드 각주에 "지난 수집값". `asOf`는 그대로 두어 8일 규칙에 걸리게.
11. **네이버 API 실패**: `fetch_index_rows` 3회 재시도(1.5s·3s 백오프) → 전부 실패 시 `indices: []`, 저장된 `history`로 `fiveDay` 재계산 시도(이력이 있으면 성공), 그래도 없으면 지수 칩 생략.
12. **숫자 파싱**: `"4,915.68"`, `"-15.29%"`, `"0%"` 처리. `float()` 직접 호출 금지.
13. **부호·반올림**: `fiveDay`는 소수 2자리 저장, 화면은 1자리. `+0.0%`(0 근처)는 `0.0%`로 부호 제거.
14. **문구 검수**: "투자 권유 아님" 고지와 충돌하는 단정·조언 금지(§7.1). "사라/팔아라/유리하다" 금지, "…였어요" 서술만.
15. **파일 쓰기**: tempfile + `replace`, 내용 동일 시 쓰지 않음(`git diff` 소음 방지). `update_insights.write` 패턴 그대로.
16. **flow 실패 격리**: `fetch_market` 예외가 `feeds.json`·`data.json` 갱신을 막지 않게 `try/except`로 감싸고 stderr만.
17. **개인정보**: 이 기능은 공개 시세·공개 일정만 다룸. 사용자 계정·메일 정보 접근 없음(설계상 신규 권한 0).

---

## 9. 테스트 계획

### 9.1 단위 테스트 `scripts/test_fetch_market.py` (unittest, 네트워크 없음)

`test_update_insights.py`와 동일한 실행 방식: `python3 -m unittest discover -s scripts -p "test_*.py"`

| # | 테스트 | 기대 |
|---|---|---|
| 1 | `parse_num('4,915.68') / ('-15.29%') / ('0%') / ('상장') / ('-')` | 4915.68 / −15.29 / 0.0 / None / None |
| 2 | `index_block` 6행(11/27~11/20 픽스처) → `fiveDay` | 708.99/645.68 → 9.81 |
| 3 | `index_block` 당일 행 포함 + `now=11:00` | 당일 행 제외 → `asOf`=직전 거래일, `fiveDay`는 그 기준 |
| 4 | `index_block` 당일 행 포함 + `now=16:13` | 당일 행 포함, `asOf`=당일 |
| 5 | `window_stats` 14일 픽스처(§3.4 5건) | `n=5, wins=3, winRate=60, medianOpen=47.0, closeWins=2` |
| 6 | `window_stats` 스팩 1건 포함 30일 픽스처 | `n=11`, `spacExcluded=1` |
| 7 | `window_stats` 보합 1건 | `flat=1`, 승률 분모에 포함·분자 제외 |
| 8 | `verdict` (0.6, +9.81) / (0.4, −3) / (0.5, +0.5) | `warm` / `cold` / `mid` |
| 9 | `verdict` N<3 → d30 대체 | `basis='d30'` |
| 10 | `verdict` indices 없음 | `indexOk=False`, 문장에 "지수" 언급 |
| 11 | `merge_listings` 기존 숫자 + 새 `'-'` | 기존 숫자 유지 |
| 12 | `merge_listings` 기존 `'-'` + 새 숫자 | 새 숫자 반영 |
| 13 | `merge_listings` 45일 밖 | 제거 |
| 14 | `build_market(nw=[])` | `previous['listings']` 유지, `stale=True` |
| 15 | `write_market` 동일 내용 2회 | 두 번째 호출 `False` |

### 9.2 실제 데이터 1회 검증 (수동, 배포 전)

```bash
python3 scripts/fetch_market.py --dry-run          # stdout 으로 온도·수치 확인
python3 scripts/fetch_market.py                    # market.json 생성
python3 -m json.tool market.json | head -40
# 2026-11-27 기준 기대: KOSDAQ fiveDay 9.81 · KOSPI 0.94 · d14 n=5 wins=3 median 47.0 · warm
```

### 9.3 화면 검증 (`check_prod.py`에 항목 추가)

- `?tab=insights` 진입 시 `#market-card`가 **최근 7일 카드 위**에 보임.
- 390px 폭: 가로 스크롤 0, 카드 높이 ≤ 180px, 배지·수치 잘림 없음.
- 다크 모드 스크린샷(`preview-mobile-market-dark.png`): 배지 대비 확인.
- `market.json` 404 상황 → 카드가 **보이지 않고** 다른 카드가 그 자리를 메움(수동: `mv market.json /tmp` 후 로컬 확인).
- 숫자 부호·색: `+`는 빨강, `−`는 파랑(`.mk-chip .up/.dn`).

---

## 10. 공수와 배포 순서

| 단계 | 내용 | 예상 |
|---|---|---|
| 1 | `scripts/fetch_market.py` 작성(§5.2 전체) | 2.5h |
| 2 | `scripts/test_fetch_market.py` 15케이스 + 기존 테스트 통과 확인 | 1.0h |
| 3 | `fetch_ipo_feeds.py` 배선 · workflow `git add` · `_headers` | 0.5h |
| 4 | `index.html` 카드 · `styles.css` · `app.js` 렌더 | 1.5h |
| 5 | 로컬 `fetch_market.py` 실행 → `market.json` 생성 → 화면·다크·390px 검증 → `check_prod.py` | 1.0h |
| 6 | 커밋(코드+market.json) → 푸시 → Actions 1회 수동 실행(`workflow_dispatch`)으로 16:13 값 확인 → `?v=` 갱신 확인 | 0.5h |
| | **합계** | **≈ 7h (반나절~하루)** |

배포 순서 주의: `market.json`이 없는 상태에서 프론트를 먼저 배포해도 카드가 `hidden`이라 안전합니다(무해한 순서). 반대로 스크립트만 먼저 배포하면 파일이 먼저 쌓여 안전.

---

## 11. 범위 밖 (이번에 하지 않는 것)

- 오늘 요약 탭에 온도 1줄 추가(§6.1) — 1스크린 밀도 문제.
- 지수 차트·스파크라인 — 카드 1개 원칙 위반. `history`는 데이터에 쌓아 두므로 나중에 붙일 수 있음.
- 섹터/업종별 등락(앞선 대화의 3번 안) — 종목↔섹터 매핑 필요.
- 유튜버 "자금·시황" 영상 분리 섹션(2번 안) — 별도 작업.
- Gemini 1줄 해설(§7.2).
- 7일 창 옵션·기간 토글 — `stats`에 d14/d30을 이미 담으므로 UI 토글만 나중에 추가 가능.

---

## 12. 구현 시 기본값(질문 없이 이대로)

| 항목 | 기본값 |
|---|---|
| 창 | 14일(표본 부족 시 30일 자동) |
| 스팩 | 제외 |
| 대표 수익률 | 중앙값 |
| 문구 | 템플릿 3종 |
| 위치 | 인사이트 탭 최상단 |
| 저장 | `market.json` |

바꾸고 싶은 값은 상수(`PRIMARY_DAYS`, `FALLBACK_DAYS`, `MIN_SAMPLE`, `SPAC`)로만 모아 두어 한 줄 수정으로 조정 가능하게 합니다.
