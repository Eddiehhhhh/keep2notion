import unittest
from unittest.mock import Mock
from workout_sync.sync import Sync, periods, datetime, TZ
from readonly_diagnostic.diagnostic import matches_parent

class Tests(unittest.TestCase):
    def test_block(self):
        a = Mock(expected_block_id=None)
        parent = dict(type='block_id',block_id='a'*32)
        self.assertFalse(matches_parent(a,parent))
        a.expected_block_id = 'b'*32
        self.assertFalse(matches_parent(a,parent))
        a.expected_block_id = 'a'*32
        self.assertTrue(matches_parent(a,parent))

    def test_periods(self):
        p = periods(datetime(2027,1,1,0,5,tzinfo=TZ))
        self.assertEqual(p['月'][0], '2027年01月')
        self.assertEqual(p['周'][0], '2026年第53周')
        self.assertEqual(p['日'][0], '2027年01月01日')

    def test_no_replay(self):
        s = Mock()
        s.find.return_value = [{}]
        Sync.append(s, 'abc', None, {}, [])
        s.create.assert_not_called()
        s.relation.assert_not_called()

    def test_wrong_log(self):
        s = Mock(logs={'abc': {'type':'running'}})
        s.request.return_value = {'data':{'id':'other'}}
        with self.assertRaises(ValueError):
            Sync.detail(s, 'abc')

    def test_recheck(self):
        s = Mock(written=0)
        s.find.return_value = []
        s.create.return_value = 'f'*32
        s.request.return_value = {'properties': {'Id': {'rich_text': [{'plain_text':'other'}]}}}
        with self.assertRaises(ValueError):
            Sync.append(s, 'abc', datetime.now(TZ), {}, ['test'])
        self.assertEqual(s.written, 0)
