"""Regression tests for SQL token boundaries in the pre-execution hook."""
import json
import runpy
import subprocess
import sys
import unittest
from pathlib import Path

HOOK = Path(__file__).resolve().parents[1] / "scripts/validate-sql.py"
executable_sql = runpy.run_path(str(HOOK))["executable_sql"]


def hook_result(sql):
    result = subprocess.run(
        [sys.executable, str(HOOK)],
        input=json.dumps({"tool_input": {"sql": sql}}),
        text=True, capture_output=True, check=True,
    )
    return json.loads(result.stdout or "{}")


class SqlHookTest(unittest.TestCase):
    def test_comments_are_trivia_at_each_token_boundary(self):
        for comment in (" ", "/* note */", "/* a /* b */ c */", "-- note\n"):
            with self.subTest(comment=comment):
                sql = comment + "SHOW" + comment + "SCHEMAS;" + comment + "SHOW TABLES"
                self.assertEqual(executable_sql(sql).split(), ["SHOW", "SCHEMAS;", "SHOW", "TABLES"])
                self.assertEqual(executable_sql("S" + comment + "HOW").split(), ["S", "HOW"])

    def test_quoted_values_and_identifiers_do_not_trigger_policy(self):
        for sql in (
            "SELECT 'that''s SERIAL; -- /* */'",
            "SELECT 'DROP DATABASE' AS note",
            'SELECT "not ""BIGSERIAL"""',
            "SELECT $$SERIAL; /*literal*/$$, $note$BIGSERIAL$note$, $1",
            "SELECT $Étiquette$SERIAL$Étiquette$, metric$SERIAL",
            r"SELECT e'it\'s SERIAL', b'it\'s BIGSERIAL'",
            "SELECT E'first'\n" + r"'second\'s SERIAL'",
            "SELECT 1 /* SERIAL /* nested */ BIGSERIAL */ -- SERIAL",
        ):
            with self.subTest(sql=sql):
                self.assertEqual(hook_result(sql), {})

    def test_quote_ends_before_code_resumes(self):
        for literal in ("'/*'", "'--'", r"'plain\'", r"E'escaped\''", "$tag$; -- note$tag$"):
            with self.subTest(literal=literal):
                sql = "SELECT " + literal + "; CREATE TABLE t (id BIGSERIAL)"
                self.assertIn("systemMessage", hook_result(sql))

    def test_real_ddl_pairs_still_warn(self):
        result = hook_result("CREATE /* table kind */ TABLE a (n INT); CREATE TABLE b (n INT)")
        self.assertIn("Multiple DDL", result["systemMessage"])

    def test_deny_takes_precedence_over_earlier_warnings(self):
        # Parse-only fragments with no target object. A preceding warning must
        # never hide a restricted command later in the batch.
        for words in (["TRUNCATE"], ["DROP", "DATABASE"]):
            for trivia in (" ", "/* note */", "-- note\n"):
                with self.subTest(words=words, trivia=trivia):
                    fragment = trivia + trivia.join(words)
                    result = hook_result("SELECT 1::SERIAL; " + fragment)
                    self.assertEqual(result["hookSpecificOutput"]["permissionDecision"], "deny")


if __name__ == "__main__":
    unittest.main()
