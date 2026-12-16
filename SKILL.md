---
name: tonie-podcast-sync
description: Use when Kreativ-Tonies should get podcast episodes or local audio, e.g. "Spiele <Kind> 2 neue Folgen <Podcast> (random) auf den Kreativtonie". Picks unused episodes, uploads, verifies the cloud.
summary: Richte tonie-podcast-sync lokal ein, verwalte Kreativ-Tonies über tonies.toml und synchronisiere Podcasts oder lokale Audiodateien auf Tonieboxen.
---

# tonie-podcast-sync

Nutze diesen Skill, wenn ein Kreativ-Tonie mit Podcast-Folgen oder lokalen Audiodateien befüllt, repariert oder neu zugeordnet werden soll.

## Was dieser Skill kann

- lokales `tonie-podcast-sync`-Setup aufbauen
- vorhandene Tonie-Zugangsdaten in `.secrets.toml` bootstrapen
- Kreativ-Tonies entdecken
- eine lokale `tonies.toml` als Wunschzustand pflegen
- Podcasts, Audio-Ordner oder explizite Audio-Dateien pro Tonie zuweisen
- einzelne oder alle Tonies synchronisieren
- lokale Installation und Config mit `doctor` prüfen
- zufällige, noch ungenutzte Podcast-Folgen (optional plus feste Datei) per `scripts/refresh_random.py` aufspielen und in der Cloud verifizieren

## Wichtige lokale Pfade

- Skill-Repo: `/Users/flo/Projects/agent-skills/tonie-podcast-sync-skill`
- Upstream-Arbeitskopie: `~/.local/share/tonie-podcast-sync`
- Skill-Konfiguration: `~/.config/tonie-podcast-sync-skill/tonies.toml`
- Operative Settings: `~/.toniepodcastsync/settings.toml`
- Secrets: `~/.toniepodcastsync/.secrets.toml`

## Aktueller Sonderfall: harter Fork/Branch

Bis die lokalen Audio-Erweiterungen upstream integriert sind, muss dieser Skill absichtlich Florians Fork und Branch verwenden:

- Primäres Repo: `git@github.com:FlorianCP/tonie-podcast-sync.git`
- HTTPS-Fallback: `https://github.com/FlorianCP/tonie-podcast-sync.git`
- Branch: `feature/local-mp3-sync`

`setup-local` stellt genau diesen Stand her. Der Skill versucht zuerst SSH und fällt bei fehlendem GitHub-SSH-Zugriff automatisch auf HTTPS zurück. Nicht stillschweigend auf PyPI oder das alte Upstream-Repo zurückfallen.

## Regeln

1. Erst `doctor` oder Dateistand prüfen, dann ändern.
2. Keine echten IDs oder Secrets ins Repository schreiben.
3. In `tonies.toml` pro Tonie **genau eine** Quelle verwenden:
   - `podcast`
   - `audio_folder`
   - `audio_files`
4. Podcast-Katalog behalten und für Alias-Auflösung nutzen.
5. Die operative `settings.toml` soll das Upstream-nahe Schema enthalten, nicht eine zweite proprietäre Skill-Sonderlogik.

## Standardablauf

### 1. Diagnose

Führe zuerst aus:

```bash
python3 scripts/tonie_sync.py doctor
```

Wenn das Setup fehlt, richte es ein.

### 2. Lokales Projekt einrichten

```bash
python3 scripts/tonie_sync.py setup-local
```

Das Kommando soll:

- das erwartete Repo klonen oder aktualisieren
- den erwarteten Branch auschecken
- eine lokale venv anlegen
- das Projekt editable installieren

### 3. Secrets bootstrapen

```bash
python3 scripts/tonie_sync.py bootstrap-secrets
```

Der Skill sucht Zugangsdaten in:

- `~/.env`
- `~/.hermes/.env`
- `~/.openclaw/.env`
- oder explizit `TONIE_SYNC_SKILL_ENV_FILE`

### 4. Lokale Wunschkonfiguration anlegen

Falls noch nicht vorhanden:

```bash
python3 scripts/tonie_sync.py init-config
```

Dann `~/.config/tonie-podcast-sync-skill/tonies.toml` mit echten lokalen Werten befüllen.

### 5. Tonies entdecken

```bash
python3 scripts/tonie_sync.py discover-tonies
```

### 6. Defaults und Zuordnungen prüfen

```bash
python3 scripts/tonie_sync.py show-config
```

## Zuordnungen

### Podcast

```bash
python3 scripts/tonie_sync.py assign --tonie benjamin --podcast pumuckl
```

Oder direkte Feed-URL:

```bash
python3 scripts/tonie_sync.py assign --tonie benjamin --podcast https://example.com/feed.xml
```

### Lokaler Audio-Ordner

```bash
python3 scripts/tonie_sync.py assign --tonie schlaflieder --audio-folder ~/Audio/Schlaflieder --episode-sorting alphabetical
```

### Explizite Dateiliste

```bash
python3 scripts/tonie_sync.py assign \
  --tonie favoriten \
  --audio-file ~/Audio/01-intro.mp3 \
  --audio-file ~/Audio/02-geschichte.mp3 \
  --episode-sorting manual
```

### Sofort zuweisen und synchronisieren

```bash
python3 scripts/tonie_sync.py assign-and-sync --tonie benjamin --podcast maus-gute-nacht
```

## Zufällige neue Folgen (Alltagsauftrag)

Typische Bitte: „Spiele <Kind> 2 neue Folgen „<Podcast>“ (random) auf den Kreativtonie“, optional „und danach die Tiermeditation“. Dafür gibt es `scripts/refresh_random.py`. Das Skript wählt zufällig ungenutzte, vollständige Folgen und lädt sie in fester Reihenfolge hoch. Dabei leert es den Tonie (`wipe`). Danach prüft es den echten Cloud-Zustand.

Starte es immer mit dem Python der Projekt-venv, weil `feedparser`, `requests` und `tonie_podcast_sync` nur dort installiert sind:

```bash
~/.local/share/tonie-podcast-sync/.venv/bin/python scripts/refresh_random.py \
  --tonie <slug|alias> --podcast "<alias>" --count 2 \
  [--append-file <fixe.mp3>] [--reset-cycle] [--exclude "<Titel>"] [--dry-run]
```

Die Optionen:

- `--podcast`: ein Alias aus `list-podcasts` (z. B. `alle gegen nico`, `pumuckl`, `lachlabor`, `anna`, `tigerentenclub`) oder eine Feed-URL.
- `--append-file`: eine feste Datei am Schluss, z. B. eine Meditation. Ihre Dauer wird bei der Kapazität mitgerechnet.
- **Hörliste je Kind und Serie:** `~/.config/tonie-podcast-sync-skill/listening-history.json` führt eine Liste pro Schlüssel `<tonie>+<podcast>`, z. B. `benjamin+checker-tobi` oder `karoline+pumuckl`. Die Liste entsteht automatisch, sobald eine Serie zum ersten Mal auf einen Tonie kommt; das gilt für jede Serie und jede Feed-URL. Nach jedem geprüften Upload trägt das Skript die Folgen dort ein.
- „Ungenutzt“ heißt: Dieses Kind hat die Folge im aktuellen Hördurchlauf dieser Serie noch nicht gehört, und sie ist gerade auf keinem Tonie des Kontos. Geschwister blockieren sich nicht: Was Benni gehört hat, darf bei Lieni neu kommen, nur nie gleichzeitig auf beiden Tonies. Titel werden normalisiert und per Präfix verglichen, weil die Cloud lange Titel kürzt.
- `--reset-cycle`: neuer Hördurchlauf für dieses Kind und diese Serie, nur auf ausdrücklichen Wunsch. Der bisherige Durchlauf wandert nach `past_cycles` und bleibt erhalten. Gespeichert wird der Reset erst zusammen mit dem geprüften Upload; mit `--dry-run`, bei Exit 3 oder bei einem Fehlschlag bleibt die Hörliste unverändert, ein Wiederholungslauf mit demselben Befehl ist also sicher.
- Fehlt die Hörliste, bricht das Skript ab (kein stilles „nichts gehört“). Nur beim allerersten Lauf `--init-history` angeben. Feed-URLs aus dem Katalog landen unter demselben Schlüssel wie ihr Alias. Schreiben läuft unter Dateisperre (`listening-history.json.lock`).
- Altbestand: `used-titles.json` und die `*-listening-cycle.json`-Ledger sind stillgelegt und werden nicht mehr gelesen; `--ledger` wird ignoriert. Vor der Umstellung lag Verlauf vor, den keinem Kind zuzuordnen war. Der zählt auf Flos Wunsch bei keinem Kind als gehört.
- Mindestdauer: Sie kommt aus dem Katalogfeld `min_episode_sec`, sonst gilt 600 s, oder aus `--min-seconds`. Damit fallen Trailer, Grüße und Sonderfolgen weg. Spätere Teile („Teil 2–9“) werden nie einzeln gewählt.
- Kapazität: 5370 s Sicherheitsgrenze, das liegt unter den 90 min des Kreativ-Tonies. Passt ein Paar nur knapp nicht (Summe unter 90:00), mit Zustimmung des Nutzers `--capacity-sec 5399` nutzen; das Skript prüft die echten Dauern vor dem Leeren.

Exit-Codes:

- `0`: geprüft erfolgreich. Die letzte Zeile ist `VERIFIED {...}` mit vollen Titeln, `history_key` und `unused_left`.
- `3`: keine passende Auswahl gefunden (`history_key`, `heard_in_cycle` in der JSON-Zeile). **Der Tonie bleibt unverändert.**
- `4`: `VERIFIED_UNRECORDED` – Upload geprüft, aber die Hörliste ließ sich nicht schreiben. Die Titel liegen in `listening-history.pending-<run>.json`; Ursache beheben, die Titel per `commit_history` nachtragen, die Datei danach entfernen. **Nicht neu hochladen.**
- `1`: Cloud-Prüfung fehlgeschlagen.
- `2`: Eingabefehler.
- Traceback mit `ConnectionError`/`write operation timed out`/`NameResolutionError` während des Uploads (z. B. Leitung durch einen Download ausgelastet): Der Tonie ist dann meist schon **geleert**, eingetragen wurde nichts. Kapitel mit frischem Client prüfen, denselben Aufruf einmal wiederholen; scheitert er erneut, nach der Leitung fragen.
- `ImportError` rund um `pydantic_core` mit Pfaden unter `~/.hermes/installs/…/python3.14`: Das Hermes-`PYTHONPATH` überdeckt die venv. `refresh_random.py` startet sich deshalb bei gesetztem `PYTHONPATH` selbst mit `-E` neu; andere Venv-Aufrufe (z. B. Prüf-Snippets) mit `env -u PYTHONPATH` starten.
- Unterbrochener Lauf (z. B. Gateway-Neustart): zuerst die Cloud-Kapitel prüfen. Sind die gewählten Folgen vollständig verarbeitet (`seconds > 0`), nur mit `commit_history(..., reset=False)` in die Hörliste nachtragen statt neu hochzuladen.

### Regeln für diesen Auftrag

1. Vorher `doctor` ausführen. Vor Benutzerwünschen, die vom Standard abweichen, zuerst `--dry-run` nutzen.
2. Nennt die Bitte nur ein Kind, nur diesen Tonie bespielen. Den anderen nicht anfassen und ihn in der Antwort als unverändert nennen.
3. Bei zwei Kindern das Skript nacheinander je Tonie ausführen. Ein späterer Lauf sieht die Kapitel des früheren in der Cloud, deshalb entstehen keine Duplikate.
4. Bei Exit-Code `3` nichts weiter ändern und den Nutzer fragen, typischerweise:
   - ohne die feste Datei,
   - Hörzyklus zurücksetzen,
   - anderer Podcast.

   Nie stillschweigend weniger Folgen hochladen oder Folgen wiederholen.
5. Einen Hördurchlauf nur auf ausdrücklichen Wunsch zurücksetzen: denselben Aufruf mit `--reset-cycle` wiederholen. `past_cycles` und `prepared/` nie löschen.
6. Arbeitskopien: Nach jedem geprüften Upload löscht `scripts/prune_cache.py` die Audiodateien älterer Läufe im Cache (`~/.cache/tonie-podcast-sync`). Es behält `prepared/`, die neuesten 3 Läufe je Tonie samt `-previous` und `.pending`-Läufe unter 14 Tagen. Manifeste und JSON bleiben immer. Von Hand: `python3 scripts/prune_cache.py --dry-run`. Weitere Audiodateien nur auf ausdrücklichen Wunsch löschen.
7. Die Antwort kurz halten:
   - je Tonie eine nummerierte Liste mit vollen Folgentiteln, Gesamtdauer und Restanzahl ungenutzter Folgen,
   - der Hinweis, welcher Tonie unverändert blieb,
   - als Schluss: „Jetzt die Toniebox(en) im WLAN synchronisieren.“

### Abendvorschlag (Cron 19:30, Thread 2706)
Job „Kreativ-Tonies – Abendvorschlag 19:30“ (no_agent) startet `~/.hermes/scripts/tonie_evening_offer.py`. Das Skript zeigt, was gerade drauf ist, und wie viele ungehörte Folgen jede Kandidatenserie noch hat (per `--dry-run`). Es schickt Knöpfe je Kind, der Standard ist vorausgewählt. Kandidaten und Standard stehen in `KIDS` im Skript.
- Antwort per „Senden“ kommt als `Benni <Serie>` / `Lieni <Serie>`. Der Antwortkontext enthält „(Für Martin: …)“ mit den Aliasen. Sofort ausführen, keine Rückfrage, nach den Regeln oben. `lassen` = diesen Tonie nicht anfassen. Freitext („Benni Lachlabor“) genauso.
- Die Zahlen „neu“ zählen gegen die Hörliste des jeweiligen Kindes für diese Serie, genau wie der echte Lauf. „Prüfung fehlgeschlagen“ heißt Fehler (Netz, Hörliste), nicht durchgehört: Ursache prüfen, nie deswegen zurücksetzen. Hat eine Serie keine 2 ungehörten Folgen mehr, fehlt sie als Knopf. Wünscht Flo sie trotzdem: Regel 4 (fragen, dann `--reset-cycle`).

### Podcast-Notizen

- **Alle gegen Nico:**
  - Normale Folgen dauern 30–54 min, also passen 2 pro Tonie oder 1 plus Meditation.
  - `(n/12)` ist die Folgennummer der Staffel, kein Mehrteiler.
  - Unter ca. 25 min sind es Sonderfolgen.
- **Pumuckl:** Der Feed ist klein (ca. 19 Folgen) und schnell erschöpft. Danach fragen, ob der Hördurchlauf von vorne beginnen soll (`--reset-cycle`).
- **Tigerentenclub:** Die Folgen sind lang (ab 29 min). 2 Folgen plus Meditation passen meist nicht, dann ohne Meditation anbieten.
- **Lachlabor** und **Anna:** Folgen dauern ca. 20–30 min, also passen 2 Folgen plus Meditation meist.

## Synchronisieren

Alle:

```bash
python3 scripts/tonie_sync.py sync --tonie all
```

Einzelnen Tonie:

```bash
python3 scripts/tonie_sync.py sync --tonie benjamin
```

## Wichtige Felder

Für alle Quellen möglich:

- `episode_sorting`
- `maximum_length`
- `episode_min_duration_sec`
- `episode_max_duration_sec`
- `volume_adjustment`
- `wipe`

Nur für Podcasts sinnvoll:

- `excluded_title_strings`
- `pinned_episode_names`

Empfohlene Sortierungen:

- Podcasts: `by_date_newest_first`, `by_date_oldest_first`, `random`
- Lokale Dateien: `alphabetical`, `manual`

## Doctor-Interpretation

`doctor` soll mindestens sichtbar machen:

- Skill-Pfad
- Projektordner/Venv/CLI vorhanden oder nicht
- Settings/Secrets/Tonie-Config vorhanden oder nicht
- ob Credentials gefunden werden
- erwartetes Repo und erwarteter Branch
- tatsächlicher Git-Remote, Branch, Commit und Dirty-Status
- ob die lokale CLI `sync-local-files` unterstützt
- welche Quellen aktuell in `tonies.toml` konfiguriert sind

## Legacy-Kompatibilität

Wenn in älteren lokalen Dateien noch `default_podcast = "pumuckl"` steht, darf der Skill das noch lesen. Für neue Einträge aber direkt `podcast = "https://..."` verwenden.

## Wenn etwas schiefgeht

1. `doctor` ausführen
2. `show-config` prüfen
3. prüfen, ob `~/.local/share/tonie-podcast-sync` wirklich auf Florians Fork/Branch steht
4. prüfen, ob `settings.toml` die erwartete Quelle enthält (`podcast`, `audio_folder` oder `audio_files`)
5. bei lokalen Audiodateien nach dem Sync den echten Cloud-Zustand prüfen (nicht nur die Erfolgszeile vertrauen): `tonie-podcast-sync list-tonies` oder direkt Kapitelzahl/Kapitelnamen per Python prüfen
6. erst dann erneut synchronisieren

## Bekannte Falle: lange lokale Dateititel

Bei lokalen Audiodateien kann ein zu langer Kapitelname in der Tonie-Cloud stillschweigend scheitern. Praktisch relevant:

- für lokale MP3s wird der Kapitelname bevorzugt aus dem ID3-Tag `TIT2` gelesen, **nicht** aus dem Dateinamen
- die Tonie-API-Library meldet fehlgeschlagene `add_chapter`-Aufrufe derzeit nicht sauber nach oben; die CLI kann also `Successfully uploaded` ausgeben, obwohl ein Kapitel am Tonie fehlt
- Symptom: nach einem Sync mit mehreren lokalen Dateien ist nur der letzte/kurze Track auf dem Tonie sichtbar

Workaround:

1. den problematischen MP3-Track in eine lokale Kopie mit **kurzem** `title`-Metadatum umschreiben, z. B. per `ffmpeg -c:a copy -metadata title='Kurzer Titel'`
2. diese vorbereitete Datei statt der Originaldatei synchronisieren
3. danach per Kapitelzahl/Kapitelnamen verifizieren, dass wirklich alle gewünschten Tracks vorhanden sind

Lange Titel sind nur eine mögliche Ursache: Ein Kapitel kann auch trotz kurzem, zuvor funktionierendem Titel fehlen.

Wenn nur das letzte Kapitel fehlt und alle vorherigen Kapitel korrekt, vollständig verarbeitet und in der richtigen Reihenfolge vorhanden sind:

1. nicht sofort alles wipen und neu hochladen
2. den Tonie per ID frisch abrufen und prüfen, dass die vorhandenen Kapitel exakt dem erwarteten Anfang der Liste entsprechen
3. nur die fehlende Datei anhängen, z. B. per `tps._api.upload_file_to_tonie(tonie, pfad, titel)`
4. danach mit einem frischen Client erneut Kapitelzahl, Reihenfolge und verarbeitete Dauer (`seconds > 0`) prüfen

## Verwandte Referenzen

- `README.md`
- `references/tonies.md`
- `references/tonies.example.toml`
- `references/podcasts.md`