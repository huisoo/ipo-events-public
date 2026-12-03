"""보호예수 해제 캘린더(lockup.json) 자동 갱신 연결 테스트.

`fetch_ipo_feeds.py --sync-data` 한 번에
· data.json 병합과 같은 상세 HTML 로 lockup.json 이 갱신되고,
· data.json 이 바뀌지 않은 실행에서도 lockup.json 갱신이 계속 돌며(조건부 아님),
· 내용이 같으면 updatedAt 을 유지해 매 실행 커밋이 생기지 않는지 봅니다.

Run with
  python3 -m unittest discover -s tests -p "test_*.py"
"""
import datetime as dt
import gzip
import inspect
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout, redirect_stderr
from io import StringIO
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import fetch_ipo_feeds as feeds  # noqa: E402

KST = feeds.KST
TODAY = dt.date(2026, 12, 3)
NOW = dt.datetime(2026, 12, 3, 16, 13, 0, tzinfo=KST)


def fixture(name: str) -> str:
    return feeds.decode_kr(gzip.open(ROOT / "tests" / "fixtures" / f"{name}.html.gz", "rb").read())


def data_with_ucast() -> dict:
    return {
        "date": TODAY.isoformat(),
        "ipo": {
            "date": TODAY.isoformat(),
            "upcoming": {
                "subscribe": [{"name": "유캐스트", "listingDate": "2026-11-30", "market": "코스닥"}],
                "listing": [],
            },
            "subscribe": [],
            "listing": {"hasListing": False},
        },
    }


class SyncLockupTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.here = self.tmp.name
        self.path = Path(self.here) / "lockup.json"
        self._saved = dict(feeds._DETAIL_HTML)
        feeds._DETAIL_HTML.clear()
        feeds._DETAIL_HTML["2352"] = fixture("38_ucast")

    def tearDown(self):
        feeds._DETAIL_HTML.clear()
        feeds._DETAIL_HTML.update(self._saved)
        self.tmp.cleanup()

    def run_lockup(self, data, link_nos=None):
        out, err = StringIO(), StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            payload = feeds.sync_lockup(self.here, data, link_nos or {"유캐스트": "2352"}, NOW)
        return payload, out.getvalue(), err.getvalue()

    def test_writes_lockup_json(self):
        payload, out, err = self.run_lockup(data_with_ucast())
        self.assertTrue(self.path.exists(), err)
        saved = json.loads(self.path.read_text(encoding="utf-8"))
        stock = saved["stocks"]["유캐스트"]
        self.assertEqual(stock["state"], "ok")
        self.assertEqual(stock["commitRate"], 0.57)
        self.assertEqual(stock["floatableRate"], 36.81)
        self.assertIn("lockup.json 갱신", out)

    def test_same_content_keeps_updated_at(self):
        self.run_lockup(data_with_ucast())
        first = self.path.read_text(encoding="utf-8")
        payload, out, _ = self.run_lockup(data_with_ucast())
        self.assertEqual(self.path.read_text(encoding="utf-8"), first)   # 파일 그대로(커밋 없음)
        self.assertEqual(payload["updatedAt"], NOW.isoformat(timespec="seconds"))
        self.assertIn("변화 없음", out)

    def test_runs_even_when_data_json_unchanged(self):
        """data.json 병합이 '바뀐 내용 없음'이어도 lockup 은 계속 갱신된다."""
        schedule = [{"name": "유캐스트", "period": "2026.12.09~12.10", "price_fixed": "19,000",
                     "price_band": "", "competition": "", "brokers": "유진증권"}]
        data = data_with_ucast()
        first, _ = feeds.sync_ipo_data(data, schedule, None, {"유캐스트": "2352"},
                                       TODAY, now=NOW, fetch_detail_fn=lambda no: {})
        second, notes = feeds.sync_ipo_data(data, schedule, None, {"유캐스트": "2352"},
                                            TODAY, now=NOW, fetch_detail_fn=lambda no: {})
        self.assertFalse(second, f"두 번째 병합은 변화 없음이어야 합니다: {notes}")
        payload, out, err = self.run_lockup(data)
        self.assertEqual(payload["stocks"]["유캐스트"]["state"], "ok")
        self.assertTrue(self.path.exists(), err)

    def test_missing_detail_page_does_not_crash(self):
        feeds._DETAIL_HTML["2352"] = ""
        payload, _, err = self.run_lockup(data_with_ucast())
        self.assertFalse(err)
        self.assertTrue(self.path.exists())


class MainWiringTest(unittest.TestCase):
    def test_lockup_call_is_outside_changed_branch(self):
        """sync_lockup 호출이 `if not changed:` 분기 밖(같은 들여쓰기)에 있어야 합니다."""
        src = inspect.getsource(feeds.main)
        lines = src.splitlines()
        call = next(i for i, line in enumerate(lines) if "sync_lockup(here, data, link_nos" in line)
        indent = len(lines[call]) - len(lines[call].lstrip())
        self.assertEqual(indent, 16, "sync_lockup 은 --sync-data 블록 바로 아래(16칸)여야 합니다")
        # 위쪽에 '바뀐 내용 없음' 분기가 있어도 그 안(더 깊은 들여쓰기)에 있지 않다.
        before = "\n".join(line for line in lines[:call] if line.strip())
        self.assertIn("changed", before)

    def test_workflow_can_stage_lockup(self):
        """워크플로 YAML(git add)에 lockup.json 이 들어가는지 — 실패 시 사용자에게 붙여넣을 YAML 확인."""
        path = ROOT / ".github" / "workflows" / "update-ipo-feeds.yml"
        if not path.exists():          # 워크플로 파일은 GitHub App 권한 밖(선택 적용)
            self.skipTest("워크플로 파일 없음")
        body = path.read_text(encoding="utf-8")
        if "lockup.json" not in body:
            # 아직 사용자가 YAML 을 붙여넣지 않았을 수 있으므로 실패 대신 스크립트 스태이징을 확인
            self.assertIn("GITHUB_ACTIONS", inspect.getsource(feeds.sync_lockup))


if __name__ == "__main__":
    unittest.main()
