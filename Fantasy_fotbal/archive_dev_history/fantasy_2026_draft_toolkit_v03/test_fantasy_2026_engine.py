import os, tempfile, unittest
from fantasy_2026_engine import (
    score_qb_core, score_skill_core, lognormal_survival, expected_threshold_games,
    load_inputs, validate_inputs, build_board, build_dst_board
)
from fantasy_2026_draft_tracker import DraftTracker, snake_owner_slot, picks_for_slot

DATA='/mnt/data/fantasy_2026_inputs.json'

class TestScoring(unittest.TestCase):
    def test_qb_hand_fixture(self):
        r={'pass_yd':4000,'pass_td':30,'int':10,'sacks':30,'rush_yd':300,'rush_td':5}
        self.assertAlmostEqual(score_qb_core(r),390.0)
    def test_skill_hand_fixture(self):
        r={'rush_yd':1000,'rush_td':10,'rec_yd':500,'rec_td':5}
        self.assertAlmostEqual(score_skill_core(r),240.0)
    def test_lognormal_monotone(self):
        self.assertGreater(lognormal_survival(100,80,.6),lognormal_survival(200,80,.6))
    def test_threshold_never_exceeds_games(self):
        self.assertLessEqual(expected_threshold_games(1800,17,.72,100),17)

class TestSnapshot(unittest.TestCase):
    @classmethod
    def setUpClass(cls): cls.p=load_inputs(DATA)
    def test_all_engine_validation(self):
        failed=[x for x in validate_inputs(self.p) if not x['pass']]
        self.assertEqual(failed,[],failed)
    def test_model_version(self): self.assertEqual(self.p['model_version'],'v0.3-draft-calibrated')
    def test_165_players_enriched(self):
        rows=sum((self.p[k] for k in ['qb_projections','rb_projections','wr_projections','te_projections']),[])
        self.assertEqual(len(rows),165); self.assertTrue(all('league_specific' in r for r in rows))
    def test_long_td_nested(self):
        for k in ['qb_projections','rb_projections','wr_projections','te_projections']:
            for r in self.p[k]: self.assertLessEqual(r['league_specific']['td50_exp'],r['league_specific']['td40_exp']+1e-9)
    def test_return_prior_rashid_shaheed(self):
        r=next(x for x in self.p['wr_projections'] if x['player']=='Rashid Shaheed')
        h=r['league_specific']['return_history']; self.assertEqual((h['kr_yd'],h['pr_yd'],h['kr_td'],h['pr_td']),(447,339,1,1))
        self.assertAlmostEqual(r['league_specific']['return_bonus_pts'],90.6*.35,places=6)
    def test_all_players_have_return_status(self):
        rows=sum((self.p[k] for k in ['qb_projections','rb_projections','wr_projections','te_projections']),[])
        self.assertTrue(all(r['league_specific']['return_history']['status'] for r in rows))
    def test_dst_full_and_known_blocks(self):
        dst={r['team']:r for r in self.p['dst_2025']}; self.assertEqual(len(dst),32)
        self.assertEqual(dst['PHI']['blocks_2025'],4) # 2 FG + 1 XP + 1 punt block
        self.assertEqual(dst['NYJ']['blocks_2025'],1)
    def test_jets_historical_return_component(self):
        x=next(r for r in self.p['dst_2025'] if r['team']=='NYJ')
        raw=.1*(x['kr_yd_2025']+x['pr_yd_2025'])+6*(x['kr_td_2025']+x['pr_td_2025'])
        self.assertAlmostEqual(raw,284.6)
    def test_dst_board(self):
        d=build_dst_board(self.p); self.assertEqual(list(d.custom_dst_rank),list(range(1,33)))
        self.assertIn(d.iloc[0].team,{'HOU','DEN','SEA','MIN','JAC'})
    def test_structural_ranks(self):
        b,_=build_board(self.p,300); r=b.set_index('player')
        self.assertLess(r.loc['Josh Allen','custom_rank'],r.loc['Josh Allen','espn_rank'])
        self.assertGreater(r.loc['Brock Bowers','custom_rank'],r.loc['Brock Bowers','espn_rank'])

class TestDraftTracker(unittest.TestCase):
    def test_snake_mapping(self):
        self.assertEqual(picks_for_slot(1)[:5],[1,20,21,40,41]); self.assertEqual(picks_for_slot(10)[:5],[10,11,30,31,50])
        self.assertEqual(snake_owner_slot(16),5); self.assertEqual(snake_owner_slot(25),5)
    def test_pick_inference_and_undo(self):
        with tempfile.TemporaryDirectory() as td:
            st=os.path.join(td,'state.json'); t=DraftTracker(DATA,st,5)
            for q in ['gibbs','bijan','jamarr','nacua']: t.pick(q)
            x=t.pick('jonathan taylor'); self.assertEqual(x['overall'],5); self.assertEqual(x['owner'],'ME')
            self.assertEqual(t.roster_counts()['RB'],1); y=t.undo(); self.assertEqual(y['name'],'Jonathan Taylor'); self.assertEqual(t.current_pick,5)
    def test_fuzzy_unique(self):
        with tempfile.TemporaryDirectory() as td:
            t=DraftTracker(DATA,os.path.join(td,'s.json'),5); self.assertEqual(t.resolve('jsn')['name'],'Jaxon Smith-Njigba')
    def test_recommendations_have_survival(self):
        with tempfile.TemporaryDirectory() as td:
            t=DraftTracker(DATA,os.path.join(td,'s.json'),5); rec=t.recommendations(8)
            self.assertEqual(len(rec),8); self.assertTrue(rec['survival'].notna().all())

if __name__=='__main__': unittest.main()
