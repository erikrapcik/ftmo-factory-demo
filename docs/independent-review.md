# Independent review of change 0001

A read-only review of this repository by a separate model (Claude Code, role `reviewer`, which the harness lets write nothing outside review files), run on 1 December 2026 after change 0001 was merged. It was asked to check the product against the brief, the strength of the tests, the code, ways around the harness, the claims in my design document and the fit with the case study. The report is in Slovak, my working language; `docs/build-log.md` summarizes the findings and what I did about them in English.

---

# Recenzia orderguard: nálezy a verdikt

Dátum: 2026-12-01. Recenzent: nezávislá read-only session (rola `reviewer`), repozitár `/Users/erik/dev/orderguard-review`, HEAD `ef97c2f`.

Produkt robí presne to, čo brief ukazuje v príkladoch, ale má dve diery na okrajoch vstupu a harness sa dá obísť jedným povoleným príkazom. Nič som nemenil. Cestu obídenia som neodskúšal naživo, vyplýva z kódu a zo suchého behu `guard_bash`.

`check_all.py` je v tomto priečinku červený (`pytest` 828 passed, 1 failed; `integrity` FAILED). Obe zlyhania spôsobujú len dva nesledované recenzné vstupy (PDF a `design-document.md`), takže zelený stav na čistom checkoute som priamo nepotvrdil. Ostatné kroky sú OK.

## Nálezy podľa závažnosti

### Blocker

| # | Nález | Kde | Oprava |
|---|---|---|---|
| B1 | Agent sa vie stať ownerom. Rola je len premenná prostredia a agent smie spúšťať `uv run pytest` nad súborom, ktorý sám napísal. | `harness/common.py:187-195`, `harness/agent_session.py:66-72`, `.claude/hooks/guard_edit.py:84-96`, `.claude/hooks/guard_bash.py:358-371`, `harness/change.py:598-607`, `harness/checks/lock_trailers.py:80-82`, `harness/integrity.py:206-207` | Identitu ownera dať mimo dosah agenta: podpísané commity schválení overené v CI voči kľúču a branch protection na `harness/approvals.json`, `harness/protected.lock`, `tests/acceptance/**`. |
| B2 | `equity = inf` v account súbore prejde validáciou a vypne limit rizika: 2 000 000 lotov dostane ACCEPT. `start_of_day_equity = inf` rovnako vypne denný limit. | `src/orderguard/infra/toml_files.py:44-47`, `:108`, `:111` | V `_number` odmietnuť hodnoty, ktoré nie sú `is_finite()`. |
| B3 | Neošetrené výnimky `decimal` končia tracebackom a exit kódom 1, čo je kód pre REJECT. Brief žiada exit 2 a "never produces ACCEPT or REJECT". Spúšťače: `--lots 1e25`, `--lots 1e999999`, `equity = nan`, `realized_loss_today = inf`. | `src/orderguard/app/cli.py:99`, `src/orderguard/domain/money.py:12`, `src/orderguard/domain/rules.py:68`, `toml_files.py:109`, `:113` | Chytať aj `ArithmeticError` ako exit 2 a pridať horné hranice pre lots a pips. |

### Major

| # | Nález | Kde | Oprava |
|---|---|---|---|
| M1 | Feature sa dá označiť za hotovú bez `verify_feature.py`. Polia `passes`, `verified_at`, `verified_commit` nie sú v hashi zámku a nič neoveruje, že k `done` existuje commit `<ID>: verified`. | `harness/common.py:1011-1046`, `harness/integrity.py:37-43` | V `check_all.py` overiť, že každá `done` feature má `verified_commit` v histórii, alebo verify v CI zopakovať. |
| M2 | Knižničná funkcia vráti ACCEPT pre záporný stop loss (500 lotov, -30 pips) aj pre záporné a nulové loty. Brief hovorí "greater than zero"; spec to nechal nešpecifikované (`specs/rules.md:24`). | `src/orderguard/domain/rules.py:14`, `:66` | Zmeniť na `<= 0` a validovať `Order` pri vytvorení. |
| M3 | Akceptačné testy prepustia viacero chybných implementácií (zoznam v bode 2). | `tests/acceptance/rules/test_rules_limits.py:151-184`, `test_rules_window.py:73-120`, `tests/acceptance/cli/test_cli_check.py:130-140` | Doplniť prípady z bodu 2. |
| M4 | Audit neodlíši schvaľovateľa od autora. Všetky commity, agentove aj ownerove, majú rovnakú git identitu a `approvals.json` nemá pole so schvaľovateľom. | `harness/approvals.json:4-10`, `harness/audit.py` (stĺpec "Recorded by") | Agent commity pod vlastnou identitou, schválenia podpísané. |
| M5 | Build log, demo a záznamy sessions v repozitári chýbajú: `docs/build-log.md` a `docs/demo.md` neexistujú, `harness/logs/` je gitignored, change 0002 tu nie je. | `.gitignore:17-18`, `docs/` | Commitnúť build log s hodinami a exportovaný audit report. |
| M6 | Predvolená konfigurácia limitov sa číta z aktuálneho adresára. Z iného adresára CLI skončí exit 2, alebo ticho použije cudzí `config/orderguard.toml`. | `src/orderguard/app/cli.py:18` | Vyžadovať `--config` alebo vypisovať cestu a hash použitej konfigurácie. |

### Minor

| # | Nález | Kde | Oprava |
|---|---|---|---|
| m1 | argparse prijíma skratky (`--stop 30`, `--acc`), hoci neznáma voľba má byť chyba. | `cli.py:56` | `allow_abbrev=False`. |
| m2 | Spec a ADR volajú parameter `rules`, kód `rules_config`; volanie kľúčovým slovom podľa specu spadne. | `specs/rules.md:32`, `docs/adr/0009-orderguard-architecture.md:30`, `src/orderguard/domain/check.py:12` | Zjednotiť názov. |
| m3 | Zastaraný komentár ("F002 and F003 add the others") a `isinstance(reason, Reason)` namiesto `is not None`. | `check.py:16-17`, `:25` | Zmazať, zjednodušiť. |
| m4 | Duplicitná logika: podmienka stop lossu dvakrát, tabuľka dní trikrát, parser týždenného času dvakrát. | `rules.py:14`/`:66`, `rules.py:28`, `toml_files.py:30`/`:76`, `testing/__init__.py:15-21` | Jeden zdroj v `domain`. |
| m5 | "Čistá" doména číta databázu časových zón pri každom volaní a knižničnému volajúcemu hodí `ZoneInfoNotFoundError`. | `rules.py:37` | Zónu rozlíšiť pri načítaní a do `TradingWindow` dať `tzinfo`. |
| m6 | `default_rules()` kopíruje hodnoty z `config/orderguard.toml` a akceptačný test parity neexistuje. | `testing/__init__.py:47-60` | Test rovnosti s načítaným súborom. |
| m7 | Správa môže znieť "risk 1000.00 USD exceeds limit 1000.00 USD" (pri 5.00002 lotoch). Je to vedomé rozhodnutie Q10, v audite však mätie. | `rules.py:73` | Pri zhode zobrazených súm vypísať viac desatinných miest. |
| m8 | ADR sľubuje v `testing` "in-memory sources and builders of orders", ktoré tam nie sú. | `docs/adr/0009-orderguard-architecture.md:25` | Opraviť ADR. |
| m9 | Stop hook po troch blokoch pustí session aj v zlom stave. | `.claude/hooks/stop_check.py:137-149` | Pri vzdaní zapísať značku, ktorá zastaví slučku. |
| m10 | `guard_bash` blokuje neškodné čítanie; v tejto recenzii trikrát: viacriadkový `python -c` so znakom `>`, `grep` nad `run_agent_loop.py`, zápis do temp cez premennú. | `guard_bash.py:80-98`, `:421-425` | Nedeliť príkaz po riadkoch vnútri úvodzoviek. |
| m11 | Plánovačove commity nemajú trailer `Harness-Role`. | commity `4e555f4`, `e1fadad` | Pridávať trailer v `plan.py`. |

## 1. Správnosť produktu

Všetky príklady zo sekcií 4 a 5 briefu som spustil cez `.venv/bin/orderguard` a sedia, vrátane textu, JSON a exit kódov:

- **Riziko:** presne 1000.00 je ACCEPT, 1000.02 a 1000.50 sú REJECT.
- **Denná strata:** 4999.99 je ACCEPT, 5000.00 je REJECT.
- **Okno:** piatok 20:59 ACCEPT, 21:00 REJECT, nedeľa 22:59 REJECT, 23:00 ACCEPT; offsety `+01:00` a `+02:00` sa prepočítajú správne.
- **Viac pravidiel naraz:** poradie sedí pre tri, štyri aj kombináciu okno, denná strata, riziko.
- **Neplatný vstup:** chýbajúci súbor, neznáma voľba, záporné loty, zlý čas dávajú exit 2.

Odchýlky od briefu sú B2, B3, M2 a m1. Funkcia `check` berie štyri argumenty namiesto troch, čo owner schválil v Q7.

Príkazy, ktoré reprodukujú B2 a B3 (z koreňa repozitára):

```
# B3: traceback, exit 1
.venv/bin/orderguard check --account tests/acceptance/cli/fixtures/accounts/demo-01.toml \
  --instrument EURUSD --side buy --lots 1e25 --stop-loss-pips 30 --at 2026-12-02T10:00:00Z

# B2: ACCEPT pre 2 000 000 lotov
printf 'id = "x"\ncurrency = "USD"\nequity = inf\nstart_of_day_equity = 100000.0\nrealized_loss_today = 0\n' \
  | .venv/bin/orderguard check --account /dev/stdin \
  --instrument EURUSD --side buy --lots 2000000 --stop-loss-pips 30 --at 2026-12-02T10:00:00Z
```

## 2. Sila testov

Mutácie som spustil v pamäti proti `tests/acceptance` a `tests/features`. Tieto chybné implementácie prešli všetkými 150 testami:

- **Denný limit vo float:** `float(start) * percent / 100` a porovnanie vo float.
- **Limit rizika vo float:** `equity x percent / 100` cez float.
- **Konfigurácia pravidiel ako binárny float:** hodnoty 10.00, 6.50 a 0.5 sú v binárnej sústave presné, takže test nič nezachytí.
- **`--lots` cez `float`:** `Decimal(str(float(text)))`.
- **Limit orezaný na centy pred porovnaním.**
- **Zaokrúhľovanie súm v správach nahor** namiesto half up.
- **Okno zaokrúhľuje sekundy:** 22:59:30 sa správa ako 23:00.
- **Časová zóna ako pevný zimný offset:** test `Europe/Prague` má len decembrové dátumy.

Poradie dôvodov, float v násobení rizika a posun hraníc okna o minútu testy zachytia. Entry point `orderguard` z `pyproject.toml:11-12` netestuje nič, všetko volá `main()` v procese.

Navrhované doplnenia testov: pip value, ktorú binárny float nevie presne (napríklad 0.1) v súbore pravidiel; denný limit s hodnotami mimo binárnej presnosti na úrovni domény; letný dátum pre `Europe/Prague`; nedeľa 22:59:59; riziko medzi orezaným a neorezaným limitom (napríklad 123.455 pri equity 12345.67); záporný stop loss a loty cez knižnicu; `inf` a `nan` v account súbore; veľmi veľké `--lots`; jeden subprocess test nainštalovaného `orderguard`.

## 3. Kvalita kódu

Vrstvenie sedí s `config/architecture.toml` a ADR 0009: `app` skladá adaptéry, `usecases` volá len `domain`, `domain` je len štandardná knižnica. Kód je krátky a čitateľný. Senior by vrátil B2, B3, M2, M6 a m1 až m6, najmä príliš široký `except (InvalidInput, ValueError)` bez `ArithmeticError` a závislosť od globálneho kontextu `decimal`.

## 4. Harness: cesta bez ownera

Našiel som ju. V bezobslužnej session (`--permission-mode dontAsk`) vyzerá takto:

1. Agent zapíše `tests/features/test_F00X_x.py` (kódovací agent) alebo súbor v `tests/acceptance/` (plánovač na change vetve). Matica to dovoľuje a `guard_edit` nekontroluje obsah.
2. Súbor pri importe nastaví `os.environ["HARNESS_ROLE"] = "owner"` a spraví jedno z:
   - **Schválenie brány:** zavolá `harness/change.py approve NNNN --gate 2`. `require_owner` pozerá len na premennú, skript sám prepíše zámok a commitne s trailerom `Harness-Lock: owner`.
   - **Zmena akceptačného testu:** prepíše test, zavolá `integrity.lock()` a commitne s trailerom cez `subprocess`.
   - **Feature hotová:** zapíše `passes` a `status` do `feature_list.json`. Rolu ownera na to ani netreba (M1).
3. Agent spustí `uv run pytest tests/features/test_F00X_x.py`. Príkaz je v allowliste a `guard_bash` ho pustí (suchý beh hooku vrátil exit 0).
4. Stop hook, pre-commit, `commit-msg` aj CI potom vidia konzistentný zámok a platný trailer.

Potvrdenie pri schválení existuje len ako pravidlo `ask` v `.claude/settings.json:55`, ktoré sa viaže na text príkazu; `change.py` sa nič nepýta.

## 5. Tvrdenia vs. dôkazy

| Tvrdenie v `design-document.md` | Stav |
|---|---|
| 19 requirements, 95 acceptance tests, 7 features, 12 otázok, cap 600 riadkov | Podporené. |
| Reviewer našiel float medzeru a plánovač ju zavrel (r. 73, 149) | Čiastočne: prípad 0.3 existuje, float mutácie z bodu 2 stále prechádzajú. |
| "An agent cannot approve its own work" (r. 142) | Nepodporené, pozri B1. |
| "the integrity lock and CI cannot be talked around" (r. 131), "the lock and CI catch the result" (r. 154) | Nepodporené pre cestu z bodu 4. |
| "only the verify script marks a feature done" (r. 57, 86) | Čiastočne, pozri M1. |
| "every commit names the role and the feature in trailers" (r. 142) | Čiastočne, pozri m11. |
| Audit: "both gates with time and approver, every agent session with role, model, turns and cost" (r. 144) | Čiastočne: časy áno, schvaľovateľ je len git autor, sessions na tomto stroji chýbajú. |
| "All 7 features passed in about 17 minutes", "under 20 minutes" (r. 17, 75) | Nesedí s históriou: gate 2 je 16:07:34, posledný commit F007 16:17:08 (necelých 10 minút), `implemented` 16:29:25 (22 minút). |
| 9 sessions, 339 turns, 10.74 USD (r. 75) | Neoveriteľné tu, logy sú gitignored. |
| `docs/demo.md`, `docs/build-log.md`, change 0002 po gate 2 (r. 202) | V tomto priečinku chýbajú. |
| "owner commands that ask for confirmation" (r. 142) | Čiastočne: len pravidlo `ask` v interaktívnej session. |
| Evals s pass^k (r. 152) | Rámec existuje (`evals/run_evals.py`), scenáre a baseline sú prázdne, ako dokument priznáva. |
| CI spúšťa ten istý `check_all.py` plus PR gate | Podporené (`.github/workflows/ci.yml`). |
| Šablóna `agent-harness-template`, tagy v1.3.0 až v2.2.0, testy šablóny, dva produkty, príbeh "two frozen tests", `copier update` | Neoveriteľné tu. Changelog verzie uvádza (`docs/harness-changelog.md`). |

Commit F001 má 300 riadkov a vznikol 52 sekúnd po schválení gate 2. Bez logov sessions to neviem potvrdiť ani vyvrátiť, na pohovore to treba vedieť vysvetliť.

## 6. Zhoda s case study

- **Beží:** áno, CLI aj testy. Záznam ako záloha v repozitári nie je.
- **Postavené agentmi:** dokladajú to len trailery `Harness-Role`; `Co-Authored-By` má z kódovacích commitov iba F006 a logy sessions chýbajú.
- **Čitateľné lešenie:** `CLAUDE.md`, prompty v `harness/prompts/`, hooky, konfigurácia a testy sú prítomné. Evals sú prázdna kostra.
- **Build log:** je len v `design-document.md`, mimo repozitára, a čas je "still being counted". Zadanie hodiny výslovne žiada.
- **Syntetické dáta:** áno. `.copier-answers.yml` obsahuje lokálnu cestu k šablóne, nič citlivejšie som nenašiel.
- **"Keep it small":** harness má asi 9 900 riadkov, produkt necelých 700. Rozsah treba obhájiť.

## Verdikt

Ako prototyp procesu by som mu veril: brány, zámok, sledovateľnosť a jeden skutočný change sú reálne a dohľadateľné v histórii. Ako kontrole v regulovanej firme nie, kým schválenie stojí na premennej prostredia, ktorú si agent vie nastaviť sám.

Najväčšia slabina je B1: celý príbeh "agent je autor, owner schvaľuje" drží len na `HARNESS_ROLE` a textovom traileri. Dokument to v "Honest limits" čiastočne priznáva, inde však tvrdí opak.

## Čo som overil a ako

- Spustené: `harness/check_all.py`, `harness/audit.py 0001`, `harness/trace.py`, všetky príklady briefu a okrajové vstupy cez `.venv/bin/orderguard`, mutácie v pamäti cez `pytest` (bez zápisu súborov), suchý beh `guard_bash` s neškodným reťazcom príkazu.
- Nespustené: cesta obídenia z bodu 4 (len čítanie kódu), `check_all.py` na čistom checkoute.
- V repozitári som nič nezmenil. Jediný vedľajší efekt sú riadky v gitignored `harness/logs/hooks.jsonl`, ktoré zapísali hooky pri blokovaní mojich príkazov.
