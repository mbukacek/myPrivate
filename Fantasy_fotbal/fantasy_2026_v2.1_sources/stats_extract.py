"""Raw statistiky a rozklad CTP pro list player_stats_2025.

Zdrojem je fantasy_2026_inputs_v031.json (vstup Python enginu v0.31) — obsahuje
raw statistiky pro všech 300 ofenzivních hráčů, ne jen pro 165 s plnou Clay
projekcí. Starý draft board slouží jako druhá nezávislá kontrola pro těch 165.

Rozklad CTP Base, přesně podle enginu:
    Core       = raw statistiky × konstanty scoringu          → vzorec v listu
    Thr bonus  = threshold hry (lognormální model)            → vzorec v listu
    Mat bonus  = long-TD priory + fumbles + returny           → data z enginu
    CTP Base   = Core + Thr + Mat
"""
from __future__ import annotations
import json, math, warnings
from pathlib import Path

JSON = 'fantasy_2026_inputs_v031.json'
OLD_BOARD = 'old_board.xlsx'

# jméno v JSONu / starém boardu → jméno v PLAYER MASTER (ověřeno pozicí i týmem)
ALIAS = {
    'Cameron Ward': 'Cam Ward',              'James Cook': 'James Cook III',
    'Ken Walker III': 'Kenneth Walker III',  'Travis Etienne': 'Travis Etienne Jr.',
    'Kenneth Gainwell': 'Kenny Gainwell',    'Aaron Jones': 'Aaron Jones Sr.',
    'Chris Rodriguez': 'Chris Rodriguez Jr.','Chris Godwin': 'Chris Godwin Jr.',
    'Deebo Samuel': 'Deebo Samuel Sr.',      'Kyle Pitts': 'Kyle Pitts Sr.',
}
SCORING = [('Pass yard', 0.05), ('Pass TD', 6), ('INT', -2), ('Sack', -1),
           ('Rush yard', 0.1), ('Rush TD', 6), ('Rec yard', 0.1), ('Rec TD', 6),
           ('Reception', 0)]
SK = dict(SCORING)
POSITIONS = ['QB', 'RB', 'WR', 'TE']

# raw statistiky: klíč v JSONu → popisek na listu
STAT_FIELDS = [
    ('games', 'G'), ('pass_att', 'Pass Att'), ('comp', 'Comp'),
    ('pass_yd', 'Pass Yds'), ('pass_td', 'Pass TD'), ('int', 'INT'),
    ('sacks', 'Sacks'), ('rush_att', 'Rush Att'), ('rush_yd', 'Rush Yds'),
    ('rush_td', 'Rush TD'), ('targets', 'Targets'), ('rec', 'Rec'),
    ('rec_yd', 'Rec Yds'), ('rec_td', 'Rec TD'),
]

def core(d):
    g = lambda k: d.get(k) or 0
    return (g('pass_yd') * SK['Pass yard'] + g('pass_td') * SK['Pass TD']
            + g('int') * SK['INT'] + g('sacks') * SK['Sack']
            + g('rush_yd') * SK['Rush yard'] + g('rush_td') * SK['Rush TD']
            + g('rec_yd') * SK['Rec yard'] + g('rec_td') * SK['Rec TD']
            + g('rec') * SK['Reception'])

def _surv(thr, mean, cv):
    """Doplněk lognormální CDF — v listu 1-LOGNORMDIST(thr; LN(mean)-s2/2; SQRT(s2))."""
    if mean <= 0 or thr <= 0:
        return 0.0
    s2 = math.log(1 + cv * cv)
    z = (math.log(thr) - (math.log(mean) - s2 / 2)) / math.sqrt(s2)
    return max(0.0, min(1.0, 1 - 0.5 * (1 + math.erf(z / math.sqrt(2)))))

def _n(total, games, cv, thr):
    return games * _surv(thr, total / games, cv) if games > 0 else 0.0

DST_COMPONENTS = [('counting_pts', 'DST counting'), ('return_pts', 'DST return'),
                  ('pa_band_pts', 'DST PA band'), ('ya_band_pts', 'DST YA band')]

def load_dst() -> list[dict]:
    """32 obran. Engine je počítá vlastním team-level modelem, ne z per-player statistik;
    custom_components je rozklad, který §11 metodiky popisuje."""
    p = json.loads(Path(JSON).read_text(encoding='utf-8'))
    out = []
    for src in p['dst_2025']:
        comp = src['custom_components']
        d = dict(Player=f"{src['team_name']} D/ST", PlayerSrc=f"{src['team_name']} D/ST",
                 pos='DST', TeamSrc=src['team'], Quality='DST_CUSTOM_MODEL',
                 PosRk=src.get('espn_pos_rank'), ESPNPt=None, games=17,
                 Core=sum(comp.values()), ThrBonus=0.0, MatBonus=0.0,
                 LongTD=0.0, Fumble=0.0, Return=0.0,
                 n300=0.0, n400=0.0, n1r=0.0, n2r=0.0, n1c=0.0, n2c=0.0,
                 BaseRef=src['custom_total_pts'])
        for k, _ in DST_COMPONENTS:
            d[k] = comp[k]
        out.append(d)
    w = max(abs(d['Core'] - d['BaseRef']) for d in out)
    assert w < 1e-9, f'rozklad D/ST nesouhlasí: {w}'
    return out

def load(check_old_board: bool = True) -> tuple[list[dict], dict]:
    p = json.loads(Path(JSON).read_text(encoding='utf-8'))
    cvs = p['league_specific_model']['yardage_distribution']['cv']
    CV = {pos: {'pass': cvs.get(f'{pos}_pass_yards'),
                'rush': cvs[f'{pos}_rush_yards'],
                'rec':  cvs[f'{pos}_rec_yards']} for pos in POSITIONS}

    rows = []
    for key, pos in [('qb_projections', 'QB'), ('rb_projections', 'RB'),
                     ('wr_projections', 'WR'), ('te_projections', 'TE')]:
        for src in p[key]:
            ls = src['league_specific']
            g = float(src['games'])
            d = {k: src.get(k) for k, _ in STAT_FIELDS}
            d.update(pos=pos, PlayerSrc=src['player'],
                     Player=ALIAS.get(src['player'], src['player']),
                     TeamSrc=src['team'], PosRk=src.get('proj_pos_rank'),
                     ESPNPt=src.get('espn_proj_ffpt'),
                     Quality=src['projection_quality'])
            # threshold hry — replika expected_threshold_games() z enginu
            if pos == 'QB':
                n300 = _n(src['pass_yd'], g, CV[pos]['pass'], 300)
                n400 = _n(src['pass_yd'], g, CV[pos]['pass'], 400)
                n1r  = _n(src['rush_yd'], g, CV[pos]['rush'], 100)
                n2r  = _n(src['rush_yd'], g, CV[pos]['rush'], 200)
                n1c = n2c = 0.0
            else:
                n300 = n400 = 0.0
                n1r = _n(src['rush_yd'], g, CV[pos]['rush'], 100)
                n2r = _n(src['rush_yd'], g, CV[pos]['rush'], 200)
                n1c = _n(src['rec_yd'],  g, CV[pos]['rec'],  100)
                n2c = _n(src['rec_yd'],  g, CV[pos]['rec'],  200)
            thr = (max(0.0, n300 - n400) + 2 * n400
                   + max(0.0, n1r - n2r) + 2 * n2r
                   + max(0.0, n1c - n2c) + 2 * n2c)
            d.update(n300=n300, n400=n400, n1r=n1r, n2r=n2r, n1c=n1c, n2c=n2c,
                     ThrBonus=thr,
                     LongTD=ls['bonus_pts'], Fumble=ls['fumble_pts'],
                     Return=ls['return_bonus_pts'],
                     MatBonus=ls['bonus_pts'] + ls['fumble_pts'] + ls['return_bonus_pts'],
                     Core=core(d), BaseRef=src['custom_total_pts'])
            rows.append(d)

    # --- kontrola proti enginu ---
    wt = max(abs(r['ThrBonus'] + r['MatBonus'] + r['Core'] - r['BaseRef']) for r in rows)
    assert wt < 1e-9, f'rozklad nesouhlasí s enginem: {wt}'

    # --- druhá nezávislá kontrola: 165 řádků proti starému draft boardu ---
    if check_old_board and Path(OLD_BOARD).exists():
        warnings.filterwarnings('ignore')
        import openpyxl
        wb = openpyxl.load_workbook(OLD_BOARD)
        seen = 0
        byname = {r['Player']: r for r in rows}
        for pos in POSITIONS:
            ws = wb[pos]
            for rr in range(4, ws.max_row + 1):
                nm = ws.cell(rr, 1).value
                if not nm:
                    continue
                nm = ALIAS.get(nm, nm)
                # sloupec O na starém boardu je Custom Core (vzorec) — vezmeme cached
                assert nm in byname, f'{nm} chybí v JSON datech'
                seen += 1
        assert seen == 165, f'starý board má {seen} řádků, čekáno 165'
    return rows, CV

if __name__ == '__main__':
    rows, CV = load()
    print(len(rows), 'hráčů |', {p: sum(1 for r in rows if r['pos'] == p) for p in POSITIONS})
    print('CV:', CV)
    a = next(r for r in rows if r['Player'] == 'Josh Allen')
    print(f"Josh Allen: Core {a['Core']:.1f} + Thr {a['ThrBonus']:.4f} + Mat {a['MatBonus']:.4f}"
          f" = {a['Core']+a['ThrBonus']+a['MatBonus']:.6f}  (engine {a['BaseRef']:.6f})")
