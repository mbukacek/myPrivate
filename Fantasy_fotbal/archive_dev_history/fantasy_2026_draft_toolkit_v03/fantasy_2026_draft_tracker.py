"""Fast local draft tracker for ESPN league 725845.

Typical practice-draft launch:
    python fantasy_2026_draft_tracker.py --data fantasy_2026_inputs.json --slot 5 --state practice_01.json

Commands inside the tracker:
    p gibbs                    record current overall pick (owner inferred from snake slot)
    p gibbs; chase; nacua      record several picks quickly
    mine allen                 force a pick to my roster
    undo                       undo last pick
    rec                        recommendations / queue
    roster                     my roster
    board rb                   top available at a position
    find mims                  search player catalog
    status                     compact draft status
    quit
"""
from __future__ import annotations
import argparse, difflib, json, os, re
from pathlib import Path
from collections import Counter
import pandas as pd
from fantasy_2026_engine import load_inputs, build_board, build_dst_board, normalize_name, player_key

N_TEAMS=10; N_ROUNDS=15
PLAYER_ALIASES={
    'jsn':'Jaxon Smith-Njigba',
    'cmc':'Christian McCaffrey',
    'arsb':'Amon-Ra St. Brown',
}

def snake_owner_slot(overall_pick:int)->int:
    rnd=(overall_pick-1)//N_TEAMS+1; within=(overall_pick-1)%N_TEAMS+1
    return within if rnd%2==1 else N_TEAMS+1-within

def picks_for_slot(slot:int,rounds:int=N_ROUNDS)->list[int]:
    return [(r-1)*N_TEAMS+(slot if r%2 else N_TEAMS+1-slot) for r in range(1,rounds+1)]

class DraftTracker:
    def __init__(self,data_path:str,state_path:str,slot:int|None=None):
        self.data_path=str(data_path); self.state_path=Path(state_path); self.payload=load_inputs(data_path)
        self.board,_=build_board(self.payload,300); self.dst=build_dst_board(self.payload)
        self.market=pd.DataFrame(self.payload['market']).copy()
        self.catalog=self._catalog()
        if self.state_path.exists():
            self.state=json.load(open(self.state_path,encoding='utf-8'))
            if slot and int(self.state['slot'])!=int(slot): raise ValueError(f"State uses slot {self.state['slot']}, not {slot}")
        else:
            if not slot: raise ValueError('New tracker needs --slot 1..10')
            if not 1<=int(slot)<=10: raise ValueError('--slot must be 1..10')
            self.state={'version':'v0.3','slot':int(slot),'picks':[]}
            self.save()
    def _catalog(self):
        rows=[]
        # ESPN market is master catalog and includes K/DST.
        for r in self.payload['market']:
            rows.append({'name':r['player'],'pos':r['pos'],'team':r['team'],'espn_rank':r['espn_rank'],'espn_pos_rank':r['espn_pos_rank'],'key':player_key(r['player'],r['team'])})
        # Add any projections absent from market (unlikely but useful for validation).
        have={x['key'] for x in rows}
        for _,r in self.board.iterrows():
            if r['key'] not in have: rows.append({'name':r['player'],'pos':r['pos'],'team':r['team'],'espn_rank':999,'espn_pos_rank':999,'key':r['key']})
        return rows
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
        nq=normalize_name(q); available=[x for x in self.catalog if x['key'] not in self.drafted_keys()]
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
        out=[]
        for k in close:
            if names[k] not in out:out.append(names[k])
        return sub[:6] if sub else out
    def resolve(self,q):
        m=self._matches(q)
        if not m: raise ValueError(f"No available player matches '{q}'")
        if len(m)>1:
            # accept clear best fuzzy match; otherwise ask for a more specific query
            sims=[difflib.SequenceMatcher(None,normalize_name(q),normalize_name(x['name'])).ratio() for x in m]
            if len(sims)==1 or (sims[0]>=.78 and (len(sims)<2 or sims[0]-sims[1]>=.12)): return m[0]
            opts=', '.join(f"{x['name']} ({x['pos']} {x['team']})" for x in m[:6])
            raise ValueError('Ambiguous: '+opts)
        return m[0]
    def pick(self,q,force_owner=None):
        x=self.resolve(q); p=self.current_pick
        if p>150: raise ValueError('Draft already has 150 picks.')
        owner=force_owner or ('ME' if self.is_my_pick(p) else 'OTHER')
        self.state['picks'].append({'overall':p,'round':(p-1)//10+1,'slot':snake_owner_slot(p),'owner':owner,**x})
        self.save(); return self.state['picks'][-1]
    def pick_many(self,text):
        out=[]
        for q in [x.strip() for x in text.split(';') if x.strip()]: out.append(self.pick(q))
        return out
    def undo(self):
        if not self.state['picks']: return None
        x=self.state['picks'].pop(); self.save(); return x
    def roster_table(self):
        return pd.DataFrame(self.my_picks()) if self.my_picks() else pd.DataFrame(columns=['overall','round','name','pos','team'])
    def _survival_label(self,espn_rank):
        nxt=self.next_my_picks(2)
        if not nxt:return 'END'
        next_after_current=next((x for x in nxt if x>self.current_pick),None)
        if next_after_current is None:return 'NOW'
        margin=float(espn_rank)-next_after_current
        if margin<=-6:return 'LIKELY GONE'
        if margin<=3:return 'BORDERLINE'
        if margin<=12:return 'MAY SURVIVE'
        return 'LIKELY WAIT'
    def recommendations(self,n=10):
        unavailable=self.drafted_keys(); b=self.board[~self.board.key.isin(unavailable)].copy()
        counts=self.roster_counts(); rnd=self.current_round
        # Transparent strategy penalties. Lower action_score is better.
        def penalty(r):
            pos=r['pos']; p=0
            if pos=='QB':
                if counts['QB']>=1:p+=55
                elif rnd<=2:p+=10
                elif rnd>=7:p-=5
            if pos=='TE':
                # no mandatory TE; only exceptional value should beat equivalent WR/RB
                p+=18 if rnd<=7 else 10
                if counts['TE']>=1:p+=35
            return p
        # Market urgency: if player is unlikely to reach our next pick, allow up to 12-rank boost.
        nxt=next((x for x in self.next_my_picks(3) if x>self.current_pick),151)
        b['urgency_bonus']=b['espn_rank'].apply(lambda x:max(0,min(12,(nxt-float(x))/2)))
        b['position_penalty']=b.apply(penalty,axis=1)
        b['action_score']=b['custom_rank']+b['position_penalty']-b['urgency_bonus']
        b['survival']=b['espn_rank'].map(self._survival_label)
        return b.sort_values(['action_score','custom_rank']).head(n)
    def top_available(self,pos=None,n=15):
        b=self.board[~self.board.key.isin(self.drafted_keys())]
        if pos:b=b[b.pos.str.upper()==pos.upper()]
        return b.head(n)
    def dst_candidates(self,n=8):
        drafted_teams={x['team'] for x in self.state['picks'] if x['pos']=='DST'}
        return self.dst[~self.dst.team.isin(drafted_teams)].head(n)
    def search(self,q): return pd.DataFrame(self._matches(q))
    def status_text(self):
        p=self.current_pick; rnd=self.current_round; counts=self.roster_counts(); my='MY PICK' if self.is_my_pick() else f"slot {snake_owner_slot(p)}"
        nxt=', '.join(map(str,self.next_my_picks(3))) or '-'
        return f"Pick {p}/150 | R{rnd} | {my} | next mine: {nxt} | roster QB{counts['QB']} RB{counts['RB']} WR{counts['WR']} TE{counts['TE']} DST{counts['DST']} K{counts['K']}"

def _print_df(df,cols):
    if df.empty:print('(none)');return
    print(df[cols].to_string(index=False))

def run_repl(t:DraftTracker):
    print('\nFantasy Draft Tracker v0.3')
    print('State:',t.state_path); print(t.status_text()); print("Type 'help'. Fastest input: p gibbs")
    while True:
        try: raw=input('draft> ').strip()
        except (EOFError,KeyboardInterrupt): print();break
        if not raw:continue
        cmd,*rest=raw.split(' ',1); arg=rest[0] if rest else '' ; c=cmd.lower()
        try:
            if c in ('q','quit','exit'):break
            if c in ('h','help','?'):
                print('p NAME[; NAME...] | mine NAME | undo | rec | roster | board [qb/rb/wr/te] | dst | find NAME | status | quit');continue
            if c in ('p','pick'):
                picks=t.pick_many(arg)
                for x in picks: print(f"#{x['overall']:>3} {x['owner']:<5} {x['name']} ({x['pos']} {x['team']})")
                print(t.status_text())
                if t.is_my_pick():
                    print('\n--- YOUR DECISION BOARD ---');_print_df(t.recommendations(10),['custom_rank','tier','player','pos','team','custom_total_pts_calc','vor','espn_rank','market_gap','survival'])
                continue
            if c=='mine':
                x=t.pick(arg,'ME');print(f"#{x['overall']} ME {x['name']} ({x['pos']} {x['team']})");print(t.status_text());continue
            if c in ('u','undo'):
                x=t.undo();print('Undid:',x['name'] if x else 'nothing');print(t.status_text());continue
            if c in ('r','rec'):
                print(t.status_text());_print_df(t.recommendations(12),['custom_rank','tier','player','pos','team','custom_total_pts_calc','vor','espn_rank','market_gap','survival']);continue
            if c=='roster':
                _print_df(t.roster_table(),['overall','round','name','pos','team','espn_rank']);continue
            if c=='board':
                pos=arg.strip().upper() or None;_print_df(t.top_available(pos,20),['custom_rank','tier','player','pos','team','custom_total_pts_calc','vor','espn_rank','market_gap']);continue
            if c=='dst':
                _print_df(t.dst_candidates(10),['custom_dst_rank','team','custom_total_pts','custom_ppg','espn_pos_rank','market_gap_dst']);continue
            if c in ('f','find'):
                _print_df(t.search(arg),['name','pos','team','espn_rank']);continue
            if c in ('s','status'):print(t.status_text());continue
            # shorthand: a bare name records one pick
            x=t.pick(raw);print(f"#{x['overall']:>3} {x['owner']:<5} {x['name']} ({x['pos']} {x['team']})");print(t.status_text())
        except Exception as e:print('!',e)
    t.save(); print('Saved',t.state_path)

def main():
    ap=argparse.ArgumentParser();ap.add_argument('--data',default='fantasy_2026_inputs.json');ap.add_argument('--state',default='draft_state.json');ap.add_argument('--slot',type=int);ap.add_argument('--show-rec',action='store_true');args=ap.parse_args()
    t=DraftTracker(args.data,args.state,args.slot)
    if args.show_rec:
        print(t.status_text());_print_df(t.recommendations(12),['custom_rank','tier','player','pos','team','custom_total_pts_calc','vor','espn_rank','market_gap','survival']);return
    run_repl(t)
if __name__=='__main__':main()
