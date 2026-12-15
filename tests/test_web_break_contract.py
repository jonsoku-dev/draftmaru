import unittest

from tests.test_web_design import graph, web_design


class TextBreakContractTests(unittest.TestCase):
    def test_only_measured_text_boundaries_are_admitted(self):
        source = graph()
        text = source['nodes'][0]['elements'][0]['text']
        for boundary in ('space', 'hard', 'none'):
            text['breakBefore'] = boundary
            web_design.validate_graph(source)
        for invalid in (None, True, 12, 'guess', {}, ['space']):
            text['breakBefore'] = invalid
            with self.assertRaisesRegex(ValueError, 'break'):
                web_design.validate_graph(source)
