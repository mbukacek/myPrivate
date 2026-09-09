# Fantasy Football 2026 — Season Handover (post-draft)

**Účel:** navazuje na `FANTASY_2026_LIVE_DRAFT_v2.1.md` (ten popisuje *build systém* — architekturu sešitu, CTP pipeline, toolchain). Tenhle dokument popisuje *stav po draftu* a slouží jako vstupní bod pro Claude Code session, která bude stavět nástroje pro týdenní management (waiver, matchupy, sezónní update).

**Datum:** 7. 9. 2026. **Draft proběhl:** 6. 9. 2026, live, 90s/pick (dokument v2.1 uváděl 60s — časový limit se před draftem změnil, na formulích to nic nemění).

---

## 0. Soubory v této složce — co je aktuální

| soubor | stav |
|---|---|
| `fantasy_2026_live_draft_v2.2_FINAL.xlsx` | **autoritativní.** Kompletní draft log, 150/150 picků, přepočítáno LibreOffice recalcem, 0 chyb (30 974 vzorců), 0 input errors. Draft slot = 4. |
| `fantasy_2026_live_draft_v2.2_slot4_used.xlsx` | **zastaralé / neúplné** — má jen 148/150 picků a 1 input error (patrně rozpracovaný ruční pokus zapsat draft živě). Nahraď/smaž ve prospěch `_FINAL`. |
| `fantasy_2026_live_draft_v2.2.xlsx` | čistý pre-draft v2.2 (draft slot ještě nenastavený/5, 0 picků) — základ, ze kterého `_FINAL` vznikl. |
| `draft_results_2026.csv` | všech 150 picků (pick, kolo, tým, hráč, pozice, CTP, VOR, ESPN rank, quality) — strojově čitelné, pro skripty. |
| `league_standings_2026.csv` | pořadí všech 10 týmů po draftu (pozor: sloupce `vor_*` jsou VOR celého 15místného rosteru — viz oprava metodiky níž, pro sílu sestavy použij starter CTP, ne tohle). |
| `fantasy_2026_v2.1_sources/` | toolchain (`build.py`, `stats_extract.py`, `verify.py`, `fantasy_2026_engine_v031.py`, `fantasy_2026_draft_tracker_v031.py`, `fantasy_2026_inputs_v031.json`, `test_engine.py`) — beze změny, pořád platí `FANTASY_2026_LIVE_DRAFT_v2.1.md`. |

---

## 1. Draft — výsledek

**Tým CzechMate, draft slot 4, 15 kol.** Roster (pick / kolo / hráč / pozice):

| pick | kolo | hráč | pozice |
|---|---|---|---|
| 4 | 1 | Puka Nacua (LAR) | WR |
| 17 | 2 | Josh Allen (BUF) | QB |
| 24 | 3 | Javonte Williams (DAL) | RB |
| 37 | 4 | Kyren Williams (LAR) | RB |
| 44 | 5 | Quinshon Judkins (CLE) | RB |
| 57 | 6 | Jaylen Waddle (DEN) | WR |
| 64 | 7 | Jadarian Price (SEA) | RB |
| 77 | 8 | Christian Watson (GB) | WR |
| 84 | 9 | Jordan Addison (MIN) | WR |
| 97 | 10 | Mark Andrews (BAL) | TE |
| 104 | 11 | Texans D/ST | D/ST |
| 117 | 12 | Jordan Mason (MIN) | RB |
| 124 | 13 | Ka'imi Fairbairn (HOU) | K |
| 137 | 14 | Aaron Jones Sr. (MIN) | RB |
| 144 | 15 | Jake Ferguson (DAL) | TE |

Plný draft všech 10 týmů (150 picků) je v `draft_results_2026.csv`.

---

## 2. DŮLEŽITÁ OPRAVA METODIKY — jak správně srovnávat týmy

První poroste tohoto vyhodnocení sčítal **VOR celého 15místného rosteru** (včetně 6 bench hráčů, kteří nikdy nenastoupí). Nezávislé vyhodnocení (ChatGPT, se stejnými CTP daty) místo toho počítalo **CTP optimální startovní devítky** (QB + 2RB + 2WR + WR/TE + 2FLEX + D/ST, kicker se nepočítá) — to je správná otázka, protože jen starteři skórují. Po přepočtu přes přesné přiřazení hráčů do slotů (bipartite matching, ne odhad) obě metody souhlasí na desetinu bodu.

**Důsledek pro pořadí:** podle celého rosteru vycházel CzechMate 2., podle startovní sestavy **1. z 10** (2055,9 CTP, náskok 78,8 na 2. místo). Rozdíl je bench depth — Bahama Knight má víc hloubky na RB/WR, ale ta sedí na bench a do skóre se nepočítá.

**Pravidlo pro budoucí nástroje:** kdykoliv se bude počítat síla týmu/rosteru pro srovnání (waiver decision, trade evaluace, power ranking), **vždy řešit optimální přiřazení do slotů** (QB, 2×RB, 2×WR, 1×WR/TE, 2×FLEX, D/ST — K se do "starter strength" nepočítá, protože nemá CTP), ne prostý součet CTP/VOR přes celý roster. Eligibility flags pro tohle jsou v `PLAYER MASTER` sloupce X–AD (QB/RB/WR/WR-TE/FLEX/D-ST/K, 0/1). V Pythonu funguje `scipy.optimize.linear_sum_assignment` na cost matici (hráči × sloty, cena = −CTP pro eligible, jinak velké číslo) — přesné a rychlé i pro 10 týmů × ~15 hráčů.

---

## 3. Aktuální kontext k rosteru (k 6.–7. 9. 2026, ověřeno webem)

- **Josh Jacobs (Champa Bay, soupeř)** je od 31. 8. na NFL Commissioner's Exempt List (obvinění z domácího násilí, bez jasného termínu návratu) — nesmí hrát ani trénovat. Bez něj padá Champa Bay ze 4. na **7. místo** v starter-CTP žebříčku (1864,2 místo 1953,2).
- **Puka Nacua** (psoas/groin) — čekaný start Week 1, ale sledovat status průběžně.
- **Jadarian Price** — potvrzeno v roli RB1 pro Seattle na Week 1.
- **Jake Ferguson** (poslední pick, 95,8 CTP) — modelově nejslabší článek rosteru, první kandidát na waiver churn.
- **Rashid Shaheed** (SEA, WR) — je v našem 364-hráčovém poolu, CTP 130,3, tag `UNDER` (trh ho podceňuje), **nedraftovaný**. Konkrétní waiver target, pokud je volný v ESPN.

---

## 4. Co dál — nástroje k postavení v Claude Code

Uživatel chce navázat na `build.py`/`stats_extract.py`/`verify.py` toolchain a rozjet **týdenní management**. Kandidáti (priorita shora):

1. **Waiver/free-agent asistent.** Vzít `PLAYER MASTER` CTP pro nedraftované hráče (Avail=TRUE) + `TIER BOARD` risk flagy, srovnat s vlastním rosterem přes starter-lineup optimalizaci (viz §2) — kolik CTP přidá waiver pickup do skutečné startovní sestavy, ne jen syrové CTP.
2. **Matchup/lineup optimizer pro daný týden.** Jakmile budou k dispozici týdenní projekce (ne jen season-long CTP), spustit stejný `linear_sum_assignment` nad aktuální týdenní projekcí místo season CTP.
3. **Power ranking / soupeři.** Automatizovat přesně tabulku z §1–2 (starter CTP všech 10 týmů) jako opakovatelný skript nad `draft_results_2026.csv` + živým rosterem po waiver pohybech — ne ruční přepočet pokaždé.
4. **News/injury integrace.** `verify.py`-styl kontrola: který hráč v mém startovním lineupu má aktuální injury designation, exempt/suspension status apod. — zdroj zatím jen ruční web search, do budoucna možná nějaký feed.
5. Z otevřených TODO v `FANTASY_2026_LIVE_DRAFT_v2.1.md` §9 zůstávají relevantní hlavně **A1–A3** (pravděpodobnostní survival, replacement normalizace DROPu) — teď už méně důležité, protože draft skončil, ale stejná matematika (VOR, replacement) se použije pro waiver asistenta v bodě 1.

---

*Připraveno v Cowork session 7. 9. 2026 jako vstupní bod pro Claude Code. Technické detaily sešitu/CTP pipeline viz `FANTASY_2026_LIVE_DRAFT_v2.1.md`.*
