"""Exercise change intake and cursor transitions with reproducible synthetic cases."""
import argparse
import copy
import json
from pathlib import Path
import random
import tempfile
import unittest
from unittest.mock import patch

try:
    from .test_maintenance_journal_boundary import batch, change_journal
except ImportError:
    from test_maintenance_journal_boundary import batch, change_journal


def malformed_cases(seed, count):
    generator = random.Random(seed)
    fields = (('status',), ('cursor','seq'), ('events',0,'seq'), ('events',0,'type'),
              ('events',0,'origin'), ('events',0,'properties'))
    values = (None, False, {}, [], ['opacity'], [{'value':True}], '', -1, 9)
    for index in range(count):
        field = generator.choice(fields)
        value = generator.choice(values)
        if field[-1]=='properties' and value in ([], ['opacity']):
            value = [value]
        yield index, field, value


def rejects_without_writing(path, field, value, scope):
    original = path.read_bytes()
    packet = batch()
    target = packet
    for key in field[:-1]:
        target = target[key]
    target[field[-1]] = value
    try:
        change_journal.ingest(path,packet,scope)
    except ValueError:
        return path.read_bytes() == original
    except TypeError:
        return False
    return False


def malformed_properties(seed, count, iteration=None):
    with tempfile.TemporaryDirectory(prefix='flow-journal-') as temporary:
        journal = Path(temporary)/'test.json'
        valid = batch()
        scope = valid['scope']
        change_journal.ingest(journal,valid,scope)
        for index, field, value in malformed_cases(seed,count):
            if iteration is not None and index != iteration:
                continue
            if not rejects_without_writing(journal,field,value,scope):
                for simpler in (None, [], {}, ''):
                    if not rejects_without_writing(journal,field,simpler,scope):
                        value = simpler
                        break
                raise AssertionError(f'seed={seed} case={index} minimal mutation={json.dumps([field,value])}')


def lifecycle_properties(seed):
    generator = random.Random(seed)
    with tempfile.TemporaryDirectory(prefix='flow-journal-') as temporary:
        path = Path(temporary)/'changes.json'
        packet = batch()
        scope = packet['scope']
        change_journal.ingest(path,packet,scope)
        mark = change_journal.query(path,scope['file_key'],scope['page_id'])['high_water']
        total = 1
        for _ in range(40):
            size = generator.randint(1, 8)
            events = [{**batch()['events'][0], 'seq':current} for current in range(total+1,total+1+size)]
            packet['events'] = events
            packet['cursor']['seq'] = total + size
            accepted = change_journal.ingest(path,packet,scope)
            assert accepted['accepted_cursor']['seq']==total+size
            written = path.read_bytes()
            replay = change_journal.ingest(path,copy.deepcopy(packet),scope)
            assert replay==accepted and path.read_bytes()==written
            observed = change_journal.query(path,scope['file_key'],scope['page_id'],cursor=mark)
            assert [row['seq'] for row in observed['events']]==list(range(total+1,total+1+size))
            assert observed['gap'] is None
            mark = observed['high_water']
            total += size
        foreign = change_journal.query(path,scope['file_key'],'0:2')
        assert foreign['events']==[] and foreign['scope'] is None


class JournalPropertiesTests(unittest.TestCase):
    def test_generated_malformed_fields_are_atomic(self):
        malformed_properties(562,250)

    def test_expired_unread_rows_are_gaps_even_without_another_native_write(self):
        for persist_prune in (False, True):
            with self.subTest(persist_prune=persist_prune), tempfile.TemporaryDirectory() as temporary:
                journal = Path(temporary) / 'changes.json'
                first = batch()
                scope = first['scope']
                args = (journal, scope['file_key'], scope['page_id'])
                with patch.object(change_journal.time, 'time', return_value=100):
                    change_journal.ingest(journal, first, scope)
                    start = change_journal.query(*args)['cursor']
                    second = {**first, 'cursor': {**first['cursor'], 'seq': 2},
                              'events': [{**first['events'][0], 'seq': 2}]}
                    change_journal.ingest(journal, second, scope)
                with patch.object(change_journal.time, 'time', return_value=101 + change_journal.MAX_AGE):
                    if persist_prune:
                        idle = {**second, 'events': []}
                        stored = change_journal._read(journal)
                        change_journal._stream(stored, *args[1:])
                        change_journal._write(journal, stored)
                        self.assertEqual(change_journal.ingest(journal, idle, scope)['accepted_cursor']['seq'], 2)
                    result = change_journal.query(*args, cursor=start)
                self.assertEqual(result['events'], [])
                self.assertEqual(result['gap'], {'from': 2, 'to': 2, 'reason': 'cursor_expired'})
                self.assertEqual(result['cursor']['seq'], 2)

    def test_recovered_listener_retains_gap_without_an_unavailable_query(self):
        with tempfile.TemporaryDirectory() as temporary:
            journal = Path(temporary) / 'changes.json'
            first = batch()
            scope = first['scope']
            args = (journal, scope['file_key'], scope['page_id'])
            change_journal.ingest(journal, first, scope)
            start = change_journal.query(*args)['cursor']
            idle = {**first, 'events': []}
            change_journal.ingest(journal, {**idle, 'status': 'unavailable',
                                           'reason': 'page-listener-unavailable'}, scope)
            change_journal.ingest(journal, idle, scope)
            result = change_journal.query(*args, cursor=start)
            self.assertEqual(result['status'], 'available')
            self.assertEqual(result['events'], [])
            self.assertEqual(result['gap']['reason'], 'listener_unavailable')

    def test_a_full_journal_drops_its_oldest_events_and_stays_usable(self):
        def ingest(journal, seq):
            events = [{**first['events'][0], 'seq': seq - 99 + index} for index in range(100)]
            change_journal.ingest(journal, {**first, 'cursor': {**first['cursor'], 'seq': seq}, 'events': events}, first['scope'])

        first = batch()
        page = (first['scope']['file_key'], first['scope']['page_id'])
        with tempfile.TemporaryDirectory() as temporary:
            journal = Path(temporary) / 'changes.json'
            ingest(journal, 100)
            start = change_journal.query(journal, *page)['cursor']
            ingest(journal, 200)
            # Release 4.2.1 and older wrote the batch that went over the limit, and then refused the file.
            limit = journal.stat().st_size - 1
            with patch.object(change_journal, 'MAX_JOURNAL_BYTES', limit):
                for seq in (300, 400):
                    ingest(journal, seq)
                    self.assertLessEqual(journal.stat().st_size, limit)
                old = change_journal.query(journal, *page, cursor=start)
                self.assertEqual((old['events'], old['gap']['reason']), ([], 'cursor_expired'))
                recent = change_journal.query(journal, *page, cursor={**start, 'seq': 390})
                self.assertEqual([event['seq'] for event in recent['events']], list(range(391, 401)))

    def test_partitioned_batches_and_replays_keep_cursor_order(self):
        lifecycle_properties(451)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--seed',type=int,default=562)
    parser.add_argument('--count',type=int,default=4000)
    parser.add_argument('--case',type=int)
    args=parser.parse_args()
    if not 1 <= args.count <= 20000 or (args.case is not None and not 0 <= args.case < args.count):
        parser.error('Choose 1–20,000 cases and a replay index within that range')
    malformed_properties(args.seed,args.count,args.case)
    if args.case is None:
        lifecycle_properties(args.seed)
    print(f'Journal rejection and cursor properties passed. seed={args.seed} count={args.count}')
