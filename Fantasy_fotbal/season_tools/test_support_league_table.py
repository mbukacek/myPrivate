import unittest

import pandas as pd

from support_league_table import cutoff_target, standings_table, top_n_cutoff_history, weekly_team_results


def _week(week, games):
    return [{'week': week, 'matchup_id': i, 'team_home': h, 'team_away': a, 'score_home': sh, 'score_away': sa,
             'winner': 'HOME' if sh > sa else 'AWAY', 'result_locked': True} for i, (h, a, sh, sa) in enumerate(games)]


def _schedule():
    # 6 teams, top-5 point: only the lowest score misses it
    rows = _week(1, [('A', 'B', 120, 119), ('C', 'D', 90, 140), ('E', 'F', 100, 101)])
    rows += _week(2, [('A', 'C', 80, 150), ('B', 'D', 130, 125), ('E', 'F', 110, 100)])
    rows.append({'week': 3, 'matchup_id': 9, 'team_home': 'A', 'team_away': 'B', 'score_home': 0, 'score_away': 0,
                 'winner': 'UNDECIDED', 'result_locked': False})
    return pd.DataFrame(rows)


class LeagueTableTest(unittest.TestCase):
    def test_week_gives_h2h_and_top_n_points(self):
        weekly = weekly_team_results(_schedule())
        self.assertEqual(sorted(weekly['week'].unique()), [1, 2])   # unlocked week ignored
        b1 = weekly[(weekly['week'] == 1) & (weekly['team'] == 'B')].iloc[0]
        self.assertEqual((b1['h2h_w'], b1['top_n_w'], b1['week_w'], b1['week_l']), (0, 1, 1, 1))   # lost 119:120 but top 5
        c1 = weekly[(weekly['week'] == 1) & (weekly['team'] == 'C')].iloc[0]
        self.assertEqual((c1['week_w'], c1['week_l']), (0, 2))     # lowest score, lost

    def test_standings_order_and_record(self):
        table = standings_table(weekly_team_results(_schedule()))
        a = table[table['team'] == 'A'].iloc[0]
        self.assertEqual((a['W'], a['L']), (2, 2))     # wk1 win + top5, wk2 loss + lowest score
        self.assertEqual(table.iloc[0]['team'], 'D')   # D: wk1 2-0, wk2 loss but top5 -> 3-1, best PF among 3-1
        self.assertEqual(table['W'].sum() + table['L'].sum(), 6 * 2 * 2)

    def test_cutoff_history_and_target(self):
        history = top_n_cutoff_history(weekly_team_results(_schedule()), our_team='A')
        w1 = history[history['week'] == 1].iloc[0]
        self.assertEqual(w1['top_n_cutoff'], 100)
        self.assertEqual(w1['first_out_score'], 90)
        self.assertEqual(w1['our_margin'], 20)
        self.assertEqual(cutoff_target(history), 100)   # max cutoff of the last weeks (wk1 100, wk2 100)
        self.assertEqual(cutoff_target(history.assign(top_n_cutoff=[100, 112])), 112)


if __name__ == '__main__':
    unittest.main()
