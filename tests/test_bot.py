"""Offline tests: no model calls, no API key, no cost.  Run: python -m unittest"""
import os
import sqlite3
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import bot  # noqa: E402
import run_eval  # noqa: E402


class TinyDatabase(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        path = os.path.join(self.dir.name, "tiny.db")
        db = sqlite3.connect(path)
        db.execute("CREATE TABLE objects (object_id INTEGER PRIMARY KEY, department TEXT, artist TEXT)")
        db.executemany("INSERT INTO objects VALUES (?, ?, ?)",
                       [(1, "Egyptian Art", None), (2, "Egyptian Art", None), (3, "Photographs", "Walker Evans")])
        db.commit()
        db.close()
        self.old_path, bot.DB_PATH = bot.DB_PATH, path

    def tearDown(self):
        bot.DB_PATH = self.old_path
        self.dir.cleanup()


class Guardrails(TinyDatabase):
    def test_runs_a_select(self):
        columns, rows, truncated = bot.run_sql("SELECT department, COUNT(*) FROM objects GROUP BY 1 ORDER BY 1")
        self.assertEqual(rows, [("Egyptian Art", 2), ("Photographs", 1)])
        self.assertFalse(truncated)

    def test_refuses_writes(self):
        for sql in ["DELETE FROM objects", "DROP TABLE objects", "UPDATE objects SET artist = 'x'"]:
            with self.assertRaises(ValueError):
                bot.run_sql(sql)

    def test_refuses_two_statements(self):
        with self.assertRaises(ValueError):
            bot.run_sql("SELECT 1; DELETE FROM objects")

    def test_database_is_read_only_even_if_a_write_slips_past(self):
        # A WITH query that tries to write: our first-word check lets it through,
        # so this proves the read-only connection is the real safety net.
        with self.assertRaises(sqlite3.Error):
            bot.run_sql("WITH x AS (SELECT 1) INSERT INTO objects (object_id) SELECT 9 FROM x")
        self.assertEqual(bot.run_sql("SELECT COUNT(*) FROM objects")[1], [(3,)])

    def test_row_cap(self):
        old, bot.MAX_ROWS = bot.MAX_ROWS, 2
        try:
            _, rows, truncated = bot.run_sql("SELECT * FROM objects")
        finally:
            bot.MAX_ROWS = old
        self.assertEqual(len(rows), 2)
        self.assertTrue(truncated)

    def test_slow_query_is_stopped(self):
        old, bot.TIMEOUT_SECONDS = bot.TIMEOUT_SECONDS, 0.2
        endless = "WITH RECURSIVE n(i) AS (SELECT 1 UNION ALL SELECT i + 1 FROM n) SELECT COUNT(*) FROM n"
        try:
            with self.assertRaises(sqlite3.OperationalError):
                bot.run_sql(endless)
        finally:
            bot.TIMEOUT_SECONDS = old

    def test_one_giant_value_is_refused(self):
        with self.assertRaises(sqlite3.Error):
            bot.run_sql("SELECT hex(zeroblob(1000000))")


class LookUp(unittest.TestCase):
    LABELS = {"artist": [("Raphael (Raffaello Sanzio or Santi)", 939), ("Raphael Soyer", 30), ("Edouard Manet", 63),
                         ("Goya (Francisco de Goya y Lucientes)", 384), ("Enrique Chagoya", 4)],
              "culture": [("Nepal (Kathmandu Valley)", 123), ("Nepalese", 23), ("China", 9000)]}

    def look_up(self, question):
        found = {f: [(l, n, bot.re.findall(r"\w+", bot.plain(l))) for l, n in v] for f, v in self.LABELS.items()}
        with mock.patch.object(bot, "_labels", found):
            return bot.look_up(question)

    def test_shows_people_who_share_a_name(self):
        found = self.look_up("How many works by Raphael are there?")
        self.assertIn("Raphael (Raffaello Sanzio or Santi) (939)", found)
        self.assertIn("Raphael Soyer (30)", found)
        self.assertNotIn("Manet", found)

    def test_ignores_accents_and_plurals(self):
        self.assertIn("Edouard Manet", self.look_up("Which Édouard Manets do we have?"))

    def test_finds_every_form_of_a_culture(self):
        found = self.look_up("How many Nepalese objects?")
        self.assertIn("Nepal (Kathmandu Valley)", found)
        self.assertNotIn("China", found)

    def test_warns_about_names_inside_other_names(self):
        self.assertIn("wrongly catch: Enrique Chagoya (4)", self.look_up("How many works by Goya?"))
        self.assertNotIn("wrongly", self.look_up("How many works by Raphael are there?"))

    def test_everyday_words_find_nothing(self):
        self.assertEqual(self.look_up("How many objects are on view?"), "")


class CleanSql(unittest.TestCase):
    def test_strips_fences_and_semicolon(self):
        self.assertEqual(bot.clean_sql("```sql\nSELECT 1;\n```"), "SELECT 1")
        self.assertEqual(bot.clean_sql("  SELECT 1  "), "SELECT 1")


class WriteAnswer(unittest.TestCase):
    def sent_to_model(self, rows, truncated):
        with mock.patch.object(bot, "_ask_model", return_value=("ok", {})) as ask_model:
            bot.write_answer("Which?", "SELECT title FROM objects", ["title"], rows, truncated)
        return ask_model.call_args.args[1]

    def test_model_is_told_the_real_row_count(self):
        self.assertIn("Row count: 18\n", self.sent_to_model([("x",)] * 18, False))
        self.assertIn("Row count: 60\n", self.sent_to_model([("x",)] * 60, False))

    def test_model_sees_every_row_the_page_shows(self):
        sent = self.sent_to_model([(f"title {i}",) for i in range(105)], False)
        self.assertIn("title 104", sent)
        self.assertNotIn("only the first", sent)

    def test_long_results_are_cut_before_the_model_reads_them(self):
        self.assertLess(len(self.sent_to_model([("x" * 90_000,)], False)), 1_000)
        sent = self.sent_to_model([("x" * 400,)] * 200, False)
        self.assertLess(len(sent), bot.MAX_TABLE + 1_000)
        self.assertIn("only see the first 124 rows", sent)  # 124 rows of 400, plus the header

    def test_long_column_names_are_cut_too(self):
        with mock.patch.object(bot, "_ask_model", return_value=("ok", {})) as ask_model:
            bot.write_answer("Which?", "SELECT 1", ["x" * 400] * 2000, [(1,) * 2000], False)
        self.assertLess(len(ask_model.call_args.args[1]), bot.MAX_TABLE + 1_000)

    def test_capped_results_are_not_given_as_a_total(self):
        sent = self.sent_to_model([("x",)] * 200, True)
        self.assertIn("Row count: more than 200\n", sent)
        self.assertIn("only the first 200 rows", sent)


class Scoring(unittest.TestCase):
    def test_same_values_match(self):
        self.assertTrue(run_eval.results_match([(5,)], [(5.0,)], ordered=False))

    def test_extra_columns_are_fine(self):
        self.assertTrue(run_eval.results_match([("Egyptian Art",)], [("Egyptian Art", 2)], ordered=False))

    def test_row_count_must_match(self):
        self.assertFalse(run_eval.results_match([("a",)], [("a",), ("b",)], ordered=False))

    def test_order_only_matters_when_asked(self):
        gold, bot_rows = [("a",), ("b",)], [("b",), ("a",)]
        self.assertTrue(run_eval.results_match(gold, bot_rows, ordered=False))
        self.assertFalse(run_eval.results_match(gold, bot_rows, ordered=True))

    def test_wrong_value_fails(self):
        self.assertFalse(run_eval.results_match([(5,)], [(6,)], ordered=False))


class ScoringUnanswerable(TinyDatabase):
    def test_refusal_is_right_only_when_there_is_no_gold(self):
        db = bot.connect()
        self.assertTrue(run_eval.score({"gold_sql": None}, bot.CANNOT_ANSWER, db)[0])
        self.assertFalse(run_eval.score({"gold_sql": None}, "SELECT 1", db)[0])
        self.assertFalse(run_eval.score({"gold_sql": "SELECT 1"}, bot.CANNOT_ANSWER, db)[0])

    def test_either_fair_reading_counts(self):
        db = bot.connect()
        q = {"gold_sql": ["SELECT 1", "SELECT 2"]}
        self.assertTrue(run_eval.score(q, "SELECT 2", db)[0])


if __name__ == "__main__":
    unittest.main()
