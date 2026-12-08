"""End-to-end tests for the demo forum, driven through the WSGI test client."""

from __future__ import annotations

import os
import re
import shutil
import tempfile
import unittest

from forum import create_app
from pyforum.testing import Client

CSRF_RE = re.compile(r'name="_csrf" value="([^"]+)"')


class ForumTestCase(unittest.TestCase):
    """Each test gets a fresh database file so the tests stay independent."""

    def setUp(self):
        self.tmpdir = tempfile.mkdtemp(prefix="pyforum-test-")
        self.db_path = os.path.join(self.tmpdir, "forum.db")
        self.app = create_app(database=self.db_path, secret_key="test-secret")
        self.client = Client(self.app)

    def tearDown(self):
        self.app.db.close()
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    # -- helpers ---------------------------------------------------------
    def csrf(self, path="/login"):
        response = self.client.get(path)
        match = CSRF_RE.search(response.text)
        self.assertIsNotNone(match, "no CSRF token on " + path)
        return match.group(1)

    def login(self, username="demo", password="demo1234"):
        token = self.csrf("/login")
        response = self.client.post(
            "/login",
            data={"_csrf": token, "username": username, "password": password},
        )
        self.assertEqual(response.status_code, 302, response.text[:400])
        return response

    # -- public pages ----------------------------------------------------
    def test_index_lists_boards_and_stats(self):
        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        self.assertIn("综合讨论", response.text)
        self.assertIn("技术交流", response.text)
        self.assertIn("欢迎来到 PyForum", response.text)

    def test_board_shows_topics(self):
        response = self.client.get("/b/tech")
        self.assertEqual(response.status_code, 200)
        self.assertIn("为什么这个论坛只用标准库？", response.text)
        self.assertIn("登录后发帖", response.text)

    def test_unknown_board_is_404(self):
        response = self.client.get("/b/nope")
        self.assertEqual(response.status_code, 404)
        self.assertIn("版块不存在", response.text)

    def test_topic_page_counts_views(self):
        first = self.client.get("/t/1")
        self.assertEqual(first.status_code, 200)
        views = self.app.db.scalar("SELECT views FROM topics WHERE id = 1")
        self.assertEqual(views, 1)
        self.client.get("/t/1")
        self.assertEqual(self.app.db.scalar("SELECT views FROM topics WHERE id = 1"), 2)

    def test_topic_body_is_escaped(self):
        now = 1_700_000_000
        topic_id = self.app.db.insert(
            "INSERT INTO topics (board_id, user_id, title, body, created_at, updated_at)"
            " VALUES (1, 1, ?, ?, ?, ?)",
            ("XSS 测试", "<script>alert(1)</script>", now, now),
        )
        response = self.client.get(f"/t/{topic_id}")
        self.assertNotIn("<script>alert(1)</script>", response.text)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", response.text)

    def test_search_finds_matching_topics(self):
        response = self.client.get("/search?q=%E6%A8%A1%E6%9D%BF")
        self.assertEqual(response.status_code, 200)
        self.assertIn("为什么这个论坛只用标准库？", response.text)
        self.assertIn("模板", response.text)

    def test_search_without_results(self):
        response = self.client.get("/search?q=zzz-nothing-matches")
        self.assertEqual(response.status_code, 200)
        self.assertIn("没有找到匹配的主题", response.text)

    def test_static_css_is_served(self):
        response = self.client.get("/static/style.css")
        self.assertEqual(response.status_code, 200)
        self.assertIn("text/css", response.header("Content-Type"))
        self.assertIn(b"--accent", response.data)

    # -- authentication --------------------------------------------------
    def test_login_rejects_wrong_password(self):
        token = self.csrf("/login")
        response = self.client.post(
            "/login", data={"_csrf": token, "username": "demo", "password": "wrong"}
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("用户名或密码不正确", response.text)

    def test_post_without_csrf_token_is_rejected(self):
        response = self.client.post(
            "/login", data={"username": "demo", "password": "demo1234"}
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("CSRF", response.text)

    def test_login_logout_round_trip(self):
        self.login()
        page = self.client.get("/")
        self.assertIn('action="/logout"', page.text)
        self.assertNotIn('href="/login"', page.text)

        token = self.csrf("/")
        response = self.client.post("/logout", data={"_csrf": token})
        self.assertEqual(response.status_code, 302)

        page = self.client.get("/")
        self.assertIn("已退出登录。", page.text)
        self.assertNotIn('action="/logout"', page.text)

    def test_register_creates_account_and_signs_in(self):
        token = self.csrf("/register")
        response = self.client.post(
            "/register",
            data={
                "_csrf": token,
                "username": "newbie",
                "password": "secret123",
                "confirm": "secret123",
            },
        )
        self.assertEqual(response.status_code, 302)
        row = self.app.db.query_one("SELECT * FROM users WHERE username = 'newbie'")
        self.assertIsNotNone(row)
        self.assertIn("newbie", self.client.get("/").text)

    def test_register_validates_input(self):
        token = self.csrf("/register")
        response = self.client.post(
            "/register",
            data={"_csrf": token, "username": "ab", "password": "123", "confirm": "123"},
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("用户名需为 3-20 个字符", response.text)
        self.assertIn("密码至少需要 6 个字符", response.text)

    # -- posting ---------------------------------------------------------
    def test_create_topic_requires_login(self):
        response = self.client.get("/b/general/new")
        self.assertEqual(response.status_code, 302)
        self.assertIn("/login", response.header("Location"))

    def test_create_topic_and_reply(self):
        self.login()

        token = self.csrf("/b/general/new")
        response = self.client.post(
            "/b/general/new",
            data={"_csrf": token, "title": "新手上路", "body": "大家好，这是我的第一帖。"},
        )
        self.assertEqual(response.status_code, 302)
        location = response.header("Location")
        self.assertRegex(location, r"^/t/\d+$")

        page = self.client.get(location)
        self.assertEqual(page.status_code, 200)
        self.assertIn("新手上路", page.text)
        self.assertIn("大家好，这是我的第一帖。", page.text)

        token = self.csrf(location)
        response = self.client.post(
            f"{location}/reply", data={"_csrf": token, "body": "自己顶一下。"}
        )
        self.assertEqual(response.status_code, 302)
        page = self.client.get(location)
        self.assertIn("自己顶一下。", page.text)

    def test_topic_validation_keeps_form_values(self):
        self.login()
        token = self.csrf("/b/general/new")
        response = self.client.post(
            "/b/general/new", data={"_csrf": token, "title": "ab", "body": ""}
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("标题至少需要 3 个字符", response.text)
        self.assertIn("正文不能为空", response.text)
        self.assertIn('value="ab"', response.text)

    def test_locked_topic_rejects_replies(self):
        self.login()
        token = self.csrf("/t/5")
        response = self.client.post(
            "/t/5/reply", data={"_csrf": token, "body": "这条回复不该被保存。"}
        )
        self.assertEqual(response.status_code, 302)
        count = self.app.db.scalar("SELECT COUNT(*) FROM replies WHERE topic_id = 5")
        self.assertEqual(count, 0)
        self.assertIn("该主题已被锁定", self.client.get("/t/5").text)

    # -- moderation ------------------------------------------------------
    def test_non_admin_cannot_pin(self):
        self.login()
        token = self.csrf("/t/2")
        response = self.client.post("/admin/topic/2/pin", data={"_csrf": token})
        self.assertEqual(response.status_code, 403)
        self.assertIn("只有管理员", response.text)
        self.assertEqual(self.app.db.scalar("SELECT pinned FROM topics WHERE id = 2"), 0)

    def test_admin_can_pin_lock_and_delete(self):
        self.login("admin", "admin123")

        token = self.csrf("/t/2")
        response = self.client.post("/admin/topic/2/pin", data={"_csrf": token})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.app.db.scalar("SELECT pinned FROM topics WHERE id = 2"), 1)

        token = self.csrf("/t/2")
        response = self.client.post("/admin/topic/2/lock", data={"_csrf": token})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.app.db.scalar("SELECT locked FROM topics WHERE id = 2"), 1)

        token = self.csrf("/t/4")
        response = self.client.post("/admin/topic/4/delete", data={"_csrf": token})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.header("Location"), "/b/general")
        self.assertIsNone(self.app.db.query_one("SELECT id FROM topics WHERE id = 4"))
        self.assertEqual(self.app.db.scalar("SELECT COUNT(*) FROM replies WHERE topic_id = 4"), 0)
        self.assertEqual(self.client.get("/t/4").status_code, 404)

    def test_error_pages_render_the_layout(self):
        response = self.client.get("/t/9999")
        self.assertEqual(response.status_code, 404)
        self.assertIn("页面不存在", response.text)
        self.assertIn("PyForum", response.text)


if __name__ == "__main__":
    unittest.main()
