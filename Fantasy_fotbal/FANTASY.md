# Fantasy Football 2026 — Project Handover

**Liga:** ESPN 725845 · 10 týmů · snake · 13 kol základní části + play off (týdny 14–16) + finále (týdny 17–18) · non-PPR · 6pt passing TD · −1/sack · return yardy 0,1 b./yd (returneři jsou v téhle lize plnohodnotní hráči) · CzechMate = náš tým (draft slot 4)
**Typ ligy (ověřeno 2026-12-08 z ESPN mSettings):** **redraft** — `keeperCount 0`, `keeperCountFuture 0`, `leagueSubType NONE`; obchodování draft picků v ESPN vypnuté (`draftSettings.isTradingEnabled false`), liga běží od 2013. Hráč se zraněním do konce sezóny nemá pro nás žádnou hodnotu → pustit, IR sloty držet pro hráče, kteří se vrátí.
**Tabulka ligy (zjištěno 2026-11-25):** každý týden **1 bod za výhru v zápase + 1 bod za skóre v top 5 ligy** (2 rozhodnutí za týden, ESPN ukazuje např. 15–7 po 11 kolech). Pořadí NElze počítat jen z výsledků zápasů — viz `support_league_table.py` a §11.
**Stav k tomuto dokumentu:** sezóna běží, week 11 odehrán (aktualizace 25. 11. 2026; CzechMate 3. místo 15–7, play off jisté, boj o nasazení 3 vs. 4). Draft proběhl 6. 9. 2026. Aktivní systém je `season_tools/` (Python ETL) — draft-day Excel toolchain je hotový a zamrzlý. Od 14. 9. existuje týdenní vrstva realita vs. odhad a týdenní review (§8b), od 25. 11. kontrola role, skutečná tabulka a kontrola doporučení (§11).
**Jak co spustit:** `season_tools/manual.txt` — kompletní seznam příkazů (týdenní rutina, měsíční/příležitostné, jednotlivé kroky refreshe), s popisem/zdrojem/cílem pro každý skript. Tenhle dokument (FANTASY.md) je metodika a proč; manual.txt je jak.
**Pojmenování reportů (2026-09-29):** analytické reporty mají prefix `A_` (odlišuje je od syrových číslovaných ETL workbooků 1_/2_/3_/4_/5_); týdenní z nich mají navíc `_w_NN` a přes týdny se NEPŘEPISUJÍ — starší týdny uživatel ručně přesouvá do `archive_season_2026/` (pro budoucí hledání: soubor ze starého týdne tam může být, ne jen v kořeni).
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
| `1_stats_nflverse_global_y_<season>.xlsx` | NFL statistiky po týdnech (2024, 2025, 2026 průběžně) + `player_usage_weekly` (snapy, target share) | nflverse |
| `1_stats_espn_global_w_<NN>.xlsx` | **skutečné statistiky týdne pro celý pool hráčů** (`week_stats_current` + `week_stats_log` s opravami statistik; `raw_stats_json` = kompletní řádek podle ESPN statId) | ESPN kona_player_info |
| `2_proj_all_global_y.xlsx` | roční raw stat predikce (engine_json + espn_live + manual) | ESPN |
| `2_proj_espn_global_w_<NN>.xlsx` | týdenní raw stat breakdown: `week_proj_*` = hráči v sestavách (input pro týdenní CTP); **`pool_proj_*` = celý pool, `pool_proj_log` = historie odhadů** (řádek při každé změně projekce/zdravotního stavu) | ESPN box_scores + kona_player_info |
| `3_news_espn_global_y.xlsx` | zranění/transakce/depth charts | ESPN |
| `4_scoring_calc_league_y.xlsx` | **naše roční CTP** (jediné číslo podle vašich pravidel) | vypočítáno |
| `4_scoring_calc_league_w_<NN>.xlsx` | **naše týdenní CTP** (`week_ctp_current`) + **naše skóre skutečného týdne** (`week_actual_calc`, přesné, sladěné s ESPN) | vypočítáno |
| `4_scoring_external_general_y.xlsx` | ESPN publikovaný roční total (PPR/non-PPR podle zdroje, ne naše pravidla) | extrakce z (2) |
| `4_scoring_external_league_w_<NN>.xlsx` | ESPN total POD NAŠIMI pravidly: projekce hráčů v sestavách (`week_score_*`) + skutečné body celého poolu (`week_actual_*`) | ESPN box_scores + kona_player_info |
| `5_roster_espn_league_y.xlsx` | aktuální rostery/waivery naší ligy + `starters_by_week` (sestava + lavička po týdnech) + `matchup_schedule` (celý rozpis a skóre) | ESPN |
| `5_roster_espn_league_y_<season>.xlsx` | archiv draftu (schéma hotové, zatím neplněno) | — |

**Mimo konvenci (záměrně):** `A_team_projection_check.xlsx`, `A_player_scoring_analysis.xlsx`, `A_waiver_candidates.xlsx`, `A_week_review_w_<NN>.xlsx` (+ vstup `week_review_notes_w_<NN>.csv`), `A_free_agent_analysis_w_<NN>.xlsx` (+ `free_agent_notes_w_<NN>.csv`), `A_scoring_prediction_w_<NN>.xlsx`, `A_scoring_analysis_w_<NN>.xlsx`, `A_week_focus_w_<NN>.xlsx` — analytické reporty (viz §9, §11 v manual.txt), ne datové sklady jedné úrovně; prefix `A_` je sjednocený 2026-09-29. Draft toolchain (`fantasy_2026_v2.1_sources/`, `fantasy_2026_live_draft_v2.2_FINAL.xlsx`) je mimo tuto konvenci úplně (§3). `1_nfl_rosters_2026.xlsx` (jersey čísla + bio z nflverse `players.csv`, `run_fetch_nfl_rosters.py`) je taky mimo konvenci — manuální, gitignored, bez historie/changelogu, nikdy nevolá `run_refresh_all.py`.

---

## 6. Živé zdroje dat

| zdroj | co dává | auth | poznámka |
|---|---|---|---|
| **ESPN Fantasy API** (`espn_api`) | roster, transakce, scoring pravidla, crosswalk, živá per-hráč projekce | ano (`.env`) | primární zdroj pro vše |
| **ESPN `box_scores(week)`** | jediný zdroj skutečně scored podle NAŠICH pravidel — ale JEN pro rostrované hráče daný týden | ano | `mMatchupScore` view, ověřeno 2026-09-08 |
| **ESPN `free_agents()`/status filtr** | volní hráči, rozlišitelné FREEAGENT vs WAIVERS (`fetch_espn_players_by_status`) | ano | `free_agents()` obě kategorie tiše slučuje, museli jsme replikovat interní filtr |
| **ESPN `kona_player_info` pro konkrétní týden** | celý pool (i volní hráči): skutečný stat řádek (statSourceId=0) i projekce (statSourceId=1) podle statId + ESPN total podle NAŠICH pravidel pro obojí; funguje i pro minulé týdny a už i pro příští týden | ano | `fetch_espn_week_player_pool`, ověřeno 2026-09-14 |
| **ESPN stav hráče (FREEAGENT/WAIVERS, `rosterLocked`)** | platí jen pro týden, pro který se ptáme; akční je jen `status.transactionScoringPeriod` z `mSettings` | ano | zjištěno 2026-09-14 neúspěšným add/drop: pro týden 2 byl Deebo Samuel volný a Addison odemčený, v transakčním týdnu 1 byl Samuel na waiveru (zápas SF už proběhl) a Addison zamčený. Liga má `rosterLocktimeType = INDIVIDUAL_GAME` — hráč se zamkne začátkem svého zápasu v aktuálním týdnu (náš nejde pustit, volný přejde na waiver) a odemkne se po přechodu na další týden. Obchody: deadline 16. 12., schválení 48 h, veto 4 hlasy |
| **ESPN `mSettings` scoringItems** | pravidla včetně `pointsOverrides` pro D/ST (slot 16) | ano | `League.settings.scoring_format` override zplošťuje — pro přesné skórování nepoužitelné |
| **nflverse** | týdenní statistiky (`stats_player/stats_player_week_<season>.csv`, i kopy), schedule, `snap_counts_<season>.csv`, `players.csv` (crosswalk espn_id ↔ gsis/pfr) | ne | starý `player_stats.csv` je od 05/2025 zamrzlý; snap counts se aktualizují se zpožděním (po 1. týdnu jen 2 zápasy) |

**Klíčové zjištění o "general" skóre** (2026-09-09, ověřeno napříč celým poolem): `engine_json` zdroj = PPR (medián chyby 0,7b), `espn_live` zdroj = **non-PPR** (medián chyby 1,5b) — NEJSOU stejné pravidlo, jak se dřív předpokládalo. Žádný z nich není naše pravidla ligy.

---

## 7. Kritické bugy nalezené a opravené (chronologicky, 2026-09-08/09)

Všechny mají regresní test.

1. **NaN poisoning** — `hodnota or 0.0` nechytí `NaN` (jen `None`); pandas tiše převádí `None` na `NaN`, když sloupec obsahuje mix hodnot. Postihlo **197 ze 437** hráčů v `ctp_our_league` (typicky WR/TE bez běžecké statistiky — Stefon Diggs, Keenan Allen...). Opraveno sdíleným `support_workbook_io.is_missing_value()`.
2. **Jaguars D/ST `UNRESOLVED`** — JSON má tým jako `"JAC"`, náš crosswalk normalizuje na `"JAX"`. `run_update_ctp.py` porovnávalo bez normalizace. Opraveno `normalize_team()` před lookupem.
3. **`scoring_format` metadata lhala** — `engine_json` bylo labelováno "ESPN non-PPR" (ve skutečnosti PPR), `espn_live` bylo labelováno "this league's own settings" (ve skutečnosti obecné non-PPR, vůbec ne naše pravidla). Opraveno na pravdivé popisky.
4. **Return yardy/TD se nikdy nepočítaly** — nejzávažnější nález. Model vždy jen přebíral zamrzlou hodnotu z draft-day JSONu pro return bonus, nikdy se nenapojil na živá ESPN data (přestože ta data existují — mylný předpoklad z 2026-09-08). Postihlo každého return specialistu: **KaVontae Turpin 45,2 → 253,0**, Malik Washington → 275,0, Rashid Shaheed → 261,4, Ashton Dulin, Chimere Dike (239,0) a další. Opraveno stejným vzorem jako fumbles (živá data × reálné KR/KRTD sazby ligy), pro roční i týdenní model.

Nálezy 2026-09-14 (týdenní vrstva realita vs. odhad):

5. **Posunuté sloupce v `4_scoring_calc_league_w_01.xlsx`** — soubor vznikl dřív, než schéma dostalo `week_return_pts`; zápisy dávaly hodnoty v novém pořadí pod starou hlavičku (`week_ctp` ukazoval return body, `Unnamed: 12`). Opraveno obecně v `support_workbook_io._align_header` (každý zápis srovná hlavičku se schématem, stará data přemapuje podle jmen); w_01 opraven na místě.
6. **nflverse přesunul data** — `player_stats.csv`/`player_stats_kicking.csv` zamrzlé od 05/2025 (proto zdánlivě „2025 ještě nevyšlo“). Přechod na `stats_player_week_<season>.csv` + nové názvy sloupců (`team`, `passing_interceptions`, `sacks_suffered`); ověřeno na 2024: 5 125 společných řádků shodných až na jednotky oprav statistik.
7. **D/ST pásmo YA100 (<100 yd, +5) se nepočítalo** — mylný předpoklad, že ESPN pole nepublikuje.
8. **Přesné skórování skutečností** — nový `support_league_scoring_model.py` (statId × body, D/ST override): 465/465 skutečných řádků i 469/469 projekcí týdne 1 sedí s ESPN na 0,05 b.

**Praktický důsledek bugu #4 pro váš roster:** Turpin (253,0) a Chimere Dike (239,0) sedí na lavičce s vyšším CTP než startující Jaylen Waddle (138,9) a Christian Watson (134,9) — stojí za zvážení prohodit sestavu.

---

## 8. Skripty — přehled

### Refresh pipeline (`run_refresh_all.py`, spouští postupně)
`run_fetch_soft_intel.py` → `run_update_rosters.py` → `run_fetch_transactions.py` → `run_build_kicker_model.py` → `run_update_ctp.py` → `run_fetch_week_proj.py` (sestavy + historie odhadů celého poolu pro aktuální a příští týden) → `run_build_week_ctp.py` → `run_fetch_week_score.py` → `run_fetch_week_stats.py` (skutečné statistiky, aktuální + předchozí týden) → `run_build_week_actual_score.py` (naše skóre skutečnosti + sladění s ESPN) → `run_fetch_week_lineups.py` (sestavy a rozpis) → `run_fetch_hard_stats.py --season 2026` (nflverse + usage)

**Historie odhadů je jen tak hustá, jak často refresh běží před zápasy** — ESPN projekce přepisuje na místě (18 ze 151 hráčů se mezi 9. 9. a výkopem pohnulo o >0,5 b.). Pro týden 2+ pouštět refresh aspoň ve středu/čtvrtek před TNF a v neděli dopoledne.

### Mimo pipeline, spouštět ručně
- `run_fetch_official_models.py --source {espn_live|engine_json|manual}` — obecné roční predikce (level 2) + extrakce do level 4 external_general.
- `run_fetch_hard_stats.py --season YYYY` — jednou za uzavřenou sezónu (2024 i 2025 hotové); aktuální sezónu pouští refresh.
- Týdenní skripty berou `--week N` pro konkrétní týden (např. doplnění po MNF nebo opravách statistik).
- `run_init_workbooks.py` — vytvoří chybějící ongoing soubory.
- `run_verify_official_model_scoring.py` — nezávislá PPR/non-PPR verifikace (jednorázová).

### Analytické reporty (jednorázové, ne ETL)
- **`run_analyze_team_projections.py`** → `team_projection_check.xlsx` — Summary + per-tým listy, naše vs obecné skóre.
- **`run_analyze_player_scoring.py`** → `player_scoring_analysis.xlsx` — Summary (year+week1, all/starters) + Season_Players + Week1_Players, srovnání naše/obecné/kalkulované napříč metodikami.
- **`run_analyze_waiver_candidates.py`** → `waiver_candidates.xlsx` — Free_Agents + Waivers, top 10 celkem + top 3/pozice podle naší roční CTP. *Nahrazeno analýzou volných hráčů níže (ponecháno pro srovnání).*
- **`run_analyze_free_agents.py`** → `free_agent_analysis_w_NN.xlsx` (+ vstup `free_agent_notes_w_NN.csv`) — volní hráči i waivery z pohledu CzechMate pro cílový týden (aktuální týden do jeho prvního výkopu, pak další). Listy: Přehled (pravidla akvizic, naše waiver pořadí, termíny, nejlepší tahy, poznámky), Doporučení, **Volní hráči** (jen hráči bez waiveru, seřazení podle `fit_score`: zlepšení sestavy > pozice, kterou nemáme čím obsadit > pokrytí bye týdne > lepší než náš nejslabší na pozici), Naše soupiska (kdo je v nejlepší sestavě, nejlepší dostupný upgrade), QB/RB/WR/TE/K/DST (top 15), Waivers, Legenda. U každého hráče: projekce týdne (ESPN podle našich pravidel + naše CTP), sezónní projekce a na zápas, naše roční CTP, loňské a letošní body, historie po týdnech, snapy, podíl returnů, nejslabší náš hráč na pozici, **zisk nejlepší sestavy pro týden i sezónu s nejlepším kandidátem na vyhození**, termín rozhodnutí (waiver claim podle ESPN `waiverProcessDate` / výkop volného hráče, pražský čas) a verdikt. Logika v `support_free_agent_model.py`.

### 8b. Týdenní review (`run_analyze_week_review.py --week N` → `week_review_w_NN.xlsx`)
Listy: **Teams** (výsledek, sestava skutečnost vs. odhad ESPN a naše CTP, nejlepší možná sestava a body na lavičce, poznámka), **Players** (každé místo na soupisce: skutečné body a statistiky vs. poslední odhad, rozpad bodů podle zdroje, snapy, automatické flagy, šablonový souhrn, poznámka), **Estimate_History** (vývoj odhadů v čase), **Free_Agents** (top skutečné výkony volných hráčů), **Legend** (pravidla flagů).
- **Očekávání = poslední odhad před výkopem hráčova zápasu** z `pool_proj_log`, případně z lineup logů (`week_proj_log` + jeho vlastní publikovaný total); bez odhadu před výkopem se bere první po výkopu (flag `ESTIMATE_AFTER_KICKOFF`). Logika v `support_week_review.py`.
- **Poznámky:** po vygenerování reportu se píší do `week_review_notes_w_NN.csv` v kořeni (`scope` team/player, `team`, `player_id` nebo prázdné + `player_name`, `note`) a report se pustí znovu — poznámky se doplní do sloupce `claude_note`.
- Kolo 1 = zkušební: odhady před výkopem existují jen pro hráče v sestavách (log z 9. 9.) a ten ještě neměl projekci returnů (u returnerů je naše CTP pod ESPN).

**Než cokoliv spustíte:** zkontrolujte, jestli nemáte některý `.xlsx` otevřený v Excelu (časté selhání zápisu, `PermissionError`).

---

## 9. Testy

**Formát reportů** (`support_report_excel.py`, platí pro všechny nové reporty): tabulky s víc než 10 sloupci mají u číselných a úzkých sloupců popisek otočený o 90° (zarovnání dolů a vlevo) a vlevo ukotvené jen jméno hráče, pozici a NFL tým (týmové tabulky jen tým). Je-li report otevřený v Excelu, uloží se vedle jako `<název>_<datum_čas>.xlsx`.

**ESPN projekce všech zbývajících týdnů (2026-10-06):** `run_fetch_future_proj.py` (součást `run_refresh_all.py`) uloží do `2_proj_espn_global_w_<aktuální týden>.xlsx` list `pool_proj_future` — celý pool × každý zbývající týden (aktuální..18), `proj_fantasy_pts_published` už podle pravidel naší ligy, u bye týdne bez řádku. Podklad pro predikci na zbytek sezóny v `A_player_card` / `A_players_summary_*` (součet přes týdny dané fáze: základní část do 13, play off 14–16, finále 17–18); starý odhad CTP/17 × zápasy zůstal vedle jako sloupce `*_ctp`. Pozor: ESPN mění týdenní projekci podle soupeře jen o ~±10 %; podíl soupeřovy obrany z dat je navíc málo stabilní (korelace po 4 zápasech s pozdějším zbytkem sezóny 0,17–0,34), proto případná vlastní korekce na soupeře musí být silně zmenšená.

**Formát „karta“ (2026-10-06, platí pro další analytické reporty):** převzato z ručně upraveného `A_player_card_05` — `support_report_excel.write_card_sheet`: bez tmavé hlavičky, tučné popisky otočené o 90°, celočíselné sloupce jako `0` (jen projekční řádek s desetinami), procenta `0%`, ostatní `0.0`, úzké sloupce (~6,5), týmové sloupce mají hlavičku podbarvenou (theme 3, 80 %), klíčové hráčské sloupce buňky (theme 9 / theme 5), zoom 115 %. Karta hráče: `run_analyze_player_card.py --player "<jméno>" --version NN` → `A_player_card_NN_<Jméno>.xlsx` (listy Summary, Rushing, Receiving, Legend); data z play-by-play `1_stats_nflverse_pbp_y_<season>.csv` (`run_fetch_pbp.py`, součást refreshe).

`season_tools/test_*.py` — **384 testů** (2026-12-08), `python -m unittest discover -p "test_*.py"`; na současném počítači `py -3.12` (dřív `C:\Users\FFUK\anaconda3\envs\my_python\python.exe`). Žádný test nedělá živé síťové volání. Git není na PATH.

---

## 10. Otevřené TODO

**Vysoká priorita:**
1. ~~Rozšířit waiver asistenta o „kolik přidá do startovní sestavy“~~ — hotovo 2026-09-14 (`run_analyze_free_agents.py`). Zbývá: hodnota lavičky pro bye týdny a zranění (teď se počítá jen nejlepší sestava).
2. Týdenní lineup optimizer (dopředu) — `starters_by_week` se už plní a zpětné optimum sestavy počítá week review; chybí verze nad projekcemi příštího týdne.
3. D/ST a K nemají živý týdenní model tak bohatý jako offense (K/D/ST weekly už funguje díky `support_kicker_model.py`/`support_week_dst_model.py`, ale sezónní D/ST pořád jede na statickém `dst_2025` z JSONu — žádný live per-team model).
4. Pravidelné spouštění refreshe před zápasy (středa/čtvrtek + neděle ráno), aby `pool_proj_log` měl skutečnou historii odhadů — kandidát na plánovanou úlohu.
5. Zvážit přechod kicker modelu z baseline 2024 na 2025 (data jsou nově k dispozici) — metodická změna, nedělat potichu.

6. (2026-11-25) Prahy `support_role_check.get_role_check_thresholds()` jsou nastavené na pár případů týdnů 5–11 — po každém týdnu porovnat `Doporučení_kontrola` (probable_cause) a prahy případně doladit; zvážit `xFP` i pro QB a kontrolu, kolik kickoffů soupeř pouští do returnu (touchback rate) jako vstup pro returnery.
7. (2026-11-25) Commitnout změny v `season_tools/` (nic z listopadu není commitnuté) a přidat `pbp_data/` do `.gitignore`.

**Střední priorita:**
5. `global_generic_models` (level 4 external, potřebuje placený FantasyPros/Yahoo klíč, nedodán).
6. Draft archiv (`5_roster_espn_league_y_2026.xlsx`) — schéma hotové, nikdy nenaplněno.
7. Vyčistit historické duplicity v `injury_log` a osiřelé `TAIL_ESTIMATE` řádky v `ctp_our_league` (1 zbývá po Jaguars fixu — jiný hráč, nízká priorita).
8. `3_news_espn_global_y.xlsx` má 3 trvale prázdné taby (zjištěno 2026-09-29): `transactions_log` je mrtvý duplikát — skutečná data jsou v `5_roster_espn_league_y.xlsx/roster_history_log` (`run_fetch_transactions.py` tam zapisuje, ne sem); `depth_charts_current` a `watchlist_notes` jsou zapomenutý backlog — schéma existuje, žádný `run_*.py` je nikdy nezapisuje. Buď dostavět, nebo smazat ze schématu.

**Nízká priorita:**
9. **Poznámka (2026-10-06, jen zaznamenáno, neopravovat bez rozhodnutí):** `team_stats.yards_for` v `1_stats_nflverse_global_y_<season>.xlsx` vypadá nadhodnocené — MIN týden 1: 409 vs. 258 čistých yardů z play-by-play (passing + receiving se zjevně sčítají zároveň). Možná to má záměr; analytická karta hráče (`A_player_card_NN.xlsx`) z něj proto nevychází, ale bere elementární data (play-by-play `1_stats_nflverse_pbp_y_<season>.csv`, týdenní hráčské statistiky).
8. `web_benchmark_current` tab (dormant, kód zachovaný pro budoucí alternativní cestu — duplicitní s `espn_live` polem).

---

## 11. Sezónní pozorování a rozhodovací proces (týdny 4–11, sepsáno 2026-11-25)

### 11.1 Pravidla ligy a ESPN, která rozhodují tahy
- **Tabulka = výhra + top 5 skóre týdne** (viz hlavička). Důsledek: cílem každého týdne je *vysoké absolutní skóre*, ne jen porazit soupeře. Týden 11: 119,90 bodu = 6. místo, hranice top 5 byla 120,70 → prohra 0–2 o 0,8 b. Hranice top 5 v sezóně 113–135 b.; `A_week_focus` list *Cíl týdne* bere maximum posledních 4 týdnů.
- **Play off postupuje 8 z 10 týmů** (ESPN `playoff_team_count`, ověřeno 1. 12.; dřív zde mylně „6“). Nasazení 3 vs. 4 má význam (soupeř 6. vs. 5. nasazený).
- **`claude_recommendations_w_NN.csv`:** text s desetinnou čárkou VŽDY v uvozovkách (1. 12. „ESPN 8,2“ bez uvozovek shodil week review; teď jen varuje).
- **Soupiska:** limit 6 RB a 6 WR mimo IR (ESPN počítá jinak než prostý počet, ale 7. WR 17. 9. odmítl). **Hráč se statusem Q/ACTIVE na IR slotu zablokuje VŠECHNY transakce**; na IR smí jen OUT/IR.
- **Waivery:** zpracování ve středu v noci; mezi zámkem hráče a zpracováním jsou volní hráči WAIVERS, od čtvrtka rána FREEAGENT = přidání okamžitě, kdo dřív přijde. Pořadí na waiveru jsme měli 9/10 → 7/10.
- **Zámky:** `INDIVIDUAL_GAME` — hráč z čtvrtečního (o Díkůvzdání i čtvrtečního odpoledního a pátečního nočního) zápasu se zamkne svým výkopem; puštění i posazení je pak nemožné. `lock_note` na Focus to hlásí.
- **Obchody:** deadline 16. 12., slabší týmy před play off nabízejí hráče — sledovat `roster_history_log`.

### 11.2 Datové poznámky (ověřeno)
- **play-by-play konvence:** u kickoffu `posteam` = PŘIJÍMAJÍCÍ tým, u puntu `posteam` = puntující tým (vracející je `defteam`). Returner id jsou gsis id → mapovat přes `player_usage_weekly.gsis_id`.
- **depth_chart_changes** = snímky se změnami initial/new/up/down/removed; stav k datu D = poslední řádek na (team, pos_abb, gsis_id) s `depth_date ≤ D`, bez `removed`.
- **Depth chart lže o returnerech** — rozhoduje, kdo reálně vracel: Turpin a Barion Brown byli KR1 na papíře a v týdnu 10 nevraceli (DAL dal kickoffy Camden Brownovi, NO Bryce Lanceovi); Anthony Tyus III byl KR3/KR4 a vracel 4 kickoffy každý zápas. Proto `support_role_check` čte returny z play-by-play.
- **ESPN podhodnocuje returnery** (skutečnost/projekce týdny 5–9: Wright 1,32, Laube 1,67) a naopak přeceňuje některé „nové KR1“ (Luke McCaffrey: odhad 11–14, skutečnost 4–7 — WAS dostává jen 3–4 kickoffy, z toho část touchback). Počet kickoffů, které tým reálně vrací, je strop bodů returnera.
- **D/ST projekce ESPN prakticky nekorelují se skutečností (r ≈ 0)** — D/ST posuzovat podle skutečného průměru bodů a returnového prostředí soupeře, ne podle projekce.
- **Zranění — oprava 8. 12. (Puka Nacua):** `run_fetch_soft_intel.py` zapisoval nový řádek jen při změně `status`/`injury_type`, přičemž `injury_type` obsahoval slovo statusu; `expected_return` byl vždy prázdný a `longComment` se zahazoval. Zpráva „IR → operace MCL, 4–5 měsíců, konec sezóny“ (22. 11.) se proto nikdy nezapsala a log tvrdil „návrat v polovině prosince“. Navíc ESPN ligový feed hráče na IR potichu vyřadí. Teď: `injury_type` = část těla (`details.type` + `detail`), `expected_return` = `details.returnDate`, `note` = krátký `||` dlouhý komentář, diff-gate porovnává i `expected_return` a `report_date`, a rostrovaní hráči s posledním stavem ≠ ACTIVE, kteří z feedu zmizeli, se dotahují z ESPN athlete endpointu (`site.web.api.espn.com/apis/common/v3/sports/football/nfl/athletes/{id}`). `A_week_focus` má sloupec `injury_detail` a varuje, když návrat padá po konci fantasy sezóny. Pozor: ESPN `news?athlete=` endpoint filtr ignoruje (vrací obecné zprávy) — nepoužívat. Křížová kontrola: Sleeper `api.sleeper.app/v1/players/nfl` (injury_status, injury_body_part) a nflverse injury report (jen hráči na aktivní soupisce, IR tam není).
- `run_build_week_ctp.py` (8. 11.): hráč vyměněný mezi NFL týmy během týdne dával duplicitní PK — `one_row_per_player` nechá řádek s týmem z `current_rosters`.

### 11.3 Hodnocení hráčů — co se osvědčilo a co ne
- **Růst role:** zranění spoluhráče na konec sezóny = legitimní trvalý růst role (Diggs po McLaurinově přetržené šlaše); dočasné zranění ne.
- **Spekulativní nákupy na lavičku** s potenciálem ~15 b. jsou v pořádku, ale když se do 1–2 týdnů neprojeví, pustit.
- **Body z TD nejsou role.** Hutchinson (WR2, 76–82 % snapů) měl 3 TD v řadě a bez nich ~3 b. z útoku; týden 11 dal 1,3 b. Kontrola: `TD_DEPENDENT` = TD tvoří ≥ 45 % bodů z útoku (bez returnů!) a útok bez TD < 6 b./zápas.
- **U returnera snapy v útoku nic neznamenají.** Turpin byl odmítnut kvůli 17 % snapů, dal 23,5 b. (5 KR + 2 PR + TD). Rozhoduje počet returnů v posledních zápasech; první zápas po absenci (`BACK_FROM_ABSENCE`) málo vypovídá.
- **Deklarovaná vs. reálná role** se kontroluje vždy (`ROLE_MISMATCH`, `RETURN_ROLE_LOST`, `RETURN_ROLE_UNDECLARED`, `TARGETS_FALLING`) a u vyrovnaných voleb rozhoduje floor/median posledních 6 zápasů a xFP, ne samotná ESPN projekce.

### 11.4 Nástroje (2026-11-25)
- `support_role_check.py` (+ `support_role_check_loader.py`): deklarovaná role (depth_chart_current) proti realitě posledních 3 zápasů (snapy, target share, WOPR, podíl běhů RB týmu, kick/punt returny z play-by-play a podíl na returnech týmu), tvar bodů posledních 4 zápasů (TD podíl z útoku, útok bez TD, podíl returnů), rozpětí 6 zápasů, **xFP** (příležitosti × ligově průměrná efektivita × body naší ligy), flagy + český verdikt. Prahy v `get_role_check_thresholds()`; zpětný test na týden 11 (jen data před týdnem) označí Hutchinsona `TD_DEPENDENT` a Turpina `RETURNER, BACK_FROM_ABSENCE`.
- `support_league_table.py`: skutečná tabulka (ověřeno proti ESPN 25. 11. — všech 10 týmů sedí), hranice top 5 po týdnech, cílová hranice.
- `support_recommendation_review.py` + vstup `claude_recommendations_w_NN.csv`: kontrola, jestli Claudovo doporučení sestavy obstálo (doporučená vs. skutečná vs. nejlepší sestava, pravděpodobná příčina chyby z flagů PŘED týdnem). Týden 11 zpětně: 4 chyby, ztráta 29,6 b. proti optimu.
- Napojení: `A_week_focus` (sloupce role na Focus + listy Role_Check, Cíl týdne, Tabulka, Top5_hranice, Legenda_role), `A_free_agent_analysis` (list Role_Check, sloupce role v Doporučení/Volní hráči/Naše soupiska), `A_week_review` (Tabulka, Top5_hranice, Doporučení_kontrola, Doporučení_souhrn, body do tabulky v Teams).

### 11.5 Týdenní proces
1. Po MNF: `run_refresh_all.py --auto-approve-soft-intel` (> 10 min, pouštět na pozadí).
2. `run_analyze_week_review.py --week N` → doplnit `post_mortem` do `claude_recommendations_w_NN.csv` → pustit znovu do souboru s příponou.
3. `run_analyze_free_agents.py`, `run_analyze_players_summary.py all`, `run_analyze_week_focus.py --week N+1`; zkontrolovat depth chart teď / −1 týden / −2 týdny a skutečné returny.
4. Doporučení sestavy a tahů napsat do `claude_recommendations_w_NN+1.csv` hned při doporučení (START/BENCH + důvod).
5. Před prvním výkopem: rozhodnout hráče čt/pá/so zápasů; před nedělí znovu refresh (zranění, neaktivní).
6. Komunikace s uživatelem česky, tabulky v konzoli; reporty nikdy nepřepisovat (nová verze = přípona).

### 11.6 Evidované chyby doporučení (ať se neopakují)
| týden | chyba | dopad | poučení |
|---|---|---|---|
| 9 | Thomas místo Hutchinsona | −1,6 b. | — |
| 10 | Puka označen za bye, ve skutečnosti zraněn (IR, návrat pol. prosince) | — | status ověřovat v injury_log, ne odhadovat |
| 10 | Bears D/ST „lepší než Bengals“ v týdnu 14 | opraveno na ≈ stejné | D/ST podle skutečného průměru, ne projekce |
| 11 | Hutchinson (TD výkyv) místo Turpina (returner po absenci), Gordon místo Tyuse | −29,6 b. proti optimu, prohra 0–2 (o 0,8 b. pod top 5) | §11.3; flagy TD_DEPENDENT / RETURNER |
| 11 | tabulka spočítaná jen z výsledků zápasů („8–3, 2. místo“) | špatné priority | §11.1, `support_league_table.py` |
| 11–14 | Puka „návrat v polovině prosince“, ve skutečnosti od 22. 11. konec sezóny (operace MCL) | blokovaný IR slot, špatné plánování play-off | §11.2 oprava injury pipeline; u IR hráčů ověřovat i athlete endpoint / web |
| 13 | doporučení z úterý nepočítalo s pozdějšími zraněními (Dike IR v sobotu, Turpin OUT) | doporučená sestava 80,7 vs. skutečná 95,7 | zdraví kontrolovat znovu v sobotu/neděli |

---

## 12. Rychlý start

```bash
cd season_tools
"C:\Users\FFUK\anaconda3\envs\my_python\python.exe" -m unittest discover -p "test_*.py"
python run_refresh_all.py --auto-approve-soft-intel
python run_analyze_player_scoring.py
python run_analyze_waiver_candidates.py
python run_analyze_week_review.py --week 1
```

Zkontrolujte, že žádný `.xlsx` není otevřený v Excelu, než spustíte cokoliv, co zapisuje.

---

*Nahrazuje `FANTASY_2026_LIVE_DRAFT_v2.1.md`, `FANTASY_2026_SEASON_HANDOVER.md`, `SEASON_TOOLS_HANDOVER.md` — přesunuty do `archive_dev_history/` pro detail, co sem záměrně nešel.*

