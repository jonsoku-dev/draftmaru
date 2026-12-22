"""The scanner's JavaScript tokens keep literals whole and report the right line."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
from ssot_js_lexer import _js_number, _js_timer_last_arg, _last_js_code_token, js_tokens


class JavaScriptLexerTests(unittest.TestCase):
    def test_slashes_start_a_regex_only_where_a_value_can_start(self):
        for text, expected in (
                ('/a"b/gi', [('re', 'a"b')]), ('return /x/', [('id', 'return'), ('re', 'x')]), ('x = /[/]\\/"/', [('id', 'x'), ('p', '='), ('re', '[/]\\/"')]),
                ('a / b', [('id', 'a'), ('p', '/'), ('id', 'b')]), ('a /= 2', [('id', 'a'), ('p', '/='), ('num', '2')]), ('(1) / 2', [('p', '('), ('num', '1'), ('p', ')'), ('p', '/'), ('num', '2')]),
                ('= /open\nx', [('p', '='), ('p', '/'), ('id', 'open'), ('id', 'x')])):
            with self.subTest(text=text):
                self.assertEqual([token[:2] for token in js_tokens(text)], expected)

    def test_templates_and_broken_strings_stay_one_token(self):
        for text, expected in (
                ('`a ${b ? `x` : "}"} \\` c`;', [('tmpl', 'a ${b ? `x` : "}"} \\` c'), ('p', ';')]), ('`open', [('tmpl', 'open')]),
                ("don't\nstop", [('id', 'don'), ('str', 't'), ('id', 'stop')]), ('"a\\"b', [('str', 'a\\"b')]), ("'it' + \"is\"", [('str', 'it'), ('p', '+'), ('str', 'is')])):
            with self.subTest(text=text):
                self.assertEqual([token[:2] for token in js_tokens(text)], expected)

    def test_lines_count_newlines_in_comments_templates_and_continued_strings(self):
        for text in ('/* a\nb */ end', '`a\nb` end', '"a\\\nb" end', '// a\nend'):
            with self.subTest(text=text):
                self.assertEqual(js_tokens(text)[-1], ('id', 'end', 2))

    def test_timer_delay_is_read_only_when_it_is_the_whole_last_argument(self):
        for call, expected in (
                ('(tick, 200)', '200'), ("(() => { run('a, 1', [2, 3]); }, 1_500)", '1_500'), ('(() => `${a}, 5`, 250) + 9', '250'), ('(() => /[,)]/.test(a), 40)', '40'), ('(() => a / 2, 300)', '300'),
                ('(tick)', None), ('(tick, delay)', None), ('(tick, 2 * 100)', None), ('(tick, (200))', None), ("(tick, '200')", None), ('(tick, 200', '200')):
            with self.subTest(call=call):
                found = _js_timer_last_arg(call, 0)
                self.assertEqual(found and found[0], expected)
                if found:
                    self.assertEqual(call[found[1]:found[1] + len(expected)], expected)

    def test_numbers_and_the_last_code_token(self):
        for raw, value in (('1_000', 1000.0), ('.5', 0.5), ('2e3', 2000.0), ('0xff', None), ('10n', None), ('\u00b2', None)):
            self.assertEqual(_js_number(raw), value, raw)
        for segment, expected in (('a + b ', ('id', 'b', 4)), ('x-1.5', ('num', '1.5', 2)), ('x+', ('p', '+', 1)), ('n = 42', ('num', '42', 4)), ('f() \n', ('p', ')', 2)), ('a.', ('p', '.', 1)), ('a.b', ('id', 'b', 2)), ('  ', ('id', 'before', -3))):
            with self.subTest(segment=segment):
                self.assertEqual(_last_js_code_token(segment, 0, len(segment), 'id', 'before', -3), expected)


if __name__ == '__main__':
    unittest.main()
