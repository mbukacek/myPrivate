#!/usr/bin/env python3
"""Nezávislá kontrola v0.36 — Python model proti přepočítanému Excelu."""
import openpyxl, subprocess, json, sys, shutil

BOOK = 'fantasy_2026_live_draft_v2.1.xlsx'
SLOT, PM0, PM1, LOG0, LOG1 = 5, 4, 367, 14, 163
R0 = 14                                    # první řádek panelu
MY_R0, MY_N = 8, 4                         # sekce MOJI HRÁČI
# PLAYER MASTER: klíč → sloupec (musí odpovídat build.py)
PMC = {'ID':'A','Player':'B','Pos':'C','Team':'D',
       'Core':'E','Thr':'F','Mat':'G','CTPBase':'H',
       'AdjTeam':'I','AdjSoS':'J','AdjUsage':'K','AdjMan':'L','CTP':'M',
       'OffPts':'N','Rank':'O','PosRank':'P','Quality':'R',
       'fQB':'S','fRB':'T','fWR':'U','fWRTE':'V','fFLEX':'W'}
ST0, ST_ROWS = 17, 332          # 300 offense + 32 D/ST
ST_OFF = 300                    # z toho ofenzivních (mají ESPN nonPPR)
STC = {'Pos':4,'Quality':6,'ESPNPt':8,'ESPNnon':9,
       'PassYds':13,'PassTD':14,'INT':15,'Sacks':16,'RushYds':18,'RushTD':19,
       'Rec':21,'RecYds':22,'RecTD':23,'ThrBonus':37,'Core':42,'BaseCalc':43}
SK = {'PassYds':0.05,'PassTD':6,'INT':-2,'Sacks':-1,'RushYds':0.1,'RushTD':6,
      'Rec':0,'RecYds':0.1,'RecTD':6}
PANELS = [('QB',9,'BF'),('RB',16,'BG'),('WR',23,'BH'),('WRTE',30,'BI'),('FLEX',37,'BJ')]

def load_players(ws):
    out = []
    for r in range(PM0, PM1 + 1):
        g = lambda k: ws[f'{PMC[k]}{r}'].value
        out.append(dict(row=r, id=g('ID'), name=g('Player'), pos=g('Pos'),
                        off=g('OffPts'), rank=g('Rank'),
                        posrank=g('PosRank'),
                        flags={k: g('f' + k) for k in ('QB','RB','WR','WRTE','FLEX')}))
    return out

P = load_players(openpyxl.load_workbook(BOOK)['PLAYER MASTER'])
# CTP Base už není ve sloupci — počítáme ho NEZÁVISLE v Pythonu (erf), list používá LOGNORMDIST
import stats_extract as SE
_off, _CVT = SE.load(check_old_board=False)
_base = {d['Player']: d['Core'] + d['ThrBonus'] + d['MatBonus'] for d in _off + SE.load_dst()}
for _p in P:
    _p['base'] = _base.get(_p['name'])
# ESPN nonPPR je teď vzorec — hodnotu musíme brát z přepočítaného sešitu
_pv = openpyxl.load_workbook(BOOK, data_only=True)['PLAYER MASTER']
for _p in P:
    _p['off'] = _pv[f'{PMC["OffPts"]}{_p["row"]}'].value

BASE_DELTA = {}
def ctp(p, adj=None):
    """CTP = ROUND(Base * (1 + pct) + man, 1);  adj = {id: (pct, man)}"""
    if p['base'] in (None, ''): return None
    base = p['base'] + BASE_DELTA.get(p['id'], 0.0)
    pct, man = (adj or {}).get(p['id'], (0.0, 0.0))
    return round(base * (1 + pct) + man, 1)

def logic(n, cushion):
    B3 = n + 1
    B4 = (B3-1)//10 + 1
    B5 = '' if B3 > 150 else ((B3-1) % 10 + 1 if B4 % 2 == 1 else 10 - (B3-1) % 10)
    if B3 > 150: B6 = ''
    else:
        cur = (B4-1)*10 + (SLOT if B4 % 2 == 1 else 11-SLOT)
        B6 = cur if B3 <= cur else (B4*10 + (SLOT if (B4+1) % 2 == 1 else 11-SLOT))
    B7 = '' if (B6 == '' or (B6-1)//10 + 1 >= 15) else \
         ((B6-1)//10 + 1)*10 + (SLOT if ((B6-1)//10 + 2) % 2 == 1 else 11-SLOT)
    B8 = (B7 if B7 != '' else B6) if B5 == SLOT else B6
    return dict(pick=B3, rnd=B4, owner=B5, nxt=B6, foll=B7, hor=B8, cush=cushion)

def pool(key, drafted, Lg, adj=None, nxt=False, mine=None):
    out = []
    for p in P:
        v = ctp(p, adj)
        if v is None or not p['flags'][key]: continue
        if mine is not None:
            if p['name'] not in mine: continue
        elif p['name'] in drafted:
            continue
        if nxt:
            if Lg['hor'] == '': continue
            if p['rank'] not in (None, '') and not (p['rank'] >= Lg['hor'] + Lg['cush']):
                continue
        out.append((v - p['id']/1e9, p, v))
    out.sort(key=lambda x: -x[0])
    return out

def recalc(picks, cushion, adj=None, stat_edit=None, out='tmp.xlsx'):
    shutil.copy(BOOK, out)
    wb = openpyxl.load_workbook(out)
    ws, pmw, stw = wb['LIVE DRAFT'], wb['PLAYER MASTER'], wb['player_stats_2025']
    for (pid, field), v in (stat_edit or {}).items():
        row = next(r for r in range(ST0, ST0 + ST_ROWS) if stw.cell(r, 1).value == pid)
        stw.cell(row, STC[field], v)
    ws['G9'] = cushion
    for i, v in enumerate(picks):
        ws.cell(LOG0 + i, 2, v)
    for pid, (pct, man) in (adj or {}).items():
        row = next(p['row'] for p in P if p['id'] == pid)
        pmw[f'{PMC["AdjTeam"]}{row}'] = pct
        pmw[f'{PMC["AdjMan"]}{row}'] = man
    wb.save(out)
    j = json.loads(subprocess.run([sys.executable, '/mnt/skills/public/xlsx/scripts/recalc.py',
                                   out, '300'], capture_output=True, text=True).stdout)
    assert j.get('status') == 'success', j
    assert j['total_errors'] == 0, j
    return openpyxl.load_workbook(out, data_only=True)

def check(picks, cushion, label, adj=None, stat_edit=None, base_delta=None):
    drafted, mine_names = set(), set()
    for i, v in enumerate(picks):
        p = next(x for x in P if (x['id'] == v if isinstance(v, int) else x['name'] == v))
        drafted.add(p['name'])
        rnd = i // 10 + 1
        slot = i % 10 + 1 if rnd % 2 == 1 else 10 - i % 10
        if slot == SLOT: mine_names.add(p['name'])
    Lg = logic(len(picks), cushion)
    wb = recalc(picks, cushion, adj, stat_edit)
    ld, lg, pmw = wb['LIVE DRAFT'], wb['LOGIC'], wb['PLAYER MASTER']
    bad = []

    for nm, got, exp in [('pick', lg['B3'].value, Lg['pick']), ('round', lg['B4'].value, Lg['rnd']),
                         ('owner', lg['B5'].value, Lg['owner']), ('next', lg['B6'].value, Lg['nxt']),
                         ('foll', lg['B7'].value, Lg['foll']), ('horizon', lg['B8'].value, Lg['hor'])]:
        if (got if got is not None else '') != exp:
            bad.append(f'LOGIC {nm}: excel={got!r} python={exp!r}')

    # CTP Base (vzorec Core+Bonus) musí souhlasit se statickým importem
    wbase = 0.0
    for p in P:
        e_b = pmw[f'{PMC["CTPBase"]}{p["row"]}'].value
        exp = p['base']
        if base_delta and p['id'] in base_delta:
            exp = None if exp is None else exp + base_delta[p['id']]
        if (e_b is None) != (exp is None):
            bad.append(f'CTP Base {p["name"]}: excel={e_b!r} očekáváno={exp!r}'); break
        if exp is not None:
            wbase = max(wbase, abs(e_b - exp))
    if wbase > 1e-9:
        bad.append(f'CTP Base max odchylka {wbase:.3g} > 1e-9')
    # Core na PLAYER MASTER == Core na player_stats_2025
    stw = wb['player_stats_2025']
    stcore = {stw.cell(r, 1).value: stw.cell(r, STC['Core']).value
              for r in range(ST0, ST0 + ST_ROWS)}
    stthr = {stw.cell(r, 1).value: stw.cell(r, STC['ThrBonus']).value
             for r in range(ST0, ST0 + ST_ROWS)}
    stbase = {stw.cell(r, 1).value: stw.cell(r, STC['BaseCalc']).value
              for r in range(ST0, ST0 + ST_ROWS)}
    ncore = 0
    for p in P:
        for k, ref in (('Core', stcore), ('Thr', stthr)):
            e_c = pmw[f'{PMC[k]}{p["row"]}'].value
            x_c = ref.get(p['id'])
            if (e_c is None) != (x_c is None) or (x_c is not None and abs(e_c - x_c) > 1e-9):
                bad.append(f'{k} {p["name"]}: PM={e_c!r} stats={x_c!r}'); break
        # rozklad Core+Thr+Mat na listu musí dát CTP Base
        if stbase.get(p['id']) is not None:
            e_b = pmw[f'{PMC["CTPBase"]}{p["row"]}'].value
            if abs(e_b - stbase[p['id']]) > 1e-9:
                bad.append(f'CTP Base vs list {p["name"]}: {e_b!r} != {stbase[p["id"]]!r}')
        if pmw[f'{PMC["Core"]}{p["row"]}'].value is not None: ncore += 1
    if ncore != ST_ROWS:
        bad.append(f'Core napárován u {ncore} hráčů, čekáno {ST_ROWS}')
    # kickeři nesmí mít CTP Base ani CTP
    for p in P:
        if p['pos'] == 'K':
            for k in ('CTPBase', 'CTP'):
                if pmw[f'{PMC[k]}{p["row"]}'].value is not None:
                    bad.append(f'{k} u kickera {p["name"]} má být prázdné'); break
    # ESPN nonPPR: u QB = publikované, u skill = publikované − recepce, u tailu prázdno
    stw2 = wb['player_stats_2025']
    espn = {}
    for r in range(ST0, ST0 + ST_ROWS):
        pub  = stw2.cell(r, STC['ESPNPt']).value
        rec  = stw2.cell(r, STC['Rec']).value or 0
        pos  = stw2.cell(r, STC['Pos']).value
        qual = stw2.cell(r, STC['Quality']).value
        espn[stw2.cell(r, 1).value] = (None if qual != 'FULL_ESPN_CLAY'
                                       else pub - (0 if pos == 'QB' else rec))
    nespn = 0
    for p in P:
        e = pmw[f'{PMC["OffPts"]}{p["row"]}'].value
        x = espn.get(p['id'])
        if (e is None) != (x is None) or (x is not None and abs(e - x) > 1e-9):
            bad.append(f'ESPN nonPPR {p["name"]}: PM={e!r} očekáváno={x!r}'); break
        if e is not None: nespn += 1
    if nespn != 165:
        bad.append(f'ESPN nonPPR vyplněno u {nespn}, čekáno 165')

    # CTP pipeline: hodnota ve sloupci CTP musí odpovídat vzorci
    for p in P[:60] + P[200:240]:
        e = pmw[f'{PMC["CTP"]}{p["row"]}'].value
        x = ctp(p, adj)
        if (e is None) != (x is None) or (x is not None and abs(e - x) > 1e-9):
            bad.append(f'CTP {p["name"]}: excel={e!r} python={x!r}'); break

    for i, (key, c0, dl) in enumerate(PANELS):
        lrow = 27 + i
        now = pool(key, drafted, Lg, adj)
        nx  = pool(key, drafted, Lg, adj, nxt=True)
        for nm, ecell, exp in [('MAXNOW', lg.cell(lrow, 7).value, now[0][2] if now else None),
                               ('NEXTMAX', lg.cell(lrow, 8).value, nx[0][2] if nx else None)]:
            if (ecell is None) != (exp is None) or (exp is not None and abs(ecell - exp) > 1e-6):
                bad.append(f'{key} {nm}: excel={ecell!r} python={exp!r}')
        e_dr = lg.cell(lrow, 9).value
        p_dr = (now[0][2] - nx[0][2]) if (now and nx) else None
        if (e_dr is None) != (p_dr is None) or (p_dr and abs(e_dr - p_dr) > 1e-6):
            bad.append(f'{key} DROP: excel={e_dr!r} python={p_dr!r}')
        # panel: celý pool, za posledním hráčem musí být prázdno
        for k in range(len(now) + 3):
            r = R0 + k
            e_nm = ld.cell(r, c0).value
            x_nm = now[k][1]['name'] if k < len(now) else None
            if e_nm != x_nm:
                bad.append(f'{key} panel {k+1}: excel={e_nm!r} python={x_nm!r}'); break
            if k < len(now):
                pl, e_off, e_mkt = now[k][1], ld.cell(r, c0+3).value, ld.cell(r, c0+4).value
                if (pl['off'] in (None,'')) != (e_off is None):
                    bad.append(f'{key} panel {k+1} Off.Pts: excel={e_off!r} data={pl["off"]!r}')
                if (pl['rank'] in (None,'')) != (e_mkt is None):
                    bad.append(f'{key} panel {k+1} Market: excel={e_mkt!r} data={pl["rank"]!r}')
                if e_mkt == 0 or e_off == 0:
                    bad.append(f'{key} panel {k+1}: NULA místo prázdna!')
        # MOJI HRÁČI v kategorii — top 4 podle CTP
        my = pool(key, drafted, Lg, adj, mine=mine_names)
        cnt = ld.cell(7, c0).value
        if cnt != f'MOJI HRÁČI · {len(my)}':
            bad.append(f'{key} pruh: excel={cnt!r} python={len(my)}')
        for k in range(MY_N):
            r = MY_R0 + k
            e_nm, e_rd, e_ctp = (ld.cell(r, c0).value, ld.cell(r, c0+3).value,
                                 ld.cell(r, c0+4).value)
            if k < len(my):
                pl, v = my[k][1], my[k][2]
                exp_rnd = (picks_index(picks, pl) // 10) + 1
                if e_nm != pl['name']:
                    bad.append(f'{key} moji {k+1}: excel={e_nm!r} python={pl["name"]!r}')
                if e_rd != exp_rnd:
                    bad.append(f'{key} moji {k+1} kolo: excel={e_rd!r} python={exp_rnd}')
                if e_ctp is None or abs(e_ctp - v) > 1e-6:
                    bad.append(f'{key} moji {k+1} CTP: excel={e_ctp!r} python={v}')
            elif e_nm is not None:
                bad.append(f'{key} moji {k+1}: má být prázdný, je {e_nm!r}')
        # tier cliff
        d = [ld[f'{dl}{r}'].value or 0 for r in range(R0, R0 + 19)]
        pos = [x for x in d if x > 0]
        thr = 2.5 * sum(d) / len(pos) if pos else 0
        exp = next((j+1 for j, g in enumerate(d) if g > thr), 0)
        if lg.cell(lrow, 11).value != exp:
            bad.append(f'{key} cliff idx: excel={lg.cell(lrow,11).value!r} python={exp}')

    print(f'[{label:30s}] pick {Lg["pick"]:3d} hor {str(Lg["hor"]):>4s} cush {cushion:2d} → '
          + ('OK' if not bad else f'{len(bad)} ROZDÍLŮ'))
    for b in bad[:8]: print('      !', b)
    return len(bad), wb

def picks_index(picks, pl):
    for i, v in enumerate(picks):
        if (isinstance(v, int) and v == pl['id']) or v == pl['name']:
            return i
    raise KeyError(pl['name'])

# ---------- scénáře ----------
order = sorted([p for p in P if isinstance(p['rank'], (int, float))
                and p['pos'] in ('QB','RB','WR','TE')], key=lambda p: p['rank'])
chalk = [p['name'] for p in order]
total = 0
total += check([], 12, 'prázdný')[0]
total += check(chalk[:20], 12, '20 picků / jména')[0]
mix = [(next(p['id'] for p in P if p['name'] == n) if i % 2 else n)
       for i, n in enumerate(chalk[:47])]
total += check(mix, 12, '47 picků / ID+jména')[0]
total += check(chalk[:110], 12, '110 picků')[0]
total += check(chalk[:145], 12, '145 picků / kolo 15')[0]
n6, wb6 = check(chalk[:150], 12, '150 picků / konec'); total += n6
total += check(chalk[:60], 0, '60 picků / cushion 0')[0]
# CTP pipeline musí být živý: −12 % Allenovi a +25 bodů Gibbsovi
allen = next(p['id'] for p in P if p['name'] == 'Josh Allen')
gibbs = next(p['id'] for p in P if p['name'] == 'Jahmyr Gibbs')
adj = {allen: (-0.12, 0.0), gibbs: (0.0, 25.0)}
total += check(chalk[:20], 12, 'korekce CTP (−12 % / +25 b)', adj)[0]

# raw statistika → CTP.  +500 pass yds Allenovi musí zvednout NEJEN Core (500*0.05 = 25),
# ale i threshold bonus — víc yardů = víc očekávaných 300+/400+ her.
# Očekávanou hodnotu počítáme nezávisle přes erf ve stats_extract, list používá LOGNORMDIST.
_a = next(d for d in _off if d['Player'] == 'Josh Allen')
_g, _cv = float(_a['games']), _CVT['QB']['pass']
def _thr_qb(pass_yd, rush_yd):
    n3 = SE._n(pass_yd, _g, _cv, 300); n4 = SE._n(pass_yd, _g, _cv, 400)
    n1 = SE._n(rush_yd, _g, _CVT['QB']['rush'], 100)
    n2 = SE._n(rush_yd, _g, _CVT['QB']['rush'], 200)
    return max(0.0, n3-n4) + 2*n4 + max(0.0, n1-n2) + 2*n2
_py_old = _a['pass_yd']
_base_old = _a['Core'] + _thr_qb(_py_old, _a['rush_yd'])
_core_new = _a['Core'] + 500 * SK['PassYds']
_base_new = _core_new + _thr_qb(_py_old + 500, _a['rush_yd'])
_delta = _base_new - _base_old
print(f'  (očekávaný posun CTP Base: {_delta:.4f} = {500*SK["PassYds"]:.1f} Core '
      f'+ {_delta - 500*SK["PassYds"]:.4f} threshold)')
BASE_DELTA[allen] = _delta
total += check(chalk[:20], 12, 'raw stat +500 pass yds → Core i Thr',
               stat_edit={(allen,'PassYds'): _py_old + 500},
               base_delta={allen: _delta})[0]
BASE_DELTA.clear()

print()
print('CELKEM ROZDÍLŮ:', total)
print()
lg6 = wb6['LOGIC']
print('konec draftu — NEXT MAX i DROP prázdné:')
for i, (key, *_ ) in enumerate(PANELS):
    print(f'   {key:6s}', [lg6.cell(27+i, c).value for c in (7, 8, 9)])
