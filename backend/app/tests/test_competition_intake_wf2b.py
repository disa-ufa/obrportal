import unittest
from datetime import datetime, timedelta, timezone
from app.services.competition_intake import intake_open


class IntakeTests(unittest.TestCase):
    def test_matrix(self):
        start = datetime(2026, 12, 1, tzinfo=timezone.utc)
        end = start + timedelta(days=1)
        for stage in ('draft', 'registration', 'review', 'final', 'closed', 'archived'):
            for enabled in (True, False, None, 1, 'true'):
                for now in (start-timedelta(microseconds=1), start, end-timedelta(microseconds=1), end):
                    with self.subTest(stage=stage, enabled=enabled, now=now):
                        self.assertEqual(intake_open(enabled, stage, start, end, now), enabled is True and stage in ('registration','review') and start <= now < end)

    def test_malformed_and_extension(self):
        now = datetime(2026, 12, 1, tzinfo=timezone.utc)
        for a,b,t in ((None, now, now), (now, None, now), (now, now, now), (now.replace(tzinfo=None), now, now), (now, now+timedelta(days=1), now.replace(tzinfo=None))):
            self.assertFalse(intake_open(True, 'registration', a,b,t))
        self.assertFalse(intake_open(True, 'review', now-timedelta(days=1), now, now))
        self.assertTrue(intake_open(True, 'review', now-timedelta(days=1), now+timedelta(days=1), now))
