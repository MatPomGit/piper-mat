# Zbiór danych

[Zbiór danych (dataset)](terminologia/zbior-danych.md) to uporządkowany zestaw nagrań i odpowiadających im metadanych używanych do trenowania, walidacji i testowania modelu głosu. Jakość zbioru danych bezpośrednio wpływa na zrozumiałość, naturalność oraz stabilność syntezy.

Kanoniczna karta zbioru danych znajduje się w `dataset/DATASET_CARD.md`. Nie jest kopiowana do dokumentacji, aby uniknąć dwóch rozbieżnych źródeł prawdy.

## Procedura przed trenowaniem

1. Uruchom walidację metadanych i plików WAV.
2. Wygeneruj deterministyczny [podział zbioru danych (data split)](terminologia/podzial-zbioru-danych.md) na część treningową, walidacyjną i testową.
3. Zapisz ziarno losowania (seed) i sumę kontrolną SHA-256 pliku `metadata.csv` po zamianie końców linii CRLF na LF. Pozostałe bajty, w tym treść transkrypcji i kolejność rekordów, pozostają istotne.
4. Uzupełnij `DATASET_CARD.md` rzeczywistymi statystykami i informacją o licencji.

```bash
python scripts/validate_dataset.py \
  --metadata dataset/metadata.csv \
  --audio-dir dataset/wavs

python scripts/create_splits.py \
  --metadata dataset/metadata.csv \
  --output dataset/splits.json \
  --seed 20260831
```

Kontrola gotowości do trenowania i wydania akceptuje równoważne końce linii LF i CRLF, również dla starszych plików podziału danych. Nie zmieniaj podziału tylko dlatego, że Git w Windows przekształcił końce linii.

Plik `dataset/splits.json` powinien zostać zamrożony przed serią eksperymentów porównawczych. Dzięki temu wszystkie wersje modelu są oceniane na tych samych danych, co ogranicza wpływ losowego podziału na wynik porównania.

Obowiązujące nazewnictwo pojęć związanych ze zbiorem danych znajduje się w [słowniku terminologii](TERMINOLOGIA.md).
