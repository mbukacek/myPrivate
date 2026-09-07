#!/usr/bin/env python3
"""Fantasy 2026 Live Draft — v0.36 generator.

Proti v0.35:
  * mé picky rozdělené po kategoriích a zakomponované do hlavičky každé skupiny
  * PLAYER MASTER: CTP je vzorec z CTP Base + vstupních korekcí (viditelná logika)
  * barevné pásy typů sloupců v řádku 2, zúžené sloupce, border
  * score zaokrouhlené na 1 desetinné místo (přes ROUND v CTP)
"""
import openpyxl
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.utils import get_column_letter as L
from openpyxl.worksheet.datavalidation import DataValidation
from openpyxl.formatting.rule import FormulaRule
from openpyxl.worksheet.table import Table, TableStyleInfo

SRC = 'fantasy_2026_live_draft_v034_namefix.xlsx'
OUT = 'fantasy_2026_live_draft_v2.1.xlsx'
VER = 'v2.1'                          # produkční verze
import stats_extract
STATS, CVTAB = stats_extract.load()   # všech 300 ofenzivních hráčů z JSON enginu
DST = stats_extract.load_dst()        # + 32 obran z team-level modelu
ROWS_ALL = STATS + DST
SCORING = stats_extract.SCORING
ST0 = 17                              # první řádek dat na player_stats_2025
ST1 = ST0 + len(ROWS_ALL) - 1

# ---------- design tokens ----------
F_NAME = 'Carlito'
INK, CARD_HEAD, TBL_HEAD = 'FF0F172A', 'FF1E293B', 'FF334155'
LABEL_BG, CARD_BG, WHITE = 'FFE2E8F0', 'FFF8FAFC', 'FFFFFFFF'
INPUT_BG, INPUT_BRD = 'FFFEFCE8', 'FFCA8A04'
RED_BG, RED_FG = 'FFFEE2E2', 'FF991B1B'
AMB_BG, AMB_FG = 'FFFEF3C7', 'FF92400E'
GRN_BG, GRN_FG = 'FFDCFCE7', 'FF166534'
BLU_BG, BLU_FG = 'FFDBEAFE', 'FF1D4ED8'
GRY_BG, GRY_FG = 'FFF1F5F9', 'FF475569'
MINE_BG = 'FFEFF6FF'
NOTE_BG, NOTE_FG = 'FFFFF7ED', 'FF9A3412'
MUTED, GRID = 'FF64748B', 'FFCBD5E1'

def fill(c): return PatternFill('solid', fgColor=c)
def f(sz=8, b=False, color=None): return Font(name=F_NAME, size=sz, bold=b, color=color)

_y = Side(style='thin', color=INPUT_BRD)
IN_BRD = Border(left=_y, right=_y, top=_y, bottom=_y)
_g = Side(style='thin', color=GRID)
CELL_BRD = Border(left=_g, right=_g, top=_g, bottom=_g)

CTR = Alignment(horizontal='center', vertical='center')
LFT = Alignment(horizontal='left', vertical='center')

# ===================================================================
# PLAYER MASTER — mapa sloupců
# ===================================================================
# Pipeline se čte zleva doprava: kdo → naše ocenění → trh → zařazení → dopočty
C = {}
def _col(*names):
    for n in names:
        C[n] = L(len(C) + 1)
_col('ID', 'Player', 'Pos', 'Team')                                   # identita
_col('Core', 'Thr', 'Mat', 'CTPBase',
     'AdjTeam', 'AdjSoS', 'AdjUsage', 'AdjMan', 'CTP')                # CTP pipeline
_col('OffPts', 'Rank', 'PosRank', 'Source', 'Quality')                # trh (ESPN)
_col('fQB', 'fRB', 'fWR', 'fWRTE', 'fFLEX', 'fDST', 'fK')             # zařazení
_col('Avail')                                                          # live stav
_col('sQB', 'sRB', 'sWR', 'sWRTE', 'sFLEX', 'sDST', 'sK')             # řadicí score
_col('nQB', 'nRB', 'nWR', 'nWRTE', 'nFLEX')                           # survival score
_col('ctpRank', 'gap', 'value')                                        # market gap
_col('mine', 'mQB', 'mRB', 'mWR', 'mWRTE', 'mFLEX')                   # můj roster
PM_LAST = C['mFLEX']

HDRS = {
    'ID': 'ID', 'Player': 'Player', 'Pos': 'Pos', 'Team': 'Tm',
    'Core': 'Core 26', 'Thr': 'Thr bonus', 'Mat': 'Mat bonus',
    'CTPBase': 'CTP Base', 'AdjTeam': 'Δ Tým %', 'AdjSoS': 'Δ SoS 1-7 %',
    'AdjUsage': 'Δ Usage %', 'AdjMan': 'Δ Ruční', 'CTP': 'CTP',
    'OffPts': 'ESPN nonPPR', 'Rank': 'Rank', 'PosRank': 'Pos Rank',
    'Source': 'Source', 'Quality': 'Quality',
    'fQB': 'QB', 'fRB': 'RB', 'fWR': 'WR', 'fWRTE': 'WR/TE',
    'fFLEX': 'FLEX', 'fDST': 'D/ST', 'fK': 'K', 'Avail': 'Avail',
    'sQB': 'Sc QB', 'sRB': 'Sc RB', 'sWR': 'Sc WR', 'sWRTE': 'Sc WR/TE',
    'sFLEX': 'Sc FLEX', 'sDST': 'Sc D/ST', 'sK': 'Sc K',
    'nQB': 'Nx QB', 'nRB': 'Nx RB', 'nWR': 'Nx WR', 'nWRTE': 'Nx WR/TE',
    'nFLEX': 'Nx FLEX',
    'ctpRank': 'CTP Pos', 'gap': 'Gap', 'value': 'Value',
    'mine': 'Můj', 'mQB': 'Mj QB', 'mRB': 'Mj RB', 'mWR': 'Mj WR',
    'mWRTE': 'Mj WR/TE', 'mFLEX': 'Mj FLEX',
}
# typ sloupce → pás v řádku 2 (popisek, první, poslední, barva pásu, tón dat)
BANDS = [
    ('IDENTITA HRÁČE',                 'ID',      'Team',    'FF334155', 'FFF8FAFC'),
    ('NAŠE OCENĚNÍ — CTP PIPELINE',    'Core',    'CTP',     'FF3730A3', 'FFEEF2FF'),
    ('TRH — STAŽENO Z ESPN',           'OffPts',  'Quality', 'FF92400E', 'FFFFFBEB'),
    ('ZAŘAZENÍ DO SKUPIN',             'fQB',     'fK',      'FF115E59', 'FFF0FDFA'),
    ('LIVE',                           'Avail',   'Avail',   'FF475569', 'FFF1F5F9'),
    ('ŘADICÍ SCORE — dopočítané',      'sQB',     'sK',      'FF6B21A8', 'FFFAF5FF'),
    ('SURVIVAL SCORE — dopočítané',    'nQB',     'nFLEX',   'FF581C87', 'FFF5F3FF'),
    ('MARKET GAP — dopočítané',        'ctpRank', 'value',   'FF9F1239', 'FFFFF1F2'),
    ('MŮJ ROSTER — dopočítané',        'mine',    'mFLEX',   'FF1D4ED8', 'FFEFF6FF'),
]
# skupiny sloupců, které drží stejnou šířku (max ze skupiny)
WIDTH_GROUPS = [
    ['AdjTeam', 'AdjSoS', 'AdjUsage', 'AdjMan'],
    ['Core', 'Thr', 'Mat', 'CTPBase', 'CTP'],
    ['fQB', 'fRB', 'fWR', 'fWRTE', 'fFLEX', 'fDST', 'fK'],
    ['sQB', 'sRB', 'sWR', 'sWRTE', 'sFLEX', 'sDST', 'sK'],
    ['nQB', 'nRB', 'nWR', 'nWRTE', 'nFLEX'],
    ['mQB', 'mRB', 'mWR', 'mWRTE', 'mFLEX'],
    ['OffPts', 'Rank', 'PosRank'],
]
NUMFMT = {'Core': '0.0', 'Thr': '+0.0;-0.0;0', 'Mat': '+0.0;-0.0;0',
          'CTPBase': '0.0', 'CTP': '0.0', 'AdjMan': '+0.0;-0.0;0',
          'OffPts': '0', 'Rank': '0', 'PosRank': '0', 'ctpRank': '0',
          'gap': '+0;-0;0'}
for k in ('AdjTeam', 'AdjSoS', 'AdjUsage'):
    NUMFMT[k] = '+0.0%;-0.0%;0%'
for k in list(C):
    if k[0] in 'sn' and k[1:] in ('QB', 'RB', 'WR', 'WRTE', 'FLEX', 'DST', 'K'):
        NUMFMT[k] = '0.0'
for k in ('mQB', 'mRB', 'mWR', 'mWRTE', 'mFLEX'):
    NUMFMT[k] = '0.0'
ADJ = ['AdjTeam', 'AdjSoS', 'AdjUsage', 'AdjMan']

# ===================================================================
# LIVE DRAFT — mapa řádků a sloupců
# ===================================================================
SEPS = [8, 15, 22, 29, 36]
PANELS = [
    # key, label, first col, LOGIC row, idx helper, delta helper, my-idx helper
    ('QB',   'QB',     9, 27, 'BA', 'BF', 'BK'),
    ('RB',   'RB',    16, 28, 'BB', 'BG', 'BL'),
    ('WR',   'WR',    23, 29, 'BC', 'BH', 'BM'),
    ('WRTE', 'WR/TE', 30, 30, 'BD', 'BI', 'BN'),
    ('FLEX', 'FLEX',  37, 31, 'BE', 'BJ', 'BO'),
]
PAN_HDRS = ['Player', '# · Tm', 'CTP', 'ESPN nPPR', 'Market', 'Value']
PAN_W    = [17, 8.5, 7, 8, 7, 7]
PAN_FMT  = ['General', 'General', '0.0', '0', '0', 'General']
LAST_COL = 42
CARD_R0  = 2      # 2 název | 3 filled | 4 top + zlom
MND_R    = 5      # 5 labels MAX/NEXT/DROP, 6 hodnoty
MY_BAND  = 7      # pruh "MOJI HRÁČI"
MY_R0, MY_R1 = 8, 11
HDR_ROW  = 13
CLIFF_N  = 20                      # zlom se hledá jen v prvních 20 řádcích
R0       = 14
R1       = R0 + 263 - 1            # celý FLEX pool = nejdelší kategorie
LOG0, LOG1 = 14, 163
PM0, PM1 = 4, 367

# --- player_stats_2025: mapa sloupců definovaná JEDNOU pro oba listy ---
ST_ORDER = ['ID', 'Player', 'PlayerSrc', 'Pos', 'Tm', 'Quality',
            'PosRk', 'ESPNPt', 'ESPNnon', 'games',
            'pass_att', 'comp', 'pass_yd', 'pass_td', 'int', 'sacks',
            'rush_att', 'rush_yd', 'rush_td',
            'targets', 'rec', 'rec_yd', 'rec_td',
            'counting_pts', 'return_pts', 'pa_band_pts', 'ya_band_pts',
            'cvPass', 'cvRush', 'cvRec',
            'n300', 'n400', 'n1r', 'n2r', 'n1c', 'n2c', 'ThrBonus',
            'LongTD', 'Fumble', 'Return', 'MatBonus',
            'Core', 'BaseCalc', 'BaseRef', 'Delta']
SC = {k: i for i, k in enumerate(ST_ORDER, start=1)}
def sc(k): return L(SC[k])

def pmr(key, absolute=True):
    d = '$' if absolute else ''
    return f"'PLAYER MASTER'!{d}{C[key]}{d}{PM0}:{d}{C[key]}{d}{PM1}"

# ===================================================================
# 1. statická data ze zdroje
# ===================================================================
src = openpyxl.load_workbook(SRC)
spm = src['PLAYER MASTER']
RAW = [[spm.cell(r, c).value for c in range(1, 19)] for r in range(PM0, PM1 + 1)]
assert len(RAW) == 364 and spm.cell(3, 1).value == 'ID', 'nečekaný tvar zdroje'
# zdroj: 0 id,1 name,2 pos,3 team,4 ctp,5 offpts,6 rank,7 posrank,8 source,9 quality,11..17 flags
STATIC = {'ID': 0, 'Player': 1, 'Pos': 2, 'Team': 3,
          'Rank': 6, 'PosRank': 7, 'Source': 8, 'Quality': 9,
          'fQB': 11, 'fRB': 12, 'fWR': 13, 'fWRTE': 14, 'fFLEX': 15,
          'fDST': 16, 'fK': 17}

# Bonus = importované CTP Base − Core ze raw statistik.
# Je to vrstva, kterou list neumí spočítat: thresholdy, long-TD, fumbles, returny.
NAME2ID = {row[STATIC['Player']]: row[STATIC['ID']] for row in RAW}
IMPORT  = {row[STATIC['ID']]: row[4] for row in RAW}   # původní CTP Base z enginu (jen pro kontrolu)
UNMATCHED = []
for d in ROWS_ALL:
    pid = NAME2ID.get(d['Player'])
    if pid is None:
        UNMATCHED.append(d['Player']); continue
    d['ID'] = pid
assert not UNMATCHED, f'nespárovaní hráči: {UNMATCHED}'
assert len({d['ID'] for d in ROWS_ALL}) == len(ROWS_ALL), 'duplicitní párování'
# rozklad z enginu musí dát importovanou hodnotu CTP Base
_w = max(abs(d['Core'] + d['ThrBonus'] + d['MatBonus'] - IMPORT[d['ID']]) for d in ROWS_ALL)
assert _w < 1e-9, f'rozklad nesouhlasí s importem CTP Base: {_w}'
print(f'rozklad Core+Thr+Mat vs import: max odchylka {_w:.3g} '
      f'u {len(STATS)} hráčů + {len(DST)} obran')

wb = openpyxl.Workbook()
ld = wb.active; ld.title = 'LIVE DRAFT'
pm = wb.create_sheet('PLAYER MASTER')
lg = wb.create_sheet('LOGIC')
st = wb.create_sheet('player_stats_2025')
nt = wb.create_sheet('NOTES')

# ===================================================================
# 2. PLAYER MASTER
# ===================================================================
pm['A1'] = f'PLAYER MASTER — CTP pipeline a live filtrování ({VER})'
pm['A1'].font = f(14, True, WHITE); pm['A1'].fill = fill(INK)
pm.merge_cells(f'A1:{PM_LAST}1'); pm.row_dimensions[1].height = 24
pm.row_dimensions[2].height = 19
pm.row_dimensions[3].height = 26

TONE = {}
for lab, k0, k1, band, tone in BANDS:
    c0, c1 = pm[f'{C[k0]}1'].column, pm[f'{C[k1]}1'].column
    pm.merge_cells(start_row=2, start_column=c0, end_row=2, end_column=c1)
    b = pm.cell(2, c0, lab)
    b.font = f(8, True, WHITE); b.fill = fill(band); b.alignment = CTR
    for cc in range(c0, c1 + 1):
        pm.cell(2, cc).fill = fill(band)
        TONE[cc] = tone

for key, col in C.items():
    c = pm[f'{col}3']
    c.value = HDRS[key]
    c.font = f(8, True, WHITE); c.fill = fill(TBL_HEAD)
    c.alignment = Alignment(horizontal='center', vertical='bottom', wrap_text=True)

for i, row in enumerate(RAW):
    r = PM0 + i
    for key, si in STATIC.items():
        pm[f'{C[key]}{r}'] = row[si]
    # --- CTP pipeline ---
    # Core 26  = přepočet raw statistik na scoring ligy, vzorec na player_stats_2025
    # Bonus    = zbytek z Python enginu (thresholdy, long TD, fumbles, returny)
    # CTP Base = Core + Bonus, nebo import u hráčů bez plné Clay projekce
    hit = f'COUNTIF(player_stats_2025!$A${ST0}:$A${ST1},${C["ID"]}{r})=0'
    pos_ = f'MATCH(${C["ID"]}{r},player_stats_2025!$A${ST0}:$A${ST1},0)'
    for k, stk in (('Core', 'Core'), ('Thr', 'ThrBonus'), ('Mat', 'MatBonus'),
                   ('OffPts', 'ESPNnon')):
        pm[f'{C[k]}{r}'] = (f'=IF({hit},"",'
                            f'INDEX(player_stats_2025!${sc(stk)}${ST0}:${sc(stk)}${ST1},{pos_}))')
    pm[f'{C["CTP"]}{r}'] = (f'=IF(${C["CTPBase"]}{r}="","",'
                            f'ROUND(${C["CTPBase"]}{r}*(1+${C["AdjTeam"]}{r}+${C["AdjSoS"]}{r}'
                            f'+${C["AdjUsage"]}{r})+${C["AdjMan"]}{r},1))')
    # kickeři nejsou na listu statistik → Core prázdný → prázdné CTP Base, ne nula
    pm[f'{C["CTPBase"]}{r}'] = (
        f'=IF(${C["Core"]}{r}="","",'
        f'${C["Core"]}{r}+${C["Thr"]}{r}+${C["Mat"]}{r})')
    for k in ADJ:
        pm[f'{C[k]}{r}'] = 0
    # --- live stav ---
    pm[f'{C["Avail"]}{r}'] = f"=COUNTIF('LIVE DRAFT'!$C${LOG0}:$C${LOG1},${C['Player']}{r})=0"
    # --- řadicí score: CTP (už zaokrouhlené) − ID/1e9 jako tie-break ---
    for key, flag in [('sQB','fQB'),('sRB','fRB'),('sWR','fWR'),
                      ('sWRTE','fWRTE'),('sFLEX','fFLEX'),('sDST','fDST')]:
        pm[f'{C[key]}{r}'] = (f'=IF(AND(${C["Avail"]}{r},${C[flag]}{r}=1,${C["CTP"]}{r}<>""),'
                              f'${C["CTP"]}{r}-${C["ID"]}{r}/1000000000,"")')
    pm[f'{C["sK"]}{r}'] = (f'=IF(AND(${C["Avail"]}{r},${C["fK"]}{r}=1,${C["Rank"]}{r}<>""),'
                           f'1000-${C["Rank"]}{r}-${C["ID"]}{r}/1000000000,"")')
    # --- survival score ---
    for key, flag in [('nQB','fQB'),('nRB','fRB'),('nWR','fWR'),
                      ('nWRTE','fWRTE'),('nFLEX','fFLEX')]:
        pm[f'{C[key]}{r}'] = (
            f'=IF(AND(${C["Avail"]}{r},${C[flag]}{r}=1,${C["CTP"]}{r}<>"",LOGIC!$B$14<>"",'
            f'IF(${C["Rank"]}{r}="",TRUE,${C["Rank"]}{r}>=LOGIC!$B$14)),'
            f'${C["CTP"]}{r}-${C["ID"]}{r}/1000000000,"")')
    # --- market gap: náš poziční rank podle CTP proti pozičnímu ranku ESPN ---
    pm[f'{C["ctpRank"]}{r}'] = (
        f'=IF(${C["CTP"]}{r}="","",SUMPRODUCT(({pmr("Pos")}=${C["Pos"]}{r})'
        f'*({pmr("CTP")}>${C["CTP"]}{r}))+1)')
    pm[f'{C["gap"]}{r}'] = (f'=IF(OR(${C["PosRank"]}{r}="",${C["ctpRank"]}{r}=""),"",'
                            f'${C["PosRank"]}{r}-${C["ctpRank"]}{r})')
    pm[f'{C["value"]}{r}'] = (f'=IF(${C["gap"]}{r}="","",IF(${C["gap"]}{r}>=8,"UNDER",'
                              f'IF(${C["gap"]}{r}<=-8,"OVER","FAIR")))')
    # --- můj roster: hráč, kterého jsem draftoval, podle kategorií ---
    pm[f'{C["mine"]}{r}'] = (f"=COUNTIFS('LIVE DRAFT'!$C${LOG0}:$C${LOG1},${C['Player']}{r},"
                             f"'LIVE DRAFT'!$D${LOG0}:$D${LOG1},\"ME\")>0")
    for key, flag in [('mQB','fQB'),('mRB','fRB'),('mWR','fWR'),
                      ('mWRTE','fWRTE'),('mFLEX','fFLEX')]:
        pm[f'{C[key]}{r}'] = (f'=IF(AND(${C["mine"]}{r},${C[flag]}{r}=1,${C["CTP"]}{r}<>""),'
                              f'${C["CTP"]}{r}-${C["ID"]}{r}/1000000000,"")')

# --- styl dat: tón skupiny, border, formát, vstupní buňky ---
for key, col in C.items():
    cc = pm[f'{col}3'].column
    for r in range(PM0, PM1 + 1):
        c = pm.cell(r, cc)
        c.font = f(8)
        c.border = CELL_BRD
        c.alignment = LFT if key in ('Player', 'Source', 'Quality') else CTR
        c.number_format = NUMFMT.get(key, 'General')
        c.fill = fill(INPUT_BG if key in ADJ else TONE[cc])
    if key in ADJ:
        pm.cell(3, cc).fill = fill(INPUT_BRD)

# --- šířky: reálný obsah, ve skupině sjednoceno na maximum ---
def content_w(key):
    fmt = NUMFMT.get(key, 'General')
    if key in STATIC:
        vals = [row[STATIC[key]] for row in RAW]
        def shown(v):
            if v is None: return 0
            if isinstance(v, float) and fmt == '0.0': return len(f'{v:.1f}')
            if isinstance(v, float) and fmt == '0':   return len(f'{v:.0f}')
            return len(str(v))
        w = max([shown(v) for v in vals] + [0])
    elif fmt.startswith('+0.0%'):  w = 7
    elif fmt == '0.0':             w = 6
    elif fmt == '+0.0;-0.0;0':     w = 6
    elif fmt in ('0', '+0;-0;0'):  w = 5
    else:                          w = 6
    return max(w, len(HDRS[key]) * 0.62)      # hlavička se láme, tak jen část

BASE_W = {k: content_w(k) for k in C}
for grp in WIDTH_GROUPS:
    m = max(BASE_W[k] for k in grp)
    for k in grp:
        BASE_W[k] = m
for k, col in C.items():
    pm.column_dimensions[col].width = round(min(BASE_W[k] + 1.4, 26), 1)
pm.column_dimensions[C['Player']].width = 22
pm.column_dimensions[C['Source']].width = 26
pm.freeze_panes = f'{C["OffPts"]}4'

tbl = Table(displayName='PlayerMaster', ref=f'A3:{PM_LAST}{PM1}')
tbl.tableStyleInfo = TableStyleInfo(name='TableStyleLight1', showRowStripes=False)
pm.add_table(tbl)

# ===================================================================
# 3. LOGIC
# ===================================================================
lg['A1'] = f'Dashboard helper calculations ({VER})'
lg['A1'].font = f(14, True, WHITE); lg['A1'].fill = fill(INK)
lg.merge_cells('A1:L1'); lg.row_dimensions[1].height = 24

HEAD = [
 (2,  'Draft slot',         "='LIVE DRAFT'!$C$2"),
 (3,  'Current pick',       f"=COUNTIF('LIVE DRAFT'!$B${LOG0}:$B${LOG1},\"<>\")+1"),
 (4,  'Round',              '=INT((B3-1)/10)+1'),
 (5,  'Current owner slot', '=IF(B3>150,"",IF(MOD(B4,2)=1,MOD(B3-1,10)+1,10-MOD(B3-1,10)))'),
 (6,  'Next own pick',
      '=IF(B3>150,"",IF(B3<=((B4-1)*10+IF(MOD(B4,2)=1,B2,11-B2)),'
      '((B4-1)*10+IF(MOD(B4,2)=1,B2,11-B2)),(B4*10+IF(MOD(B4+1,2)=1,B2,11-B2))))'),
 (7,  'Following own pick',
      '=IF(B6="","",IF(INT((B6-1)/10)+1>=15,"",'
      '(INT((B6-1)/10)+1)*10+IF(MOD(INT((B6-1)/10)+2,2)=1,B2,11-B2)))'),
 (8,  'Decision horizon',   '=IF(B5=B2,IF(B7="",B6,B7),B6)'),
 (9,  'Survival cushion',   "='LIVE DRAFT'!$G$9"),
 (14, 'Survival cut',       '=IF(OR(B8="",B9=""),"",B8+B9)'),
 (10, 'Picks until turn',   '=IF(B6="","",B6-B3)'),
 (11, 'My picks',           f"=COUNTIF('LIVE DRAFT'!$D${LOG0}:$D${LOG1},\"ME\")"),
 (12, 'Roster left',        '=15-B11'),
 (13, 'Input errors',
      f'=COUNTIF(\'LIVE DRAFT\'!$E${LOG0}:$E${LOG1},"~?~?")'
      f'+COUNTIF(\'LIVE DRAFT\'!$F${LOG0}:$F${LOG1},"DUP")'
      f'+COUNTIF(\'LIVE DRAFT\'!$C${LOG0}:$C${LOG1},"~?~? ID")'),
]
for r, lab, formula in HEAD:
    a = lg.cell(r, 1, lab); a.font = f(9, True, INK); a.fill = fill(LABEL_BG)
    lg.cell(r, 2, formula).font = f(9)

for r, p in [(15,'QB'),(16,'RB'),(17,'WR'),(18,'TE'),(19,'DST'),(20,'K')]:
    a = lg.cell(r, 1, f'{p} count'); a.font = f(9, True, INK); a.fill = fill(LABEL_BG)
    lg.cell(r, 2, f"=COUNTIFS('LIVE DRAFT'!$D${LOG0}:$D${LOG1},\"ME\","
                  f"'LIVE DRAFT'!$E${LOG0}:$E${LOG1},\"{p}\")").font = f(9)
for r, lab, formula in [(21,'Skill count','=B16+B17+B18'),
                        (22,'WR/TE filled','=MIN(1,MAX(0,B17-2)+B18)'),
                        (23,'FLEX filled','=MIN(2,MAX(0,B16-2)+MAX(0,B17-2)+B18-B22)'),
                        (25,'Roster CTP',
                         f'=SUMPRODUCT(({pmr("mine")}=TRUE)*IF({pmr("CTP")}="",0,{pmr("CTP")}))')]:
    a = lg.cell(r, 1, lab); a.font = f(9, True, INK); a.fill = fill(LABEL_BG)
    lg.cell(r, 2, formula).font = f(9)
lg['B25'].number_format = '0.0'
a = lg.cell(24, 1, 'Cliff sensitivity'); a.font = f(9, True, INK); a.fill = fill(LABEL_BG)
b = lg.cell(24, 2, 2.5); b.font = f(9, True, INK); b.fill = fill(INPUT_BG); b.border = IN_BRD

for i, h in enumerate(['Slot','Filled','Need','Top available','','Category','MAX NOW',
                       'NEXT MAX','DROP','Cliff thr','Cliff idx','Cliff drop'], start=1):
    if h:
        c = lg.cell(27 - 1, i, h)
        c.font = f(8, True, WHITE); c.fill = fill(TBL_HEAD); c.alignment = CTR

_P = {p[0]: p for p in PANELS}
SLOTS = [
 (27, 'QB',    '=MIN(B15,1)', '=MAX(0,1-B15)', 'sQB',   'nQB',   _P['QB'][5]),
 (28, 'RB',    '=MIN(B16,2)', '=MAX(0,2-B16)', 'sRB',   'nRB',   _P['RB'][5]),
 (29, 'WR',    '=MIN(B17,2)', '=MAX(0,2-B17)', 'sWR',   'nWR',   _P['WR'][5]),
 (30, 'WR/TE', '=B22',        '=1-B22',        'sWRTE', 'nWRTE', _P['WRTE'][5]),
 (31, 'FLEX',  '=B23',        '=2-B23',        'sFLEX', 'nFLEX', _P['FLEX'][5]),
 (32, 'D/ST',  '=MIN(B19,1)', '=MAX(0,1-B19)', 'sDST',  None,    None),
 (33, 'K',     '=MIN(B20,1)', '=MAX(0,1-B20)', 'sK',    None,    None),
]
for r, name, filled, need, sk, nk, dl in SLOTS:
    lg.cell(r, 1, name).font = f(9, True)
    lg.cell(r, 2, filled).font = f(9)
    lg.cell(r, 3, need).font = f(9)
    S, NAMES, CTPS = pmr(sk), pmr('Player'), pmr('CTP')
    lg.cell(r, 4, f'=IF(COUNT({S})=0,"",INDEX({NAMES},MATCH(LARGE({S},1),{S},0)))').font = f(9)
    lg.cell(r, 6, name).font = f(9, True)
    if name != 'K':
        lg.cell(r, 7, f'=IF(COUNT({S})=0,"",INDEX({CTPS},MATCH(LARGE({S},1),{S},0)))').font = f(9)
        lg.cell(r, 7).number_format = '0.0'
    if nk:
        N = pmr(nk)
        lg.cell(r, 8, f'=IF(COUNT({N})=0,"",INDEX({CTPS},MATCH(LARGE({N},1),{N},0)))').font = f(9)
        lg.cell(r, 8).number_format = '0.0'
        lg.cell(r, 9, f'=IF(OR($G{r}="",$H{r}=""),"",$G{r}-$H{r})').font = f(9, True)
        lg.cell(r, 9).number_format = '0.0'
        D = f"'LIVE DRAFT'!${dl}${R0}:${dl}${R0+CLIFF_N-2}"
        lg.cell(r, 10, f'=IF(COUNTIF({D},">0")=0,0,'
                       f'$B$24*SUM({D})/COUNTIF({D},">0"))').font = f(9)
        lg.cell(r, 10).number_format = '0.0'
        lg.cell(r, 11, f'=IF(COUNTIF({D},">"&$J{r})=0,0,'
                       f'SUMPRODUCT(MATCH(1,--({D}>$J{r}),0)))').font = f(9)
        lg.cell(r, 12, f'=IF($K{r}=0,0,INDEX({D},$K{r}))').font = f(9)
        lg.cell(r, 12).number_format = '0.0'
for col, w in zip('ABCDEFGHIJKL', [23,23,10,24,3,10,10,10,10,10,9,10]):
    lg.column_dimensions[col].width = w

# ===================================================================
# 4. LIVE DRAFT
# ===================================================================
ld['A1'] = f'LIVE DRAFT — CTP × OFFICIAL ESPN RANK   ·   {VER}'
ld['A1'].font = f(14, True, WHITE); ld['A1'].fill = fill(INK)
ld.merge_cells(start_row=1, start_column=1, end_row=1, end_column=LAST_COL)
ld.row_dimensions[1].height = 24
for r in range(2, MY_R1 + 1): ld.row_dimensions[r].height = 18
ld.row_dimensions[14].height = 6
ld.row_dimensions[HDR_ROW].height = 22
for r in range(R0, R1 + 1): ld.row_dimensions[r].height = 16

LEFT = [
 (2, 'Draft slot',         '__INPUT_SLOT__', 'Current owner',
     '=IF(LOGIC!B5="","",IF(LOGIC!B5=$C$2,"ME","OTHER"))'),
 (3, 'Current pick',       '=LOGIC!B3',  'Decision horizon', '=LOGIC!B8'),
 (4, 'Round',              '=LOGIC!B4',  'Survival cut',     '=LOGIC!B14'),
 (5, 'Next own pick',      '=LOGIC!B6',  'Input errors',     '=LOGIC!B13'),
 (6, 'Following pick',     '=LOGIC!B7',  'Best D/ST',        '=LOGIC!D32'),
 (7, 'Picks until turn',   '=LOGIC!B10', 'Best K',           '=LOGIC!D33'),
 (8, 'My picks',           '=LOGIC!B11', 'Roster CTP',       '=LOGIC!B25'),
 (9, 'Roster left',        '=LOGIC!B12', 'Survival cushion', '__INPUT_CUSHION__'),
]
for r, l1, v1, l2, v2 in LEFT:
    ld.merge_cells(start_row=r, start_column=1, end_row=r, end_column=2)
    ld.merge_cells(start_row=r, start_column=4, end_row=r, end_column=6)
    a = ld.cell(r, 1, l1); a.font = f(9, True, INK); a.alignment = LFT
    c = ld.cell(r, 4, l2); c.font = f(9, True, INK); c.alignment = LFT
    for cc in (1, 2, 4, 5, 6): ld.cell(r, cc).fill = fill(LABEL_BG)
    b = ld.cell(r, 3); d = ld.cell(r, 7)
    if v1 == '__INPUT_SLOT__':
        b.value = 5; b.fill = fill(INPUT_BG); b.border = IN_BRD; b.font = f(10, True, INK)
    else:
        b.value = v1; b.font = f(9)
    if v2 == '__INPUT_CUSHION__':
        d.value = 12; d.fill = fill(INPUT_BG); d.border = IN_BRD; d.font = f(10, True, INK)
    else:
        d.value = v2; d.font = f(9)
    b.alignment = CTR; d.alignment = CTR
ld['G8'].number_format = '0.0'

ld.merge_cells('A10:B10')
a = ld.cell(10, 1, 'Run (10 picků)'); a.font = f(9, True, INK); a.alignment = LFT
ld.cell(10, 2).fill = fill(LABEL_BG); a.fill = fill(LABEL_BG)
for i, pos in enumerate(['RB', 'WR', 'QB', 'TE']):
    c = ld.cell(10, 3 + i,
        f'=COUNTIFS(INDEX($E${LOG0}:$E${LOG1},MAX(1,LOGIC!$B$3-10)):'
        f'INDEX($E${LOG0}:$E${LOG1},MAX(1,LOGIC!$B$3-1)),"{pos}")')
    c.font = f(9, True); c.alignment = CTR
    c.number_format = f'"{pos} "0'; c.fill = fill(CARD_BG)

# --- karta kategorie: stav poolu + MAX/NEXT/DROP + moji hráči ---
for key, label, c0, lrow, idx, dl, midx in PANELS:
    ld.merge_cells(start_row=CARD_R0, start_column=c0, end_row=CARD_R0, end_column=c0 + 5)
    h = ld.cell(CARD_R0, c0, label)
    h.font = f(9, True, WHITE); h.fill = fill(CARD_HEAD); h.alignment = CTR
    for k, val in enumerate([
        f'="Filled "&LOGIC!B{lrow}&" / "&(LOGIC!B{lrow}+LOGIC!C{lrow})',
        f'="Top: "&LOGIC!D{lrow}&IF(LOGIC!K{lrow}=0,"   ·   bez zlomu",'
        f'"   ·   zlom za "&LOGIC!K{lrow}&"  (-"&TEXT(LOGIC!L{lrow},"0")&")")',
    ], start=1):
        rr = CARD_R0 + k
        ld.merge_cells(start_row=rr, start_column=c0, end_row=rr, end_column=c0 + 5)
        c = ld.cell(rr, c0, val)
        c.font = f(9, k == 1, INK); c.fill = fill(CARD_BG); c.alignment = CTR
    for j, (lab, lgcol) in enumerate([('MAX NOW', 'G'), ('NEXT MAX*', 'H'), ('DROP', 'I')]):
        cc = c0 + j * 2
        ld.merge_cells(start_row=MND_R, start_column=cc, end_row=MND_R, end_column=cc + 1)
        t = ld.cell(MND_R, cc, lab)
        t.font = f(8, True, WHITE); t.fill = fill(TBL_HEAD); t.alignment = CTR
        ld.merge_cells(start_row=MND_R + 1, start_column=cc, end_row=MND_R + 1, end_column=cc + 1)
        v = ld.cell(MND_R + 1, cc, f'=LOGIC!{lgcol}{lrow}')
        v.font = f(9, True, INK); v.fill = fill(CARD_BG); v.alignment = CTR
        v.number_format = '0.0'
    # --- moji hráči v této kategorii ---
    MS = pmr('m' + key)
    ld.merge_cells(start_row=MY_BAND, start_column=c0, end_row=MY_BAND, end_column=c0 + 5)
    b = ld.cell(MY_BAND, c0, f'="MOJI HRÁČI · "&COUNT({MS})')
    b.font = f(8, True, WHITE); b.fill = fill(BLU_FG); b.alignment = CTR
    for r in range(MY_R0, MY_R1 + 1):
        k = r - MY_R0 + 1
        ld[f'{midx}{r}'] = (f'=IF(COUNT({MS})<{k},"",MATCH(LARGE({MS},{k}),{MS},0))')
        ld[f'{midx}{r}'].font = f(8)
        nmref = f'INDEX({pmr("Player")},${midx}{r})'
        ld.merge_cells(start_row=r, start_column=c0, end_row=r, end_column=c0 + 2)
        cells = [
            (c0,     f'=IF(${midx}{r}="","",{nmref})', 'General'),
            (c0 + 3, f'=IF(${midx}{r}="","",'
                     f'INT((MATCH({nmref},$C${LOG0}:$C${LOG1},0)-1)/10)+1)', '"K"0'),
            (c0 + 4, f'=IF(${midx}{r}="","",INDEX({pmr("CTP")},${midx}{r}))', '0.0'),
            (c0 + 5, f'=IF(${midx}{r}="","",IF(INDEX({pmr("OffPts")},${midx}{r})="","",'
                     f'INDEX({pmr("OffPts")},${midx}{r})))', '0'),
        ]
        for cc, val, fmt in cells:
            c = ld.cell(r, cc, val)
            c.font = f(8, cc == c0, BLU_FG); c.fill = fill(MINE_BG)
            c.number_format = fmt
            c.alignment = LFT if cc == c0 else CTR
        for cc in (c0 + 1, c0 + 2):
            ld.cell(r, cc).fill = fill(MINE_BG)

# --- hlavičky tabulek ---
for i, h in enumerate(['Pick', 'Vstup: ID / jméno', 'Hráč', 'Owner', 'Poz', 'Check'], start=1):
    c = ld.cell(HDR_ROW, i, h)
    c.font = f(8, True, WHITE); c.fill = fill(TBL_HEAD); c.alignment = CTR
for key, label, c0, lrow, idx, dl, midx in PANELS:
    for j, h in enumerate(PAN_HDRS):
        c = ld.cell(HDR_ROW, c0 + j, h)
        c.font = f(8, True, WHITE); c.fill = fill(TBL_HEAD); c.alignment = CTR

# --- draft log ---
for r in range(LOG0, LOG1 + 1):
    a = ld.cell(r, 1, r - LOG0 + 1); a.font = f(8, False, MUTED); a.alignment = CTR
    b = ld.cell(r, 2); b.font = f(9); b.fill = fill(INPUT_BG); b.alignment = LFT
    ld.cell(r, 3, f'=IF($B{r}="","",IF(ISNUMBER($B{r}),'
                  f'IF(COUNTIF({pmr("ID")},$B{r})=0,"?? ID",'
                  f'INDEX({pmr("Player")},MATCH($B{r},{pmr("ID")},0))),$B{r}))').font = f(8, True)
    ld.cell(r, 4, f'=IF($C{r}="","",IF(IF(MOD(INT(($A{r}-1)/10)+1,2)=1,'
                  f'MOD($A{r}-1,10)+1,10-MOD($A{r}-1,10))=$C$2,"ME","OTHER"))').font = f(8)
    ld.cell(r, 5, f'=IF($C{r}="","",IF(COUNTIF({pmr("Player")},$C{r})=0,"??",'
                  f'INDEX({pmr("Pos")},MATCH($C{r},{pmr("Player")},0))))').font = f(8)
    ld.cell(r, 6, f'=IF($C{r}="","",IF(COUNTIF($C${LOG0}:$C{r},$C{r})>1,"DUP","OK"))').font = f(8)
    for cc in (4, 5, 6): ld.cell(r, cc).alignment = CTR

# --- panely top 20 + helpery ---
for key, label, c0, lrow, idx, dl, midx in PANELS:
    S = pmr('s' + key)
    for r in range(R0, R1 + 1):
        k = r - R0 + 1
        ld[f'{idx}{r}'] = f'=IF(COUNT({S})<{k},"",MATCH(LARGE({S},{k}),{S},0))'
        ld[f'{idx}{r}'].font = f(8)
        for j, pk in enumerate(['Player', 'ID', 'CTP', 'OffPts', 'Rank', 'value']):
            cell = ld.cell(r, c0 + j)
            ref = pmr(pk)
            if j == 1:
                cell.value = (f'=IF(${idx}{r}="","",INDEX({ref},${idx}{r})&" · "&'
                              f'INDEX({pmr("Team")},${idx}{r}))')
            elif j in (3, 4, 5):
                cell.value = (f'=IF(${idx}{r}="","",IF(INDEX({ref},${idx}{r})="","",'
                              f'INDEX({ref},${idx}{r})))')
            else:
                cell.value = f'=IF(${idx}{r}="","",INDEX({ref},${idx}{r}))'
            cell.font = f(8, j == 0)
            cell.number_format = PAN_FMT[j]
            cell.alignment = LFT if j == 0 else CTR
        if r < R1:
            ctp = L(c0 + 2)
            ld[f'{dl}{r}'] = f'=IF(OR(${ctp}{r}="",${ctp}{r+1}=""),0,${ctp}{r}-${ctp}{r+1})'
            ld[f'{dl}{r}'].font = f(8); ld[f'{dl}{r}'].number_format = '0.0'

# --- poznámka ---
P0, P1 = PANELS[0][2], PANELS[-1][2] + 5
ld.merge_cells(start_row=R1 + 2, start_column=P0, end_row=R1 + 3, end_column=P1)
n = ld.cell(R1 + 2, P0,
    '* NEXT MAX = nejlepší CTP, který podle oficiálního ranku přežije do Survival cut '
    '(= decision horizon + cushion z G9).  Filled x / y nese i Need (= y - x).  '
    'MOJI HRÁČI = mé picky eligible pro danou kategorii, '
    'top 4 podle CTP; hráč se záměrně objeví ve všech kategoriích, kam patří (§16 metodiky).  '
    'Off.Pts = publikovaná ESPN projekce, jiný scoring — jen sanity reference.  '
    'Market = oficiální ESPN Non-PPR overall rank; prázdno = hráč v Top 300 není.')
n.font = f(8, False, NOTE_FG); n.fill = fill(NOTE_BG)
n.alignment = Alignment(wrap_text=True, vertical='top')

# --- šířky ---
for col, w in zip('ABCDEFG', [5.5, 13, 20, 8, 6, 7, 15]):
    ld.column_dimensions[col].width = w
for key, label, c0, lrow, idx, dl, midx in PANELS:
    for j, w in enumerate(PAN_W):
        ld.column_dimensions[L(c0 + j)].width = w
for sc_ in SEPS:
    ld.column_dimensions[L(sc_)].width = 1.3
    for r in range(2, R1 + 4):
        ld.cell(r, sc_).fill = fill(INK)
for i in range(LAST_COL + 1, 68):
    ld.column_dimensions[L(i)].width = 9
    ld.column_dimensions[L(i)].hidden = True
ld.freeze_panes = f'A{HDR_ROW + 1}'

# ===================================================================
# 5. validace + podmíněné formátování
# ===================================================================
dv = DataValidation(type='whole', operator='between', formula1='1', formula2='10',
                    allow_blank=False, showErrorMessage=True,
                    errorTitle='Neplatný draft slot', error='Zadej celé číslo 1 až 10.')
ld.add_data_validation(dv); dv.add(ld['C2'])
dv2 = DataValidation(type='whole', operator='between', formula1='0', formula2='40',
                     allow_blank=False, showErrorMessage=True,
                     errorTitle='Neplatný cushion', error='Zadej celé číslo 0 až 40 (typicky 8–20).')
ld.add_data_validation(dv2); dv2.add(ld['G9'])
dv3 = DataValidation(type='list', formula1=f"={pmr('Player')}", allow_blank=True,
                     showErrorMessage=False, showInputMessage=True, promptTitle='Vstup',
                     prompt='Napiš ID hráče (číslo) nebo celé jméno.')
ld.add_data_validation(dv3); dv3.add(f'B{LOG0}:B{LOG1}')

def cf(ws, rng, formula, bg, fg, bold=False):
    ws.conditional_formatting.add(rng, FormulaRule(
        formula=[formula], fill=fill(bg), font=Font(name=F_NAME, color=fg, bold=bold)))

Z = LOG0
cf(ld, f'A{LOG0}:F{LOG1}', f'$A{Z}=LOGIC!$B$3', AMB_BG, AMB_FG, True)
cf(ld, f'A{LOG0}:F{LOG1}', f'$D{Z}="ME"', BLU_BG, BLU_FG, True)
cf(ld, f'A{LOG0}:F{LOG1}',
   f'IF(MOD(INT(($A{Z}-1)/10)+1,2)=1,MOD($A{Z}-1,10)+1,10-MOD($A{Z}-1,10))=$C$2',
   MINE_BG, BLU_FG)
cf(ld, f'A{LOG0}:F{LOG1}', f'$D{Z}="OTHER"', GRY_BG, GRY_FG)
cf(ld, f'B{LOG0}:B{LOG1}', f'AND($B{Z}<>"",$C{Z}="?? ID")', RED_BG, RED_FG, True)
cf(ld, f'C{LOG0}:C{LOG1}', f'AND($C{Z}<>"",$E{Z}="??")', RED_BG, RED_FG, True)
cf(ld, f'F{LOG0}:F{LOG1}', f'$F{Z}="DUP"', RED_BG, RED_FG, True)
cf(ld, 'C10:F10', 'C10>=5', RED_BG, RED_FG, True)
for key, label, c0, lrow, idx, dl, midx in PANELS:
    mkt, val = L(c0 + 4), L(c0 + 5)
    rng = f'{mkt}{R0}:{mkt}{R1}'
    cf(ld, rng, f'AND(ISNUMBER(${mkt}{R0}),${mkt}{R0}<LOGIC!$B$8-4)', RED_BG, RED_FG, True)
    cf(ld, rng, f'AND(ISNUMBER(${mkt}{R0}),${mkt}{R0}>=LOGIC!$B$8-4,'
               f'${mkt}{R0}<=LOGIC!$B$8+4)', AMB_BG, AMB_FG)
    cf(ld, rng, f'AND(ISNUMBER(${mkt}{R0}),${mkt}{R0}>LOGIC!$B$8+4)', GRN_BG, GRN_FG)
    vrng = f'{val}{R0}:{val}{R1}'
    cf(ld, vrng, f'${val}{R0}="UNDER"', GRN_BG, GRN_FG, True)
    cf(ld, vrng, f'${val}{R0}="OVER"', RED_BG, RED_FG)
# PLAYER MASTER: nenulová korekce ať je vidět
for k in ADJ:
    pm.conditional_formatting.add(f'{C[k]}{PM0}:{C[k]}{PM1}', FormulaRule(
        formula=[f'${C[k]}{PM0}<>0'], fill=fill(AMB_BG),
        font=Font(name=F_NAME, color=AMB_FG, bold=True)))


# ===================================================================
# 4b. player_stats_2025 — raw statistiky + celý rozklad CTP Base
# ===================================================================
# Sloupce (1-based) → dopisky řeší L(); rozklad je Core + Thr + Mat = CTP Base

st['A1'] = 'player_stats_2025 — raw statistiky a celý rozklad CTP Base'
st['A1'].font = f(14, True, WHITE); st['A1'].fill = fill(INK)
st.merge_cells(f'A1:{sc("Delta")}1'); st.row_dimensions[1].height = 24
st['A2'] = ('POZOR: obsahem jsou ESPN Mike Clay projekce na sezónu 2026, modelové odhady pro deep tail '
            '(zdroj fantasy_2026_inputs_v031.json, engine v0.31, as_of 2026-08-30). '
'a 32 obran z team-level modelu enginu. NEJSOU to skutečné statistiky sezóny 2025 — '
            'název listu je podle zadání. Sloupec Quality rozlišuje FULL_ESPN_CLAY, '
            'TAIL_ESTIMATE a DST_CUSTOM_MODEL.')
st['A2'].font = f(8, True, NOTE_FG); st['A2'].fill = fill(NOTE_BG)
st.merge_cells(f'A2:{sc("Delta")}2')

# --- konstanty scoringu ---
st['B4'] = 'KONSTANTY SCORINGU  —  zdroj pro Core 26'
st['B4'].font = f(9, True, WHITE); st['B4'].fill = fill(TBL_HEAD); st.merge_cells('B4:C4')
SCROW = {}
for i, (lab, val) in enumerate(SCORING):
    r = 5 + i
    a = st.cell(r, 2, lab); a.font = f(8, True, INK); a.fill = fill(LABEL_BG); a.border = CELL_BRD
    b = st.cell(r, 3, val); b.font = f(8, True, INK); b.fill = fill(INPUT_BG)
    b.border = IN_BRD; b.alignment = CTR
    SCROW[lab] = f'$C${r}'

# --- koeficienty variace pro lognormální threshold model ---
st['E4'] = 'CV — lognormální model'
st['E4'].font = f(9, True, WHITE); st['E4'].fill = fill(TBL_HEAD); st.merge_cells('E4:H4')
for j, h in enumerate(['Pos', 'CV pass', 'CV rush', 'CV rec']):
    c = st.cell(5, 5 + j, h); c.font = f(8, True, WHITE); c.fill = fill(TBL_HEAD); c.alignment = CTR
for i, pos in enumerate(['QB', 'RB', 'WR', 'TE']):
    r = 6 + i
    a = st.cell(r, 5, pos); a.font = f(8, True, INK); a.fill = fill(LABEL_BG); a.border = CELL_BRD
    for j, k in enumerate(['pass', 'rush', 'rec']):
        c = st.cell(r, 6 + j, CVTAB[pos][k])
        c.font = f(8, True, INK); c.fill = fill(INPUT_BG); c.border = IN_BRD; c.alignment = CTR
CVP, CVR, CVC = '$F$6:$F$9', '$G$6:$G$9', '$H$6:$H$9'
POSCOL = '$E$6:$E$9'
st.cell(10, 5, 'Kalibrace: 2025 (engine)').font = f(8, False, MUTED)
st.merge_cells('E10:H10')

SG = [
    ('IDENTITA',            'ID',      'Quality',  'FF334155', 'FFF8FAFC'),
    ('REFERENCE ESPN',      'PosRk',   'games',    'FF92400E', 'FFFFFBEB'),
    ('PASSING',             'pass_att','sacks',    'FF1D4ED8', 'FFEFF6FF'),
    ('RUSHING',             'rush_att','rush_td',  'FF115E59', 'FFF0FDFA'),
    ('RECEIVING',           'targets', 'rec_td',   'FF6B21A8', 'FFFAF5FF'),
    ('D/ST MODEL — data z enginu', 'counting_pts', 'ya_band_pts', 'FF0F766E', 'FFECFDF5'),
    ('CV',                  'cvPass',  'cvRec',    'FF475569', 'FFF1F5F9'),
    ('THRESHOLD HRY — vzorec', 'n300', 'ThrBonus', 'FF3730A3', 'FFEEF2FF'),
    ('PRIORY — data z enginu', 'LongTD','MatBonus', 'FF7C2D12', 'FFFFF7ED'),
    ('CTP BASE',            'Core',    'BaseCalc', 'FF1E293B', 'FFE2E8F0'),
    ('KONTROLA',            'BaseRef', 'Delta',    'FF9F1239', 'FFFFF1F2'),
]
ST_HDRS = {'ID':'ID','Player':'Player','PlayerSrc':'Player (engine)','Pos':'Pos','Tm':'Tm',
           'Quality':'Quality','PosRk':'Proj Pos Rk','ESPNPt':'ESPN pub.',
           'ESPNnon':'ESPN nonPPR','games':'G',
           'pass_att':'Pass Att','comp':'Comp','pass_yd':'Pass Yds','pass_td':'Pass TD',
           'int':'INT','sacks':'Sacks','rush_att':'Rush Att','rush_yd':'Rush Yds',
           'rush_td':'Rush TD','targets':'Targets','rec':'Rec','rec_yd':'Rec Yds',
           'rec_td':'Rec TD',
           'counting_pts':'DST counting','return_pts':'DST return',
           'pa_band_pts':'DST PA band','ya_band_pts':'DST YA band',
           'cvPass':'CV pass','cvRush':'CV rush','cvRec':'CV rec',
           'n300':'n 300+','n400':'n 400+','n1r':'n 100+ ru','n2r':'n 200+ ru',
           'n1c':'n 100+ re','n2c':'n 200+ re','ThrBonus':'Thr bonus',
           'LongTD':'Long TD','Fumble':'Fumble','Return':'Return','MatBonus':'Mat bonus',
           'Core':'Core 26','BaseCalc':'CTP Base','BaseRef':'Base (engine)','Delta':'Δ'}
ST_TONE = {}
for lab, k0, k1, band, tone in SG:
    c0, c1 = SC[k0], SC[k1]
    st.merge_cells(start_row=ST0-2, start_column=c0, end_row=ST0-2, end_column=c1)
    b = st.cell(ST0-2, c0, lab)
    b.font = f(8, True, WHITE); b.fill = fill(band); b.alignment = CTR
    for cc in range(c0, c1+1):
        st.cell(ST0-2, cc).fill = fill(band); ST_TONE[cc] = tone
st.row_dimensions[ST0-2].height = 19
st.row_dimensions[ST0-1].height = 26
for k, i in SC.items():
    c = st.cell(ST0-1, i, ST_HDRS[k])
    c.font = f(8, True, WHITE); c.fill = fill(TBL_HEAD)
    c.alignment = Alignment(horizontal='center', vertical='bottom', wrap_text=True)

TEAM_BY_ID = {row[STATIC['ID']]: row[STATIC['Team']] for row in RAW}
def _thr(r, is_qb_only, yd, cv, threshold, extra_guard=''):
    """games * (1 - LOGNORMDIST(thr; LN(mean)-s2/2; SQRT(s2))), s2 = LN(1+cv^2)"""
    g, s2 = f'${sc("games")}{r}', f'LN(1+${cv}{r}^2)'
    return (f'=IF(OR({extra_guard}{g}<=0,${yd}{r}<=0),0,'
            f'{g}*(1-LOGNORMDIST({threshold},LN(${yd}{r}/{g})-{s2}/2,SQRT({s2}))))')

for i, d in enumerate(ROWS_ALL):
    r = ST0 + i
    st.cell(r, SC['ID'], d['ID'])
    st.cell(r, SC['Tm'], TEAM_BY_ID[d['ID']])
    for k, dk in (('Player','Player'), ('PlayerSrc','PlayerSrc'), ('Pos','pos'),
                  ('Quality','Quality'), ('PosRk','PosRk'), ('ESPNPt','ESPNPt')):
        st.cell(r, SC[k], d[dk])
    for k, _ in stats_extract.STAT_FIELDS:
        st.cell(r, SC[k], d.get(k))
    P, RU, RE = sc('pass_yd'), sc('rush_yd'), sc('rec_yd')
    QBONLY = f'${sc("Pos")}{r}<>"QB",'
    NOTQB  = f'${sc("Pos")}{r}="QB",'
    st.cell(r, SC['cvPass'], f'=IF(${sc("Pos")}{r}<>"QB","",INDEX({CVP},MATCH(${sc("Pos")}{r},{POSCOL},0)))')
    for k, _lab in stats_extract.DST_COMPONENTS:
        st.cell(r, SC[k], d.get(k))
    OFF = f'COUNTIF({POSCOL},${sc("Pos")}{r})=0'
    st.cell(r, SC['cvRush'], f'=IF({OFF},"",INDEX({CVR},MATCH(${sc("Pos")}{r},{POSCOL},0)))')
    st.cell(r, SC['cvRec'],  f'=IF({OFF},"",INDEX({CVC},MATCH(${sc("Pos")}{r},{POSCOL},0)))')
    st.cell(r, SC['n300'], _thr(r, True, P, sc('cvPass'), 300, QBONLY))
    st.cell(r, SC['n400'], _thr(r, True, P, sc('cvPass'), 400, QBONLY))
    st.cell(r, SC['n1r'],  _thr(r, False, RU, sc('cvRush'), 100))
    st.cell(r, SC['n2r'],  _thr(r, False, RU, sc('cvRush'), 200))
    st.cell(r, SC['n1c'],  _thr(r, False, RE, sc('cvRec'), 100, NOTQB))
    st.cell(r, SC['n2c'],  _thr(r, False, RE, sc('cvRec'), 200, NOTQB))
    st.cell(r, SC['ThrBonus'],
            f'=MAX(0,${sc("n300")}{r}-${sc("n400")}{r})+2*${sc("n400")}{r}'
            f'+MAX(0,${sc("n1r")}{r}-${sc("n2r")}{r})+2*${sc("n2r")}{r}'
            f'+MAX(0,${sc("n1c")}{r}-${sc("n2c")}{r})+2*${sc("n2c")}{r}')
    # ESPN publikované číslo míchá scoringy: u QB non-PPR, u RB/WR/TE PPR.
    # Odečtením recepcí je celý sloupec non-PPR, tedy srovnatelný s naší ligou.
    st.cell(r, SC['ESPNnon'],
            f'=IF(${sc("Quality")}{r}<>"FULL_ESPN_CLAY","",'
            f'${sc("ESPNPt")}{r}-IF(${sc("Pos")}{r}="QB",0,${sc("rec")}{r}))')
    st.cell(r, SC['LongTD'], d['LongTD'])
    st.cell(r, SC['Fumble'], d['Fumble'])
    st.cell(r, SC['Return'], d['Return'])
    st.cell(r, SC['MatBonus'],
            f'=${sc("LongTD")}{r}+${sc("Fumble")}{r}+${sc("Return")}{r}')
    st.cell(r, SC['Core'],
            f'=IF(${sc("Pos")}{r}="DST",'
            f'${sc("counting_pts")}{r}+${sc("return_pts")}{r}'
            f'+${sc("pa_band_pts")}{r}+${sc("ya_band_pts")}{r},'
            f'${sc("pass_yd")}{r}*{SCROW["Pass yard"]}+${sc("pass_td")}{r}*{SCROW["Pass TD"]}'
            f'+${sc("int")}{r}*{SCROW["INT"]}+${sc("sacks")}{r}*{SCROW["Sack"]}'
            f'+${sc("rush_yd")}{r}*{SCROW["Rush yard"]}+${sc("rush_td")}{r}*{SCROW["Rush TD"]}'
            f'+${sc("rec_yd")}{r}*{SCROW["Rec yard"]}+${sc("rec_td")}{r}*{SCROW["Rec TD"]}'
            f'+${sc("rec")}{r}*{SCROW["Reception"]})')
    st.cell(r, SC['BaseCalc'],
            f'=${sc("Core")}{r}+${sc("ThrBonus")}{r}+${sc("MatBonus")}{r}')
    st.cell(r, SC['BaseRef'], d['BaseRef'])
    st.cell(r, SC['Delta'], f'=ROUND(${sc("BaseCalc")}{r}-${sc("BaseRef")}{r},9)')

NF = {'ESPNPt':'0','ESPNnon':'0',
      'counting_pts':'0.0','return_pts':'0.0','pa_band_pts':'0.0','ya_band_pts':'0.0',
      'cvPass':'0.00','cvRush':'0.00','cvRec':'0.00','n300':'0.000','n400':'0.000',
      'n1r':'0.000','n2r':'0.000','n1c':'0.000','n2c':'0.000','ThrBonus':'0.00',
      'LongTD':'0.0','Fumble':'0.0','Return':'0.0','MatBonus':'0.00',
      'Core':'0.0','BaseCalc':'0.0','BaseRef':'0.0','Delta':'0.000000000'}
for k, cc in SC.items():
    for r in range(ST0, ST1 + 1):
        c = st.cell(r, cc)
        c.font = f(8); c.border = CELL_BRD; c.fill = fill(ST_TONE[cc])
        c.alignment = LFT if k in ('Player','PlayerSrc','Quality') else CTR
        c.number_format = NF.get(k, 'General')
W = {'ID':4.4,'Player':21,'PlayerSrc':19,'Pos':4.6,'Tm':4.6,'Quality':15,
     'PosRk':6.5,'ESPNPt':7,'ESPNnon':8,'games':4.2,
     'counting_pts':8,'return_pts':8,'pa_band_pts':8,'ya_band_pts':8,'ThrBonus':8,'MatBonus':8,
     'Core':7.4,'BaseCalc':8,'BaseRef':9,'Delta':10}
for k, cc in SC.items():
    st.column_dimensions[L(cc)].width = W.get(k, 6.8)
st.freeze_panes = f'C{ST0}'
for rule, colr in ((f'{sc("Delta")}{ST0}<>0', (RED_BG, RED_FG)),
                   (f'{sc("Delta")}{ST0}=0', (GRN_BG, GRN_FG))):
    st.conditional_formatting.add(f'{sc("Delta")}{ST0}:{sc("Delta")}{ST1}', FormulaRule(
        formula=[rule], fill=fill(colr[0]), font=Font(name=F_NAME, color=colr[1], bold=True)))
st.conditional_formatting.add(f'{sc("Quality")}{ST0}:{sc("Quality")}{ST1}', FormulaRule(
    formula=[f'{sc("Quality")}{ST0}="TAIL_ESTIMATE"'], fill=fill(AMB_BG),
    font=Font(name=F_NAME, color=AMB_FG)))
st.conditional_formatting.add(f'{sc("Quality")}{ST0}:{sc("Quality")}{ST1}', FormulaRule(
    formula=[f'{sc("Quality")}{ST0}="DST_CUSTOM_MODEL"'], fill=fill('FFECFDF5'),
    font=Font(name=F_NAME, color='FF0F766E')))
stbl = Table(displayName='PlayerStats2025', ref=f'A{ST0-1}:{sc("Delta")}{ST1}')
stbl.tableStyleInfo = TableStyleInfo(name='TableStyleLight1', showRowStripes=False)
st.add_table(stbl)

# ===================================================================
# 6. NOTES
# ===================================================================
nt['A1'] = f'LIVE DRAFT {VER} — definice a legenda'
nt['A1'].font = f(14, True, WHITE); nt['A1'].fill = fill(INK)
nt.merge_cells('A1:B1'); nt.row_dimensions[1].height = 24

NOTES = [
 ('VSTUPNÍ BUŇKY', ''),
 ('LIVE DRAFT', 'C2 draft slot · G9 survival cushion · B14:B163 zadávání picků '
                '(ID hráče nebo celé jméno). Nic jiného na tomto listu needituj.'),
 ('PLAYER MASTER', f'Čtyři korekční sloupce CTP pipeline ({HDRS["AdjTeam"]}, {HDRS["AdjSoS"]}, '
                   f'{HDRS["AdjUsage"]}, {HDRS["AdjMan"]}) jsou vstupy — žlutě. Výchozí 0, '
                   'takže CTP = CTP Base. Nenulová hodnota se obarví.'),
 ('LOGIC', 'B24 cliff sensitivity (násobek průměrné mezery, výchozí 2,5).'),
 ('', ''),
 ('CTP PIPELINE', ''),
 ('Rozklad', 'CTP Base = Core 26 + Thr bonus + Mat bonus. První dva jsou VZORCE na listu '
             'player_stats_2025, třetí jsou data. Base import je původní hodnota z enginu '
             'v0.31 a slouží jako audit — CTP Base ji reprodukuje na 13 platných číslic.'),
 ('Core 26', 'Raw statistiky × konstanty scoringu ligy. Vzorec — změň statistiku a přepočítá se.'),
 ('Thr bonus', 'Bonusy za threshold hry: 300+/400+ passing, 100+/200+ rushing a receiving. '
               'Lognormální model přes LOGNORMDIST s pozičním koeficientem variace, přenesený '
               'z Python enginu. Závisí na yardech na zápas, takže se změnou statistiky '
               'se přepočítá také — to je hlavní přínos proti v0.37.'),
 ('Mat bonus', 'Long-TD priory (40+/50+), fumbles a return yardy. Data z enginu; list je '
               'nepřepočítává, protože podle enginu nejsou z agregovaných projekcí '
               'identifikovatelné. Z celkových 654 bonusových bodů je 426 ve Thr (vzorec) '
               'a 228 v Mat (data).'),
 ('Δ Tým %', 'Efekt změny týmu. Procentní korekce, +10 % = 1,10× CTP Base.'),
 ('Δ SoS 1-7 %', 'Efekt obtížnosti soupeřů v prvních 7 kolech.'),
 ('Δ Usage %', 'Efekt trendu vytížení — konec předchozí sezony, konkurence v kabině.'),
 ('Δ Ruční', 'Přímá korekce v bodech. Tvůj odhad, který model nezachytí.'),
 ('CTP', 'ROUND(CTP Base × (1 + Δ Tým + Δ SoS + Δ Usage) + Δ Ruční; 1). '
         'Všechno v sešitě dál pracuje s touto hodnotou, ne s Base. '
         'Zaokrouhlení na 1 desetinu je záměr: rozdíly pod 0,1 bodu jsou šum modelu '
         'a při shodě rozhodne nižší ID, tedy lepší ESPN rank.'),
 ('Kde co editovat', 'Raw statistika → list player_stats_2025 (propíše se do Core i Thr). '
                     'Nemodelovaný efekt → korekční sloupce v PLAYER MASTER. '
                     'Konstanty scoringu a CV → bloky v hlavičce player_stats_2025.'),
 ('', ''),
 ('TYPY SLOUPCŮ (pásy v řádku 2)', ''),
 ('Identita hráče', 'ID, jméno, pozice, tým. ID je to, co zadáváš do draft logu.'),
 ('Naše ocenění', 'CTP pipeline — jediné místo, kde vzniká naše hodnota hráče.'),
 ('Trh (ESPN)', 'Stažená data: publikovaná projekce, overall a poziční rank, zdroj, kvalita. '
                'Nikdy se nemíchá s CTP.'),
 ('Zařazení do skupin', 'Eligibility příznaky pro kategorie. Hráč patří do všech, kam smí.'),
 ('Live', 'Available — přepočítává se po každém zadaném picku.'),
 ('Řadicí score', 'CTP + tie-break, prázdno pokud hráč není dostupný nebo do kategorie nepatří. '
                  'Tohle řadí panely.'),
 ('Survival score', 'Totéž, ale jen pro hráče, kteří podle ranku přežijí do Survival cut.'),
 ('Market gap', 'Náš poziční rank podle CTP proti pozičnímu ranku ESPN. '
                'UNDER = trh podceňuje o 8+ míst.'),
 ('Můj roster', 'Které hráče jsem draftoval, po kategoriích. Plní sekci MOJI HRÁČI v kartách.'),
 ('', ''),
 ('DASHBOARD', ''),
 ('MAX NOW', 'Nejlepší CTP dostupný v kategorii teď.'),
 ('NEXT MAX', 'Nejlepší CTP, který přežije do Survival cut. Hráč bez ranku se počítá jako přeživší.'),
 ('DROP', 'MAX NOW − NEXT MAX. Prázdno, pokud je některý pool prázdný. '
          'POZOR: tvrdý řez, přeceňuje cenu čekání u hráčů s velkou mezerou v ranku — '
          'viz bod 2.0 v plánu, řeší Tier 2.'),
 ('Zlom za N', 'Kolik hráčů v Top 20 zbývá do mezery větší než 2,5× průměrná mezera panelu.'),
 ('MOJI HRÁČI', 'Mé picky eligible pro danou kategorii, top 4 podle CTP, s kolem a Off.Pts. '
                'Počet v pruhu. WR se objeví ve WR, WR/TE i FLEX — záměrně, viz §16.'),
 ('Run (10 picků)', '5 a víc z posledních 10 na jedné pozici = běží run, survival je optimistický.'),
 ('', ''),
 ('Kompatibilita', 'Bez FILTER, SORTBY, LET, TAKE, CHOOSECOLS i bez AGGREGATE. '
                   'Jen IF, AND, OR, COUNT, COUNTIF(S), INDEX, MATCH, LARGE, SUMPRODUCT, '
                   'ROUND, TEXT, INT, MOD. Funguje v Excelu, LibreOffice i Google Sheets.'),
 ('Error policy', 'Žádné IFERROR maskující chyby ve vzorcích.'),
]
r = 3
for a_, b_ in NOTES:
    if a_ and not b_:
        c = nt.cell(r, 1, a_); c.font = f(9, True, WHITE); c.fill = fill(TBL_HEAD)
        nt.cell(r, 2, '').fill = fill(TBL_HEAD)
    elif a_:
        nt.cell(r, 1, a_).font = f(9, True, INK)
        c = nt.cell(r, 2, b_); c.font = f(9)
        c.alignment = Alignment(wrap_text=True, vertical='top')
    r += 1
nt.column_dimensions['A'].width = 26
nt.column_dimensions['B'].width = 108

wb.save(OUT)
print('saved', OUT)
print('PM sloupců:', len(C), '| poslední:', PM_LAST)
