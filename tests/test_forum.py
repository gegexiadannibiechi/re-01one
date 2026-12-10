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

    def make_board(self, slug="extra", name="额外版块", description="测试用版块。"):
        position = self.app.db.scalar(
            "SELECT COALESCE(MAX(position), 0) + 1 FROM boards", default=1
        )
        return self.app.db.insert(
            "INSERT INTO boards (slug, name, description, position) VALUES (?, ?, ?, ?)",
            (slug, name, description, position),
        )

    def make_topic(self, board_id, title, body="正文", user="demo", pinned=0, locked=0):
        now = 1_700_000_000
        user_id = self.app.db.query_one(
            "SELECT id FROM users WHERE username = ?", (user,)
        ).id
        return self.app.db.insert(
            "INSERT INTO topics (board_id, user_id, title, body, created_at, updated_at,"
            " pinned, locked) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (board_id, user_id, title, body, now, now, pinned, locked),
        )

    # -- boards ----------------------------------------------------------
    def test_fresh_database_starts_with_demo_boards(self):
        rows = self.app.db.query(
            "SELECT slug, name, description, position FROM boards ORDER BY position"
        )
        self.assertEqual(
            [(row.slug, row.name, row.description, row.position) for row in rows],
            [
                ("general", "咒术回战战力讨论", "68虎借过所有", 1),
                ("tech", "1000元以内配的电脑可以打瓦吗", "随便聊聊", 2),
                ("site", "理性讨论花生和瓜子哪个更权威", "花生借过瓜子", 3),
            ],
        )

        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        self.assertIn("咒术回战战力讨论", response.text)
        self.assertIn("1000元以内配的电脑可以打瓦吗", response.text)
        self.assertIn("理性讨论花生和瓜子哪个更权威", response.text)
        self.assertNotIn("还没有任何版块", response.text)

    def test_seed_creates_topics_that_match_their_boards(self):
        rows = self.app.db.query(
            "SELECT b.slug AS board_slug, t.title AS title"
            " FROM topics t JOIN boards b ON b.id = t.board_id ORDER BY t.id"
        )
        self.assertEqual(
            [row.title for row in rows],
            [
                "五条悟和两面宿傩，到底谁更强？",
                "1000 元预算，二手主机怎么配才能稳 60 帧？",
                "核显能打瓦吗？5600G 够不够用？",
                "花生和瓜子，到底谁才是零食界的权威？",
                "有没有人觉得瓜子壳太麻烦了？",
            ],
        )
        self.assertEqual(
            [row.board_slug for row in rows],
            ["general", "tech", "tech", "site", "site"],
        )
        self.assertEqual(self.app.db.scalar("SELECT COUNT(*) FROM replies"), 6)

        pairs = self.app.db.query(
            "SELECT t.title AS title, r.body AS body FROM replies r"
            " JOIN topics t ON t.id = r.topic_id ORDER BY r.id"
        )
        self.assertEqual(len(pairs), 6)
        self.assertTrue(all(row.body for row in pairs))

        self.assertIn("五条悟和两面宿傩", self.client.get("/b/general").text)
        self.assertIn("核显能打瓦吗", self.client.get("/b/tech").text)
        self.assertIn("花生和瓜子", self.client.get("/b/site").text)

    def test_seed_creates_demo_accounts_and_boards(self):
        usernames = [
            row.username
            for row in self.app.db.query("SELECT username FROM users ORDER BY id")
        ]
        self.assertEqual(usernames, ["admin", "demo"])
        self.assertEqual(self.app.db.scalar("SELECT COUNT(*) FROM boards"), 3)

    def test_new_board_form_requires_login(self):
        response = self.client.get("/b/new")
        self.assertEqual(response.status_code, 302)
        self.assertIn("/login", response.header("Location"))
        self.assertIn("next=/b/new", response.header("Location"))

    def test_logged_in_user_can_create_board(self):
        self.login()
        token = self.csrf("/b/new")
        response = self.client.post(
            "/b/new",
            data={
                "_csrf": token,
                "name": "Python 学习",
                "slug": "",
                "description": "一起写 Python。",
            },
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.header("Location"), "/b/python")

        board = self.app.db.query_one("SELECT * FROM boards WHERE slug = 'python'")
        self.assertEqual(board.name, "Python 学习")
        self.assertEqual(board.description, "一起写 Python。")
        self.assertEqual(board.position, 4)

        page = self.client.get("/b/python")
        self.assertEqual(page.status_code, 200)
        self.assertIn("Python 学习", page.text)
        self.assertIn("版块「Python 学习」已创建。", page.text)

        home = self.client.get("/")
        self.assertIn("Python 学习", home.text)
        self.assertIn("新建版块", home.text)

    def test_chinese_board_names_get_unique_auto_slugs(self):
        self.login()
        token = self.csrf("/b/new")
        first = self.client.post(
            "/b/new",
            data={"_csrf": token, "name": "闲聊区", "slug": "", "description": ""},
        )
        self.assertEqual(first.status_code, 302)
        self.assertEqual(first.header("Location"), "/b/board")

        token = self.csrf("/b/new")
        second = self.client.post(
            "/b/new",
            data={"_csrf": token, "name": "灌水区", "slug": "", "description": ""},
        )
        self.assertEqual(second.status_code, 302)
        self.assertEqual(second.header("Location"), "/b/board-2")
        self.assertEqual(self.app.db.scalar("SELECT COUNT(*) FROM boards"), 5)

    def test_create_board_validates_input(self):
        self.login()
        token = self.csrf("/b/new")
        response = self.client.post(
            "/b/new",
            data={
                "_csrf": token,
                "name": "x",
                "slug": "Bad Slug!",
                "description": "长" * 121,
            },
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("版块名称需为 2-30 个字符", response.text)
        self.assertIn("版块地址只能使用小写字母", response.text)
        self.assertIn("版块简介不能超过 120 个字符", response.text)
        self.assertIn('value="bad slug!"', response.text)
        self.assertEqual(self.app.db.scalar("SELECT COUNT(*) FROM boards"), 3)

    def test_create_board_rejects_duplicate_slug(self):
        self.login()
        token = self.csrf("/b/new")
        response = self.client.post(
            "/b/new",
            data={"_csrf": token, "name": "综合讨论", "slug": "general", "description": ""},
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("已经被使用", response.text)
        self.assertEqual(self.app.db.scalar("SELECT COUNT(*) FROM boards"), 3)

    # -- public pages ----------------------------------------------------
    def test_index_lists_boards_and_stats(self):
        board_id = self.make_board()
        self.make_topic(board_id, "第一帖")
        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        self.assertIn("额外版块", response.text)
        self.assertIn("第一帖", response.text)
        self.assertIn("<span>主题</span>", response.text)

    def test_board_page_lists_topics(self):
        board_id = self.make_board()
        self.make_topic(board_id, "版块里的主题")
        response = self.client.get("/b/extra")
        self.assertEqual(response.status_code, 200)
        self.assertIn("版块里的主题", response.text)
        self.assertIn("登录后发帖", response.text)

    def test_empty_board_shows_hint(self):
        self.make_board()
        response = self.client.get("/b/extra")
        self.assertIn("这个版块还没有主题", response.text)

    def test_unknown_board_is_404(self):
        response = self.client.get("/b/nope")
        self.assertEqual(response.status_code, 404)
        self.assertIn("版块不存在", response.text)

    def test_topic_page_counts_views(self):
        topic_id = self.make_topic(self.make_board(), "浏览量测试")
        first = self.client.get(f"/t/{topic_id}")
        self.assertEqual(first.status_code, 200)
        views = self.app.db.query_one(
            "SELECT views FROM topics WHERE id = ?", (topic_id,)
        ).views
        self.assertEqual(views, 1)
        self.client.get(f"/t/{topic_id}")
        views = self.app.db.query_one(
            "SELECT views FROM topics WHERE id = ?", (topic_id,)
        ).views
        self.assertEqual(views, 2)

    def test_topic_body_is_escaped(self):
        topic_id = self.make_topic(
            self.make_board(), "XSS 测试", body="<script>alert(1)</script>"
        )
        response = self.client.get(f"/t/{topic_id}")
        self.assertNotIn("<script>alert(1)</script>", response.text)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", response.text)

    def test_search_finds_matching_topics(self):
        self.make_topic(
            self.make_board(), "模板引擎怎么用", body="想了解模板的转义规则。"
        )
        response = self.client.get("/search?q=%E6%A8%A1%E6%9D%BF")
        self.assertEqual(response.status_code, 200)
        self.assertIn("模板引擎怎么用", response.text)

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
        self.make_board()
        response = self.client.get("/b/extra/new")
        self.assertEqual(response.status_code, 302)
        self.assertIn("/login", response.header("Location"))

    def test_create_topic_and_reply(self):
        self.make_board()
        self.login()

        token = self.csrf("/b/extra/new")
        response = self.client.post(
            "/b/extra/new",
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
        self.assertIn("自己顶一下。", self.client.get(location).text)

    def test_topic_validation_keeps_form_values(self):
        self.make_board()
        self.login()
        token = self.csrf("/b/extra/new")
        response = self.client.post(
            "/b/extra/new", data={"_csrf": token, "title": "ab", "body": ""}
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("标题至少需要 3 个字符", response.text)
        self.assertIn("正文不能为空", response.text)
        self.assertIn('value="ab"', response.text)

    def test_locked_topic_rejects_replies(self):
        topic_id = self.make_topic(self.make_board(), "锁定的主题", locked=1)
        self.login()
        token = self.csrf(f"/t/{topic_id}")
        response = self.client.post(
            f"/t/{topic_id}/reply", data={"_csrf": token, "body": "这条回复不该被保存。"}
        )
        self.assertEqual(response.status_code, 302)
        count = self.app.db.scalar(
            "SELECT COUNT(*) FROM replies WHERE topic_id = ?", (topic_id,)
        )
        self.assertEqual(count, 0)
        self.assertIn("该主题已被锁定", self.client.get(f"/t/{topic_id}").text)

    # -- moderation ------------------------------------------------------
    def test_non_admin_cannot_pin(self):
        topic_id = self.make_topic(self.make_board(), "普通主题")
        self.login()
        token = self.csrf(f"/t/{topic_id}")
        response = self.client.post(f"/admin/topic/{topic_id}/pin", data={"_csrf": token})
        self.assertEqual(response.status_code, 403)
        self.assertIn("只有管理员", response.text)
        pinned = self.app.db.query_one(
            "SELECT pinned FROM topics WHERE id = ?", (topic_id,)
        ).pinned
        self.assertEqual(pinned, 0)

    def test_admin_can_pin_lock_and_delete(self):
        board_id = self.make_board()
        topic_id = self.make_topic(board_id, "管理员操作对象")
        doomed_id = self.make_topic(board_id, "待删除主题")
        self.login("admin", "admin123")

        token = self.csrf(f"/t/{topic_id}")
        response = self.client.post(f"/admin/topic/{topic_id}/pin", data={"_csrf": token})
        self.assertEqual(response.status_code, 302)
        pinned = self.app.db.query_one(
            "SELECT pinned FROM topics WHERE id = ?", (topic_id,)
        ).pinned
        self.assertEqual(pinned, 1)

        token = self.csrf(f"/t/{topic_id}")
        response = self.client.post(f"/admin/topic/{topic_id}/lock", data={"_csrf": token})
        self.assertEqual(response.status_code, 302)
        locked = self.app.db.query_one(
            "SELECT locked FROM topics WHERE id = ?", (topic_id,)
        ).locked
        self.assertEqual(locked, 1)

        token = self.csrf(f"/t/{doomed_id}")
        response = self.client.post(f"/admin/topic/{doomed_id}/delete", data={"_csrf": token})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.header("Location"), "/b/extra")
        self.assertIsNone(
            self.app.db.query_one("SELECT id FROM topics WHERE id = ?", (doomed_id,))
        )
        self.assertEqual(self.client.get(f"/t/{doomed_id}").status_code, 404)

    def test_error_pages_render_the_layout(self):
        response = self.client.get("/t/9999")
        self.assertEqual(response.status_code, 404)
        self.assertIn("页面不存在", response.text)
        self.assertIn("PyForum", response.text)


if __name__ == "__main__":
    unittest.main()
