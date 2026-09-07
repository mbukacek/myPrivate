# Fantasy Football 2026 — metodika, datové zdroje a vývoj modelu

**Projekt:** ESPN Fantasy Football 2026  
**Liga:** ESPN league 725845  
**Aktuální dokumentovaná verze:** Live Draft v0.34  
**Datum:** 31. 8. 2026  
**Účel:** zachytit kompletní logiku modelu, datové zdroje, konstrukci CTP, práci s Market Rankem, vývoj od VOR k současnému category-based přístupu a strukturu live Excelu.

---

# 1. Cíl projektu

Cílem není obecný fantasy-football ranking, ale nástroj optimalizovaný pro konkrétní ligu s nestandardním scoringem a rosterem.

Projekt má dvě vrstvy:

1. **Ocenění hráčů**
   - odhad očekávaných fantasy bodů podle pravidel této ligy;
   - oddělení našeho vlastního ocenění od externího draftového trhu.

2. **Rozhodování během draftu**
   - sledování dostupnosti hráčů;
   - sledování obsazení roster slotů;
   - samostatné vyhodnocení kategorií `QB`, `RB`, `WR`, `WR/TE`, `FLEX`, `D/ST`, `K`;
   - sledování distribuce CTP v jednotlivých kategoriích;
   - porovnání nejlepšího hráče dostupného nyní s očekávanou kvalitou, která může zůstat do dalšího našeho picku.

Základní princip:

> **CTP určuje kvalitu hráče. Market Rank určuje očekávanou draftovou cenu a pravděpodobnost, že hráč přežije do dalšího kola.**

Tyto veličiny se nemají směšovat.

---

# 2. Parametry ligy

## 2.1 Základní nastavení

- 10 týmů
- Head-to-Head Points
- snake draft
- 15 kol
- roster size: 15
- bench: 5
- IR: 2
- draft pick time: 60 sekund
- waiver: 1 den
- waiver priority: inverse order of standings, reset týdně
- bez acquisition limitu
- bez FAAB
- bez keeperů

## 2.2 Starter slots

- QB: 1
- RB: 2
- WR: 2
- WR/TE: 1
- FLEX: 2
- D/ST: 1
- K: 1

Důležité důsledky:

- není povinný TE slot;
- TE tedy soupeří s WR o `WR/TE`;
- TE současně soupeří s RB/WR o `FLEX`;
- dva FLEX sloty zvyšují význam hloubky RB/WR;
- pouze jeden QB slot znamená, že scarcity QB nesmí být přeceněna;
- D/ST může být mimořádně významné kvůli return-yard scoringu.

## 2.3 Position maximums

- QB 2
- RB 6
- WR 6
- TE 5
- D/ST 2
- K 2

---

# 3. Scoring ligy

## Passing

- 0.05 / passing yard
- 6 / passing TD
- +0.5 za 40+ yard TD pass
- +1 za 50+ yard TD pass
- -2 za interception
- +2 za 2-point conversion
- +1 za 300–399 passing yards v zápase
- +2 za 400+ passing yards v zápase
- -1 za sack

`-1 za sack` je velmi nestandardní pravidlo a významně mění hodnotu některých QB.

## Rushing

- 0.1 / rushing yard
- 6 / rushing TD
- +1 za 40+ rushing TD
- +1.5 za 50+ rushing TD
- +2 za 2-point conversion
- +1 za 100–199 rushing yards v zápase
- +2 za 200+ rushing yards v zápase

## Receiving

- 0.1 / receiving yard
- 6 / receiving TD
- +0.5 za 40+ receiving TD
- +1 za 50+ receiving TD
- +2 za 2-point conversion
- +1 za 100–199 receiving yards v zápase
- +2 za 200+ receiving yards v zápase
- **bez PPR**

## Kicking

- PAT +1
- missed PAT -0.5
- missed FG -1
- FG 0–39: +2
- FG 40–49: +3
- FG 50–59: +4
- FG 60+: +4

## D/ST

Return scoring:
- kickoff return yards: 0.1 / yard
- punt return yards: 0.1 / yard
- KR/PR/INT/FUM/blocked-kick return TD: +6

Defense:
- sack +1
- blocked kick +2
- interception +2
- fumble recovery +2
- safety +2

Points allowed:
- 0: +5
- 1–6: +4
- 7–13: +3
- 14–17: +1
- 18–21: +0.5
- 28–34: -1
- 35–45: -3
- 46+: -5

Yards allowed:
- <100: +5
- 100–199: +3
- 200–299: +2
- 350–399: -1
- 400–449: -3
- 450–499: -5
- 500–549: -6
- 550+: -7

Misc:
- individual return yards obdobně
- return TD +6
- fumble recovery TD +6
- fumbles lost -2

---

# 4. Datové zdroje

## 4.1 ESPN Mike Clay 2026 Projection Guide

Hlavní statistická projekce pro hráče s plnou projekcí.

https://g.espncdn.com/s/ffldraftkit/26/NFLDK2026_CS_ClayProjections2026.pdf?adddata=2026CS_ClayProjections2026

Používané veličiny:
- games
- pass attempts / completions
- passing yards / TD / INT / sacks
- rushing attempts / yards / TD
- targets / receptions / receiving yards / TD

Aktuálně:
- `FULL_ESPN_CLAY`: 165 offensive hráčů

## 4.2 ESPN 2026 Non-PPR Top 300

Oficiální ESPN draft ranking / hlavní market proxy.

https://g.espncdn.com/s/ffldraftkit/26/NFL26_CS_Non300.pdf?adddata=2026CS_Non300

Použití:
- Official Rank
- Official Pos Rank
- market reference pro live draft

Důležité:
> ESPN ranking není skutečné ADP. Je to oficiální pořadí / default draft-board proxy.

## 4.3 4for4 2026 Standard Cheat Sheet

Externí sanity check.

https://www.4for4.com/fantasy-football-cheat-sheet/standard/2026

## 4.4 FantasyPros 2026 Standard Rankings

Externí ranking sanity check.

https://www.fantasypros.com/nfl/rankings/?scoring=STD&type=draft

## 4.5 FantasyPros deep offensive tail

Použit pro doplnění offensive universe za hranici plných ESPN projekcí.

Tito hráči jsou označeni:
`TAIL_ESTIMATE`

## 4.6 FantasyPros Kicker rankings

Top 32 relevantních kickerů.

https://www.fantasypros.com/2026/07/fantasy-football-draft-rankings-tiers-kickers-2026-cowboys-aubrey-2026/

## 4.7 FantasyPros D/ST rankings

Externí sanity reference.

https://www.fantasypros.com/2026/08/fantasy-football-5-defenses-to-draft-2026-dst/

## 4.8 NFL.com special teams 2025

Kickoff returns:
https://www.nfl.com/stats/team-stats/special-teams/kickoff-returns/2025/reg/all

Punt returns:
https://www.nfl.com/stats/team-stats/special-teams/punt-returns/2025/reg/all

Role:
- kalibrace return volume;
- D/ST return model;
- individual return-role sanity checks.

## 4.9 NFL.com defense 2025

Použité oblasti:
- passing defense
- rushing defense
- fumbles
- scoring
- standings

https://www.nfl.com/stats/team-stats/defense/passing/2025/reg/all  
https://www.nfl.com/stats/team-stats/defense/rushing/2025/reg/all  
https://www.nfl.com/stats/team-stats/defense/fumbles/2025/reg/all  
https://www.nfl.com/stats/team-stats/defense/scoring/2025/reg/all  
https://www.nfl.com/standings/league/2025/REG

## 4.10 StatMuse

Použit pro benchmarky game-level thresholdů:
- 300+/400+ passing games
- 100+/200+ rushing games
- 100+/200+ receiving games

## 4.11 nflverse

Identifikován jako vhodný budoucí zdroj pro:
- game-level historická data
- rolling form
- usage
- posledních 6 kol předchozí sezony
- přesnější threshold kalibraci

---

# 5. Datový universe

Offense:
- 300 hráčů
- 37 QB
- 96 RB
- 119 WR
- 48 TE

Special teams:
- 32 D/ST
- 32 K

Celkem:
**364 draftable entities**

Kvalita offensive projekcí:
- 165 `FULL_ESPN_CLAY`
- 135 `TAIL_ESTIMATE`

---

# 6. CTP — Custom Total Points

`CTP` = očekávané celkové fantasy body hráče podle scoringu naší ligy.

\[
CTP_i = E[\text{fantasy points}_i \mid \text{league scoring}]
\]

Současný live draft používá:
> **uvnitř každé kategorie jsou hráči řazeni výhradně podle CTP.**

## QB core

\[
Core =
0.05\cdot PassYds
+6\cdot PassTD
-2\cdot INT
-Sacks
+0.1\cdot RushYds
+6\cdot RushTD
\]

Dále:
- threshold bonusy
- long-TD bonusy
- fumbles
- returns, pokud relevantní

## RB / WR / TE core

\[
Core =
0.1\cdot RushYds
+6\cdot RushTD
+0.1\cdot RecYds
+6\cdot RecTD
\]

Bez PPR.

---

# 7. Threshold bonus model

Season projections neobsahují přímo počty:
- 300+ passing games
- 400+ passing games
- 100+ rushing games
- 200+ rushing games
- 100+ receiving games
- 200+ receiving games

Princip:
1. sezonní yardage → průměr na zápas;
2. game-level yardage aproximována lognormálním rozdělením;
3. variance řízena pozičním coefficient of variation;
4. dopočítají se pravděpodobnosti překročení thresholdů;
5. násobí se očekávaným počtem zápasů.

Např.:

\[
E[N_{300-399}]
=
G\cdot[P(X\ge300)-P(X\ge400)]
\]

\[
E[N_{400+}]
=
G\cdot P(X\ge400)
\]

---

# 8. Long-TD bonus model

Aggregate projekce neobsahují 40+/50+ TD přímo.

Použit:
- shrinkovaný prior;
- úprava podle efektivity;
- clipping;
- cap bonusu.

Cíl:
> nepředstírat přesnost, kterou agregované projections neposkytují.

---

# 9. Fumbles

Fumbles lost:
\[
-2
\]

Kde není explicitní projekce, používá se konzervativní prior / aproximace.

---

# 10. Individual return scoring

Return yards jsou v této lize velmi významné.

Např.:
\[
1000\ return\ yards = 100\ fantasy\ points
\]

Model používá observed 2025 return data a regression / retention faktor.

---

# 11. D/ST model

\[
D/ST\ CTP =
ReturnPoints
+
CountingDefense
+
PointsAllowed
+
YardsAllowed
\]

Return volume je silně regresováno směrem k průměru, protože mezi sezonami je volatilní.

D/ST přesné sezónní point totals je proto vhodné chápat spíš jako relativní ranking než deterministickou predikci.

---

# 12. Official Pts

V Live Draft v0.34 je vedle CTP:
`Off.Pts`

Význam:
> publikované ESPN projected fantasy points tam, kde máme plnou Mike Clay projekci.

Důležité:
- nejde o naši ligu;
- ESPN scoring se liší;
- slouží jako externí sanity reference.

---

# 13. Market Rank

Market Rank odpovídá otázce:
> **Kdy přibližně může být hráč draftován ostatními?**

V Live Draft v0.34:
- offense: oficiální ESPN Non-PPR overall rank;
- deep tail bez oficiálního ESPN ranku: blank;
- D/ST a K: poziční reference.

Market Rank není:
- CTP
- naše ocenění
- VOR
- projected points

Je to draft-market veličina.

---

# 14. Původní model: VOR a Custom Rank

Původně:

\[
VOR_i = CTP_i - Replacement(position_i)
\]

Replacement přibližně:
- QB12
- RB36
- WR46
- TE proti WR replacement baseline

A:
\[
CustomRank = rank(VOR)
\]

Výhoda:
- explicitní scarcity.

Nevýhoda:
- příliš agresivně transformovala čistou bodovou hodnotu;
- mohla preferovat průměrného hráče mělké pozice před absolutně elitním scorerem.

---

# 15. Změna filozofie: CTP jako primární hodnota

Nový princip:

> **Player quality = CTP. Positional scarcity = samostatná dynamická draftovací vrstva.**

Otázka A:
> Jak dobrý je hráč?

\[
CTP_i
\]

Otázka B:
> Jak urgentní je nyní draftovat konkrétní slot / kategorii?

To se řeší dynamicky.

---

# 16. Rozhodování podle kategorií

Kategorie:
- QB
- RB
- WR
- WR/TE
- FLEX
- D/ST
- K

Jeden hráč může figurovat ve více kategoriích.

WR:
- WR
- WR/TE
- FLEX

RB:
- RB
- FLEX

TE:
- WR/TE
- FLEX

To je záměrné a odpovídá eligibility slotům.

---

# 17. Top 20 distributions

V každé kategorii sledujeme Top 20 dostupných hráčů podle CTP.

Nejde pouze o maximum.

Příklad:

RB:
\[
250,248,246,243,205,\dots
\]

WR:
\[
235,218,216,214,\dots
\]

První má výrazný cliff až po několika hráčích.
Druhý má okamžitý propad po WR1.

Proto sledujeme lokální tvar distribuce.

---

# 18. MAX NOW

\[
MAXNOW_s = \max_{i\in available(s)} CTP_i
\]

Nejlepší hráč kategorie dostupný právě teď.

---

# 19. NEXT MAX

Současný survival proxy:

\[
NEXTMAX_s =
\max
\{
CTP_i:
i\in available(s),
OfficialRank_i\ge DecisionHorizon
\}
\]

Interpretace:
> nejlepší CTP, který podle oficiálního ranku může přibližně přežít do dalšího relevantního picku.

Není to zatím probabilistická simulace.

---

# 20. DROP

\[
DROP_s = MAXNOW_s - NEXTMAX_s
\]

Interpretace:
> přibližná cena čekání v dané kategorii.

Např.:
- RB now 250
- RB next 210
- DROP = 40

versus:
- QB now 390
- QB next 378
- DROP = 12

→ větší tlak na RB.

---

# 21. Role počtu volných slotů

DROP nestačí.

Musí být interpretován spolu s:
- Need QB
- Need RB
- Need WR
- Need WR/TE
- Need FLEX
- Need D/ST
- Need K

Po každém našem picku se occupancy přepočítává.

---

# 22. Rozhodovací logika

V každém našem picku:

1. aktualizovat dostupné hráče;
2. aktualizovat roster occupancy;
3. pro každou kategorii:
   - Top 20 podle CTP
   - MAX NOW
   - NEXT MAX
   - DROP
   - Need
4. vybrat nejurgentnější kategorii;
5. z ní vzít hráče s nejvyšším CTP.

Zásadní princip:
> **nejdřív pozice / slot, potom konkrétní hráč.**

---

# 23. Překryv kategorií

WR ovlivňuje:
- WR
- WR/TE
- FLEX

RB:
- RB
- FLEX

Nelze tedy nezávisle sčítat value těchto skupin.

Po každém picku se musí všechny views znovu přepočítat nad stejným available-player poolem.

---

# 24. Live Draft Excel — filozofie

Původně měl být live nástrojem Python tracker.

Později byl zvolen Excel dashboard, protože:
- během 60 sekund je robustnější;
- není potřeba externí runtime;
- rozhodování je hlavně filtrování master tabulky;
- na velkém monitoru lze zobrazit všechny kategorie současně.

Současná filozofie:

> **Python = pre-draft model engine**  
> **Excel = live draft interface**

---

# 25. Live Draft v0.34

Soubor:
`/mnt/data/fantasy_2026_live_draft_v034.xlsx`

## Hlavní list LIVE DRAFT

Horní část:
- Draft slot
- Current pick
- Round
- Next own pick
- Following own pick
- Picks until turn
- My picks
- Roster left
- Current owner
- Decision horizon
- Input errors
- Best D/ST
- D/ST CTP
- Best K
- K rank

Occupancy cards:
- QB
- RB
- WR
- WR/TE
- FLEX
- D/ST
- K

Každá karta:
- Filled
- Need
- Top available

## Spodní část

Pět panelů vedle sebe:
- QB
- RB
- WR
- WR/TE
- FLEX

Sloupce:
- Player
- Team
- CTP
- Off.Pts
- Market

Top 20 je řazeno čistě podle CTP.

## Draft input

Jediný ruční vstup:
`Drafted player (INPUT)`

Po sekvenčním zadávání se dopočítá:
- ME / OTHER
- Position
- duplicita
- availability
- roster occupancy
- všech pět category views

---

# 26. Excel kompatibilita

v0.32 používala:
- FILTER
- SORTBY
- LET
- TAKE
- CHOOSECOLS

To vedlo v uživatelově Excelu k:
`#NAME?`

v0.34 proto používá konzervativní funkce:
- IF
- COUNT
- COUNTIF
- COUNTIFS
- INDEX
- MATCH
- AGGREGATE

Zásada:
> nepoužívat IFERROR k maskování syntaktických / kompatibilitních chyb.

---

# 27. Aktuální artefakty

Hlavní live workbook:
`/mnt/data/fantasy_2026_live_draft_v034.xlsx`

Aktuální data:
`/mnt/data/fantasy_2026_inputs_v031.json`

Engine:
`/mnt/data/fantasy_2026_engine_v031.py`

Tracker:
`/mnt/data/fantasy_2026_draft_tracker_v031.py`

Testy:
`/mnt/data/test_fantasy_2026_engine_v031.py`

Starší board:
`/mnt/data/fantasy_2026_draft_board_v031.xlsx`

---

# 28. Validace

Model v0.31:
- universe size
- 300 offense
- 32 D/ST
- 32 K
- uniqueness
- scoring reconciliation
- threshold invariants
- preservation of full ESPN projections
- deep player visibility
- tracker catalog
- snake logic

Výsledek:
**15/15 tests passed**

Live workbook v0.34 byl testován i simulací prvních 5 picků.

Kontrola:
- hráči zmizí z relevantních views;
- pick 5 při slotu 5 je `ME`;
- occupancy se aktualizuje;
- decision horizon se přepočítá;
- žádné:
  - #NAME?
  - #REF!
  - #VALUE!
  - #DIV/0!
  - #N/A

---

# 29. Strategické závěry

## TE
Bez povinného TE slotu mizí klasická TE scarcity.

## QB
QB je hodnotnější díky:
- 6-point passing TD
- 1 point / 20 passing yards

ale `-1 sack` může hodnotu výrazně snižovat.

## RB / WR
Sedm skill starter slots znamená vysokou potřebu depth.

## D/ST
Return yards mohou D/ST výrazně zvednout nad standardní ligy.

## K
Primárně late-round / streaming.

---

# 30. Vývoj myšlenek

## Fáze 1 — league-specific scoring
Cíl:
> přepočítat hráče podle přesných pravidel ligy.

Výstup:
`CTP`

## Fáze 2 — statický VOR
Přidána scarcity přes replacement level.

Výstup:
`Custom Rank = rank(VOR)`

## Fáze 3 — oddělení player quality a scarcity
Nová filozofie:
- CTP = kvalita hráče
- Market = draft price
- scarcity = dynamická vrstva

## Fáze 4 — category decision model
Kategorie:
- QB
- RB
- WR
- WR/TE
- FLEX
- D/ST
- K

## Fáze 5 — NEXT MAX / DROP

\[
DROP = MAXNOW - NEXTMAX
\]

jako pressure signal.

## Fáze 6 — Excel live interface
Během draftu:
- zadávat pouze drafted player list;
- vše ostatní filtrovat nad master table.

---

# 31. Otevřené TODO

## TODO 1 — market-gap labels
Zjednodušit:
- Underpriced
- Fair
- Overpriced

bez agresivních labelů typu AVOID.

## TODO 2 — lepší projections
Více zohlednit:
- konec předchozí sezony
- usage trend
- posledních několik kol
- příchody / odchody
- nové QB / WR
- competition
- offensive line
- coaching/system
- prvních 6 kol nové sezony

## TODO 3 — team-change adjustment

Budoucí modul:

\[
Adjustment =
f(
role,
carries,
targets,
redzone,
QB,
OL,
competition,
coach,
team\ scoring,
return\ role
)
\]

## TODO 4 — skutečný ADP

Budoucí Market model:

\[
MarketRank =
f(
ESPN\ ADP,
ESPN\ default\ rank,
external\ ADP,
practice\ drafts
)
\]

## TODO 5 — mock-draft calibration

Z mocků sledovat:
- actual pick
- rozdíl proti official rank
- positional runs
- QB timing
- D/ST timing
- TE behavior

## TODO 6 — probabilistic survival

Místo hard cutu:

\[
P(player\ survives\ to\ next\ pick)
\]

a poté:

\[
E[NextMax]
\]

## TODO 7 — ultimate category score

Budoucí kombinace:
- Need
- MAX NOW
- NEXT MAX
- DROP
- slope Top 20
- tier cliff
- survival probability
- roster occupancy

Např.:

\[
CategoryScore_s =
f(
Need_s,
MAXNOW_s,
NEXTMAX_s,
Slope_s,
Survival_s
)
\]

Zatím neimplementováno.

---

# 32. Interpretační zásady

## CTP
Jak dobrý je hráč pro naši ligu?

## Off.Pts
Jakou bodovou produkci mu připisuje ESPN ve svém scoringu?

## Market
Jak vysoko je hráč v oficiálním ESPN Non-PPR rankingu?

## DROP
Jak moc může kvalita kategorie klesnout, pokud ji nyní přeskočíme?

## Need
Kolik relevantních starter slotů ještě musíme obsadit?

---

# 33. Současná draftovací heuristika

Při našem picku:

1. číst QB / RB / WR / WR-TE / FLEX;
2. u každé kategorie sledovat:
   - Top 20
   - MAX NOW
   - NEXT MAX
   - DROP
   - Need
3. vybrat kategorii s největším draft pressure;
4. v ní vzít hráče s nejvyšším CTP.

---

# 34. Dlouhodobý matematický cíl

Ideální formulace:

\[
i^*
=
\arg\max_i
E[
FinalStartingRosterPoints
\mid
pick_i\ now
]
\]

s omezeními:
- roster slots
- positional eligibility
- draft order
- market survival
- future availability
- bench value

Současný category model je praktická, auditovatelná aproximace tohoto problému.

---

# 35. Reprodukční workflow

## Před draftem
1. aktualizovat projekce;
2. aktualizovat ESPN official rank;
3. přepočítat CTP;
4. aktualizovat D/ST;
5. aktualizovat K;
6. vygenerovat nový PLAYER MASTER;
7. otestovat workbook;
8. provést practice draft.

## Během draftu
1. otevřít LIVE DRAFT;
2. nastavit draft slot;
3. po každém picku zadat hráče;
4. při vlastním picku číst:
   - Need
   - MAX NOW
   - NEXT MAX
   - DROP
   - Top 20
   - Market
5. vybrat kategorii;
6. vzít nejvyšší CTP v této kategorii.

## Po draftu
1. uložit workbook;
2. uložit draft sequence;
3. porovnat actual picks s Market Rank;
4. použít data pro další kalibraci.

---

# 36. Shrnutí

Nejdůležitější principy současné metodiky:

1. **CTP je hlavní ocenění hráče.**
2. **Market Rank je cena na draft trhu, ne kvalita hráče.**
3. **Positional scarcity není schovaná uvnitř CTP.**
4. **Scarcity se vyhodnocuje dynamicky přes category distributions.**
5. **Rozhodujeme nejdřív o kategorii, potom o hráči.**
6. **WR/TE/FLEX jsou překrývající se views nad stejným player poolem.**
7. **Top 20 je důležitější než jediný top player.**
8. **DROP aproximuje cenu čekání.**
9. **Excel je preferovaný live interface.**
10. **Python zůstává pre-draft / calibration engine.**

---

**Status metodiky:** aktivní pracovní dokument.  
**Neimplementované změny jsou explicitně označeny jako TODO.**
