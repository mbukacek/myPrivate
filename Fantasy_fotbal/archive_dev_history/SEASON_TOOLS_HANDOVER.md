# Fantasy Football 2026 — season_tools Handover (post-implementation)

**Datum:** 8. 9. 2026. **Účel:** navazuje na `FANTASY_2026_SEASON_HANDOVER.md` (ten popisuje stav *po draftu* a zadání pro tuhle práci). Tenhle dokument popisuje **stav `season_tools/` ETL vrstvy** po dvou intenzivních implementačních session téhož dne — architekturu, co je hotové, co je rozpracované, slepé uličky a co dál. Napsáno jako vstupní bod pro Claude Code session v novém okně, bez znalosti předchozí konverzace.

---

## 0. Kontext a filozofie projektu

Uživatel chce **plně autonomní** datovou vrstvu — žádná ruční příprava snapshotů, Python si má umět všechno stáhnout sám (credentials doplní, pokud budou potřeba). Preferovaný pracovní styl (viz i CLAUDE.md konvence z jiného uživatelova projektu, Maatbase): anglické názvy/komentáře v kódu, žádné bare module-level konstanty (factory funkce), explicitní `if/elif` dispatch místo registrů, plochá struktura souborů (`support_*.py` / `run_*.py` / `test_*.py`), disciplína "revert→fail→restore→pass" u regresních testů.

**Slovesa v zadání mají význam:** "navrhni"/"analyzuj" = jen text, žádný kód. "Připrav plán" = tabulka plánu, pořád bez kódu. "implementuj"/"vyřeš" = rovnou upravit soubory.

**Credentials:** uživatel explicitně řekl, že tyhle konkrétní (ESPN SWID/espn_s2) nepovažuje za bezpečnostně citlivé a chce je mít trvale uložené — `season_tools/.env` (gitignored). To je výjimka z obecné opatrnosti s credentials, ne obecné pravidlo.

---

## 1. Datová taxonomie (uživatelův model, potvrzený a implementovaný)

| # | kategorie | princip | zápisový vzor |
|---|---|---|---|
| 1 | Statická historická data | jednorázové stažení, ruční re-trigger = **přepis** | `replace_snapshot` |
| 2 | Predikce výkonu (hráči/týmy) | mění se, potřeba historie + "predikce k datu" | `projections_current` (snapshot) + `projections_long` (changelog) |
| 3 | Soupisky týmů v lize | stejné jako 2 | `current_rosters` (snapshot) + `roster_history_log` (append) |
| 4 | Referenční scoring tabulky | stejné jako 2 | `league_scoring_rules` (snapshot) + `league_scoring_rules_log` (changelog) |
| 5 | Naše počítané modely (CTP hráčů i týmů) | **jen aktuální verze + timestamp**, historie zbytečná (dopočítatelná z bodu 2) | `ctp_our_league` — čistý snapshot, žádný log |
| 6 | News/zranění/transakce | eventy, jen vstupy, ale bez re-logování nezměněných | `injury_log`/`roster_history_log` — append, ale s diff-gate |

**Budoucí flow** (uživatelův popis, zatím ne plně automatizovaný do jednoho příkazu — viz `run_refresh_all.py`):
1. refresh dat (soft data → predikce → historická data → referenční scoring)
2. přepočet našich scoring modelů (hráči, týmy — **týmový model zatím neexistuje**)
3. "manažerská činnost" (trade/waiver návrhy, upozornění na zranění/formu) — **zatím nedefinováno, budoucí práce**

---

## 2. Architektura — šest jádrových sešitů

Všechny v rootu repozitáře, generované/aktualizované skripty v `season_tools/`. `fantasy_2026_v2.1_sources/` (draft-day toolchain) zůstává **beze změny** — `run_update_ctp.py` je jediný skript, co do něj úmyslně zasahuje (importuje `fantasy_2026_engine_v031.py` jako orákulum pro CTP matematiku).

| sešit | účel | poznámka |
|---|---|---|
| `data_hard_stats_<season>.xlsx` | vrstva 1 — jeden soubor na NFL sezónu | dnes existuje jen `_2024.xlsx` (2025 nflverse ještě nepublikoval) |
| `data_official_models.xlsx` | vrstva 2 — predikce | |
| `data_soft_intel.xlsx` | vrstva 3 + 6 — zranění/transakce/depth charts | |
| `scoring_models.xlsx` | vrstva 4 (referenční scoring) + 5 (naše CTP) + web_benchmark | |
| `draft_data_2026.xlsx` | archiv draftu | **schéma existuje, nikdy nenaplněno** — draft data žijí zatím v `draft_results_2026.csv`/`league_standings_2026.csv` v rootu, ne v tomhle sešitu |
| `league_rosters.xlsx` | vrstva 3 | |

### Stav dat k 8. 9. 2026 (ověřeno živě, ne z paměti)

| sešit / záložka | řádků | populuje |
|---|---:|---|
| `data_hard_stats_2024/player_stats_weekly` | 5480 | `run_fetch_hard_stats.py` |
| `data_hard_stats_2024/game_results` | 285 | `run_fetch_hard_stats.py` |
| `data_hard_stats_2024/team_stats` | 570 | `run_fetch_hard_stats.py` (odvozeno, žádný vlastní zdroj) |
| `data_hard_stats_2024/kicker_stats_season` | 45 | `run_build_kicker_model.py` |
| `data_official_models/projections_current` | 833 | `run_fetch_official_models.py` (332 engine_json + 501 espn_live) |
| `data_official_models/projections_long` | 833 | totéž (changelog, dnes = current, protože první náplň) |
| `data_soft_intel/injury_log` | 2400 | `run_fetch_soft_intel.py` — **pozor:** 2400 = 3× 800 z dob PŘED diff-gate mechanismem (duplicitní obsah ze session dřív ten samý den); po zavedení `append_rows_if_changed` přibylo 0 dalších. Volitelný budoucí úklid: dedup starých duplicit, není blokující. |
| `data_soft_intel/transactions_log` | 0 | **neplní se** — transakce dnes jdou do `league_rosters/roster_history_log`, ne sem (viz §6, mírná duplicita konceptu v schématu) |
| `data_soft_intel/depth_charts_current` | 0 | schéma existuje, žádný fetch skript |
| `data_soft_intel/watchlist_notes` | 0 | ruční/budoucí |
| `scoring_models/league_scoring_rules` | 64 | `run_update_ctp.py` (živě z ESPN) |
| `scoring_models/league_scoring_rules_log` | 64 | totéž |
| `scoring_models/ctp_our_league` | 366 | `run_update_ctp.py` (332 offense+D/ST) + `run_build_kicker_model.py` (34 K) |
| `scoring_models/web_benchmark_current` | 150 | `run_analyze_team_projections.py` |
| `scoring_models/global_generic_models` | 0 | **neimplementováno** — potřebuje placený FantasyPros/Yahoo klíč |
| `scoring_models/model_comparison` | 0 | neimplementováno |
| `draft_data_2026/*` (3 záložky) | 0 | neimplementováno, draft data jsou v CSV v rootu |
| `league_rosters/current_rosters` | 150 | `run_update_rosters.py` |
| `league_rosters/roster_history_log` | 2 | `run_fetch_transactions.py` — **živě ověřeno**: zachytilo skutečný waiver (Burghsfinest 412 dropnul Huntera Henryho, přidal Rashida Shaheeda) |
| `league_rosters/starters_by_week` | 0 | čeká na začátek sezóny (potřeba skutečné výsledky týdnů) |
| `league_rosters/matchup_schedule` | 0 | neimplementováno |

---

## 3. Soubory — role

### `support_*.py` (sdílená logika)

| soubor | role |
|---|---|
| `support_schema.py` | **jediný zdroj pravdy** pro layout všech 6 sešitů — tab názvy, sloupce, write_mode, primary_key. `get_stat_metric_columns()` = kanonické pořadí 16 statistických metrik (musí se propagovat všude, pokud se změní). `get_league_config()` = league_id/season. |
| `support_ids.py` | player_id crosswalk — `build_player_index`, `resolve_player_id(s)`, aliasy jmen (`get_known_name_aliases`), normalizace týmů. Stabilní `player_id` = ESPN athlete ID (ne rank-based ID z draft dashboardu). |
| `support_sources.py` | **jedna funkce na zdroj**, žádný registr. `fetch_espn_player_pool` (crosswalk), `fetch_espn_player_projections` (živý rozklad statistik — dnešní klíčový nález), `fetch_espn_league_scoring_settings`, `fetch_espn_injuries`, `fetch_espn_transactions`, `fetch_nflverse_player_stats`, `fetch_nflverse_kicking_stats`, `fetch_nflverse_schedules`, `fetch_sleeper_players` (nevyužito pro identitu), `read_manual_import`, `load_env_file`/`get_espn_credentials`. |
| `support_transform.py` | normalizace syrových dat do schématu tabulky — jedna funkce na (zdroj → tab). |
| `support_workbook_io.py` | zápisové primitivy: `create_workbook`, `ensure_tabs_exist`, `read_tab`, `append_rows`, `replace_snapshot`, **`upsert_snapshot`** (merge-by-key, pro tabulky psané víc než jedním skriptem), **`append_rows_if_changed`** (changelog gate), `latest_rows_by_key`, `next_log_id`, `apply_autofilter`. |
| `support_validate.py` | kontroly po loadu — schema shape, duplicate PK, referential (unresolved player_id), value range, allowed values. |
| `support_kicker_model.py` | kicker projekční logika (postavená od nuly, viz §7) — čistá logika, plně testovaná. |

### `run_*.py` (entry pointy)

| skript | co dělá | potřebuje ESPN auth |
|---|---|---|
| `run_init_workbooks.py` | vytvoří chybějící sešity (hlavičky + autofilter) | ne |
| `run_fetch_hard_stats.py --season YYYY` | nflverse stats/schedule/team_stats pro jednu sezónu | ano (crosswalk) |
| `run_fetch_official_models.py --source {espn_live,engine_json,manual}` | vrstva 2 | ano |
| `run_fetch_soft_intel.py [--auto-approve]` | zranění, review-then-approve workflow | ne nutně (fallback bez credentials funguje) |
| `run_update_rosters.py` | aktuální soupisky (espn_api League přímo) | ano |
| `run_fetch_transactions.py [--size N]` | poslední transakce (espn_api recent_activity) | ano |
| `run_build_kicker_model.py [--history-season YYYY]` | kicker model od nuly (viz §7) | ano |
| `run_update_ctp.py` | přepočet CTP hráčů + D/ST, refresh scoring rules | ano |
| `run_refresh_all.py [--auto-approve-soft-intel]` | orchestruje: soft intel → rostery → transakce → kicker → CTP | ano |
| `run_analyze_team_projections.py` | **jednorázová analýza** (ne ETL) — `team_projection_check.xlsx`, Summary + 10 týmových listů | ano |
| `run_verify_official_model_scoring.py` | **jednorázová verifikace** — nezávisle přepočítává PPR/non-PPR hypotézu, výstup `official_model_scoring_verification.csv` | ne |

### Testy

`season_tools/test_*.py`, 7 souborů, **71 testů**, spouští se `python -m unittest discover -p "test_*.py"` přes `C:\Users\FFUK\anaconda3\envs\my_python\python.exe` (na tomhle stroji není python v systémovém PATH). Žádné testy nedělají živé síťové volání — ty se ověřují ručně přímo proti API a výsledek se zapisuje do paměti/dokumentace.

---

## 4. Zápisové vzory — kdy který

```
replace_snapshot      jeden zapisovatel, žádná historie (current_rosters, league_scoring_rules,
                       data_hard_stats/* po přepnutí na "re-download = overwrite")
upsert_snapshot        víc zapisovatelů do stejné tabulky (ctp_our_league: offense/D-ST z
                       run_update_ctp.py + K z run_build_kicker_model.py — replace_snapshot by
                       vzájemně přepisovaly)
append_rows            čistý log, žádný diff-check (roster_history_log, transactions přes
                       run_fetch_transactions.py — eventy mají hodnotu samy o sobě)
append_rows_if_changed changelog s diff-gate — nezaloguje nezměněné re-potvrzení
                       (projections_long, league_scoring_rules_log, injury_log)
```

**Provenance sloupce** (na `projections_current/long` a `ctp_our_league`): `pulled_at`/`as_of_date` = kdy skript BĚŽEL. `source_data_as_of` = jak stará jsou VSTUPNÍ data (pro `engine_json` fixní `2026-08-30`, pro `espn_live` = pulled_at datum, pro kickery = "2024 season (nflverse kicking stats)", tedy sezóna, ne datum). Tohle rozlišení vysvětlilo minimálně dva reálné případy (Dylan Sampson, Malik Washington) — viz §8.

---

## 5. Živé zdroje dat (autonomní, bez manuálního snapshotu)

| zdroj | co dává | auth |
|---|---|---|
| **ESPN Fantasy API** (`espn_api` knihovna) | roster, transakce, scoring rules, crosswalk, **živý per-hráč rozklad projekce statistik** | ano (SWID/espn_s2, .env) |
| **nflverse** | historická data hráčů/kopů/schedule | ne |
| **Sleeper API** | hráčská DB (nevyužito pro identitu, jen zbytkově) | ne |

Zbytek (FantasyPros, Yahoo, Odds API, PFF) — přehled uložen v Claude paměti (`reference_nfl_fantasy_apis`), zatím nepoužito, nepotřebné credentials nedodány.

**Jediný zbylý statický vstup:** `fantasy_2026_v2.1_sources/fantasy_2026_inputs_v031.json` (`as_of=2026-08-30`) — používaný jen jako **fixní historický referenční bod** (`--source engine_json`), ne jako živě obnovovaný zdroj. To je záměr, ne mezera — draft-day vintage má hodnotu jako pevný srovnávací bod.

---

## 6. Slepé uličky a opravené chyby (ať se neopakují)

1. **Sleeper jako primární crosswalk** — zavrženo, `espn_id` pokrývalo jen ~55 % hráčů (chyběl i Jahmyr Gibbs). Nahrazeno `fetch_espn_player_pool` (espn_api League přímo).
2. **Ruční loop přes 32 ESPN team-roster endpointů** (`site.api.espn.com/.../teams/{id}/roster`) — zavrženo, Arizona intermitentně 404uje (ověřeno opakovaně, není to náš bug). Nahrazeno `espn_api`'s `free_agents()`+`team.roster` (jiná cesta, Arizonu obsahuje správně).
3. **Syrové HTTP requesty na `fantasy.espn.com`** pro rostery/transakce — blokováno bot-ochranou (403, pak HTML místo JSON i s User-Agentem). Nahrazeno `espn_api` knihovnou, která to řeší za nás.
4. **Kicker bez týmu se vyprojektoval jako #1** — `espn_api`'s `proTeam` pro hráče bez aktuálního týmu vrací **doslovný string `'None'`**, ne Python `None`/NaN. `filter_players_with_current_team` opraveno a regresně otestováno (revert→fail→restore→pass).
5. **`official_model_pts` není "obecný scoring", je to konkrétně PPR** — nezávisle přepočítáno (`run_verify_official_model_scoring.py`): odchylka od PPR přepočtu 2,49b, od non-PPR 49b, od naší ligové Core 57,5b. Naše liga je non-PPR — proto WR/TE/RB měli u official_model velké odchylky, QB skoro žádné (recepce QB nescoruje).
6. **ESPN živý rozklad statistik má nekonzistentní jednotky** — počty (attempts/completions/receptions/TD) jsou sezónní součty, ale yardové položky (`passingYards`/`rushingYards`/`receivingYards`) jsou **týdenní tempo** v tom samém dictu. Ověřeno na QB i WR (×17 sedí na známé sezónní číslo). Řešeno explicitním `yardage_metrics_needing_scale` v transform funkci, ne tichým předpokladem.
7. **`ctp_our_league` dvojí "as of" sloupec** (z předminulého kola) — po zjednodušení `ctp_our_league` na čistý snapshot (bod 5 taxonomie) přestal mít odkud brát historii. Redesignováno: report teď srovnává **dva různé zdroje `official_model`** (engine_json vs espn_live) místo dvou verzí CTP — to skutečně ukazuje rozdíl, protože espn_live se opravdu mění.
8. **`pd.concat` FutureWarning v `upsert_snapshot`** — kosmetické (nemá vliv na to, co se zapíše do Excelu přes openpyxl), potlačeno `warnings.catch_warnings()` s vysvětlujícím komentářem, ne ignorováno tiše.
9. **Excel 31-znakový limit na název záložky** — narazili jsme na to jednou (`player_stats_season_current_2026`), teď hlídáno testem (`test_support_schema.TabNameLengthTests`).
10. **Windows file lock** — pokud má uživatel sešit otevřený v Excelu, zápis spadne na `PermissionError`. Řešení: požádat o zavření, ne silou obcházet.

---

## 7. Kicker model (postavený od nuly, §7 pro referenci)

Žádný takový model dřív v projektu neexistoval (`kickers_2026` v JSONu má jen rank/tým/bye). Postaveno:
- Historická data: nflverse `player_stats_kicking.csv`, agregováno na sezónu, uloženo do `kicker_stats_season`.
- Scoring pravidla: **živě z `espn_api` league.settings.scoring_format** (FG 0-39=2b, 40-49=3b, 50+=4b, missed=-1b, PAT made=1b, missed=-0,5b) — skutečná pravidla ligy, ne odhad.
- Projekce: poslední kompletní sezóna (default 2024) škálovaná na 17 zápasů, kvalitativně tagovaná `K_HISTORICAL_MODEL` (≥8 zápasů osobní historie) vs `K_LEAGUE_AVERAGE_ESTIMATE` (fallback).
- `MIN_GAMES_FOR_PERSONAL_HISTORY = 8` — jediný "magic number", zdokumentovaný v `support_kicker_model.py`.

---

## 8. Ověřené konkrétní případy (pro důvěru v systém)

- **CzechMate `scoring_starters` = 2055,9** — přesně sedí na ručně spočítané číslo z `FANTASY_2026_SEASON_HANDOVER.md` §2.
- **Malik Washington**: `official_model_pts_engine_json`=84,08 (starý snapshot) vs `official_model_pts_espn_live`=275,28 — živý zdroj sám zachytil povýšení do základní sestavy (potvrzeno i v `injury_log`: "listed as a starting wide receiver").
- **Josh Jacobs**: velký rozdíl vysvětlen NFL Exempt List zprávou (31. 8.), o které stará data nevěděla.
- **Rashid Shaheed transakce** — `roster_history_log` živě zachytil, že si ho někdo vzal z waiveru; přesně ten hráč, co byl v HANDOVERu označený jako "UNDER" target.

---

## 9. Otevřené TODO / roadmapa

**Vysoká priorita (přímo navazuje na HANDOVER §4):**
1. **Waiver/free-agent asistent** — srovnání volných hráčů (`Avail=TRUE`) proti aktuálnímu rosteru přes optimální přiřazení do slotů (bipartite matching, `scipy.optimize.linear_sum_assignment`) — **zatím neimplementováno**.
2. **Týdenní lineup optimizer** — čeká na týdenní projekce (budou dostupné, jakmile začne sezóna a `starters_by_week` se začne plnit).
3. **Power ranking / týmový scoring model** — kategorie 5 taxonomie zmiňuje "scoring modely týmů", ale **žádný týmový model neexistuje** — jen hráčský CTP. Potřeba: agregace startovní sestavy přes bipartite matching (stejná matematika jako bod 1), automatizovaně přes `draft_results_2026.csv` + `league_rosters.xlsx`.
4. **Injury/news integrace do rozhodování** — data teď existují (`injury_log`), ale nic je zatím aktivně nekontroluje proti mému rosteru a neupozorňuje.

**Střední priorita:**
5. `global_generic_models` — potřebuje placený FantasyPros nebo Yahoo API klíč (uživatel zatím nedodal).
6. `draft_data_2026.xlsx` — schéma existuje, ale draft data pořád jen v CSV v rootu, ne v tomhle sešitu.
7. `data_soft_intel/transactions_log` vs `league_rosters/roster_history_log` — mírně překrývající se koncept, transakce dnes jdou jen do druhého. Stálo by za to buď `transactions_log` odstranit ze schématu, nebo ujasnit rozdíl.
8. `depth_charts_current`, `watchlist_notes`, `matchup_schedule`, `starters_by_week` — schéma hotové, fetch/populace chybí (poslední dvě čekají přirozeně na start sezóny).
9. Rozšířit `append_rows_if_changed` diff-gate i na `current_rosters`/`league_scoring_rules` (dnes plain `replace_snapshot`) — uživatel to zmínil jako "stejné jako bod 2", ale posoudili jsme přínos jako nízký vzhledem k tomu, že obě už jsou snapshot+log strukturované. Revisit, pokud si to uživatel výslovně vyžádá.

**Nízká priorita / nice-to-have:**
10. Vyčistit historické duplicity v `injury_log` (2400 řádků, z toho ~1600 jsou pre-diff-gate duplicity).
11. `Δ Team %`/`Δ SoS %`/`Δ Usage %` korekční sloupce v `ctp_our_league` — infrastruktura existuje, nikdy nenaplněná (TODO B3 z `LIVE_DRAFT_v2.1.md`, teď navíc máme Odds API jako možný SoS zdroj — viz paměťová reference).

---

## 10. Rychlý start pro příští session

```bash
# ověřit, že testy prochází
cd season_tools && "C:\Users\FFUK\anaconda3\envs\my_python\python.exe" -m unittest discover -p "test_*.py"

# kompletní refresh (soft intel → rostery → transakce → kicker → CTP)
python run_refresh_all.py --auto-approve-soft-intel

# jednorázová analýza/report
python run_analyze_team_projections.py
```

Než cokoliv spustíte, zkontrolujte, jestli uživatel nemá některý z `.xlsx` souborů otevřený v Excelu (časté selhání zápisu).

---

*Připraveno 8. 9. 2026 jako vstupní bod pro pokračování v novém okně. Navazující dokument na `FANTASY_2026_SEASON_HANDOVER.md`. Otevřené TODO viz §9.*
