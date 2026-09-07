import os, tempfile, unittest
from fantasy_2026_engine_v031 import (
    score_qb_core, score_skill_core, load_inputs, validate_inputs,
    build_board, build_dst_board, build_kicker_board, player_key
)
from fantasy_2026_draft_tracker_v031 import DraftTracker, snake_owner_slot, picks_for_slot

DATA='/mnt/data/fantasy_2026_inputs_v031.json'

class TestScoring(unittest.TestCase):
    def test_qb_hand_fixture(self):
        r={'pass_yd':4000,'pass_td':30,'int':10,'sacks':30,'rush_yd':300,'rush_td':5}
        self.assertAlmostEqual(score_qb_core(r),390.0)
    def test_skill_hand_fixture(self):
        r={'rush_yd':1000,'rush_td':10,'rec_yd':500,'rec_td':5}
        self.assertAlmostEqual(score_skill_core(r),240.0)

class TestUniverse(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.p=load_inputs(DATA)

    def test_engine_validations(self):
        failed=[x for x in validate_inputs(self.p) if not x['pass']]
        self.assertEqual(failed,[],failed)

    def test_exact_universe_sizes(self):
        self.assertEqual(len(self.p['offense_universe']),300)
        self.assertEqual(len(self.p['dst_2025']),32)
        self.assertEqual(len(self.p['kickers_2026']),32)

    def test_projection_counts_by_position(self):
        self.assertEqual(len(self.p['qb_projections']),37)
        self.assertEqual(len(self.p['rb_projections']),96)
        self.assertEqual(len(self.p['wr_projections']),119)
        self.assertEqual(len(self.p['te_projections']),48)

    def test_quality_split(self):
        rows=sum((self.p[k] for k in ['qb_projections','rb_projections','wr_projections','te_projections']),[])
        full=sum(not r['is_estimated'] for r in rows)
        est=sum(bool(r['is_estimated']) for r in rows)
        self.assertEqual((full,est),(165,135))

    def test_stars_remain_full_projection(self):
        checks=['Lamar Jackson','Derrick Henry','Nico Collins','Trey McBride','Cam Ward']
        board,_=build_board(self.p,None)
        for name in checks:
            row=board[board.player==name]
            self.assertEqual(len(row),1,name)
            self.assertEqual(row.iloc[0].projection_quality,'FULL_ESPN_CLAY',name)

    def test_full_board_300_unique(self):
        b,_=build_board(self.p,None)
        self.assertEqual(len(b),300)
        self.assertTrue(b['key'].is_unique)
        self.assertEqual(list(b.custom_rank),list(range(1,301)))

    def test_deep_players_visible(self):
        b,_=build_board(self.p,None)
        for name in ['Christian Kirk',"J'Mari Taylor",'Mason Taylor']:
            self.assertIn(name,set(b.player))
        self.assertEqual(b[b.player=='Mason Taylor'].iloc[0].projection_quality,'TAIL_ESTIMATE')

    def test_special_teams_boards(self):
        self.assertEqual(len(build_dst_board(self.p)),32)
        self.assertEqual(len(build_kicker_board(self.p)),32)

class TestTracker(unittest.TestCase):
    def test_snake_mapping(self):
        self.assertEqual(picks_for_slot(1)[:5],[1,20,21,40,41])
        self.assertEqual(picks_for_slot(10)[:5],[10,11,30,31,50])

    def test_catalog_contains_all_classes(self):
        with tempfile.TemporaryDirectory() as td:
            t=DraftTracker(DATA,os.path.join(td,'s.json'),5)
            c=t.catalog
            self.assertEqual(sum(x['pos'] in ('QB','RB','WR','TE') for x in c),300)
            self.assertEqual(sum(x['pos']=='DST' for x in c),32)
            self.assertEqual(sum(x['pos']=='K' for x in c),32)

    def test_resolve_deep_player(self):
        with tempfile.TemporaryDirectory() as td:
            t=DraftTracker(DATA,os.path.join(td,'s.json'),5)
            self.assertEqual(t.resolve('christian kirk')['name'],'Christian Kirk')

    def test_recommendations_have_quality(self):
        with tempfile.TemporaryDirectory() as td:
            t=DraftTracker(DATA,os.path.join(td,'s.json'),5)
            rec=t.recommendations(15)
            self.assertEqual(len(rec),15)
            self.assertTrue(rec['projection_quality'].notna().all())

    def test_pick_and_undo(self):
        with tempfile.TemporaryDirectory() as td:
            t=DraftTracker(DATA,os.path.join(td,'s.json'),5)
            for q in ['gibbs','bijan','jamarr','nacua']: t.pick(q)
            x=t.pick('jonathan taylor')
            self.assertEqual(x['overall'],5)
            self.assertEqual(x['owner'],'ME')
            self.assertEqual(t.undo()['name'],'Jonathan Taylor')

if __name__=='__main__':
    unittest.main()
