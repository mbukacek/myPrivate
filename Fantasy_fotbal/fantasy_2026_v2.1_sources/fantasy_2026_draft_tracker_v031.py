"""Fast local draft tracker v0.31 for ESPN league 725845.

Launch:
    python fantasy_2026_draft_tracker_v031.py --data fantasy_2026_inputs_v031.json --slot 5 --state practice_01.json

Fast commands:
    p gibbs                    record current pick
    p gibbs; bijan; jamarr     batch several picks
    rec                        recommendations
    roster                     your roster
    board rb                   top available offense by position
    dst                        all available D/ST by custom rank
    k                          kicker candidates
    find NAME                  search full catalog
    undo                       undo last pick
"""
from __future__ import annotations
import argparse, difflib, json
from pathlib import Path
from collections import Counter
import pandas as pd
from fantasy_2026_engine_v031 import (
    load_inputs, build_board, build_dst_board, build_kicker_board,
    normalize_name, player_key
)

N_TEAMS=10
N_ROUNDS=15
PLAYER_ALIASES={
    'jsn':'Jaxon Smith-Njigba',
    'cmc':'Christian McCaffrey',
    'arsb':'Amon-Ra St. Brown',
    'jamarr':"Ja'Marr Chase",
    'jt':'Jonathan Taylor',
}

def snake_owner_slot(overall_pick:int)->int:
    rnd=(overall_pick-1)//N_TEAMS+1
    within=(overall_pick-1)%N_TEAMS+1
    return within if rnd%2==1 else N_TEAMS+1-within

def picks_for_slot(slot:int,rounds:int=N_ROUNDS)->list[int]:
    return [(r-1)*N_TEAMS+(slot if r%2 else N_TEAMS+1-slot) for r in range(1,rounds+1)]

class DraftTracker:
    def __init__(self,data_path:str,state_path:str,slot:int|None=None):
        self.data_path=str(data_path)
        self.state_path=Path(state_path)
        self.payload=load_inputs(data_path)
        self.board,_=build_board(self.payload,None)
        self.dst=build_dst_board(self.payload)
        self.kickers=build_kicker_board(self.payload)
        self.catalog=self._catalog()

        if self.state_path.exists():
            self.state=json.load(open(self.state_path,encoding='utf-8'))
            if slot and int(self.state['slot'])!=int(slot):
                raise ValueError(f"State uses slot {self.state['slot']}, not {slot}")
        else:
            if not slot: raise ValueError('New tracker needs --slot 1..10')
            if not 1<=int(slot)<=10: raise ValueError('--slot must be 1..10')
            self.state={'version':'v0.31','slot':int(slot),'picks':[]}
            self.save()

    def _catalog(self):
        rows=[]
        # 300 offense
        for r in self.payload['offense_universe']:
            rows.append({
                'name':r['player'],'pos':r['pos'],'team':r['team'],
                'market_rank':r['market_rank'],'market_pos_rank':r['market_pos_rank'],
                'market_source':r['market_source'],
                'key':player_key(r['player'],r['team'])
            })
        # all 32 D/ST
        dst_market={r['team']:r for r in self.payload['dst_2025']}
        for tm,r in dst_market.items():
            rows.append({
                'name':f"{r['team_name']} D/ST",'pos':'DST','team':tm,
                'market_rank':r.get('espn_rank') or 999,
                'market_pos_rank':r.get('fantasypros_pos_rank') or r.get('espn_pos_rank') or 999,
                'market_source':'FantasyPros/ESPN D/ST',
                'key':player_key(f"{r['team_name']} D/ST",tm)
            })
        # all 32 kicker candidates
        for r in self.payload['kickers_2026']:
            rows.append({
                'name':r['player'],'pos':'K','team':r['team'],
                'market_rank':900+r['rank'],'market_pos_rank':r['rank'],
                'market_source':r['source'],
                'key':player_key(r['player'],r['team'])
            })
        # Ensure unique player keys.
        seen=set(); out=[]
        for r in rows:
            if r['key'] in seen: continue
            seen.add(r['key']); out.append(r)
        return out

    @property
    def current_pick(self): return len(self.state['picks'])+1
    @property
    def current_round(self): return (self.current_pick-1)//10+1
    def is_my_pick(self,p=None): return snake_owner_slot(p or self.current_pick)==int(self.state['slot'])
    def next_my_picks(self,n=3,from_pick=None):
        p=from_pick or self.current_pick
        return [x for x in picks_for_slot(int(self.state['slot'])) if x>=p][:n]
    def save(self):
        self.state_path.write_text(json.dumps(self.state,ensure_ascii=False,indent=2),encoding='utf-8')
    def drafted_keys(self): return {x['key'] for x in self.state['picks']}
    def my_picks(self): return [x for x in self.state['picks'] if x['owner']=='ME']
    def roster_counts(self): return Counter(x['pos'] for x in self.my_picks())

    def _matches(self,q):
        nq=normalize_name(q)
        available=[x for x in self.catalog if x['key'] not in self.drafted_keys()]
        alias_target=PLAYER_ALIASES.get(nq)
        if alias_target:
            target=normalize_name(alias_target)
            hit=[x for x in available if normalize_name(x['name'])==target]
            if hit:return hit
        exact=[x for x in available if normalize_name(x['name'])==nq]
        if exact:return exact
        sub=[x for x in available if nq and nq in normalize_name(x['name'])]
        if len(sub)==1:return sub
        names={normalize_name(x['name']):x for x in available}
        close=difflib.get_close_matches(nq,list(names),n=6,cutoff=.45)
        return [names[k] for k in close]

    def resolve(self,q):
        m=self._matches(q)
        if not m: raise ValueError(f"No available player matches '{q}'")
        if len(m)>1:
            sims=[difflib.SequenceMatcher(None,normalize_name(q),normalize_name(x['name'])).ratio() for x in m]
            if sims[0]>=.78 and (len(sims)<2 or sims[0]-sims[1]>=.12): return m[0]
            opts=', '.join(f"{x['name']} ({x['pos']} {x['team']})" for x in m[:6])
            raise ValueError('Ambiguous: '+opts)
        return m[0]

    def pick(self,q,force_owner=None):
        x=self.resolve(q); p=self.current_pick
        if p>150: raise ValueError('Draft already has 150 picks.')
        owner=force_owner or ('ME' if self.is_my_pick(p) else 'OTHER')
        self.state['picks'].append({
            'overall':p,'round':(p-1)//10+1,'slot':snake_owner_slot(p),
            'owner':owner,**x
        })
        self.save()
        return self.state['picks'][-1]

    def pick_many(self,text):
        return [self.pick(q) for q in [x.strip() for x in text.split(';') if x.strip()]]

    def undo(self):
        if not self.state['picks']: return None
        x=self.state['picks'].pop(); self.save(); return x

    def roster_table(self):
        return pd.DataFrame(self.my_picks()) if self.my_picks() else pd.DataFrame(
            columns=['overall','round','name','pos','team']
        )

    def _survival_label(self,market_rank):
        nxt=self.next_my_picks(3)
        next_after_current=next((x for x in nxt if x>self.current_pick),None)
        if next_after_current is None:return 'NOW'
        margin=float(market_rank)-next_after_current
        if margin<=-6:return 'LIKELY GONE'
        if margin<=3:return 'BORDERLINE'
        if margin<=12:return 'MAY SURVIVE'
        return 'LIKELY WAIT'

    def recommendations(self,n=12):
        unavailable=self.drafted_keys()
        b=self.board[~self.board.key.isin(unavailable)].copy()
        counts=self.roster_counts(); rnd=self.current_round

        def penalty(r):
            pos=r['pos']; p=0
            if pos=='QB':
                if counts['QB']>=1:p+=55
                elif rnd<=2:p+=10
                elif rnd>=7:p-=5
            if pos=='TE':
                p+=18 if rnd<=7 else 10
                if counts['TE']>=1:p+=35
            return p

        nxt=next((x for x in self.next_my_picks(3) if x>self.current_pick),151)
        b['urgency_bonus']=b['market_rank'].apply(lambda x:max(0,min(12,(nxt-float(x))/2)))
        b['position_penalty']=b.apply(penalty,axis=1)
        b['action_score']=b['custom_rank']+b['position_penalty']-b['urgency_bonus']
        b['survival']=b['market_rank'].map(self._survival_label)
        return b.sort_values(['action_score','custom_rank']).head(n)

    def top_available(self,pos=None,n=25):
        b=self.board[~self.board.key.isin(self.drafted_keys())]
        if pos:b=b[b.pos.str.upper()==pos.upper()]
        return b.head(n)

    def dst_candidates(self,n=12):
        drafted={x['team'] for x in self.state['picks'] if x['pos']=='DST'}
        return self.dst[~self.dst.team.isin(drafted)].head(n)

    def kicker_candidates(self,n=15):
        drafted={x['key'] for x in self.state['picks'] if x['pos']=='K'}
        k=self.kickers.copy()
        k['key']=[player_key(nm,tm) for nm,tm in zip(k.player,k.team)]
        return k[~k.key.isin(drafted)].head(n)

    def search(self,q): return pd.DataFrame(self._matches(q))

    def status_text(self):
        p=self.current_pick; counts=self.roster_counts()
        owner='MY PICK' if self.is_my_pick() else f"slot {snake_owner_slot(p)}"
        nxt=', '.join(map(str,self.next_my_picks(3))) or '-'
        return (f"Pick {p}/150 | R{self.current_round} | {owner} | next mine: {nxt} | "
                f"QB{counts['QB']} RB{counts['RB']} WR{counts['WR']} TE{counts['TE']} "
                f"DST{counts['DST']} K{counts['K']}")

def _print_df(df,cols):
    if df.empty: print('(none)'); return
    cols=[c for c in cols if c in df.columns]
    print(df[cols].to_string(index=False))

def run_repl(t:DraftTracker):
    print('\nFantasy Draft Tracker v0.31 — 300 offense + 32 D/ST + 32 K')
    print('State:',t.state_path)
    print(t.status_text())
    print("Type 'help'. Fastest input: p gibbs")
    while True:
        try: raw=input('draft> ').strip()
        except (EOFError,KeyboardInterrupt): print(); break
        if not raw: continue
        cmd,*rest=raw.split(' ',1); arg=rest[0] if rest else ''; c=cmd.lower()
        try:
            if c in ('q','quit','exit'): break
            if c in ('h','help','?'):
                print('p NAME[; NAME...] | mine NAME | undo | rec | roster | board [qb/rb/wr/te] | dst | k | find NAME | status | quit')
                continue
            if c in ('p','pick'):
                for x in t.pick_many(arg):
                    print(f"#{x['overall']:>3} {x['owner']:<5} {x['name']} ({x['pos']} {x['team']})")
                print(t.status_text())
                if t.is_my_pick():
                    print('\n--- YOUR DECISION BOARD ---')
                    _print_df(t.recommendations(12),[
                        'custom_rank','tier','player','pos','team','custom_total_pts_calc','vor',
                        'market_rank','market_gap','draftability','projection_quality','survival'
                    ])
                continue
            if c=='mine':
                x=t.pick(arg,'ME'); print(f"#{x['overall']} ME {x['name']} ({x['pos']} {x['team']})"); print(t.status_text()); continue
            if c in ('u','undo'):
                x=t.undo(); print('Undid:',x['name'] if x else 'nothing'); print(t.status_text()); continue
            if c in ('r','rec'):
                print(t.status_text())
                _print_df(t.recommendations(12),[
                    'custom_rank','tier','player','pos','team','custom_total_pts_calc','vor',
                    'market_rank','market_gap','draftability','projection_quality','survival'
                ]); continue
            if c=='roster':
                _print_df(t.roster_table(),['overall','round','name','pos','team','market_rank']); continue
            if c=='board':
                pos=arg.strip().upper() or None
                _print_df(t.top_available(pos,25),[
                    'custom_rank','tier','player','pos','team','custom_total_pts_calc','vor',
                    'market_rank','market_gap','draftability','projection_quality'
                ]); continue
            if c=='dst':
                _print_df(t.dst_candidates(12),['custom_dst_rank','team','custom_total_pts','custom_ppg','market_pos_rank','market_gap_dst']); continue
            if c in ('k','kick','kicker'):
                _print_df(t.kicker_candidates(15),['rank','player','team','bye']); continue
            if c in ('f','find'):
                _print_df(t.search(arg),['name','pos','team','market_rank','market_pos_rank','market_source']); continue
            if c in ('s','status'): print(t.status_text()); continue
            x=t.pick(raw); print(f"#{x['overall']:>3} {x['owner']:<5} {x['name']} ({x['pos']} {x['team']})"); print(t.status_text())
        except Exception as e: print('!',e)
    t.save(); print('Saved',t.state_path)

def main():
    ap=argparse.ArgumentParser()
    ap.add_argument('--data',default='fantasy_2026_inputs_v031.json')
    ap.add_argument('--state',default='draft_state_v031.json')
    ap.add_argument('--slot',type=int)
    ap.add_argument('--show-rec',action='store_true')
    args=ap.parse_args()
    t=DraftTracker(args.data,args.state,args.slot)
    if args.show_rec:
        print(t.status_text())
        _print_df(t.recommendations(12),[
            'custom_rank','tier','player','pos','team','custom_total_pts_calc','vor',
            'market_rank','market_gap','draftability','projection_quality','survival'
        ])
        return
    run_repl(t)

if __name__=='__main__': main()
