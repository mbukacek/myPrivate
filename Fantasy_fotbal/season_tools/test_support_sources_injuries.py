"""Parsing of ESPN injury entries (league feed + athlete endpoint) — pure, no network."""
import unittest

from support_sources import parse_espn_athlete_injury, parse_espn_injury_entry


def _entry(**overrides):
    entry = {
        'status': 'Injured Reserve', 'date': '2026-11-22T01:25Z',
        'shortComment': 'Nacua (knee/toe) is expected to be sidelined 4-to-5 months after surgery.',
        'longComment': 'He will be done for the season.',
        'type': {'description': 'Injured Reserve'},
        'details': {'type': 'Knee - MCL', 'detail': 'Surgery', 'side': 'Right', 'returnDate': '2027-02-15T00:00:00.000+00:00'},
    }
    entry.update(overrides)
    return entry


class ParseEspnInjuryEntryTests(unittest.TestCase):
    def test_body_part_detail_and_return_date_come_from_details(self):
        row = parse_espn_injury_entry(_entry())
        self.assertEqual(row['injury_type'], 'Knee - MCL (Surgery)')
        self.assertEqual(row['expected_return'], '2027-02-15')
        self.assertEqual(row['long_note'], 'He will be done for the season.')

    def test_without_details_falls_back_to_status_word(self):
        row = parse_espn_injury_entry(_entry(details=None))
        self.assertEqual(row['injury_type'], 'Injured Reserve')
        self.assertIsNone(row['expected_return'])

    def test_not_specified_detail_is_omitted(self):
        row = parse_espn_injury_entry(_entry(details={'type': 'Toe', 'detail': 'Not Specified', 'returnDate': '2026-12-20'}))
        self.assertEqual(row['injury_type'], 'Toe')


class ParseEspnAthleteInjuryTests(unittest.TestCase):
    def test_latest_injury_of_the_athlete(self):
        payload = {'athlete': {'displayName': 'Puka Nacua', 'team': {'abbreviation': 'LAR'}, 'injuries': [
            _entry(date='2026-11-22T01:25:00.000+00:00'),
            _entry(date='2026-11-15T16:00:00.000+00:00', shortComment='expected back mid-December', details={'type': 'Knee'}),
        ]}}
        row = parse_espn_athlete_injury(payload, '4426515')
        self.assertEqual(row['espn_athlete_id'], '4426515')
        self.assertEqual(row['report_date'], '2026-11-22T01:25Z')   # same format as the league feed
        self.assertEqual(row['expected_return'], '2027-02-15')
        self.assertEqual(row['team'], 'LAR')

    def test_no_injury_listed(self):
        self.assertIsNone(parse_espn_athlete_injury({'athlete': {'displayName': 'X', 'injuries': []}}, '1'))


if __name__ == '__main__':
    unittest.main()
