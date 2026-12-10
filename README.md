# PyForum

一个只用 Python 标准库写成的论坛：`pyforum/` 是可复用的小框架，`forum/` 是建在它上面的演示论坛。没有 Flask、没有 Jinja、没有第三方包——路由、会话、模板引擎、CSRF、SQLite 访问全部手写。

## 快速开始

```bash
python run.py
```

然后打开 <http://127.0.0.1:8000/>。

演示账号（首次启动自动写入）：

| 用户名 | 密码 | 说明 |
| --- | --- | --- |
| `admin` | `admin123` | 管理员，可置顶 / 锁定 / 删除主题 |
| `demo` | `demo1234` | 普通成员 |

首次启动会在项目根目录创建 `forum.db`，写入上面两个演示账号，以及三个初始版块：「咒术回战战力讨论」「1000元以内配的电脑可以打瓦吗」「理性讨论花生和瓜子哪个更权威」；每个版块还自带几条贴合其主题的示例帖子与回复。登录用户仍可在首页点「新建版块」继续开新版块，地址留空会自动生成。常用参数：

| 参数 | 说明 |
| --- | --- |
| `--host` / `--port` | 监听地址与端口，默认 `127.0.0.1:8000` |
| `--db PATH` | 使用指定的 SQLite 文件 |
| `--no-seed` | 空库启动，不写演示数据 |
| `--debug` | 调试模式：显示 traceback，模板改动立即生效 |

也可以用环境变量配置：`PYFORUM_DB` 指定数据库路径，`PYFORUM_SECRET` 指定会话签名密钥（默认值只适合本地开发）。

## 功能

- 新库自带三个初始版块；登录用户还可以自行新建版块（名称必填，地址可选，留空自动生成唯一 slug）
- 初始示例帖子按版块归类（如「五条悟和两面宿傩，到底谁更强？」），回复都紧贴所属主题
- 版块、主题列表与主题详情页，列表分页（每页 10 条）
- 注册 / 登录 / 退出；密码 PBKDF2 加盐哈希，会话保存在签名 cookie 中
- 发表主题、回复主题；锁定的主题拒绝新回复
- 搜索：在标题和正文中匹配关键词，SQL `LIKE` 通配符会被转义
- 管理员操作：置顶、锁定、删除主题；非管理员访问返回 403
- CSRF 防护：所有写操作校验 `_csrf` 令牌
- 浏览量统计、相对时间（“3 分钟前”）、统一的 404 / 403 / 500 错误页

## 目录结构

```
run.py              启动入口（argparse + pyforum.server.serve）
pyforum/            框架
  app.py            App：路由注册、请求分发、会话与 CSRF、静态文件、错误处理
  routing.py        路由匹配与 url_for
  request.py        WSGI 请求封装（表单、查询串、cookies、session）
  response.py       Response / HTMLResponse / JSONResponse / Redirect / HTTPError
  sessions.py       签名 cookie 会话与 flash 消息
  security.py       密码哈希、CSRF、cookie 签名、安全跳转
  templates.py      模板引擎（extends / block / include / for / if / 过滤器）
  db.py             线程安全的 SQLite 封装，行对象支持 row.title
  testing.py        可直接调用 WSGI 应用的测试客户端
  server.py         多线程 wsgiref 开发服务器
forum/              演示论坛
  app.py            视图与路由
  db.py             建表、演示账号、初始版块与示例帖子
  templates/        base.html 及各页面模板
  static/style.css  样式表
  static/images/    首页顶部横幅图片
tests/              单元测试与论坛端到端测试
```

## 在代码里使用框架

```python
from pyforum import App, Redirect
from pyforum.server import serve

app = App(secret_key="change-me", template_folder="templates")
app.enable_csrf()                     # 校验所有 POST/PUT/PATCH/DELETE 的 _csrf


@app.get("/")
def index(request):
    return app.render(request, "index.html", title="你好")


@app.post("/posts")
def create_post(request):
    title = request.form.get("title", "")
    return Redirect("/")


if __name__ == "__main__":
    serve(app, port=8000)             # 多线程 wsgiref 开发服务器
```

模板中使用 `{{ csrf_input }}`（或 `{{ csrf_input() }}`）输出隐藏的 CSRF 字段。演示论坛的入口更简单：

```python
from forum import create_app

app = create_app(database="forum.db", debug=True)
```

## 模板语法

- `{% extends "base.html" %}`、`{% block content %}…{% endblock %}`、`{% include "partial.html" %}`
- `{% for item in items %}…{% empty %}…{% endfor %}`，`{% if %} / {% elif %} / {% else %} / {% endif %}`
- 变量默认自动转义；需要输出可信 HTML 时用 `{{ value|safe }}`
- `{{ topic.created_at|date }}`、`{{ value|default("—") }}`、`{{ text|truncate(40) }}`，以及论坛自定义的 `ago`、`excerpt` 过滤器

## 运行测试

```bash
python -m unittest discover -s tests -t .
```

测试套件包含框架单元测试和 `tests/test_forum.py` 里的论坛端到端测试（初始版块与示例帖子、创建版块、注册、登录、发帖、回复、管理员操作、CSRF、404 等），全部通过 `pyforum.testing.Client` 直接调用 WSGI 应用，无需启动服务器。

## 说明与限制

- 会话数据存放在签名 cookie 中，不占服务器内存，也不支持服务端主动失效
- 数据存放在单个 SQLite 文件里，适合小型社区；写入通过事务串行化
- `serve()` 面向本地开发，不建议直接暴露到公网
- 需要 Python 3.10 或更高版本（开发与测试在 Python 3.13 上完成）
