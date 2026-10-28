import json
import tempfile
import unittest
from pathlib import Path
from screen_flows import investigate

class FlowTests(unittest.TestCase):
    def test_event_identity_and_source_references(self):
        event=dict(uniqueId='tx:log:1',hash='0x123',sender='unused',**{'from':'0xaa','to':'0xbb'},rawContract={'value':'0x2','address':'0xcc','decimal':'0x0'})
        raw=dict(address='0xaa',out=[event,dict(event,uniqueId='tx:log:2')],**{'in':[event]})
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'raw.json';p.write_text(json.dumps(raw))
            f=investigate(raw,p)
            self.assertEqual(len(f['edges']),2)
            self.assertEqual(f['edges'][0]['amount_raw'],'0x2')
            for edge in f['edges']:
                direction,index=edge['source_pointer'].strip('/').split('/')
                self.assertEqual(raw[direction][int(index)]['uniqueId'],edge['event_id'])
            self.assertEqual(f['top_counterparties'][0]['transfer_events'],2)
