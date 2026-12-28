# Trenowanie etapowe i wznawianie

[Trenowanie etapowe (staged training)](terminologia/trenowanie.md) polega na podzieleniu długiego procesu uczenia modelu na kilka niezależnych sesji. Po zakończeniu każdej sesji stan modelu i optymalizatora jest zapisywany w [punkcie kontrolnym (checkpoint)](terminologia/punkt-kontrolny.md), powstaje raport z metrykami i wykresami, a komputer można bezpiecznie wyłączyć. Kolejne uruchomienie automatycznie [wznawia trenowanie (resume training)](terminologia/wznowienie-trenowania.md) od końca poprzedniej sesji.

## Plan sesji

Plan znajduje się w `configs/pl_PL-mateusz-medium.json`:

```json
"sessions": {
  "epochs_per_session": [250, 250, 250, 250]
}
```

Epoka (epoch) oznacza jedno pełne przejście przez zbiór treningowy. Domyślnie plan obejmuje cztery sesje po 250 dodatkowych epok. Można go zmienić, np.:

```json
[200, 200, 200]
```

dla trzech sesji albo:

```json
[150, 150, 150, 150, 150, 150]
```

dla sześciu sesji. Wartości oznaczają dodatkowe epoki wykonywane w danej sesji, a nie bezwzględne numery epok. Menedżer odczytuje epokę bazowego punktu kontrolnego i sam oblicza poprawne `trainer.max_epochs`.

## Kontrola przed pierwszym trenowaniem

Po sklonowaniu repozytorium i pobraniu Git LFS wykonaj:

```bash
git lfs pull
python -m pip install -e '.[train]'
./build_monotonic_align.sh
python setup.py build_ext --inplace
python scripts/check_training_ready.py
```

Na Windows po instalacji zależności i zbudowaniu rozszerzenia uruchom:

```powershell
python scripts/check_training_ready.py
```

Kontrola sprawdza m.in.:

- konfigurację trenowania i plan sesji,
- obecność `metadata.csv` i plików WAV,
- czy pliki Git LFS zostały rzeczywiście pobrane,
- bazowy punkt kontrolny,
- moduły `torch`, `lightning`, `tensorboard`, `librosa` i `piper`,
- rozszerzenie `monotonic_align`,
- podstawową ilość wolnego miejsca na dysku.

## Uruchomienie pierwszej sesji

Linux:

```bash
./train.sh
```

Windows PowerShell:

```powershell
.\train.ps1
```

Skrypt:

1. odczytuje bazowy punkt kontrolny,
2. odczytuje jego numer epoki,
3. oblicza cel pierwszej sesji,
4. uruchamia `python -m piper.train fit`,
5. po poprawnym zakończeniu znajduje `last.ckpt`,
6. archiwizuje punkt końcowy oraz najlepsze punkty według `val_mel` i `val_mos`, jeśli są dostępne,
7. generuje raport Markdown i wykresy SVG,
8. zapisuje `output/training_state/state.json`.

Po komunikacie:

```text
Sesja N zakończona. Można bezpiecznie wyłączyć komputer.
```

komputer może zostać wyłączony.

## Wznowienie w kolejnym dniu

Uruchom dokładnie to samo polecenie:

```powershell
.\train.ps1
```

albo:

```bash
./train.sh
```

Menedżer odczyta `output/training_state/state.json`, wybierze końcowy punkt kontrolny poprzedniej sesji, sprawdzi jego pełny stan, numer epoki i SHA-256 z dziennika poprzedniej sesji (jeżeli jest dostępna), a dopiero potem wznowi pełny stan Lightning. Obejmuje to model, optymalizatory, harmonogramy współczynnika uczenia (learning-rate schedulers) oraz licznik epok i kroków zapisany w punkcie kontrolnym.

Nie trzeba ręcznie podawać ścieżki do poprzedniego punktu kontrolnego.

## Ochrona przed równoczesnymi sesjami

Menedżer stosuje blokadę międzyprocesową (interprocess lock) powiązaną z katalogiem stanu. Przed rozpoczęciem sesji musi uzyskać wyłączną blokadę pliku `output/training_state/.train_sessions.lock`. Gdy inny proces trenuje już model w tym samym katalogu stanu, kolejne uruchomienie kończy się kontrolowanym błędem zamiast nadpisywać raporty i punkty kontrolne.

Blokada jest zwalniana automatycznie po zakończeniu procesu, także gdy trening zakończy się błędem. Sam plik `.train_sessions.lock` pozostaje na dysku celowo i nie należy go usuwać ręcznie. Opcje `--status` i `--dry-run` nie przejmują blokady, ponieważ nie uruchamiają treningu. Mechanizm obejmuje `train.sh`, `train.ps1`, `train_sessions.py`, `train_voice.py` oraz bezpośrednie uruchomienie `piper_train_compat.py`. Podproces zgodnego trenera otrzymuje od uruchamiającego go menedżera identyfikator właściciela blokady, aby uniknąć ponownego blokowania tej samej sesji. W przypadku starszej konfiguracji bez sekcji `training.sessions` bezpośredni program używa katalogu `training.output_dir/training_state`.

Właściwy proces trenowania utrzymuje dodatkową blokadę `.train_worker.lock`. Nowy menedżer sprawdza ją przed rozpoczęciem kolejnej sesji. Dzięki temu przerwanie procesu nadrzędnego nie umożliwia uruchomienia nowej sesji, gdy poprzedni proces treningowy jeszcze działa. Pliki obu blokad pozostają na dysku i nie należy ich usuwać ręcznie.

Blokada korzysta z mechanizmów systemowych Windows i Linux. Nie należy traktować jej jako rozproszonej synchronizacji między odrębnymi komputerami lub różnymi środowiskami systemowymi współdzielącymi katalog stanu.

## Sprawdzenie postępu bez uruchamiania trenowania

Linux:

```bash
./train.sh --status
```

Windows:

```powershell
.\train.ps1 -Status
```

Przykładowy wynik:

```text
Ukończone sesje: 2/4
Punkt startowy: epoka 2164 (...)
Ostatni punkt kontrolny: output/training_state/session_02/last.ckpt
Następna sesja: 3, dodatkowe epoki: 250
```

## Podgląd następnej sesji

Tryb próbny (dry run) pozwala sprawdzić planowane polecenia bez uruchamiania właściwych obliczeń:

```bash
./train.sh --dry-run
```

lub:

```powershell
.\train.ps1 -DryRun
```

## Raport po każdej sesji

Raporty trafiają do:

```text
output/training_reports/session_01/
output/training_reports/session_02/
...
```

Każdy katalog zawiera:

```text
REPORT.md
summary.json
charts/
```

Generator odczytuje skalarne logi TensorBoard i tworzy wykresy SVG dla najważniejszych dostępnych metryk, w szczególności metryk zawierających nazwy `loss`, `mel`, `mos`, `disc`, `gen`, `kl`, `duration` i `learning_rate`.

Raport zawiera dla każdej wybranej metryki:

- pierwszy i ostatni krok,
- wartość początkową i końcową,
- minimum i maksimum,
- wykres przebiegu w czasie.

## Punkty kontrolne po sesji

Trwałe punkty trafiają do:

```text
output/training_state/session_01/
```

W zależności od dostępnych metryk mogą znajdować się tam:

```text
last.ckpt
best_val_mel.ckpt
best_val_mos.ckpt
```

`last.ckpt` jest punktem używanym do wznowienia kolejnej sesji. Punkty `best_*` służą do późniejszego odsłuchu i wyboru kandydata do eksportu ONNX. Punkt `best_val_mos.ckpt` powstaje tylko wtedy, gdy w konfiguracji włączono pomiar średniej oceny opinii słuchaczy (Mean Opinion Score, MOS), a UTMOS został poprawnie załadowany i zwrócił metrykę `val_mos`. Brak tej metryki nie blokuje zapisu `best_val_mel.ckpt` ani `last.ckpt`. Opcjonalne punkty `best_*` są weryfikowane przed i po archiwizacji. Uszkodzony punkt opcjonalny zostaje pominięty z ostrzeżeniem i nie blokuje poprawnego `last.ckpt`.

Piper zapisuje `last.ckpt` i najlepsze modele przez projektowe wywołania zwrotne `AtomicModelCheckpoint`. Najpierw zapisuje kompletny plik roboczy w katalogu docelowym, wymusza zapis na dysk, a dopiero potem zastępuje checkpoint docelowy. W razie przerwania zapisu poprzedni poprawny checkpoint pozostaje dostępny, a pozostałości tymczasowe można bezpiecznie usunąć po zatrzymaniu treningu. Projekt po zakończeniu sesji archiwizuje wybrane pliki i może usunąć pozostałe tymczasowe punkty kontrolne, aby ograniczyć zajętość dysku.

## Przerwanie awaryjne

Po awarii Windows `0xC0000005` menedżer podejmuje do trzech prób wznowienia. Każda próba wymaga nowego zweryfikowanego punktu kontrolnego. Jeśli nie ma postępu, program kończy pracę. Inne błędy nie powodują automatycznego ponowienia. Opcja `--native-retries 0` wyłącza ponawianie. Poprzedni log pozostaje w pliku `training.attempt_NNN.log`.

Jeżeli trenowanie zostanie przerwane błędem albo ręcznie przed dojściem do zaplanowanego końca sesji, `state.json` nie jest przesuwany do kolejnej sesji. Następne uruchomienie wybierze poprawny `last.ckpt` o najwyższym numerze epoki z przerwanej sesji. Menedżer sprawdza zgodność dziennika, czas zapisu i pełny stan modelu oraz optymalizatora. Jeżeli nie ma poprawnego punktu pośredniego, użyje ostatniego zatwierdzonego punktu kontrolnego poprzedniej sesji. Docelowy limit epok nie zmienia się. Nie trzeba usuwać plików blokad ani punktów kontrolnych.

Gdy trenowanie zakończyło się, a awaria nastąpiła podczas archiwizacji lub raportowania, menedżer sprawdza zapisane metadane sesji, sumę kontrolną SHA-256, numer epoki, parametry modelu, stan optymalizatora i pętli Lightning. Jeśli archiwalny punkt jest kompletny, sesja zostaje zatwierdzona w `state.json` bez ponawiania kosztownego trenowania. Jeżeli suma kontrolna lub struktura nie są zgodne, program zatrzymuje odzyskiwanie i nie nadpisuje archiwum. Brak metadanych pozwalających potwierdzić pochodzenie punktu pośredniego oznacza wznowienie od ostatniego zatwierdzonego checkpointu.

Zapis `state.json` jest wykonywany przed sprzątaniem tymczasowych punktów kontrolnych. Nieudane usuwanie plików roboczych daje ostrzeżenie, a nie unieważnia już zatwierdzonej sesji.

Nie należy wyłączać komputera przez odcięcie zasilania podczas zapisu punktu kontrolnego. Najbezpieczniej poczekać na zakończenie zaplanowanej sesji.

## Jednorazowe trenowanie bez menedżera sesji

Interfejs niskiego poziomu pozostaje dostępny:

```bash
python scripts/train_voice.py --dry-run
python scripts/train_voice.py
```

Można również jawnie podać punkt wznowienia i limit epok:

```bash
python scripts/train_voice.py \
  --checkpoint output/training_state/session_02/last.ckpt \
  --max-epochs 2915 \
  --default-root-dir output/manual-run
```

Bezpośrednie wywołanie zgodnego trenera `piper_train_compat.py` również przejmuje blokadę. Domyślnie odczytuje katalog stanu z `configs/pl_PL-mateusz-medium.json`. W przypadku innego pliku konfiguracji należy przekazać dodatkową opcję `--piper-mat-config`, np.:

```bash
python scripts/piper_train_compat.py fit --piper-mat-config configs/moj-glos.json
```

Opcja `--piper-mat-config` jest przeznaczona dla programu zgodności i nie jest przekazywana do parsera Lightning. Należy używać tej samej ścieżki do katalogu stanu we wszystkich sposobach uruchamiania trenowania. Bezpośrednie wywołanie `python -m piper.train`, omijające skrypty projektu, nie korzysta z tej blokady.

Do normalnego trenowania głosu zalecany jest jednak `train.sh` lub `train.ps1`, ponieważ menedżer sesji pilnuje stanu, raportów i archiwizacji.

Terminologię używaną w tym dokumencie należy utrzymywać zgodnie ze [słownikiem projektu](TERMINOLOGIA.md).
