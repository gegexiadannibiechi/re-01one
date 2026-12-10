"""The demo forum, built entirely on top of the pyforum framework."""

from __future__ import annotations

import functools
import math
import os
import re
from urllib.parse import quote

from pyforum import App, HTTPError, Redirect
from pyforum.security import check_password, csrf_token, hash_password, safe_next_url
from pyforum.sessions import flash, get_flashed_messages
from pyforum.templates import template_filter
from pyforum.utils import now_ts, time_ago

from .db import init_db, open_database

__all__ = ["create_app", "DEFAULT_DB"]

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DEFAULT_DB = os.path.join(os.path.dirname(BASE_DIR), "forum.db")
PER_PAGE = 10
USERNAME_RE = re.compile(r"^[\w\u4e00-\u9fff]{3,20}$")
BOARD_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{1,29}$")

TOPIC_SELECT = """
    SELECT t.*, u.username, b.slug AS board_slug, b.name AS board_name
    FROM topics t
    JOIN users u ON u.id = t.user_id
    JOIN boards b ON b.id = t.board_id
"""


@template_filter("ago")
def _filter_ago(value):
    """Human readable relative time, e.g. ``{{ topic.updated_at|ago }}``."""
    return time_ago(value)


@template_filter("excerpt")
def _filter_excerpt(value, length=120):
    """Collapse whitespace and cut the text down to ``length`` characters."""
    text = " ".join(str(value or "").split())
    try:
        length = int(length)
    except (TypeError, ValueError):
        length = 120
    if length <= 0 or len(text) <= length:
        return text
    return text[:length] + "…"


def _page_number(value, default: int = 1) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError):
        return default
    return max(1, number)


def create_app(database: str = None, secret_key: str = None, debug: bool = False, seed: bool = True) -> App:
    """Build the forum application.

    ``database`` may be a file path or ``":memory:"`` (handy in tests).
    """
    database = database or os.environ.get("PYFORUM_DB") or DEFAULT_DB
    app = App(
        secret_key=secret_key or os.environ.get("PYFORUM_SECRET") or "pyforum-dev-secret",
        template_folder=os.path.join(BASE_DIR, "templates"),
        static_folder=os.path.join(BASE_DIR, "static"),
        debug=debug,
    )
    app.enable_csrf()
    db = open_database(database)
    init_db(db, seed=seed)
    app.db = db
    register_routes(app, db)
    return app


def register_routes(app: App, db) -> None:
    """Attach every view of the forum to ``app``."""

    # -- helpers ---------------------------------------------------------
    def login_required(view):
        @functools.wraps(view)
        def wrapper(request, **kwargs):
            if request.user is None:
                target = safe_next_url(request.path)
                return Redirect(f"{app.url_for('login')}?next={quote(target, safe='/')}")
            return view(request, **kwargs)

        return wrapper

    def admin_required(view):
        @functools.wraps(view)
        def wrapper(request, **kwargs):
            if request.user is None:
                return Redirect(app.url_for("login"))
            if not request.user.is_admin:
                raise HTTPError(403, "只有管理员可以执行这个操作。")
            return view(request, **kwargs)

        return wrapper

    def get_board(slug):
        board = db.query_one("SELECT * FROM boards WHERE slug = ?", (slug,))
        if board is None:
            raise HTTPError(404, "版块不存在。")
        return board

    def get_topic(topic_id):
        topic = db.query_one(TOPIC_SELECT + " WHERE t.id = ?", (topic_id,))
        if topic is None:
            raise HTTPError(404, "主题不存在，可能已经被删除。")
        return topic

    def board_slug_from(name):
        """Turn a board name into a URL friendly slug (may come back empty)."""
        slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
        return slug[:26].strip("-")

    def unique_board_slug(base):
        base = base or "board"
        candidate = base
        suffix = 2
        while db.query_one("SELECT id FROM boards WHERE slug = ?", (candidate,)):
            candidate = f"{base}-{suffix}"
            suffix += 1
        return candidate

    # -- hooks -----------------------------------------------------------
    @app.before_request
    def load_current_user(request):
        user_id = request.session.get("user_id")
        if user_id:
            user = db.query_one("SELECT * FROM users WHERE id = ?", (user_id,))
            if user is None:
                request.session.pop("user_id", None)
            else:
                request.user = user

    @app.context_processor
    def inject_layout(request):
        return {
            "current_user": request.user,
            "flashes": get_flashed_messages(request.session, with_categories=True),
            "boards": db.query("SELECT * FROM boards ORDER BY position, id"),
            "static_url": app.static_url_path,
            "now": now_ts(),
        }

    # -- reading ---------------------------------------------------------
    def index_context(**extra):
        """Values shared by the home page and the inline "new board" form."""
        context = {
            "boards": db.query(
                """
                SELECT b.*,
                       (SELECT COUNT(*) FROM topics t WHERE t.board_id = b.id) AS topic_count,
                       (SELECT COUNT(*) FROM replies r
                          JOIN topics t ON t.id = r.topic_id
                         WHERE t.board_id = b.id) AS reply_count
                FROM boards b
                ORDER BY b.position, b.id
                """
            ),
            "latest": db.query(TOPIC_SELECT + " ORDER BY t.updated_at DESC LIMIT 8"),
            "stats": {
                "topics": db.scalar("SELECT COUNT(*) FROM topics", default=0),
                "replies": db.scalar("SELECT COUNT(*) FROM replies", default=0),
                "users": db.scalar("SELECT COUNT(*) FROM users", default=0),
            },
            "name": "",
            "slug": "",
            "description": "",
            "errors": [],
            "show_board_form": False,
            "page_title": "首页",
        }
        context.update(extra)
        return context

    @app.get("/")
    def index(request):
        return app.render(request, "index.html", **index_context())

    # -- boards ----------------------------------------------------------
    # ``/b/new`` is registered before ``/b/<slug:board_slug>``: the router
    # walks routes in order, so otherwise "new" would be read as a slug.
    @app.get("/b/new")
    @login_required
    def new_board(request):
        # The form lives on the home page, so render it in place.
        return app.render(
            request, "index.html", **index_context(page_title="创建版块", show_board_form=True)
        )

    @app.post("/b/new")
    @login_required
    def create_board(request):
        name = (request.form.get("name") or "").strip()
        slug = (request.form.get("slug") or "").strip().lower()
        description = (request.form.get("description") or "").strip()
        errors = []
        if not 2 <= len(name) <= 30:
            errors.append("版块名称需为 2-30 个字符。")
        if slug and not BOARD_SLUG_RE.match(slug):
            errors.append("版块地址只能使用小写字母、数字、连字符和下划线，长度 2-30。")
        if len(description) > 120:
            errors.append("版块简介不能超过 120 个字符。")
        if not errors:
            if slug:
                if db.query_one("SELECT id FROM boards WHERE slug = ?", (slug,)):
                    errors.append("这个版块地址已经被使用了，换一个吧。")
            else:
                slug = unique_board_slug(board_slug_from(name))
        if errors:
            return app.render(
                request,
                "index.html",
                status=400,
                **index_context(
                    page_title="创建版块",
                    show_board_form=True,
                    name=name,
                    slug=slug,
                    description=description,
                    errors=errors,
                ),
            )

        position = db.scalar(
            "SELECT COALESCE(MAX(position), 0) + 1 FROM boards", default=1
        )
        with db.transaction():
            db.insert(
                "INSERT INTO boards (slug, name, description, position) VALUES (?, ?, ?, ?)",
                (slug, name, description, position),
            )
        flash(request.session, f"版块「{name}」已创建。", "success")
        return Redirect(app.url_for("board", board_slug=slug))

    @app.get("/b/<slug:board_slug>")
    def board(request, board_slug):
        current_board = get_board(board_slug)
        total = db.scalar(
            "SELECT COUNT(*) FROM topics WHERE board_id = ?", (current_board.id,), default=0
        )
        pages = max(1, math.ceil(total / PER_PAGE))
        page = min(_page_number(request.args.get("page")), pages)
        topics = db.query(
            """
            SELECT t.*, u.username,
                   (SELECT COUNT(*) FROM replies r WHERE r.topic_id = t.id) AS reply_count
            FROM topics t
            JOIN users u ON u.id = t.user_id
            WHERE t.board_id = ?
            ORDER BY t.pinned DESC, t.updated_at DESC
            LIMIT ? OFFSET ?
            """,
            (current_board.id, PER_PAGE, (page - 1) * PER_PAGE),
        )
        return app.render(
            request,
            "board.html",
            board=current_board,
            topics=topics,
            page=page,
            pages=pages,
            total=total,
            page_title=current_board.name,
        )

    @app.get("/t/<int:topic_id>")
    def topic(request, topic_id):
        current_topic = get_topic(topic_id)
        db.execute("UPDATE topics SET views = views + 1 WHERE id = ?", (topic_id,))
        replies = db.query(
            """
            SELECT r.*, u.username, u.is_admin
            FROM replies r
            JOIN users u ON u.id = r.user_id
            WHERE r.topic_id = ?
            ORDER BY r.created_at, r.id
            """,
            (topic_id,),
        )
        return app.render(
            request,
            "topic.html",
            topic=current_topic,
            replies=replies,
            page_title=current_topic.title,
        )

    @app.get("/search")
    def search(request):
        query = (request.args.get("q") or "").strip()
        results = []
        if query:
            escaped = query.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
            like = f"%{escaped}%"
            results = db.query(
                TOPIC_SELECT
                + """
                WHERE t.title LIKE ? ESCAPE '\\' OR t.body LIKE ? ESCAPE '\\'
                ORDER BY t.updated_at DESC
                LIMIT 50
                """,
                (like, like),
            )
        return app.render(
            request,
            "search.html",
            query=query,
            results=results,
            page_title="搜索",
        )

    # -- writing ---------------------------------------------------------
    @app.get("/b/<slug:board_slug>/new")
    @login_required
    def new_topic(request, board_slug):
        current_board = get_board(board_slug)
        return app.render(
            request,
            "new_topic.html",
            board=current_board,
            title="",
            body="",
            errors=[],
            page_title="发表新主题",
        )

    @app.post("/b/<slug:board_slug>/new")
    @login_required
    def create_topic(request, board_slug):
        current_board = get_board(board_slug)
        title = (request.form.get("title") or "").strip()
        body = (request.form.get("body") or "").strip()
        errors = []
        if len(title) < 3:
            errors.append("标题至少需要 3 个字符。")
        elif len(title) > 80:
            errors.append("标题不能超过 80 个字符。")
        if not body:
            errors.append("正文不能为空。")
        elif len(body) > 5000:
            errors.append("正文不能超过 5000 个字符。")
        if errors:
            return app.render(
                request,
                "new_topic.html",
                status=400,
                board=current_board,
                title=title,
                body=body,
                errors=errors,
                page_title="发表新主题",
            )

        now = now_ts()
        with db.transaction():
            topic_id = db.insert(
                "INSERT INTO topics (board_id, user_id, title, body, created_at, updated_at)"
                " VALUES (?, ?, ?, ?, ?, ?)",
                (current_board.id, request.user.id, title, body, now, now),
            )
        flash(request.session, "主题已发布。", "success")
        return Redirect(app.url_for("topic", topic_id=topic_id))

    @app.post("/t/<int:topic_id>/reply")
    @login_required
    def create_reply(request, topic_id):
        current_topic = get_topic(topic_id)
        target = app.url_for("topic", topic_id=topic_id)
        body = (request.form.get("body") or "").strip()

        if current_topic.locked and not request.user.is_admin:
            flash(request.session, "该主题已锁定，无法回复。", "error")
            return Redirect(target)
        if not body:
            flash(request.session, "回复内容不能为空。", "error")
            return Redirect(target)
        if len(body) > 2000:
            flash(request.session, "回复不能超过 2000 个字符。", "error")
            return Redirect(target)

        now = now_ts()
        with db.transaction():
            db.insert(
                "INSERT INTO replies (topic_id, user_id, body, created_at) VALUES (?, ?, ?, ?)",
                (topic_id, request.user.id, body, now),
            )
            db.execute("UPDATE topics SET updated_at = ? WHERE id = ?", (now, topic_id))
        flash(request.session, "回复已发布。", "success")
        return Redirect(target)

    # -- authentication --------------------------------------------------
    @app.get("/register")
    def register_form(request):
        return app.render(
            request, "register.html", username="", errors=[], page_title="注册"
        )

    @app.post("/register")
    def register(request):
        username = (request.form.get("username") or "").strip()
        password = request.form.get("password") or ""
        confirm = request.form.get("confirm") or ""
        errors = []
        if not USERNAME_RE.match(username):
            errors.append("用户名需为 3-20 个字符，可以使用中文、字母、数字或下划线。")
        if len(password) < 6:
            errors.append("密码至少需要 6 个字符。")
        if password != confirm:
            errors.append("两次输入的密码不一致。")
        if not errors and db.query_one("SELECT id FROM users WHERE username = ?", (username,)):
            errors.append("这个用户名已经被注册了。")
        if errors:
            return app.render(
                request,
                "register.html",
                status=400,
                username=username,
                errors=errors,
                page_title="注册",
            )

        user_id = db.insert(
            "INSERT INTO users (username, password_hash, created_at) VALUES (?, ?, ?)",
            (username, hash_password(password), now_ts()),
        )
        request.session.clear()
        request.session["user_id"] = user_id
        csrf_token(request.session)
        flash(request.session, f"欢迎加入，{username}！", "success")
        return Redirect("/")

    @app.get("/login")
    def login_form(request):
        return app.render(
            request,
            "login.html",
            username="",
            next_url=safe_next_url(request.args.get("next")),
            error="",
            page_title="登录",
        )

    @app.post("/login")
    def login(request):
        username = (request.form.get("username") or "").strip()
        password = request.form.get("password") or ""
        next_url = safe_next_url(request.form.get("next"))
        user = db.query_one("SELECT * FROM users WHERE username = ?", (username,))
        if user is None or not check_password(password, user.password_hash):
            return app.render(
                request,
                "login.html",
                status=400,
                username=username,
                next_url=next_url,
                error="用户名或密码不正确。",
                page_title="登录",
            )

        request.session.clear()
        request.session["user_id"] = user.id
        csrf_token(request.session)
        flash(request.session, f"欢迎回来，{user.username}。", "success")
        return Redirect(next_url)

    @app.post("/logout")
    def logout(request):
        request.session.clear()
        flash(request.session, "已退出登录。", "info")
        return Redirect("/")

    # -- moderation ------------------------------------------------------
    @app.post("/admin/topic/<int:topic_id>/pin")
    @admin_required
    def pin_topic(request, topic_id):
        current_topic = get_topic(topic_id)
        db.execute("UPDATE topics SET pinned = 1 - pinned WHERE id = ?", (topic_id,))
        message = "已取消置顶。" if current_topic.pinned else "已置顶。"
        flash(request.session, message, "success")
        return Redirect(app.url_for("topic", topic_id=topic_id))

    @app.post("/admin/topic/<int:topic_id>/lock")
    @admin_required
    def lock_topic(request, topic_id):
        current_topic = get_topic(topic_id)
        db.execute("UPDATE topics SET locked = 1 - locked WHERE id = ?", (topic_id,))
        message = "已解锁。" if current_topic.locked else "已锁定。"
        flash(request.session, message, "success")
        return Redirect(app.url_for("topic", topic_id=topic_id))

    @app.post("/admin/topic/<int:topic_id>/delete")
    @admin_required
    def delete_topic(request, topic_id):
        current_topic = get_topic(topic_id)
        with db.transaction():
            db.execute("DELETE FROM replies WHERE topic_id = ?", (topic_id,))
            db.execute("DELETE FROM topics WHERE id = ?", (topic_id,))
        flash(request.session, "主题已删除。", "success")
        return Redirect(app.url_for("board", board_slug=current_topic.board_slug))

    # -- error pages -----------------------------------------------------
    @app.errorhandler(404)
    def not_found(request, exc):
        return app.render(request, "error.html", status=404, title="页面不存在", detail=str(exc))

    @app.errorhandler(403)
    def forbidden(request, exc):
        return app.render(request, "error.html", status=403, title="没有权限", detail=str(exc))

    @app.errorhandler(500)
    def server_error(request, exc):
        return app.render(
            request, "error.html", status=500, title="服务器出错了", detail=str(exc)
        )
