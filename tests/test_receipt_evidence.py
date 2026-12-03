from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from quaybulletin.desk import NoticeDesk
from quaybulletin.fixtures import load_settings, stage_initial
from quaybulletin.fixtures import load_scenario


def observation(identifier, sampled, received, value, origin='registered'):
    return {'identifier': identifier, 'field': 'queue_minutes', 'sampled': sampled,
            'received': received, 'schema': 2, 'unit': 'min', 'value': value, 'origin': origin}


class TestReceiptEvidenceLifecycle(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / 'lifecycle.sqlite3'
        self.now = 1_000_000
        self.desk = NoticeDesk(self.path, load_settings(), lambda: self.now)
        self._seed_catalog()

    def _seed_catalog(self):
        catalog = {
            'draft': 'seed', 'expected_generation': 0,
            'changes': [
                {'operation': 'upsert', 'sequence': 1, 'identifier': 'desk-north',
                 'title': '北区夜间窗口', 'detail': '夜间窗口 码头报关', 'source': '登记点1',
                 'district': '北区', 'category': '单证类别甲', 'tags': ['夜间窗口'], 'audience': ['public'],
                 'opens': self.now - 1000, 'closes': self.now + 7200, 'capacity': 5,
                 'desk_grade': 3.0, 'fallback': 24, 'quality': 0.9, 'flags': []},
                {'operation': 'upsert', 'sequence': 1, 'identifier': 'desk-south',
                 'title': '南区夜间窗口', 'detail': '夜间窗口 码头报关', 'source': '登记点2',
                 'district': '南区', 'category': '单证类别甲', 'tags': ['夜间窗口'], 'audience': ['public'],
                 'opens': self.now - 1000, 'closes': self.now + 7200, 'capacity': 5,
                 'desk_grade': 3.0, 'fallback': 24, 'quality': 0.9, 'flags': []},
            ],
        }
        self.desk.manage('stage', catalog)
        self.desk.manage('publish', {'draft': 'seed', 'effective_at': self.now - 1000})
        self.desk.manage('lexicon', {'expected_generation': 0, 'effective_at': self.now - 1000,
                                     'entries': [{'source': '夜班报关', 'target': '夜间窗口', 'priority': 20}]})
        self.desk.manage('restrictions', {'expected_generation': 0, 'effective_at': self.now - 1000, 'rules': []})

    def _load_observations(self, rows, generation, effective=None):
        return self.desk.manage('observations', {
            'expected_generation': generation, 'effective_at': effective or self.now, 'rows': rows})

    def query(self, request_id, **extra):
        body = {'request_id': request_id, 'subject': 'trip-1', 'text': '夜班报关',
                'at': self.now, 'amount': 1, 'limit': 4} | extra
        return self.desk.search(body, 'reader')

    def test_minute_rollover_short_report_keeps_measured_median_in_receipt(self):
        # Anchor now to a whole minute so trusted and crowdsource samples share one minute bucket.
        self.now = 1_000_020
        self.desk.clock = lambda: self.now
        self._load_observations([
            observation('desk-north', self.now - 20, self.now - 10, 12, 'registered'),
            observation('desk-north', self.now - 18, self.now - 9, 14, 'patrol'),
        ], 0)
        self._load_observations([
            observation('desk-north', self.now - 5, self.now - 2, 1, 'crowdsource'),
        ], 1)
        receipt = self.query('minute-edge')
        north = next(item for item in receipt['customs_desks'] if item['identifier'] == 'desk-north')
        self.assertEqual(north['signals']['value'], 13)
        suppressed = receipt['details']['signal_audit']['desk-north']['suppressed']
        self.assertEqual(suppressed[0]['reason'], 'unverified_short_report_suppressed')
        self.assertEqual(receipt['trip_advice']['verdict'], 'go')

    def test_late_correction_leaves_original_receipt_readable_with_its_evidence(self):
        self.now = 1_000_020
        self.desk.clock = lambda: self.now
        original_row = observation('desk-north', self.now - 30, self.now - 20, 12)
        self._load_observations([original_row], 0)
        first = self.query('original')
        self.assertEqual(first['customs_desks'][0]['signals']['value'], 12)
        # Late correction with the same unique key but a changed value collides with the original.
        corrected_row = dict(original_row, value=2)
        conflict_report = self._load_observations([original_row, corrected_row], 1, self.now + 100)
        self.assertTrue(any(row['reason'] == 'conflicting_observation' for row in conflict_report['rejected']))
        self.now += 200
        # The stored receipt is immutable; the edition change is surfaced instead of a silent rewrite.
        from quaybulletin.storage import Problem
        with self.assertRaises(Problem) as error:
            self.desk.receipt('reader', 'original')
        self.assertEqual(error.exception.code, 'edition_changed')
        # A fresh request retires the disputed key: fallback value is used and the conflict is documented.
        follow_up = self.query('follow-up')
        north = next(item for item in follow_up['customs_desks'] if item['identifier'] == 'desk-north')
        self.assertEqual(north['signals']['value'], 24)
        audit = follow_up['details']['signal_audit']['desk-north']
        self.assertTrue(any(row['reason'] == 'conflicting_observation' for row in audit['rejected']))
        # The original receipt body remains stored verbatim for audit, even though live reads are blocked.
        with self.desk.ledger.transaction() as tx:
            stored = tx.receipt('reader', 'original')
        self.assertIsNotNone(stored)
        self.assertEqual(stored[1]['request_id'], 'original')

    def test_other_district_supplement_never_enters_local_receipt(self):
        self.now = 1_000_020
        self.desk.clock = lambda: self.now
        self._load_observations([observation('desk-north', self.now - 30, self.now - 20, 12)], 0)
        local = self.query('north-only', district='北区')
        self.assertEqual({item['identifier'] for item in local['customs_desks']}, {'desk-north'})
        # Another district reports a brand new short queue edition.
        self._load_observations([observation('desk-south', self.now - 5, self.now - 2, 1, 'crowdsource')], 1)
        refreshed = self.query('north-only-2', district='北区')
        self.assertEqual({item['identifier'] for item in refreshed['customs_desks']}, {'desk-north'})
        self.assertNotIn('desk-south', refreshed['details']['signal_audit'])

    def test_expired_measurement_forces_uncertain_even_when_fallback_looks_safe(self):
        ttl = self.desk.settings['feature_ttl']
        self._load_observations([
            observation('desk-north', self.now - ttl - 60, self.now - ttl - 50, 5),
        ], 0)
        receipt = self.query('stale-trip')
        north_audit = receipt['details']['signal_audit']['desk-north']
        self.assertEqual(north_audit['reason'], 'expired_observation')
        window = next(w for w in receipt['trip_advice']['windows'] if w['identifier'] == 'desk-north')
        self.assertEqual(window['verdict'], 'uncertain')
        self.assertEqual(receipt['trip_advice']['verdict'], 'uncertain')
        self.assertTrue(any('expired_observation' in risk for risk in receipt['trip_advice']['risks']))

    def test_near_close_window_can_finish_is_recorded_with_full_basis(self):
        self.now = 2_000_000
        self._load_observations([observation('desk-north', self.now - 30, self.now - 20, 5)], 0, self.now)
        # Tight window: 5 min wait (300s) + 360s service = 660s; close in 700s fits with 40s slack
        # but the 180s safety buffer is not covered.
        self.desk.manage('stage', {
            'draft': 'tight', 'expected_generation': 1,
            'changes': [{'operation': 'upsert', 'sequence': 2, 'identifier': 'desk-north',
                         'title': '北区夜间窗口', 'detail': '夜间窗口 码头报关', 'source': '登记点1',
                         'district': '北区', 'category': '单证类别甲', 'tags': ['夜间窗口'], 'audience': ['public'],
                         'opens': self.now - 1000, 'closes': self.now + 700, 'capacity': 5,
                         'desk_grade': 3.0, 'fallback': 24, 'quality': 0.9, 'flags': []}],
        })
        self.desk.manage('publish', {'draft': 'tight', 'effective_at': self.now})
        receipt = self.query('tight-window')
        window = next(w for w in receipt['trip_advice']['windows'] if w['identifier'] == 'desk-north')
        self.assertEqual(window['verdict'], 'uncertain')
        self.assertEqual(window['slack_seconds'], 40)
        self.assertEqual(window['buffered_slack_seconds'], 40 - 180)
        self.assertIn('service_seconds=360', window['basis'])


if __name__ == '__main__':
    unittest.main()
