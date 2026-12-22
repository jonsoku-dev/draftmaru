"""Sentences of the sample business that the screen patterns ship with; on a screen of a real product they are left over."""
import functools
import json
from pathlib import Path
import re

SAMPLES = Path(__file__).resolve().parents[1] / 'library' / 'design-ops' / 'patterns'


@functools.cache
def sample_texts():
    """Texts long enough to be told from ordinary labels: three words, or eight signs without spaces between words."""
    found = set()

    def look(value):
        for item in value.values() if isinstance(value, dict) else value:
            if isinstance(item, (dict, list)):
                look(item)
            elif isinstance(item, str) and (len(re.findall(r'[^\W\d_]{2,}', item)) >= 3 or len(re.findall(r'[぀-ヿ㐀-鿿가-힣]', item)) >= 8):
                found.add(' '.join(item.split()))
    for locale in ('en', 'ko', 'ja'):
        look(json.loads((SAMPLES / f'{locale}.json').read_text(encoding='utf-8')))
    return frozenset(found)
