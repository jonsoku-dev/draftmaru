from contextlib import redirect_stderr, redirect_stdout
import hashlib
from io import BytesIO, StringIO
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT / 'tools'
for directory in (TOOLS, ROOT / 'tests'):
    if str(directory) not in sys.path:
        sys.path.insert(0, str(directory))
import asset_batch
import design_bundle
import design_review
from workflow import Event, State
from direction_fixture import selected_direction
from design_directions import guard_production, verify_asset_pack


class WriteGuardTests(unittest.TestCase):
    def test_asset_entry_rejects_missing_choice_before_writing(self):
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            concept = base / 'project.md'
            concept.write_text('A game campaign with a shared art context.')
            target = base / 'nested' / 'production'
            parents_before = set(base.iterdir())
            with self.assertRaisesRegex(ValueError, State.WAIT_SELECTION.name):
                asset_batch.freeze(concept, [], ['mark:logo'], target, batch_id='batch', game_id='game',
                                  concept_id='concept', version='1')
            self.assertEqual(set(base.iterdir()), parents_before)

    def test_a_written_approval_claim_does_not_unlock_either_entry(self):
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            selection = base / 'unverified.json'
            selection.write_text(json.dumps({'approved': True, 'candidate_id': 'A', 'workflow_state': State.SELECTED.value}))
            output = base / 'output'
            with self.assertRaisesRegex(ValueError, State.WAIT_SELECTION.name):
                design_bundle.build(base/'design.json', base/'graph.json', output, selection_path=selection)
            self.assertFalse(output.exists())
            with self.assertRaisesRegex(ValueError, State.WAIT_SELECTION.name):
                asset_batch.freeze(base/'concept.md', [], [], output, batch_id='batch', game_id='game',
                                  concept_id='concept', version='1', selection_path=selection)
            self.assertFalse(output.exists())

    def test_batch_carries_the_actual_candidate_and_rechecks_inputs_for_dispatch(self):
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            concept = base/'concept.md'
            concept.write_text('Use a shared game world and the exact chosen printable composition.')
            with selected_direction(base) as selected:
                out = base/'pack'
                roles = ['label:logo','key:key_art','cast:character','plate:section_title','frame:button_frame']
                result = asset_batch.freeze(concept, [], roles, out, selection_path=selected.selection_path,
                                            batch_id='batch-id',game_id='example',concept_id='game',version='1')
                batch = json.loads((out/'batch.json').read_text())
                self.assertEqual(result['workflow_state'], State.BATCH_FROZEN.value)
                evidence = json.loads((out/'generation-requests.json').read_text())['requests']
                self.assertEqual({r['evidence_input']['candidate_id'] for r in evidence},{'A'})
                self.assertEqual(len(batch['references']), 2)
                for ref in batch['references']:
                    self.assertTrue((out/ref['path']).is_file())
                admission = asset_batch.release_requests(selected.selection_path,out/'batch.json',out/'generation-requests.json')
                self.assertEqual(admission['state'],State.GENERATION.value)
                packet = json.loads((out/'generation-requests.json').read_text())
                packet['requests'][0]['args']['prompt'] = 'Unreviewed replacement.'
                (out/'generation-requests.json').write_text(json.dumps(packet))
                with self.assertRaisesRegex(ValueError, 'Cached host requests differ'):
                    asset_batch.release_requests(selected.selection_path,out/'batch.json',out/'generation-requests.json')
                (out/batch['references'][0]['path']).write_bytes(b'changed while waiting')
                with self.assertRaises(ValueError):
                    guard_production(selected.selection_path,event=Event.GENERATE,batch_path=out/'batch.json')

    def test_a_batch_names_each_missing_or_unclear_input(self):
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp).resolve()
            concept, text, bad_reference = base/'concept.md', base/'notes.txt', base/'reference.png'
            concept.write_text('One shared game world.')
            text.write_text('not an image')
            bad_reference.symlink_to(text)
            damaged, raster = [base/'flip.png', base/'cut.png', base/'cut.jpg'], BytesIO()
            Image.new('RGB', (400, 300), 'red').save(raster, 'PNG')
            raster = bytearray(raster.getvalue())
            damaged[1].write_bytes(raster[:20])
            raster[60] ^= 255
            damaged[0].write_bytes(raster)
            damaged[2].write_bytes(b'\xff\xd8\xff')
            graph = {'version': 1, 'game_id': 'aurora', 'edges': [], 'nodes': [{'id': 'S', 'type': 'screen', 'title': 'Reader', 'status': 'planned'}]}
            roles = ['label:logo', 'key:key_art', 'cast:character', 'plate:section_title', 'frame:button_frame']
            base_args = dict(batch_id='one', game_id='aurora', concept_id='world', version='1')
            with selected_direction(base, graph) as selected:
                for message, positional, options in (
                        ('Unknown asset profile', {}, {'profile': 'poster'}), ('stable nonempty identifiers', {}, {'version': ' '}), ('smaller website role inventory', {}, {'profile': 'website'}),
                        ('differs from the selected game', {}, {'game_id': 'other'}), ('regular concept file', {'concept': base/'gone.md'}, {}), ('ID:kind', {'roles': ['label:poster']}, {}),
                        ('complete unique game role inventory', {'roles': roles[:2]}, {}), ('complete unique game role inventory', {'roles': [*roles, roles[0]]}, {}),
                        ('regular image files', {'references': [bad_reference]}, {}), ('PNG or JPEG', {'references': [text]}, {}), ('ID:kind', {'roles': ['hero']}, {}),
                        *((f'{path.name} is damaged', {'references': [path]}, {}) for path in damaged)):
                    with self.subTest(message=message, options=options), self.assertRaisesRegex(ValueError, message):
                        args = {'concept': concept, 'references': [], 'roles': roles, **positional}
                        asset_batch.freeze(args['concept'], args['references'], args['roles'], base/'pack', selection_path=selected.selection_path, **{**base_args, **options})
                    self.assertFalse((base/'pack').exists())
                argv = ['asset_batch.py', '--selection', str(selected.selection_path), '--concept', str(concept), '--batch-id', 'one', '--game-id', 'aurora', '--concept-id', 'world', '--version', '1', '--out', str(base/'pack'),
                        *(part for role in roles for part in ('--role', role))]
                stdout, stderr = StringIO(), StringIO()
                with patch.object(sys, 'argv', argv), redirect_stdout(stdout):
                    asset_batch.main()
                self.assertEqual(json.loads(stdout.getvalue())['batch'], str(base/'pack/batch.json'))
                self.assertEqual(len(json.loads((base/'pack/generation-requests.json').read_text())['requests']), 5)
                with patch.object(sys, 'argv', argv), redirect_stderr(stderr), self.assertRaises(SystemExit) as stopped:
                    asset_batch.main()
                self.assertEqual(stopped.exception.code, 1)
                self.assertIn('File exists', stderr.getvalue())
                shutil.copy(base/'pack/generation-requests.json', base/'elsewhere.json')
                with self.assertRaisesRegex(ValueError, 'next to the current frozen batch'):
                    asset_batch.release_requests(selected.selection_path, base/'pack/batch.json', base/'elsewhere.json')
                batch = json.loads((base/'pack/batch.json').read_text())
                batch['concept']['path'] = str(base/'pack/concept.md')
                (base/'pack/batch.json').write_text(json.dumps(batch))
                with self.assertRaisesRegex(ValueError, 'inside the batch directory'):
                    asset_batch.release_requests(selected.selection_path, base/'pack/batch.json', base/'pack/generation-requests.json')

    def test_returned_assets_of_the_frozen_batch_are_verified_against_the_tool_output(self):
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp).resolve()
            concept = base/'concept.md'
            concept.write_text('Use a shared game world and the exact chosen printable composition.')
            with selected_direction(base) as selected:
                pack = base/'pack'
                roles = ['label:logo','key:key_art','cast:character','plate:section_title','frame:button_frame']
                batch = dict(selection_path=selected.selection_path, batch_id='batch-id', game_id='example', concept_id='game', version='1')
                with self.assertRaisesRegex(ValueError, 'Icons are editable vectors'):
                    asset_batch.freeze(concept, [], [*roles, 'icon:icon'], pack, **batch)
                self.assertFalse(pack.exists())
                asset_batch.freeze(concept, [], roles, pack, **batch)
                managed = base/'managed'
                managed.mkdir()
                raster = BytesIO()
                Image.new('RGB', (4, 4), (20, 40, 60)).save(raster, 'PNG')
                raster = raster.getvalue()

                def pinned(path, raw):
                    path.write_bytes(raw)
                    return {'path': path.name, 'sha256': hashlib.sha256(raw).hexdigest()}

                assets = []
                for request in json.loads((pack/'generation-requests.json').read_text())['requests']:
                    role = request['role_ids'][0]
                    call_id = 'call-' + role
                    (managed/(call_id + '.png')).write_bytes(raster)
                    source = pinned(pack/(role + '.png'), raster)
                    event = {'tool': 'image_gen.imagegen', 'tool_call_id': call_id, 'input': request['evidence_input'],
                             'output': {'image_path': str(managed/(call_id + '.png')), 'sha256': source['sha256']}}
                    assets.append({'role_id': role, 'batch_id': 'batch-id', 'source': source, 'derivative': source,
                                   'generation': {'tool': event['tool'], 'tool_call_id': call_id,
                                                  'evidence': pinned(pack/(role + '.json'), json.dumps(event).encode())}})
                receipts = pack/'receipts.json'
                receipts.write_text(json.dumps({'assets': assets}))
                with patch.object(design_review, 'generated_artifact_root', return_value=managed):
                    result = verify_asset_pack(selected.selection_path, pack/'batch.json', receipts)
                    self.assertEqual([item['role_id'] for item in result['sources']], ['label','key','cast','plate','frame'])
                    ready = guard_production(selected.selection_path, event=Event.IMPLEMENT, batch_path=pack/'batch.json', asset_receipts=receipts)
                    self.assertEqual(ready['state'], State.IMPLEMENTATION.value)
                    first = json.loads((pack/'label.json').read_text())
                    for message, change, event in (('every frozen role required', lambda rows: rows.pop(), {}), ('unbound to actual selected batch', lambda rows: rows[0].update(batch_id='other'), {}),
                                                   ('Known original imagegen artifact', None, {'output': {**first['output'], 'image_path': str(pack/'label.png')}})):
                        changed = json.loads(json.dumps(assets))
                        if change:
                            change(changed)
                        else:
                            changed[0]['generation']['evidence'] = pinned(pack/'changed-event.json', json.dumps({**first, **event}).encode())
                        refused = pack/'refused.json'
                        refused.write_text(json.dumps({'assets': changed}))
                        with self.subTest(message), self.assertRaisesRegex(ValueError, message):
                            verify_asset_pack(selected.selection_path, pack/'batch.json', refused)
                    damaged = json.loads(json.dumps(assets))
                    damaged[0]['source'] = pinned(pack/'damaged.png', raster[:40] + b'changed' + raster[47:])
                    refused.write_text(json.dumps({'assets': damaged}))
                    with self.assertRaisesRegex(ValueError, 'The image damaged.png is damaged'):
                        verify_asset_pack(selected.selection_path, pack/'batch.json', refused)
                    (managed/'call-key.png').write_bytes(raster + b'redrawn')
                    with self.assertRaisesRegex(ValueError, 'original bytes/hash differ'):
                        verify_asset_pack(selected.selection_path, pack/'batch.json', receipts)

    def test_selected_game_does_not_compile_before_asset_results_exist(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            graph = {'version':1,'game_id':'test-game','nodes':[{'id':'example','type':'screen',
                     'title':'Show the game','status':'planned'}],'edges':[]}
            with selected_direction(root,graph,native_review=True) as selected:
                with self.assertRaisesRegex(ValueError,'asset production'):
                    design_bundle.build(root/'unused.json',selected.product_graph,root/'native-import',
                                        selection_path=selected.selection_path)
                self.assertFalse((root/'native-import').exists())

    def test_production_bundle_cli_blocks_without_output(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            out = root / 'bundle'
            result = subprocess.run([sys.executable, '-B', str(TOOLS/'design_bundle.py'), '--design',
                                     str(root/'design.json'), '--graph', str(root/'graph.json'), '--out', str(out)],
                                    capture_output=True, text=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn(State.WAIT_SELECTION.name, result.stderr)
            self.assertFalse(out.exists())


if __name__ == '__main__':
    unittest.main()
