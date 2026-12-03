from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from quaybulletin.fixtures import load_settings
from quaybulletin.storage import NoticeLedger
from quaybulletin.bulletin_editions.contracts import BulletinEditionsEntry
from quaybulletin.queue_estimates.service import QueueEstimatesObservations
from quaybulletin.queue_estimates.history import signal_audit, select
from quaybulletin.queue_estimates.contracts import QueueEstimatesObservation


def obs(identifier, sampled, received, value, origin='registered', schema=2, unit='min'):
    return QueueEstimatesObservation(identifier, sampled, received, schema, unit, value, origin)


class TestSameMinuteSuppression(unittest.TestCase):
    def setUp(self):
        self.settings = load_settings()
        # Anchor so every sampled value in these cases shares the same whole-minute bucket.
        self.at = 1780001250

    def feature(self, history, baseline=24):
        return select(history, self.at, baseline, self.settings)

    def test_unverified_short_report_cannot_displace_prior_second_multi_origin_measurement(self):
        history = (
            obs('desk', self.at - 20, self.at - 10, 12, 'registered'),
            obs('desk', self.at - 18, self.at - 9, 14, 'patrol'),
            # A single unverified very short queue arrives seconds later inside the same sampled minute.
            obs('desk', self.at - 5, self.at - 2, 1, 'crowdsource'),
        )
        feature = self.feature(history)
        self.assertIsNone(feature.reason)
        self.assertEqual(feature.value, 13)  # median of 12 and 14, short report ignored
        self.assertEqual(len(feature.suppressed), 1)
        suppressed = feature.suppressed[0]
        self.assertEqual(suppressed['reason'], 'unverified_short_report_suppressed')
        self.assertEqual(suppressed['origin'], 'crowdsource')
        self.assertEqual(suppressed['value'], 1)
        self.assertEqual(sorted(suppressed['detail']['trusted_origins']), ['patrol', 'registered'])

    def test_unverified_report_is_used_when_no_trusted_vote_exists(self):
        history = (
            obs('desk', self.at - 5, self.at - 2, 2, 'crowdsource'),
            obs('desk', self.at - 4, self.at - 1, 4, 'passerby'),
        )
        feature = self.feature(history)
        self.assertIsNone(feature.reason)
        self.assertEqual(feature.value, 3)
        self.assertFalse(feature.suppressed)

    def test_unverified_long_report_is_not_treated_as_short_queue(self):
        history = (
            obs('desk', self.at - 20, self.at - 10, 12, 'registered'),
            obs('desk', self.at - 5, self.at - 2, 30, 'crowdsource'),
        )
        feature = self.feature(history)
        # 30 minutes exceeds the short-report threshold, so it is a normal competing origin vote.
        self.assertFalse(feature.suppressed)
        self.assertEqual(sorted(origin for origin, _ in feature.observations), ['crowdsource', 'registered'])

    def test_older_minute_observations_do_not_enter_live_median(self):
        history = (
            obs('desk', self.at - 65, self.at - 60, 2, 'registered'),
            obs('desk', self.at - 10, self.at - 5, 20, 'registered'),
        )
        feature = self.feature(history)
        self.assertEqual(feature.value, 20)
        self.assertEqual(feature.observations, (('registered', self.at - 10),))


class TestStaleReasonsAndAudit(unittest.TestCase):
    def setUp(self):
        self.settings = load_settings()
        self.at = 1780001250

    def test_expired_feature_records_rejected_evidence(self):
        stale = (obs('desk', self.at - self.settings['feature_ttl'] - 10,
                     self.at - self.settings['feature_ttl'] - 5, 8),)
        feature = select(stale, self.at, 24, self.settings)
        self.assertEqual(feature.reason, 'expired_observation')
        self.assertEqual(feature.value, 24)
        self.assertEqual(feature.rejected[0]['reason'], 'expired_observation')

    def test_incompatible_schema_is_listed_in_rejected(self):
        bad = (obs('desk', self.at - 10, self.at - 5, 8, schema=9, unit='s'),)
        feature = select(bad, self.at, 24, self.settings)
        self.assertEqual(feature.reason, 'incompatible_schema')
        self.assertEqual(feature.rejected[0]['reason'], 'incompatible_schema')

    def test_signal_audit_carries_adopted_suppressed_and_rejected_lists(self):
        history = (
            obs('desk', self.at - 20, self.at - 10, 12, 'registered'),
            obs('desk', self.at - 5, self.at - 2, 1, 'crowdsource'),
        )
        signals = {'desk': select(history, self.at, 24, self.settings)}
        audit = signal_audit(signals)['desk']
        self.assertEqual(audit['adopted'], [{'origin': 'registered', 'sampled': self.at - 20}])
        self.assertEqual(audit['suppressed'][0]['reason'], 'unverified_short_report_suppressed')
        self.assertEqual(audit['rejected'], [])


class TestPersistedRejections(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.ledger = NoticeLedger(Path(folder.name) / 'reject.sqlite3')
        self.features = QueueEstimatesObservations(load_settings())
        self.entry = BulletinEditionsEntry.read({
            'identifier': 'notice-a', 'title': '柜', 'detail': '夜间窗口', 'source': '登记点1',
            'district': '北区', 'category': '单证类别甲', 'tags': ['夜间窗口'], 'audience': ['public'],
            'opens': 1, 'closes': 2_000_000_000, 'capacity': 5, 'desk_grade': 3.0,
            'fallback': 24, 'quality': 0.9, 'flags': [],
        })

    def load(self, rows, generation=0, effective=100):
        form = {'expected_generation': generation, 'effective_at': effective, 'rows': rows}
        with self.ledger.transaction(writing=True) as tx:
            return self.features.append(tx, form)

    def test_clock_order_rejection_is_persisted_and_visible_to_later_reads(self):
        good = {'identifier': 'notice-a', 'field': 'queue_minutes', 'sampled': 200,
                'received': 210, 'schema': 2, 'unit': 'min', 'value': 9, 'origin': 'registered'}
        bad = {'identifier': 'notice-a', 'field': 'queue_minutes', 'sampled': 220,
               'received': 215, 'schema': 2, 'unit': 'min', 'value': 2, 'origin': 'registered'}
        report = self.load([good, bad])
        self.assertEqual([row['reason'] for row in report['rejected']], ['observation_clock_order'])
        with self.ledger.transaction() as tx:
            marker, signals = self.features.at(tx, (self.entry,), 500)
        audit = signals['notice-a'].rejected
        self.assertEqual(len(audit), 1)
        self.assertEqual(audit[0]['reason'], 'observation_clock_order')
        self.assertEqual(audit[0]['observation']['value'], 2)
        # The rejected row never entered the stored edition.
        self.assertEqual(signals['notice-a'].value, 9)

    def test_late_correction_is_rejected_on_conflict_and_bad_value_never_takes_effect(self):
        first = {'identifier': 'notice-a', 'field': 'queue_minutes', 'sampled': 200,
                 'received': 210, 'schema': 2, 'unit': 'min', 'value': 9, 'origin': 'registered'}
        # A late re-delivery of the same sampling moment with a changed value: same desk/sampled/
        # schema/origin but a new received timestamp, so the two readings directly contradict.
        corrected = dict(first, received=240, value=3)
        report = self.load([first, corrected])
        self.assertTrue(all(row['reason'] == 'conflicting_observation' for row in report['rejected']))
        with self.ledger.transaction() as tx:
            _, signals = self.features.at(tx, (self.entry,), 500)
        # The disputed measurement is retired; the register fallback is used, never the bad value.
        self.assertEqual(signals['notice-a'].value, self.entry.estimated_queue_min)
        reasons = {row['reason'] for row in signals['notice-a'].rejected}
        self.assertEqual(reasons, {'conflicting_observation'})

    def test_rejections_remain_hidden_before_their_effective_time(self):
        good = {'identifier': 'notice-a', 'field': 'queue_minutes', 'sampled': 850,
                'received': 855, 'schema': 2, 'unit': 'min', 'value': 9, 'origin': 'registered'}
        # received < sampled is rejected at ingestion; the stored good row keeps the feature live.
        bad = {'identifier': 'notice-a', 'field': 'queue_minutes', 'sampled': 860,
               'received': 215, 'schema': 2, 'unit': 'min', 'value': 2, 'origin': 'registered'}
        self.load([good], 0, 100)
        self.load([bad], 1, 800)
        with self.ledger.transaction() as tx:
            _, early = self.features.at(tx, (self.entry,), 500)
            _, late = self.features.at(tx, (self.entry,), 900)
        self.assertEqual(early['notice-a'].rejected, ())
        self.assertIn('observation_clock_order', [row['reason'] for row in late['notice-a'].rejected])


if __name__ == '__main__':
    unittest.main()
