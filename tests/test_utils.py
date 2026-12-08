"""Tests for small helpers: escaping, records and time formatting."""

import time
import unittest

from pyforum.utils import (
    Markup,
    Record,
    escape,
    format_ts,
    now_ts,
    time_ago,
    undefined,
)


class EscapeTests(unittest.TestCase):
    def test_escapes_markup(self):
        self.assertEqual(escape("<b>&</b>"), "&lt;b&gt;&amp;&lt;/b&gt;")

    def test_quotes_are_escaped(self):
        self.assertEqual(escape('a "b" \'c\''), "a &quot;b&quot; &#x27;c&#x27;")

    def test_markup_is_passed_through(self):
        value = Markup("<i>ok</i>")
        self.assertIs(escape(value), value)

    def test_non_strings(self):
        self.assertEqual(escape(42), "42")
        self.assertEqual(escape(None), "None")


class UndefinedTests(unittest.TestCase):
    def test_falsy_and_empty(self):
        self.assertFalse(undefined)
        self.assertEqual(str(undefined), "")
        self.assertEqual(len(undefined), 0)
        self.assertEqual(list(undefined), [])

    def test_chained_lookups(self):
        self.assertIs(undefined.name, undefined)
        self.assertIs(undefined["key"], undefined)

    def test_equality(self):
        self.assertEqual(undefined, None)
        self.assertNotEqual(undefined, 0)

    def test_dunder_access_raises(self):
        with self.assertRaises(AttributeError):
            undefined.__deepcopy__


class RecordTests(unittest.TestCase):
    def test_attribute_and_key_access(self):
        record = Record({"id": 1, "title": "你好"})
        self.assertEqual(record.id, 1)
        self.assertEqual(record["title"], "你好")
        self.assertEqual(record.title, "你好")

    def test_missing_attribute_is_undefined(self):
        record = Record({"id": 1})
        self.assertIs(record.body, undefined)
        self.assertFalse(record.body)

    def test_record_is_a_dict(self):
        record = Record({"id": 1})
        self.assertIsInstance(record, dict)
        self.assertEqual(dict(record), {"id": 1})


class TimeTests(unittest.TestCase):
    def test_format_ts(self):
        self.assertEqual(format_ts(0), "")
        self.assertEqual(format_ts(None), "")
        self.assertEqual(format_ts(0 + 1700000000, "%Y"), "2023")
        self.assertEqual(format_ts("bad"), "")

    def test_time_ago_buckets(self):
        now = 1_700_000_000
        self.assertEqual(time_ago(now, now), "刚刚")
        self.assertEqual(time_ago(now - 120, now), "2 分钟前")
        self.assertEqual(time_ago(now - 3 * 3600, now), "3 小时前")
        self.assertEqual(time_ago(now - 5 * 86400, now), "5 天前")
        self.assertEqual(time_ago(now + 100, now), "刚刚")
        self.assertEqual(time_ago(None), "")

    def test_time_ago_falls_back_to_date(self):
        now = 1_700_000_000
        self.assertRegex(time_ago(now - 90 * 86400, now), r"^\d{4}-\d{2}-\d{2}$")

    def test_now_ts_is_close_to_time(self):
        self.assertLessEqual(abs(now_ts() - int(time.time())), 2)


if __name__ == "__main__":
    unittest.main()
