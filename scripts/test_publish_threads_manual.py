import os
import unittest
from unittest.mock import patch

import publish_threads_manual as manual


class ManualThreadsTests(unittest.TestCase):
    def setUp(self):
        self.env = patch.dict(os.environ, {
            "THREADS_POST_TEXT": "반가워요.\n\nhttps://ipo.mydon.kr/about/",
            "THREADS_PUBLISH": "true",
            "GITHUB_REF": "refs/heads/main",
            "GITHUB_RUN_ATTEMPT": "1",
        }, clear=True)
        self.env.start()
        self.addCleanup(self.env.stop)

    @patch.object(manual, "credentials")
    def test_preview_no_network(self, credentials):
        os.environ["THREADS_PUBLISH"] = "false"
        self.assertEqual(manual.main(), 0)
        credentials.assert_not_called()

    @patch.object(manual, "credentials")
    def test_invalid_body_no_network(self, credentials):
        for text in [" \n ", "한" * 501]:
            with self.subTest(text=text[:10]):
                os.environ["THREADS_POST_TEXT"] = text
                self.assertEqual(manual.main(), 2)
        credentials.assert_not_called()

    @patch.object(manual, "credentials")
    def test_branch_and_rerun_blocked(self, credentials):
        os.environ["GITHUB_REF"] = "refs/heads/feature"
        self.assertEqual(manual.main(), 2)
        os.environ.update(GITHUB_REF="refs/heads/main", GITHUB_RUN_ATTEMPT="2")
        self.assertEqual(manual.main(), 2)
        credentials.assert_not_called()

    @patch.object(manual, "create_container")
    @patch.object(manual, "graph_get", return_value={"id": "42", "username": "other"})
    @patch.object(manual, "credentials", return_value=("42", "fake"))
    def test_wrong_account_blocked(self, credentials, get, create):
        self.assertEqual(manual.main(), 2)
        create.assert_not_called()

    @patch.object(manual, "create_container")
    @patch.object(manual, "credentials", return_value=("42", "fake"))
    def test_duplicate_skipped(self, credentials, create):
        with patch.object(manual, "graph_get", side_effect=[
            {"id": "42", "username": manual.HANDLE},
            {"data": [{"text": os.environ["THREADS_POST_TEXT"]}]},
        ]):
            self.assertEqual(manual.main(), 0)
        create.assert_not_called()

    @patch.object(manual, "say")
    @patch.object(manual, "publish_container", return_value="98")
    @patch.object(manual, "create_container", return_value="99")
    @patch.object(manual, "graph_get", side_effect=[
        {"id": "42", "username": manual.HANDLE}, {"data": []},
        {"permalink": "https://www.threads.com/@ipo.mydon/post/Abc"},
    ])
    @patch.object(manual, "credentials", return_value=("42", "fake"))
    def test_plain_text_publishes_once_and_returns_url(self, credentials, get, create, publish, say):
        self.assertEqual(manual.main(), 0)
        create.assert_called_once_with(manual.API_BASE, "42", os.environ["THREADS_POST_TEXT"], "fake")
        publish.assert_called_once_with(manual.API_BASE, "42", "99", "fake", attempts=1)
        say.assert_called_once_with("발행 완료: https://www.threads.com/@ipo.mydon/post/Abc")

    def test_unverified_post_link_is_not_returned(self):
        self.assertEqual(manual.safe_url("https://example.org/@ipo.mydon/post/Abc"), "")
        self.assertEqual(manual.safe_url("https://www.threads.com/@other/post/Abc"), "")


if __name__ == "__main__":
    unittest.main()
