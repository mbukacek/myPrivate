# Fantasy Football 2026 — Live Draft **v2.1** (produkční)

**Liga:** ESPN 725845 · 10 týmů · snake · 15 kol · 60 s/pick · non-PPR · 6pt passing TD · −1/sack · bez povinného TE
**Draft slot:** 5
**Datum dokumentu:** 31. 8. 2026
**Účel:** handover. Popisuje stav, architekturu, toolchain, ověření, nalezené chyby a otevřené úkoly tak, aby v tom mohla pokračovat jiná session bez znalosti předchozí konverzace.

---

## 0. Soubory a jejich role

### Dodávané / produkční

| soubor | role |
|---|---|
| `fantasy_2026_live_draft_v2.1.xlsx` | **produkční sešit.** Jediné, co se používá při draftu. |
| `FANTASY_2026_LIVE_DRAFT_v2.1.md` | tento dokument |

### Toolchain (generuje sešit)

| soubor | role |
|---|---|
| `build.py` | **generátor celého sešitu.** Sešit je výstup, ne zdroj. |
| `stats_extract.py` | čte JSON enginu, počítá Core / threshold / rozklad, drží ALIAS tabulku jmen |
| `verify.py` | nezávislá kontrola — Python model proti přepočítanému Excelu |

### Vstupy (read-only)

| soubor | co z něj bere |
|---|---|
| `fantasy_2026_inputs_v031.json` | raw statistiky 300 ofenzivních hráčů, threshold model (CV), long-TD/fumble/return priory, `dst_2025` s komponentami, kickeři |
| `fantasy_2026_live_draft_v034_namefix.xlsx` | ID, jméno, pozice, tým, ESPN rank, Pos rank, Source, Quality, **eligibility příznaky** (viz TODO C1) |
| `old_board.xlsx` | druhá nezávislá kontrola Core pro 165 hráčů s plnou Clay projekcí |
| `fantasy_2026_engine_v031.py` + `fantasy_2026_draft_tracker_v031.py` | referenční implementace; 15 unit testů běží zeleně a slouží jako oracle |

> **KRITICKÉ:** sešit je **generovaný**. Ruční editace .xlsx se při dalším `python3 build.py` ztratí. Změny se dělají v `build.py`.
> Výjimka: **vstupní buňky** (žlutě orámované) jsou určené k ruční editaci během draftu a build je resetuje na výchozí hodnoty.

---

## 1. Stav

Hotové a ověřené:

- celý dashboard pro live draft (5 kategorií, top pool, roster, run detektor, tier cliff)
- CTP pipeline jako **viditelný vzorec** od raw statistik po finální hodnotu
- 332 z 364 hráčů má rozklad hodnoty spočítaný v listu (300 offense + 32 D/ST); 32 kickerů se řadí podle ranku, CTP nemají
- threshold model přenesený z Python enginu do listu (`LOGNORMDIST`)
- 26 510 vzorců, recalc bez jediné chyby
- 9 verifikačních scénářů draftu, 0 rozdílů proti nezávislému Python modelu

Neimplementované (viz §9): pravděpodobnostní survival, replacement normalizace DROPu, reálné ADP, kalibrace σ.

---

## 2. Architektura sešitu

Pět listů. Tok dat: `player_stats_2025` → `PLAYER MASTER` → `LOGIC` → `LIVE DRAFT`, a zpět `LIVE DRAFT` (zadané picky) → `PLAYER MASTER` (dostupnost).

### 2.1 LIVE DRAFT — jediná obrazovka pro draft

Řádky:

| řádky | obsah |
|---|---|
| 1 | titul |
| 2–9 | **vlevo** (A–G) stavový blok · **vpravo** (H–AN) karty kategorií |
| 10 | detektor position runu (C10:F10) |
| 13 | hlavičky tabulek |
| 14–163 | **draft log** (A–F) |
| 14–276 | **panely** dostupných hráčů (H–AN) |
| 278–279 | poznámka |

Levý stavový blok (popisek přes A:B nebo D:F, hodnota v C nebo G):

```
Draft slot [C2 vstup]      Current owner
Current pick               Decision horizon
Round                      Survival cut
Next own pick              Input errors
Following pick             Best D/ST
Picks until turn           Best K
My picks                   Roster CTP
Roster left                Survival cushion [G9 vstup]
Run (10 picků)  RB · WR · QB · TE
```

Karta kategorie (3 + 2 + 1 + 4 řádky):

```
řádek 2   název kategorie (QB / RB / WR / WR/TE / FLEX)
řádek 3   Filled x / y                      ← Need = y − x, samostatný řádek už není
řádek 4   Top: <hráč>  ·  zlom za N (−X)
řádek 5   MAX NOW | NEXT MAX* | DROP        (popisky)
řádek 6   hodnoty
řádek 7   MOJI HRÁČI · n                    (pruh)
řádky 8–11  moji hráči v kategorii: jméno · kolo · CTP · ESPN nPPR (top 4 podle CTP)
```

Panely: 5 kategorií po 6 sloupcích, oddělené tenkými tmavými sloupci (šířka 1,3).

| kategorie | první sloupec | délka poolu |
|---|---|---|
| QB | H (9) | 37 |
| RB | N (16) | 96 |
| WR | U (23) | 119 |
| WR/TE | AB (30) | 167 |
| FLEX | AI (37) | 263 |

Oddělovače: sloupce 8, 15, 22, 29, 36.
Sloupce panelu: `Player · # · Tm · CTP · ESPN nPPR · Market · Value`.
Fyzicky má každý panel 263 řádků (nejdelší pool); za koncem vlastního poolu je prázdno.

Skryté helpery (od sloupce 43 dál): indexy řádků panelů, delty CTP pro cliff, index mého picku, pozice v rosteru.

Podmíněné formátování draft logu, v tomto pořadí (rozhoduje první, které sedí):

1. `$A14=LOGIC!$B$3` → aktuální pick, jantarově
2. `$D14="ME"` → už zadaný můj pick, sytě modře
3. snake vzorec = `$C$2` → **i budoucí** moje picky, světle modře
4. `$D14="OTHER"` → cizí pick, šedě

### 2.2 PLAYER MASTER — 364 hráčů, řádky 4–367

Pás v řádku 2 dělí sloupce podle typu, hlavičky v řádku 3.

| pás | sloupce | obsah |
|---|---|---|
| IDENTITA HRÁČE | A–D | ID, Player, Pos, Tm |
| **NAŠE OCENĚNÍ — CTP PIPELINE** | E–M | Core 26, Thr bonus, Mat bonus, CTP Base, Δ Tým %, Δ SoS 1-7 %, Δ Usage %, Δ Ruční, CTP |
| TRH — STAŽENO Z ESPN | N–R | ESPN nonPPR, Rank, Pos Rank, Source, Quality |
| ZAŘAZENÍ DO SKUPIN | S–Y | QB, RB, WR, WR/TE, FLEX, D/ST, K (0/1) |
| LIVE | Z | Avail |
| ŘADICÍ SCORE | AA–AG | Sc QB … Sc K |
| SURVIVAL SCORE | AH–AL | Nx QB … Nx FLEX |
| MARKET GAP | AM–AO | CTP Pos, Gap, Value |
| MŮJ ROSTER | AP–AU | Můj, Mj QB … Mj FLEX |

Vstupní buňky: **I, J, K, L** (korekce CTP), výchozí 0, žlutě, nenulová hodnota se obarví.

Klíčové vzorce (řádek `r`):

```
Avail    =COUNTIF('LIVE DRAFT'!$C$14:$C$163;$B{r})=0
Sc <kat> =IF(AND($Z{r};<příznak>=1;$M{r}<>"");$M{r}-$A{r}/1000000000;"")
Nx <kat> =IF(AND($Z{r};<příznak>=1;$M{r}<>"";LOGIC!$B$14<>"";
              IF($O{r}="";TRUE;$O{r}>=LOGIC!$B$14));$M{r}-$A{r}/1000000000;"")
CTP Pos  =IF($M{r}="";"";SUMPRODUCT(($C$4:$C$367=$C{r})*($M$4:$M$367>$M{r}))+1)
Gap      =IF(OR($P{r}="";$AM{r}="");"";$P{r}-$AM{r})
Můj      =COUNTIFS('LIVE DRAFT'!$C$14:$C$163;$B{r};'LIVE DRAFT'!$D$14:$D$163;"ME")>0
```

**Tie-break:** `−ID/1e9`. Při shodě zaokrouhleného CTP vyhraje **nižší ID**, tedy lepší ESPN rank. Bez toho by `MATCH` mohl trefit špatný řádek.

### 2.3 LOGIC — pomocné výpočty

| buňka | význam |
|---|---|
| B2 | Draft slot ← `'LIVE DRAFT'!$C$2` |
| B3 | Current pick = `COUNTIF(B14:B163;"<>")+1` |
| B4 | Round |
| B5 | Current owner slot |
| B6 | Next own pick |
| B7 | Following own pick — **strop na 15. kole**, pak prázdno |
| B8 | Decision horizon = `IF(B5=B2; IF(B7="";B6;B7); B6)` |
| B9 | Survival cushion ← `'LIVE DRAFT'!$G$9` |
| B10 | Picks until turn |
| B11 | My picks · B12 Roster left · B13 Input errors |
| **B14** | **Survival cut** = `IF(OR(B8="";B9="");"";B8+B9)` |
| B15–B20 | počty QB/RB/WR/TE/DST/K v mém rosteru |
| B21 | Skill count · B22 WR/TE filled · B23 FLEX filled |
| B24 | **Cliff sensitivity** (vstup, výchozí 2,5) |
| B25 | Roster CTP |

Slot tabulka, řádky 27–33 (QB, RB, WR, WR/TE, FLEX, D/ST, K):

| sloupec | význam |
|---|---|
| B / C | Filled / Need |
| D | Top available |
| G / H / I | MAX NOW / NEXT MAX / DROP |
| J / K / L | Cliff práh / index / velikost propadu |

### 2.4 player_stats_2025 — 332 řádků (17–348)

> **Název je zavádějící a je podle zadání.** Obsahem NEJSOU statistiky sezóny 2025, ale ESPN Mike Clay **projekce na 2026** (snapshot 2026-08-26), modelové odhady pro deep tail a team-level model obran. Varování je i v řádku 2 listu. Pokud se sem někdy dostanou skutečná data 2025 (nflverse), je potřeba to rozdělit na dva listy.

Konstantové bloky v hlavičce:

- **B4:C13** konstanty scoringu ligy — jediný zdroj pro `Core 26`
- **E4:H9** koeficienty variace (CV) pro lognormální threshold model, po pozicích

Pásy a sloupce:

| pás | sloupce | obsah |
|---|---|---|
| IDENTITA | A–F | ID, Player, Player (engine), Pos, Tm, Quality |
| REFERENCE ESPN | G–J | Proj Pos Rk, ESPN pub., **ESPN nonPPR**, G |
| PASSING | K–P | Pass Att, Comp, Pass Yds, Pass TD, INT, Sacks |
| RUSHING | Q–S | Rush Att, Rush Yds, Rush TD |
| RECEIVING | T–W | Targets, Rec, Rec Yds, Rec TD |
| D/ST MODEL | X–AA | DST counting, DST return, DST PA band, DST YA band |
| CV | AB–AD | CV pass, CV rush, CV rec |
| THRESHOLD HRY — vzorec | AE–AK | n 300+, n 400+, n 100+ ru, n 200+ ru, n 100+ re, n 200+ re, **Thr bonus** |
| PRIORY — data z enginu | AL–AO | Long TD, Fumble, Return, **Mat bonus** |
| CTP BASE | AP–AQ | **Core 26**, **CTP Base** |
| KONTROLA | AR–AS | Base (engine), **Δ** |

`Quality`: `FULL_ESPN_CLAY` 165 · `TAIL_ESTIMATE` 135 (oranžově) · `DST_CUSTOM_MODEL` 32 (zeleně).

**Sloupec Δ je trvalá pojistka.** Musí být nula na všech 332 řádcích; nenulová hodnota se obarví červeně. Je to rozdíl mezi tím, co spočítá list, a tím, co spočítal engine.

### 2.5 NOTES

Legenda vstupních buněk, definice všech pojmů, popis pipeline, seznam použitých funkcí. Aktualizuje se v `build.py`, sekce `NOTES = [...]`.

---

## 3. CTP pipeline — jak vzniká hodnota hráče

```
raw statistiky                                    [player_stats_2025, K–W]
        ↓  × konstanty scoringu ligy (B4:C13)
Core 26                                           [AP, VZOREC]
        +
Thr bonus  = threshold hry, lognormální model     [AK, VZOREC]
        +
Mat bonus  = long-TD priory + fumbles + returny   [AO, DATA z enginu]
        =
CTP Base                                          [AQ → PLAYER MASTER H]
        ↓  × (1 + Δ Tým + Δ SoS + Δ Usage) + Δ Ruční     [vstupní buňky I–L]
CTP  = ROUND(…; 1)                                [PLAYER MASTER M]
        ↓
všechno ostatní v sešitě
```

### Core 26

```
Core = PassYds×0,05 + PassTD×6 + INT×(−2) + Sacks×(−1)
     + RushYds×0,1 + RushTD×6 + RecYds×0,1 + RecTD×6 + Rec×0
```

Unijní vzorec pro všechny pozice — chybějící statistika je prázdná buňka a v Excelu se násobí jako nula. **Ověřeno, že žádný skill hráč nemá pass statistiky a žádný QB receiving**, takže unijní vzorec nemůže nic přepočítat dvakrát.

U D/ST místo toho: `Core = DST counting + DST return + DST PA band + DST YA band`.

### Thr bonus (threshold hry)

Bonusy ligy: +1 za 300–399 passing yardů v zápase, +2 za 400+; +1 za 100–199 rush/rec yardů, +2 za 200+.
Sezónní projekce ale počty takových her neobsahuje, takže se modelují lognormálně:

```
mean = totalYards / games
s²   = LN(1 + CV²)
P(X ≥ threshold) = 1 − LOGNORMDIST(threshold; LN(mean) − s²/2; SQRT(s²))
n(threshold)     = games × P(X ≥ threshold)

Thr = MAX(0; n300−n400) + 2×n400
    + MAX(0; n100ru−n200ru) + 2×n200ru
    + MAX(0; n100re−n200re) + 2×n200re
```

CV podle pozice (kalibrováno v enginu na počty her ze sezóny 2025):

| pos | CV pass | CV rush | CV rec |
|---|---|---|---|
| QB | 0,37 | 1,50 | 1,20 |
| RB | — | 0,52 | 0,60 |
| WR | — | 1,20 | 0,72 |
| TE | — | 1,20 | 1,30 |

`LOGNORMDIST` je funkce z Excelu 2007, nepotřebuje `_xlfn.` prefix a je i v LibreOffice a Google Sheets.
Guardy: pro nulové yardy nebo nesprávnou pozici vrací 0 **před** vyhodnocením `LN()`, takže nikdy nenastane `#NUM!`.

**Přenesení tohoto modelu do listu je hlavní přínos verze 2.x.** Znamená to, že změna raw statistiky se propíše nejen do lineárního Core, ale i do pravděpodobnosti velkých her. Ověřeno: +500 pass yardů Josh Allenovi zvedne CTP Base o **27,43** bodu = 25,0 (Core) + 2,43 (threshold).

### Mat bonus (co zůstalo v datech)

Long-TD priory (40+/50+), fumbles, individual return yards. Engine sám píše, že z agregovaných sezónních projekcí nejsou identifikovatelné. **Z celkových 654 bonusových bodů je 426 ve Thr (vzorec) a 228 v Mat (data).**

Důsledek: když upravíš raw statistiku, `Mat bonus` se **nepřepočítá**. Pro velké změny objemu ho uprav ručně nebo použij `Δ Ruční`.

### Korekční vstupy

| sloupec | typ | k čemu |
|---|---|---|
| `Δ Tým %` | procenta | efekt změny týmu |
| `Δ SoS 1-7 %` | procenta | obtížnost soupeřů v prvních 7 kolech |
| `Δ Usage %` | procenta | trend vytížení, konkurence v kabině |
| `Δ Ruční` | body | cokoli, co model nezachytí |

Výchozí 0 → `CTP = CTP Base`. Tím je zaručeno, že produkční chování je identické s enginem.

### Zaokrouhlení

`CTP` se zaokrouhluje na 1 desetinné místo **záměrně**. Rozdíly pod 0,1 bodu jsou šum modelu; při shodě rozhodne tie-break, tedy lepší ESPN rank. Po zaokrouhlení vznikla jediná shoda v celém RB poolu.

---

## 4. Rozhodovací vrstva

| pojem | definice | pozor |
|---|---|---|
| **MAX NOW** | nejvyšší CTP dostupný v kategorii teď | — |
| **NEXT MAX** | nejvyšší CTP mezi hráči, kteří podle ranku přežijí do `Survival cut` | **tvrdý řez, viz §8.1** |
| **Survival cut** | `Decision horizon + Survival cushion` | po posledním picku prázdné |
| **DROP** | `MAX NOW − NEXT MAX` | prázdné, když je některý pool prázdný |
| **Zlom za N** | kolik hráčů v prvních 20 řádcích panelu zbývá do mezery větší než `B24 ×` průměrná kladná mezera | počítá se **jen z prvních 20**, ne z celého poolu |
| **Run (10 picků)** | kolik z posledních 10 picků padlo na danou pozici | 5+ = běží run, survival je optimistický |
| **Value** | náš poziční rank podle CTP proti pozičnímu ranku ESPN | UNDER = trh podceňuje o 8+ míst |
| **MOJI HRÁČI** | mé picky eligible pro kategorii, top 4 podle CTP | hráč se záměrně objeví ve všech kategoriích, kam patří (§16 metodiky) |

Cliff se **musí** počítat jen z prvních 20 řádků. Kdyby se počítal z celého poolu, plochý tail stlačí průměrnou mezeru a zlom se bude hlásit pořád.

---

## 5. Toolchain

### Vygenerovat sešit

```bash
python3 build.py
python3 /mnt/skills/public/xlsx/scripts/recalc.py fantasy_2026_live_draft_v2.1.xlsx 550
```

`build.py` vypíše kontrolu rozkladu proti enginu a počet sloupců. `recalc.py` musí vrátit `"status": "success"` a `"total_errors": 0`.

> openpyxl zapisuje vzorce **bez** hodnot. Bez `recalc.py` je sešit pro cokoli, co čte cached hodnoty, prázdný.

### Ověřit

```bash
python3 verify.py
```

Musí skončit `CELKEM ROZDÍLŮ: 0`.

### Referenční engine jako oracle

```bash
python3 -m unittest test_engine -v     # 15 testů, musí být zeleně
```

### Kde se co mění

| změna | místo |
|---|---|
| layout, vzorce, formátování, NOTES | `build.py` |
| rozklad CTP, threshold model, ALIAS jmen | `stats_extract.py` |
| nový kontrolní scénář | `verify.py` |
| aktualizace projekcí | nový `fantasy_2026_inputs_v031.json`, pak rebuild |

### Konvence, které se vyplatilo držet

1. **Mapy sloupců na jednom místě.** `C` (PLAYER MASTER), `SC`/`ST_ORDER` (statistiky), `PANELS`/`SLOTS` (LIVE DRAFT) jsou definované jednou a všechno se z nich odvozuje. Dvakrát se stalo, že natvrdo psané písmeno sloupce se rozešlo s realitou a rozbilo výpočet.
2. **Při textových náhradách v `build.py` vždy `assert s.count(old)==1`.** Tichá neúspěšná náhrada už jednou vyrobila chybu, která se projevila až za dva kroky.
3. **Po každé změně layoutu spustit `verify.py`.** Zachytil postupně tři regrese, které recalc neviděl.

---

## 6. Verifikace

`verify.py` postaví nezávislý Python model, do kopie sešitu zapíše picky, nechá přepočítat LibreOffice a porovná. Kontroluje:

- `LOGIC` — pick, round, owner slot, next / following own pick, decision horizon
- `CTP Base` proti nezávislému Python výpočtu (list: `LOGNORMDIST`, Python: `erf`)
- `Core` a `Thr bonus` na PLAYER MASTER proti listu statistik
- `ESPN nonPPR` proti analytické definici (u QB publikované, u skill publikované − recepce, u tailu prázdno)
- `MAX NOW` / `NEXT MAX` / `DROP` pro všech 5 kategorií
- **celý pool každého panelu** plus tři řádky za jeho koncem (musí být prázdné)
- prázdnost `ESPN nonPPR` a `Market` tam, kde data nejsou (a explicitně, že tam **není nula**)
- `MOJI HRÁČI` — počet v pruhu, jména, kolo, CTP, prázdnost zbylých slotů
- tier cliff — práh i index
- kickeři nesmí mít `CTP Base` ani `CTP`

Scénáře: prázdný draft · 20 picků jmény · 47 picků mix ID a jmen · 110 picků · 145 picků (kolo 15) · 150 picků (konec) · cushion 0 · korekce CTP −12 % / +25 b · editace raw statistiky +500 pass yds.

**Výsledek v2.1: 26 510 vzorců, 0 chyb v recalcu, 9/9 scénářů bez rozdílu.**

Přesnost napříč všemi 300 ofenzivními hráči a šesti threshold počty: max odchylka Excel vs Python **5,1 × 10⁻¹³** (hranice double).

---

## 7. Nalezené a opravené chyby

Chronologicky. Uvedeny včetně příčiny, protože několik z nich je systémových a mohou se vrátit.

### Zděděné z původního sešitu

| # | chyba | příčina a dopad |
|---|---|---|
| 1 | `#NAME?` v celém sešitě | `AGGREGATE` je Excel 2010+, **není v LibreOffice ani Google Sheets**. Bylo jich 519 a nesly celý řadicí engine. Nahrazeno `LARGE` — `AGGREGATE(14;6;X;k)` je funkčně totožné s `LARGE(X;k)`, protože rozsahy nemohou obsahovat chyby (volba 6 byla zbytečná). |
| 2 | `Market` a `Off.Pts` zobrazovaly **0 místo prázdna** | `INDEX` na prázdnou buňku vrací 0. 135 hráčů nemá Off.Pts, 40 nemá rank. Horší než kosmetika: podmíněné formátování bralo 0 jako platný rank a **obarvilo hráče bez ranku červeně jako „utečou hned"**. Ve 13.–15. kole tak svítilo 15–18 z 20 řádků WR panelu. |
| 3 | `Input errors` počítalo každý QB, RB, WR a TE | `COUNTIF(rozsah;"??")` — **`?` je v COUNTIF zástupný znak**, vzor `??` matchuje každý dvouznakový řetězec. Na testu se 4 picky, 1 překlepem a 1 duplicitou hlásila v0.34 pět chyb místo dvou. Opraveno escapováním na `"~?~?"`. |
| 4 | `Following own pick` bez stropu | Od picku 146 vracelo 156, tedy neexistující pick. Survival test `rank ≥ 156` vyhodil skoro všechny a CF obarvilo celý board červeně. |
| 5 | prázdný NEXT MAX pool → `DROP` = celé MAX NOW | Fallback `IF(COUNT(…)=0;0;…)` u prázdného poolu dělal z DROPu 327 bodů. |
| 6 | definice tabulky vs hlavičky | 12 z 30 sloupců mělo v `table1.xml` zastaralé názvy (`Rank QB` místo `Score QB`). Excel to hlásí jako poškozený obsah a soubor „opraví" přepsáním hlaviček. |
| 7 | tie-break směrem k horšímu hráči | `+ID/1e9` dávalo při shodě CTP přednost vyššímu ID. Změněno na `−ID/1e9`. |
| 8 | validace draft slotu byla atrapa | Prázdná definice, nic nebránilo napsat 0 nebo 11 a rozsypat snake matematiku. |

### Zavedené během práce a zachycené verifikací

| # | chyba | jak se projevila |
|---|---|---|
| 9 | prázdný horizont v aritmetice | Jakmile survival test začal počítat `horizon + cushion`, po picku 150 se sčítalo prázdno s číslem → 1 640 buněk `#VALUE!`. Vyřešeno buňkou `Survival cut`, která hraniční stav ošetří jednou. |
| 10 | tichá neúspěšná textová náhrada | Patch neodpovídal odsazením, `str.replace` selhal bez chyby a `Survival cushion` dál ukazoval na buňku, kde byl po přeskládání layoutu text. Od té doby `assert s.count(old)==1`. |
| 11 | přesunutý draft slot | Po přeskládání levého bloku zůstaly tři odkazy na starou buňku a sešit počítal se slotem 0. |
| 12 | kolize sloupců helperů | Cliff v `LOGIC` odkazoval na `AR:AV`, kam se mezitím přesunul roster. Všechny karty hlásily „bez zlomu". Vyřešeno odvozením sloupců z `PANELS`. |
| 13 | `CTP Base` = 0 u kickerů | `IF(Core="";BaseImp;…)` s prázdným BaseImp vrací 0. Doplněn guard na obojí prázdné. |
| 14 | zastaralé očekávání v testu | Po přenesení threshold modelu dal test +500 pass yds hodnotu 27,43, ne 25. **Chyba byla v testu, ne v sešitě** — a byl to důkaz, že nová funkčnost žije. |

---

## 8. Analýzy, které se nesmí zapomenout

### 8.1 NEXT MAX je rozbité — případ Josh Allen

Tři nezávislé vady tvrdého řezu. **První dvě jsou vážné.**

**Cushion není regulátor, je to přepínač.** Na picku 35 s horizontem 36:

| cushion | survival cut | NEXT MAX | DROP |
|---|---|---|---|
| 0 | 36 | 431,5 (Allen) | **0,0** |
| 6 | 42 | 383,5 (Stafford) | **48,0** |
| 12 | 48 | 383,5 | 48,0 |
| 20 | 56 | 383,5 | 48,0 |

Mezi rankem 37 a 85 není jediný QB (Allen 36, Stafford 86), takže každý řez v té padesátipickové mezeře dá stejnou odpověď. DROP skočí z 0 na 48 a dál se nehne.

**Tvrdý řez ignoruje vzdálenost k horizontu.** Na picku 35 je další pick 36 — Allen musí přežít **jeden pick**. Model na něj pouští celý dvanáctipickový cushion. Pravděpodobnostní verze dá:

| σ | P(přežije 1 pick) | E[NEXT MAX] | DROP |
|---|---|---|---|
| 6 | 0,92 | 427,8 | 3,7 |
| 8 | 0,94 | 428,7 | 2,8 |
| 12 | 0,96 | 429,6 | 1,9 |

Skutečná cena čekání jsou **~3 body, ne 48** — přestřel o víc než řád.

**Body nejsou srovnatelné napříč pozicemi.** Replacement QB12 / RB30 / WR30:

| | CTP | VOR | Δ na dalšího | Δ jako % VOR |
|---|---|---|---|---|
| QB1 Josh Allen | 431,5 | 85,1 | 48,0 | **56 %** |
| RB1 Jahmyr Gibbs | 300,3 | 145,3 | 20,1 | 14 % |
| WR1 Puka Nacua | 241,3 | 110,0 | 16,7 | 15 % |

Allen má **nejvyšší CTP na boardu, ale nejnižší VOR z těch tří**. Syrový bodový DROP tady ukazuje správným směrem z nesprávného důvodu.

**Náprava:** viz §9, body A1–A3. Engine už má spočítané replacement levely (`replacement`: QB12, RB36, WR46, TE proti WR baseline) a funkci `build_board()`, která VOR počítá — není potřeba to vymýšlet, jen přenést.

### 8.2 ESPN publikované body míchaly PPR a non-PPR

Původní sloupec `Off.Pts` bral publikované ESPN projekce, ale **zdroj míchá dva scoringy podle pozice**: hlavička ve starém boardu je u QB `ESPN FF Pt`, u RB/WR/TE `ESPN PPR FF Pt`.

Rozklad delty proti našemu Core, analyticky odvozený a ověřený na všech 300 hráčích s **max chybou 0,00**:

| pozice | medián Δ (před) | analytická predikce |
|---|---|---|
| QB | +45,6 | `0,01×PassYds + 2×PassTD − Sacks` |
| RB | −15,7 | `−Recepce` |
| WR | −48,5 | `−Recepce` |
| TE | −41,4 | `−Recepce` |

`|Δ + recepce|` u skill pozic: medián 0,62, max 5,80. Není to korelace, je to identita.

Na dashboardu tak vedle sebe stálo číslo, které u WR nadhodnocovalo o ~48 a u QB podhodnocovalo o ~45 — **93 bodů rozpětí čistého artefaktu scoringu**.

**Opraveno:** sloupec přejmenován na `ESPN nonPPR` a u skill pozic se odečítá počet recepcí. Po opravě:

| pozice | medián Δ (po) |
|---|---|
| QB | **+53,8** ← reálný efekt naší ligy |
| RB | +0,6 |
| WR | +0,2 |
| TE | −0,3 |

U skill pozic zbylo zaokrouhlení, u QB reálný signál. Sloupec je teď použitelný napříč pozicemi a říká, o kolik náš scoring hráče přeceňuje proti ESPN defaultu.

Zbytkový nález: **u QB je publikované číslo o medián −5,6 bodu nižší** než rekonstrukce ESPN pravidel. Velikost odpovídá ztraceným fumblům, které ESPN default trestá −2 a rekonstrukce je neobsahuje. Neověřeno.

### 8.3 D/ST hodnota je ze 70 % return yardy

Dřívější podezření, že D/ST CTP 252–313 je konstantní offset v modelu, **bylo mylné**. Rozklad na komponenty to ukázal:

```
49ers D/ST:  counting 74,7 + return 183,9 + PA band 3,7 + YA band −10,4 = 252,0
```

**Return points tvoří medián 70 % D/ST hodnoty** (rozsah 60–85 %). Liga dává 0,1 bodu za každý return yard, kickoff i punt; top tým nasbírá ~1500 KR + ~280 PR yardů = ~178 bodů jen za returny. §2.2 metodiky to tvrdí přímo, tenhle rozklad to poprvé ukazuje číselně.

Důsledek: **D/ST CTP je na stejné škále jako ofenziva zcela legitimně** a nejlepší obrana (313) projektuje víc bodů než nejlepší RB (300) i WR (241).

Neznamená to brát obranu ve druhém kole. Rozpětí přes všech 32 obran je jen 61 bodů, takže VOR nejlepší obrany je ~30–40 bodů proti 145 u RB1. Což je znovu argument pro §9/A3.

### 8.4 Kompatibilita nebyla nikdy problém Excelu

Původní metodika zakazovala `FILTER`, `SORTBY`, `LET`, `TAKE`, `CHOOSECOLS`, protože v0.32 hlásila `#NAME?`. Uživatel má ale **Excel 365**, který je všechny umí.

Skutečná příčina byla v generátoru: moderní funkce se musí do xlsx zapsat pod interním jménem (`_xlfn.LET`, `_xlfn._xlws.FILTER`, `_xlfn.CHOOSECOLS`, parametry `LET` navíc `_xlpm.`). Zapsané holé je Excel nepozná. Ověřeno, že v0.34 neobsahovala ani jeden takový prefix.

**Přesto v2.1 dynamická pole nepoužívá** — rozhodnutí padlo dva dny před ostrým draftem a přepis řadicího enginu byl vyhodnocen jako větší riziko než přínos. Sešit tak funguje i v LibreOffice a Google Sheets. Použité funkce (všechny Excel 2007-era, bez prefixu):

```
AND · COUNT · COUNTIF · COUNTIFS · IF · INDEX · INT · ISNUMBER · LARGE
LN · LOGNORMDIST · MATCH · MAX · MIN · MOD · OR · ROUND · SQRT · SUM
SUMPRODUCT · TEXT · TRUE
```

**Pro v3 je přepis na `LET`/`SORT`/`FILTER` reálná a doporučená cesta** — jen musí generátor psát prefixy.

---

## 9. Otevřené TODO

### A. Rozhodovací vrstva (největší analytický přínos)

**A1 — pravděpodobnostní survival.** Nahradit tvrdý řez podmíněnou pravděpodobností:

```
S(x) = 1 / (1 + EXP((x − rank) / σ))
P(přežije z p do h) = S(h)/S(p) = (1 + EXP((p − rank)/σ)) / (1 + EXP((h − rank)/σ))
```

Podíl je klíčový: obsahuje vzdálenost k horizontu a sám se opraví u hráčů, kteří propadli (rank 20 volný na picku 60 dostane vysokou pravděpodobnost). Hráč bez ranku → 1.

**A2 — E[NEXT MAX] přes pořádkové statistiky.** Panel je už seřazený podle CTP, takže:

```
P(k je nejlepší přeživší) = pS(k) × Π (1 − pS(j))  pro j < k
E[NEXT MAX] = Σ CTP(k) × P(k je nejlepší) + zbytková hmota × CTP(poslední)
```

Běžící součin je jeden sloupec dolů panelem. **Past:** `SUMPRODUCT` spadne na textovém `""` — je potřeba numerický sloupec CTP, který místo prázdna vrací 0.

**A3 — replacement normalizace DROPu.** Přenést z enginu baseline (QB12 / RB36 / WR46 / TE proti WR46) a zobrazovat DROP i jako procento VOR nejlepšího hráče kategorie. Vážit počtem slotů: bod QB náskoku plní jeden slot, bod RB náskoku až čtyři (2 RB + 2 FLEX). Neodporuje §15 metodiky — CTP zůstává čisté, tohle je scarcity vrstva.

**A4 — jedno pressure číslo.** `Pressure = DROP × NeedWeight`, kde NeedWeight je 1 při Need>0, ~0,35 pod position max, jinak 0. **Pozor na překryv (§23):** WR je ve WR, WR/TE i FLEX, takže prostý max přes 5 kategorií ho počítá třikrát. FLEX a WR/TE započítat jen když Need RB i WR je nula.

**A5 — kalibrace σ.** Z draftů měřit rozdíl `skutečný pick − official rank`. Směrodatná odchylka je σ pro A1, medián je systematický posun pro `Survival cushion`. Zvlášť sledovat, kdy padají QB, TE a D/ST.

### B. Model hodnoty hráče

**B1 — port long-TD / fumble / return modelu do listu.** Zbývajících 228 bonusových bodů z `Mat bonus`. Engine má metodu (`long_td_prior`: shrinkovaný prior TD-share s clippingem efektivity), ale explicitně říká, že z agregovaných projekcí nejsou přesné počty identifikovatelné.

**B2 — skutečná data sezóny 2025.** `nflverse` pro game-level historii, rolling form, usage. Pak **rozdělit `player_stats_2025` na dva listy** — pozorování vs projekce — a název konečně bude odpovídat obsahu.

**B3 — naplnit korekční sloupce.** `Δ Tým %` a `Δ SoS 1-7 %` mají infrastrukturu, ale jsou nulové. Potřebují vlastní model (odchody/příchody, offensive line, coaching, rozpis prvních 7 kol).

**B4 — reálné ADP.** Nahradit ESPN default rank kombinací ESPN ADP, externího ADP a practice draftů.

### C. Technický dluh

**C1 — závislost na `v034_namefix.xlsx`.** Eligibility příznaky, ESPN rank, Pos rank, Source a Quality se berou ze staré verze sešitu. Ranky a Pos rank jsou přitom v JSONu (`offense_universe`: `market_rank`, `market_pos_rank`, `espn_rank`, `espn_pos_rank`, navíc `bye` a `auction`, které sešit vůbec nevyužívá). Příznaky jsou odvoditelné z `Pos`. Odstranit tuhle závislost a generovat všechno z JSONu.

**C2 — `bye` week se nikde nepoužívá.** JSON ho má pro ofenzivu i obrany. Při draftu je užitečný (kolize bye týdnů v rosteru).

**C3 — FLEX karta ukazuje jen top 4 z až 13 hráčů.** Počet je v pruhu, ale seznam se odřízne. Rozšíření na 6 řádků stojí dva řádky výšky hlavičky.

**C4 — přepis na dynamická pole.** Viz §8.4. 26 510 vzorců by se dalo zredukovat o řád.

**C5 — velikost a rychlost.** 520 kB, 26 510 vzorců. Přepočet v LibreOffice trvá desítky sekund, v Excelu výrazně méně, ale při 60 s na pick to je potřeba změřit na reálném stroji. Kdyby to bylo pomalé, zkrátit panely zpět na ~40 řádků je jednořádková změna (`R1` v `build.py`).

---

## 10. Známá omezení

1. **`Mat bonus` se nepřepočítává** při změně raw statistiky (§3).
2. **`player_stats_2025` neobsahuje statistiky 2025** navzdory názvu (§2.4).
3. **32 kickerů nemá CTP.** Řadí se podle `1000 − rank`, protože pro ně neexistuje bodová projekce.
4. **D/ST se řadí podle CTP, ale absolutní číslo je jen relativní ranking** (§11 metodiky) — a ze 70 % je to regresovaný objem return yardů (§8.3).
5. **135 z 300 ofenzivních hráčů je `TAIL_ESTIMATE`** — odhad z pozičního market ranku, ne projekce. `ESPN nonPPR` u nich zůstává prázdné záměrně.
6. **NEXT MAX a DROP jsou tvrdý řez** s vadami popsanými v §8.1. Do nápravy je čti jako pořadí, ne jako čísla.
7. **Cliff se počítá jen z prvních 20 řádků panelu**, i když panel zobrazuje celý pool.
8. **10 jmen se mezi zdroji liší příponou** (`James Cook` vs `James Cook III`, `Deebo Samuel` vs `Deebo Samuel Sr.` a dalších 8). Mapování je v `stats_extract.ALIAS`, každé ověřeno pozicí i týmem. Spojení mezi listy jde přes **ID**, ne jméno.
9. **Draft log předpokládá sekvenční zadávání.** `Current pick` je počet neprázdných buněk; mezera v zadávání dá špatný pick.

---

## 11. Rychlý start pro draft

1. Otevřít `fantasy_2026_live_draft_v2.1.xlsx`, list **LIVE DRAFT**.
2. `C2` = draft slot (1–10). `G9` = survival cushion (výchozí 12).
3. Po každém picku zapsat do `B14:B163` **ID hráče nebo celé jméno**. ID je vidět v panelu ve sloupci `# · Tm`.
4. Při vlastním picku (řádek svítí jantarově, `Current owner` = ME) čti z karet: `Filled`, `Top`, `zlom`, `MAX NOW`, `NEXT MAX`, `DROP`, `MOJI HRÁČI`. Vlevo `Run (10 picků)` — 5+ na pozici znamená běžící run.
5. Kontrola: `Input errors` musí být 0. `??` v `Poz` = nerozpoznané jméno, `?? ID` = neexistující ID, `DUP` v `Check` = duplicita.
6. Po draftu uložit sekvenci picků — je to vstup pro kalibraci σ (§9/A5).

---

*Dokument odpovídá stavu `fantasy_2026_live_draft_v2.1.xlsx`: 5 listů, 26 510 vzorců, 0 chyb v recalcu, 9/9 verifikačních scénářů bez rozdílu.*
