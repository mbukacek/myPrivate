"""Fantasy Football 2026 deterministic engine — ESPN league 725845, v0.3.

Source of truth for custom scoring, calibrated league-specific bonuses, VOR,
D/ST valuation and draft-time recommendation data.
"""
from __future__ import annotations
import argparse, json, math, re
from pathlib import Path
import pandas as pd

TEAM_ALIASES = {"BAL":"BLT","HOU":"HST","ARI":"ARZ","CLE":"CLV","JAC":"JAX"}

def normalize_team(team: str) -> str: return TEAM_ALIASES.get(team,team)
def normalize_name(name: str) -> str:
    s=name.lower().replace('’',"'")
    s=re.sub(r"\b(iii|ii|iv|jr\.?|sr\.?)\b","",s)
    s=s.replace("kenneth walker","ken walker").replace("kenny gainwell","kenneth gainwell")
    return re.sub(r"[^a-z0-9]+","",s)
def player_key(name: str, team: str) -> str: return f"{normalize_name(name)}|{normalize_team(team)}"

def load_inputs(path: str|Path) -> dict:
    with open(path,encoding='utf-8') as f: return json.load(f)

def score_qb_core(row) -> float:
    return .05*float(row['pass_yd'])+6*float(row['pass_td'])-2*float(row['int'])-1*float(row['sacks'])+.1*float(row['rush_yd'])+6*float(row['rush_td'])
def score_skill_core(row) -> float:
    return .1*(float(row['rush_yd'])+float(row['rec_yd']))+6*(float(row['rush_td'])+float(row['rec_td']))

def normal_cdf(z: float) -> float: return .5*(1+math.erf(z/math.sqrt(2)))
def lognormal_survival(threshold: float, mean: float, cv: float) -> float:
    if mean<=0 or threshold<=0: return 0.0
    s2=math.log(1+cv*cv); s=math.sqrt(s2); mu=math.log(mean)-s2/2
    return max(0.0,min(1.0,1-normal_cdf((math.log(threshold)-mu)/s)))
def expected_threshold_games(total_yards: float,games: float,cv: float,threshold: float) -> float:
    if games<=0: return 0.0
    return games*lognormal_survival(threshold,total_yards/games,cv)

def recompute_league_specific(row: dict,pos: str,payload: dict) -> dict:
    """Recompute calibrated non-core components from raw source projection."""
    model=payload['league_specific_model']; cvs=model['yardage_distribution']['cv']; g=float(row['games'])
    c={}
    if pos=='QB':
        n300=expected_threshold_games(row['pass_yd'],g,cvs['QB_pass_yards'],300)
        n400=expected_threshold_games(row['pass_yd'],g,cvs['QB_pass_yards'],400)
        c['pass_300_399_games']=max(0,n300-n400); c['pass_400_plus_games']=n400
        c['pass_game_bonus_pts']=c['pass_300_399_games']+2*n400
        n100=expected_threshold_games(row['rush_yd'],g,cvs['QB_rush_yards'],100); n200=expected_threshold_games(row['rush_yd'],g,cvs['QB_rush_yards'],200)
        c['rush_100_199_games']=max(0,n100-n200); c['rush_200_plus_games']=n200; c['rush_game_bonus_pts']=c['rush_100_199_games']+2*n200
        c['rec_100_199_games']=c['rec_200_plus_games']=c['rec_game_bonus_pts']=0.0
    else:
        n100=expected_threshold_games(row['rush_yd'],g,cvs[f'{pos}_rush_yards'],100); n200=expected_threshold_games(row['rush_yd'],g,cvs[f'{pos}_rush_yards'],200)
        c['rush_100_199_games']=max(0,n100-n200); c['rush_200_plus_games']=n200; c['rush_game_bonus_pts']=c['rush_100_199_games']+2*n200
        n100=expected_threshold_games(row['rec_yd'],g,cvs[f'{pos}_rec_yards'],100); n200=expected_threshold_games(row['rec_yd'],g,cvs[f'{pos}_rec_yards'],200)
        c['rec_100_199_games']=max(0,n100-n200); c['rec_200_plus_games']=n200; c['rec_game_bonus_pts']=c['rec_100_199_games']+2*n200
        c['pass_300_399_games']=c['pass_400_plus_games']=c['pass_game_bonus_pts']=0.0
    # Materialized high-variance priors are intentionally used here; builder records derivation metadata.
    mat=row.get('league_specific',{})
    for k in ('td40_exp','td50_exp','bonus_pts','fumbles_lost_exp','fumble_pts','return_history','return_bonus_pts'):
        c[k]=mat.get(k,0.0 if k!='return_history' else {})
    c['league_specific_bonus_pts']=sum(float(c[x]) for x in ('pass_game_bonus_pts','rush_game_bonus_pts','rec_game_bonus_pts','bonus_pts','fumble_pts','return_bonus_pts'))
    return c

def _projection_frame(records,pos,payload) -> pd.DataFrame:
    rows=[]
    for raw in records:
        r=dict(raw); core=score_qb_core(r) if pos=='QB' else score_skill_core(r)
        ls=recompute_league_specific(r,pos,payload); total=core+ls['league_specific_bonus_pts']
        r.update({'pos':pos,'key':player_key(r['player'],r['team']),'custom_core_pts_calc':core,'league_specific_bonus_pts_calc':ls['league_specific_bonus_pts'],'custom_total_pts_calc':total,'ppg_calc':total/float(r['games'])})
        rows.append(r)
    return pd.DataFrame(rows)

def all_offense(payload: dict) -> pd.DataFrame:
    return pd.concat([
        _projection_frame(payload['qb_projections'],'QB',payload),_projection_frame(payload['rb_projections'],'RB',payload),
        _projection_frame(payload['wr_projections'],'WR',payload),_projection_frame(payload['te_projections'],'TE',payload)
    ],ignore_index=True,sort=False)

def build_board(payload: dict, top_market: int|None=200) -> tuple[pd.DataFrame,dict]:
    proj=all_offense(payload)
    qb=proj[proj.pos=='QB']; rb=proj[proj.pos=='RB']; wr=proj[proj.pos=='WR']
    rep=payload['replacement']
    baselines={
        'QB':float(qb.nlargest(int(rep['QB_rank']),'custom_total_pts_calc').iloc[-1]['custom_total_pts_calc']),
        'RB':float(rb.nlargest(int(rep['RB_rank']),'custom_total_pts_calc').iloc[-1]['custom_total_pts_calc']),
        'WR':float(wr.nlargest(int(rep['WR_rank']),'custom_total_pts_calc').iloc[-1]['custom_total_pts_calc']),
    }; baselines['TE']=baselines['WR']
    market=pd.DataFrame(payload['market']); market['key']=[player_key(n,t) for n,t in zip(market.player,market.team)]
    market=market[market.pos.isin(['QB','RB','WR','TE'])]
    if top_market is not None: market=market[market.espn_rank<=top_market]
    b=market.merge(proj[['key','player','team','pos','games','custom_core_pts_calc','league_specific_bonus_pts_calc','custom_total_pts_calc','ppg_calc']],on='key',how='inner',suffixes=('','_proj'))
    b['replacement_pts']=b['pos'].map(baselines); b['vor']=b['custom_total_pts_calc']-b['replacement_pts']
    # rank all joined offense by roster-aware VOR
    b=b.sort_values(['vor','custom_total_pts_calc'],ascending=False).reset_index(drop=True); b['custom_rank']=range(1,len(b)+1)
    b['market_gap']=b['espn_rank']-b['custom_rank']; b['market_round']=((b.espn_rank-1)//10+1).astype(int)
    def tier(v):
        if v>=110:return 'S'
        if v>=85:return 'A'
        if v>=65:return 'B'
        if v>=45:return 'C'
        if v>=25:return 'D'
        if v>=10:return 'E'
        return 'F'
    def flag(g):
        if g>=20:return 'STRONG TARGET'
        if g>=10:return 'TARGET'
        if g<=-20:return 'AVOID AT ESPN PRICE'
        if g<=-10:return 'OVERPRICED'
        return 'FAIR'
    b['tier']=b.vor.map(tier); b['value_flag']=b.market_gap.map(flag)
    return b,baselines

def build_dst_board(payload:dict)->pd.DataFrame:
    d=pd.DataFrame(payload['dst_2025']).copy().sort_values('custom_total_pts',ascending=False).reset_index(drop=True)
    d['custom_dst_rank']=range(1,len(d)+1)
    d['market_gap_dst']=d.apply(lambda r: (r['espn_pos_rank']-r['custom_dst_rank']) if pd.notna(r.get('espn_pos_rank')) else None,axis=1)
    return d

def validate_inputs(payload:dict)->list[dict]:
    out=[]
    def add(name,ok,detail):out.append({'test':name,'pass':bool(ok),'detail':str(detail)})
    market=pd.DataFrame(payload['market']); ranks=sorted(market.espn_rank.astype(int))
    add('ESPN market ranks contiguous',ranks==list(range(1,301)),f'{len(ranks)} rows')
    add('Market normalized keys unique',market.assign(key=[player_key(n,t) for n,t in zip(market.player,market.team)]).key.is_unique,'player+team')
    proj=all_offense(payload); add('165 offensive projections loaded',len(proj)==165,len(proj))
    add('Core scoring materialization reconciles',float((proj.custom_core_pts_calc-proj.custom_core_pts).abs().max())<1e-8,float((proj.custom_core_pts_calc-proj.custom_core_pts).abs().max()))
    # materialized total reconciliation
    mat=[]
    for key,pos in [('qb_projections','QB'),('rb_projections','RB'),('wr_projections','WR'),('te_projections','TE')]:
        for r in payload[key]: mat.append(abs((score_qb_core(r) if pos=='QB' else score_skill_core(r))+r['league_specific']['league_specific_bonus_pts']-r['custom_total_pts']))
    add('League-specific total reconciles',max(mat)<1e-8,max(mat))
    # threshold invariants
    bad=0
    for key in ['qb_projections','rb_projections','wr_projections','te_projections']:
        for r in payload[key]:
            ls=r['league_specific']; g=r['games']
            if ls['pass_300_399_games']+ls['pass_400_plus_games']>g+1e-9 or ls['rush_100_199_games']+ls['rush_200_plus_games']>g+1e-9 or ls['rec_100_199_games']+ls['rec_200_plus_games']>g+1e-9 or ls['td50_exp']>ls['td40_exp']+1e-9:bad+=1
    add('Threshold/long-TD invariants',bad==0,bad)
    dst=build_dst_board(payload); add('32 D/ST rows',len(dst)==32,len(dst)); add('D/ST totals finite',dst.custom_total_pts.notna().all() and (dst.custom_total_pts>0).all(),f"min {dst.custom_total_pts.min():.1f}")
    b,base=build_board(payload,200); add('Top-200 market offense joins projections',len(b)>=150,len(b)); add('Ranks unique',b.custom_rank.is_unique,len(b))
    # structural behavior
    rank=dict(zip(b.player,b.custom_rank)); espn=dict(zip(b.player,b.espn_rank))
    add('Custom QB scoring boosts Josh Allen',rank.get('Josh Allen',999)<espn.get('Josh Allen',0),f"custom {rank.get('Josh Allen')} vs ESPN {espn.get('Josh Allen')}")
    add('No mandatory TE discounts Brock Bowers',rank.get('Brock Bowers',0)>espn.get('Brock Bowers',999),f"custom {rank.get('Brock Bowers')} vs ESPN {espn.get('Brock Bowers')}")
    return out

def recommend_available(board:pd.DataFrame,unavailable:set[str]|None=None,n:int=12)->pd.DataFrame:
    unavailable=unavailable or set(); return board[~board.key.isin(unavailable)].head(n).copy()

def main():
    ap=argparse.ArgumentParser(); ap.add_argument('--data',default='fantasy_2026_inputs.json'); ap.add_argument('--top',type=int,default=30); ap.add_argument('--validate',action='store_true'); ap.add_argument('--dst',action='store_true'); args=ap.parse_args()
    p=load_inputs(args.data)
    if args.validate:
        tests=validate_inputs(p)
        for t in tests:print(('PASS' if t['pass'] else 'FAIL'),'-',t['test'],'-',t['detail'])
        if not all(x['pass'] for x in tests):raise SystemExit(1)
    if args.dst:
        print(build_dst_board(p)[['custom_dst_rank','team','custom_total_pts','custom_ppg','espn_pos_rank','market_gap_dst']].head(args.top).to_string(index=False));return
    b,base=build_board(p,200);print('Replacement levels',base);print(b[['custom_rank','tier','player','pos','team','custom_total_pts_calc','league_specific_bonus_pts_calc','vor','espn_rank','market_gap','value_flag']].head(args.top).to_string(index=False))
if __name__=='__main__':main()
