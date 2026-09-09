# Fantasy Football 2026 — Project Handover

**Liga:** ESPN 725845 · 10 týmů · snake · 15 kol · non-PPR · 6pt passing TD · −1/sack · CzechMate = náš tým (draft slot 4)
**Stav k tomuto dokumentu:** sezóna běží, week 1. Draft proběhl 6. 9. 2026. Aktivní systém je `season_tools/` (Python ETL) — draft-day Excel toolchain je hotový a zamrzlý.
**Účel dokumentu:** nahrazuje `FANTASY_2026_LIVE_DRAFT_v2.1.md`, `FANTASY_2026_SEASON_HANDOVER.md` a `SEASON_TOOLS_HANDOVER.md` jedním průběžně platným vstupním bodem. Ty tři soubory jsou přesunuté do `archive_dev_history/` pro detail na úrovni vzorců/kódu, který sem záměrně nešel celý.

---

## 1. Filozofie a konvence

- **Plně autonomní datová vrstva** — žádná ruční příprava snapshotů, Python si stahuje sám.
- Anglické názvy/komentáře v kódu, žádné bare module-level konstanty (factory funkce), explicitní `if/elif` dispatch místo registrů, plochá struktura souborů (`support_*.py` / `run_*.py` / `test_*.py`).
- Disciplína **revert→fail→restore→pass** u regresních testů — každý opravený bug má test, co by ho chytil.
- **Credentials:** ESPN SWID/espn_s2 v `season_tools/.env` (gitignored) — uživatel je explicitně nepovažuje za citlivé, chce je trvale uložené (výjimka z obecné opatrnosti).
- **Terminologie skóre** (klíčové, používá se všude):
  - **global** = univerzálně platné, nezávislé na scoring pravidlech (raw statistiky, zranění, reálná fakta).
  - **general** = fantasy total podle OBECNÉHO/generického pravidla — nejspíš odlišné od naší ligy.
  - **league** = fantasy total podle SKUTEČNÝCH pravidel naší ligy (jediné číslo, co se dá důvěřovat pro rozhodování).

---

## 2. Draft — výsledek a klíčová oprava metodiky

**Náš tým CzechMate**, slot 4: Puka Nacua, Josh Allen, Javonte Williams, Kyren Williams, Quinshon Judkins, Jaylen Waddle, Jadarian Price, Christian Watson, Jordan Addison, Mark Andrews, Texans D/ST, Jordan Mason, Ka'imi Fairbairn, Aaron Jones Sr., Jake Ferguson. (Roster se od draftu změnil waivery — viz `5_roster_espn_league_y.xlsx` pro aktuální stav.)

**Metodická oprava, platí natrvalo:** síla týmu/rosteru se počítá jako **optimální přiřazení do startovních slotů** (QB, 2×RB, 2×WR, 1×WR/TE, 2×FLEX, D/ST — K se nepočítá), ne součet CTP/VOR přes celý 15místný roster. Podle celého rosteru vycházel CzechMate 2., podle startovní sestavy **1. z 10**. Rozdíl je bench depth, co se nikdy nepočítá do skóre.

**Kandidáti na budoucí nástroje** (z původního handoveru, pořadí priority): waiver/FA asistent (částečně hotovo, viz §6), týdenní lineup optimizer (čeká na víc týdnů dat), power ranking/soupeři (částečně hotovo přes `team_projection_check.xlsx`), injury/news integrace do rozhodování (data existují, aktivní alerting ne).

---

## 3. Draft-day Excel toolchain (hotový, zamrzlý, beze změn)

Samostatný systém v `fantasy_2026_v2.1_sources/` — generovaný Excel dashboard (`build.py` → `.xlsx`), použitý živě při draftu 6. 9. 2026. **Nikdo v `season_tools/` na něj nezapisuje**, jen `run_update_ctp.py` z něj importuje `fantasy_2026_engine_v031.py` jako matematický oracle (core scoring funkce, viz §7 bod 4 pro jak se to používá s živými daty).

**Výsledek:** 5 listů, 26 510 vzorců, 0 chyb v recalcu, 9/9 verifikačních scénářů bez rozdílu. CTP pipeline: `Core 26` (lineární scoring) + `Thr bonus` (lognormální threshold-game model, `LOGNORMDIST`) + `Mat bonus` (long-TD/fumble/return priory z JSONu) = `CTP Base` → korekce (Δ Tým/SoS/Usage/Ruční) → `CTP`.

**Dva nálezy odsud, co přímo předznamenaly bugy opravené v `season_tools`:**
- **ESPN publikované skóre míchá PPR/non-PPR podle pozice** (§8.2 originálu) — přesně tenhle jev jsme o týden později znovu objevili a kvantifikovali v `season_tools` (viz §7 níže).
- **D/ST hodnota je ze 70 % return yardy** (§8.3 originálu) — přesně tahle mechanika byla příčinou bugu s KaVontae Turpinem, co jsme opravili 2026-09-09 (viz §7).

Plný detail (formuláře, layout, všech 14 zděděných/zavedených chyb, TODO A1–C5) je v `archive_dev_history/FANTASY_2026_LIVE_DRAFT_v2.1.md`.

---

## 4. Datová taxonomie

| # | kategorie | princip | zápisový vzor |
|---|---|---|---|
| 1 | Statická historická data | jednorázové stažení, re-trigger = přepis | `replace_snapshot` |
| 2 | Predikce výkonu (hráči) | historie + "predikce k datu" | `_current` (snapshot) + `_long`/`_log` (changelog) |
| 3 | Soupisky týmů v lize | stejné jako 2 | `current_rosters` + `roster_history_log` |
| 4 | Referenční scoring tabulky | stejné jako 2 | `league_scoring_rules` + `_log` |
| 5 | Naše počítané modely | jen aktuální verze + timestamp, historie zbytečná | `ctp_our_league` / `week_ctp_current` — čistý snapshot |
| 6 | News/zranění/transakce | eventy, append s diff-gate kde dává smysl | `injury_log`, `roster_history_log` |

**Zápisové primitivy** (`support_workbook_io.py`): `replace_snapshot` (1 zapisovatel), `upsert_snapshot` (víc zapisovatelů do stejné tabulky), `append_rows` (čistý log), `append_rows_if_changed` (changelog s diff-gate).

---

## 5. Aktuální architektura souborů (`season_tools/`)

Konvence názvů (zavedena 2026-09-09): `{level}_{level_word}_{zdroj}_{scope}_{frekvence}[_{instance}]`.
- **level**: 1=stats, 2=proj, 3=news, 4=scoring, 5=roster
- **zdroj**: nflverse / espn / calc (my) / external / all
- **scope**: global (fakta) / general (obecné pravidlo) / league (naše pravidla)
- **frekvence**: y (průběžný soubor) / w (jeden soubor na týden, s číslem týdne)

| soubor | obsah | zdroj dat |
|---|---|---|
| `1_stats_nflverse_global_y_<season>.xlsx` | historické NFL statistiky | nflverse |
| `2_proj_all_global_y.xlsx` | roční raw stat predikce (engine_json + espn_live + manual) | ESPN |
| `2_proj_espn_global_w_<NN>.xlsx` | týdenní raw stat breakdown (input pro naši týdenní CTP) | ESPN box_scores |
| `3_news_espn_global_y.xlsx` | zranění/transakce/depth charts | ESPN |
| `4_scoring_calc_league_y.xlsx` | **naše roční CTP** (jediné číslo podle vašich pravidel) | vypočítáno |
| `4_scoring_calc_league_w_<NN>.xlsx` | **naše týdenní CTP** | vypočítáno |
| `4_scoring_external_general_y.xlsx` | ESPN publikovaný roční total (PPR/non-PPR podle zdroje, ne naše pravidla) | extrakce z (2) |
| `4_scoring_external_league_w_<NN>.xlsx` | ESPN box-score total, ale POD NAŠIMI pravidly (jediný externí zdroj scored podle nás) | ESPN box_scores |
| `5_roster_espn_league_y.xlsx` | aktuální rostery/waivery naší ligy | ESPN |
| `5_roster_espn_league_y_<season>.xlsx` | archiv draftu (schéma hotové, zatím neplněno) | — |

**Mimo konvenci (záměrně):** `team_projection_check.xlsx`, `player_scoring_analysis.xlsx`, `waiver_candidates.xlsx` — jednorázové analytické reporty (viz §9), ne datové sklady jedné úrovně. Draft toolchain (`fantasy_2026_v2.1_sources/`, `fantasy_2026_live_draft_v2.2_FINAL.xlsx`) je mimo tuto konvenci úplně (§3).

---

## 6. Živé zdroje dat

| zdroj | co dává | auth | poznámka |
|---|---|---|---|
| **ESPN Fantasy API** (`espn_api`) | roster, transakce, scoring pravidla, crosswalk, živá per-hráč projekce | ano (`.env`) | primární zdroj pro vše |
| **ESPN `box_scores(week)`** | jediný zdroj skutečně scored podle NAŠICH pravidel — ale JEN pro rostrované hráče daný týden | ano | `mMatchupScore` view, ověřeno 2026-09-08 |
| **ESPN `free_agents()`/status filtr** | volní hráči, rozlišitelné FREEAGENT vs WAIVERS (`fetch_espn_players_by_status`) | ano | `free_agents()` obě kategorie tiše slučuje, museli jsme replikovat interní filtr |
| **nflverse** | historická data hráčů/kopů/schedule | ne | |

**Klíčové zjištění o "general" skóre** (2026-09-09, ověřeno napříč celým poolem): `engine_json` zdroj = PPR (medián chyby 0,7b), `espn_live` zdroj = **non-PPR** (medián chyby 1,5b) — NEJSOU stejné pravidlo, jak se dřív předpokládalo. Žádný z nich není naše pravidla ligy.

---

## 7. Kritické bugy nalezené a opravené (chronologicky, 2026-09-08/09)

Všechny mají regresní test.

1. **NaN poisoning** — `hodnota or 0.0` nechytí `NaN` (jen `None`); pandas tiše převádí `None` na `NaN`, když sloupec obsahuje mix hodnot. Postihlo **197 ze 437** hráčů v `ctp_our_league` (typicky WR/TE bez běžecké statistiky — Stefon Diggs, Keenan Allen...). Opraveno sdíleným `support_workbook_io.is_missing_value()`.
2. **Jaguars D/ST `UNRESOLVED`** — JSON má tým jako `"JAC"`, náš crosswalk normalizuje na `"JAX"`. `run_update_ctp.py` porovnávalo bez normalizace. Opraveno `normalize_team()` před lookupem.
3. **`scoring_format` metadata lhala** — `engine_json` bylo labelováno "ESPN non-PPR" (ve skutečnosti PPR), `espn_live` bylo labelováno "this league's own settings" (ve skutečnosti obecné non-PPR, vůbec ne naše pravidla). Opraveno na pravdivé popisky.
4. **Return yardy/TD se nikdy nepočítaly** — nejzávažnější nález. Model vždy jen přebíral zamrzlou hodnotu z draft-day JSONu pro return bonus, nikdy se nenapojil na živá ESPN data (přestože ta data existují — mylný předpoklad z 2026-09-08). Postihlo každého return specialistu: **KaVontae Turpin 45,2 → 253,0**, Malik Washington → 275,0, Rashid Shaheed → 261,4, Ashton Dulin, Chimere Dike (239,0) a další. Opraveno stejným vzorem jako fumbles (živá data × reálné KR/KRTD sazby ligy), pro roční i týdenní model.

**Praktický důsledek bugu #4 pro váš roster:** Turpin (253,0) a Chimere Dike (239,0) sedí na lavičce s vyšším CTP než startující Jaylen Waddle (138,9) a Christian Watson (134,9) — stojí za zvážení prohodit sestavu.

---

## 8. Skripty — přehled

### Refresh pipeline (`run_refresh_all.py`, spouští postupně)
`run_fetch_soft_intel.py` → `run_update_rosters.py` → `run_fetch_transactions.py` → `run_build_kicker_model.py` → `run_update_ctp.py` → `run_fetch_week_proj.py` → `run_build_week_ctp.py` → `run_fetch_week_score.py`

### Mimo pipeline, spouštět ručně
- `run_fetch_official_models.py --source {espn_live|engine_json|manual}` — obecné roční predikce (level 2) + extrakce do level 4 external_general.
- `run_fetch_hard_stats.py --season YYYY` — jednou za sezónu.
- `run_init_workbooks.py` — vytvoří chybějící ongoing soubory.
- `run_verify_official_model_scoring.py` — nezávislá PPR/non-PPR verifikace (jednorázová).

### Analytické reporty (jednorázové, ne ETL)
- **`run_analyze_team_projections.py`** → `team_projection_check.xlsx` — Summary + per-tým listy, naše vs obecné skóre.
- **`run_analyze_player_scoring.py`** → `player_scoring_analysis.xlsx` — Summary (year+week1, all/starters) + Season_Players + Week1_Players, srovnání naše/obecné/kalkulované napříč metodikami.
- **`run_analyze_waiver_candidates.py`** → `waiver_candidates.xlsx` — Free_Agents + Waivers, top 10 celkem + top 3/pozice podle naší roční CTP.

**Než cokoliv spustíte:** zkontrolujte, jestli nemáte některý `.xlsx` otevřený v Excelu (časté selhání zápisu, `PermissionError`).

---

## 9. Testy

`season_tools/test_*.py` — **116 testů**, `python -m unittest discover -p "test_*.py"` přes `C:\Users\FFUK\anaconda3\envs\my_python\python.exe`. Žádný test nedělá živé síťové volání.

---

## 10. Otevřené TODO

**Vysoká priorita:**
1. Rozšířit waiver asistenta o skutečnou "kolik CTP přidá do startovní sestavy" logiku (bipartite matching), ne jen syrové CTP.
2. Týdenní lineup optimizer — potřebuje víc týdnů `starters_by_week` dat.
3. D/ST a K nemají živý týdenní model tak bohatý jako offense (K/D/ST weekly už funguje díky `support_kicker_model.py`/`support_week_dst_model.py`, ale sezónní D/ST pořád jede na statickém `dst_2025` z JSONu — žádný live per-team model).
4. `1_stats_nflverse_global_y` pro 2025 sezónu, jakmile nflverse publikuje.

**Střední priorita:**
5. `global_generic_models` (level 4 external, potřebuje placený FantasyPros/Yahoo klíč, nedodán).
6. Draft archiv (`5_roster_espn_league_y_2026.xlsx`) — schéma hotové, nikdy nenaplněno.
7. Vyčistit historické duplicity v `injury_log` a osiřelé `TAIL_ESTIMATE` řádky v `ctp_our_league` (1 zbývá po Jaguars fixu — jiný hráč, nízká priorita).

**Nízká priorita:**
8. `web_benchmark_current` tab (dormant, kód zachovaný pro budoucí alternativní cestu — duplicitní s `espn_live` polem).

---

## 11. Rychlý start

```bash
cd season_tools
"C:\Users\FFUK\anaconda3\envs\my_python\python.exe" -m unittest discover -p "test_*.py"
python run_refresh_all.py --auto-approve-soft-intel
python run_analyze_player_scoring.py
python run_analyze_waiver_candidates.py
```

Zkontrolujte, že žádný `.xlsx` není otevřený v Excelu, než spustíte cokoliv, co zapisuje.

---

*Nahrazuje `FANTASY_2026_LIVE_DRAFT_v2.1.md`, `FANTASY_2026_SEASON_HANDOVER.md`, `SEASON_TOOLS_HANDOVER.md` — přesunuty do `archive_dev_history/` pro detail, co sem záměrně nešel.*
