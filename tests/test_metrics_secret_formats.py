"""Common credential text from ordinary screen copy must stay out of local metrics."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
from metrics.secrets import scrub_secrets


class CredentialTextTests(unittest.TestCase):
    def test_scrub_quoted_short_header_and_encoded_credentials(self):
        rows = (
            ('Password: "tea for two"', ('tea for two',)),
            ('password=1234', ('1234',)),
            ('Cookie: tenant=private-tenant; bearer=private-cookie', ('private-tenant', 'private-cookie')),
            ('Authorization: Digest username="user", response="digest-secret"', ('digest-secret',)),
            ('https://test.invalid/?%74oken=encoded-secret', ('encoded-secret',)),
        )
        for text, hidden in rows:
            with self.subTest(text=text):
                clean = scrub_secrets(text)
                self.assertTrue(all(value not in clean for value in hidden),
                                'explicitly identifiable credential must not be retained')
                self.assertEqual(clean, scrub_secrets(clean))
        design = 'Style token: Primary. Basic membership. Booking confirmation'
        self.assertEqual(scrub_secrets(design), design)


if __name__ == '__main__':
    unittest.main()
