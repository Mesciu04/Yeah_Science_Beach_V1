# 🏖️ Yeah, Science Beach

Estrae automaticamente le **spiagge libere italiane** da OpenStreetMap e genera un CSV pronto per l'importazione.

## Caratteristiche

- 🗺️ Estrazione dati da **OpenStreetMap** via Overpass API
- 📍 Geocoding inverso via **Nominatim** per regione, provincia e comune
- 🎯 **Fallback intelligente zoom 18** per province/comuni mancanti (risolve BAT e altre province)
- 🔄 **Fallback automatico** su più endpoint Overpass
- 💾 **Cache persistente** per le chiamate Nominatim
- 🌊 **Separazione automatica** tra spiagge marine e di fiume/lago
- 📊 Output CSV con slug URL-safe e link Google Maps
- 🚀 Retry automatico e gestione rate limiting

## Requisiti

- Python 3.8+
- `requests`

```bash
pip install requests
```

## Installazione

```bash
git clone https://github.com/Mesciu04/Yeah_Science_Beach.git
cd Yeah_Science_Beach
pip install requests
```

## Uso

### Uso base

```bash
python yeah_science_beach.py
```

Output di default:
- `~/Downloads/spiagge_marine.csv` (spiagge di mare)
- `~/Downloads/spiagge_fiume_lago.csv` (spiagge di fiume/lago)

### Opzioni

```bash
# Output personalizzato
python yeah_science_beach.py -o spiagge_marine.csv -i spiagge_fiume.csv

# Test veloce (1 sola regione)
python yeah_science_beach.py --dry-run

# Limita numero di spiagge
python yeah_science_beach.py --limit 100

# Con email per Nominatim (consigliata)
python yeah_science_beach.py --email tua@email.com

# Output verboso
python yeah_science_beach.py -v
```

### Tutte le opzioni

| Opzione | Default | Descrizione |
|---------|---------|-------------|
| `-o, --output-marine` | `~/Downloads/spiagge_marine.csv` | File CSV spiagge marine |
| `-i, --output-inland` | `~/Downloads/spiagge_fiume_lago.csv` | File CSV spiagge fiume/lago |
| `--cache` | `~/.cache/yeah-science-beach/nominatim_cache.json` | File cache Nominatim |
| `--email` | - | Email per Nominatim (migliora rate limit) |
| `--pause` | 1.1 | Pausa tra chiamate Nominatim (secondi) |
| `--overpass-timeout` | 180 | Timeout query Overpass (secondi) |
| `--request-timeout` | 200 | Timeout HTTP client (secondi) |
| `--retry-sleep` | 30 | Pausa prima di retry (secondi) |
| `--overpass-url` | - | Forza endpoint Overpass specifico |
| `--limit` | 0 | Limita numero spiagge (0 = nessun limite) |
| `--dry-run` | - | Processa solo 1 regione (test) |
| `-v, --verbose` | - | Output debug |

## Output CSV

Il CSV generato contiene le seguenti colonne:

| Colonna | Descrizione |
|---------|-------------|
| `id` | Vuoto (da generare dal sistema di destinazione) |
| `title` | Nome spiaggia o `{Comune} N` |
| `slug` | URL-safe slug univoco |
| `maps_url_raw` | Link Google Maps |
| `embed_google_maps_link` | Link embed Google Maps |
| `lat` | Latitudine |
| `lng` | Longitudine |
| `region` | Regione |
| `province` | Sigla provincia (es. LE, BA) |
| `comune` | Nome comune |
| `description` | Vuoto |
| `image_urls` | `[]` |

## Filtri OSM

La query Overpass filtra per:

```
natural=beach
AND NOT leisure=beach_resort
AND NOT tourism=beach_resort
AND NOT fee=yes
AND NOT access=private
AND NOT access=no
```

## Rate Limiting

Lo script rispetta le policy di utilizzo:

- **Nominatim**: 1 richiesta/secondo (configurabile con `--pause`)
- **Overpass**: Retry automatico con backoff esponenziale

## Cache

La cache Nominatim viene salvata automaticamente ogni 20 chiamate e alla fine dell'esecuzione. In caso di interruzione, i dati già scaricati non vengono persi.

Posizione di default:
- Linux/macOS: `~/.cache/yeah-science-beach/nominatim_cache.json`
- Con `XDG_CACHE_HOME`: `$XDG_CACHE_HOME/yeah-science-beach/nominatim_cache.json`

## Fallback Zoom 18 per Province/Comuni

Lo script implementa un **sistema di fallback intelligente** per garantire l'estrazione completa di provincia e comune, anche per località problematiche.

### Come funziona

1. **Prima chiamata** (zoom 10): Nominatim viene interrogato con zoom 10 (livello città)
2. **Fallback automatico** (zoom 18): Se provincia o comune sono vuoti, viene effettuata una seconda chiamata con zoom 18 (massimo dettaglio)
3. **Risultato**: I dati mancanti vengono recuperati con precisione a livello di edificio

### Province problematiche risolte

Questo sistema risolve completamente l'estrazione per province come:

- **BT** (Barletta-Andria-Trani) - 55% delle spiagge richiedono fallback
- Altre province con geocoding Nominatim incompleto a zoom 10

### Statistiche

Durante l'esecuzione, lo script mostra:
- `nominatim_fallback_calls`: Numero di chiamate fallback effettuate
- `nominatim_fallback_success`: Numero di dati recuperati con successo

**Esempio**: Su 47 spiagge in provincia BT, 26 (55%) hanno richiesto il fallback con **100% di successo**.

## Esempio Output

```
2025-01-15 10:30:00 [INFO] Spiagge Libere Italia v2.0.0
2025-01-15 10:30:00 [INFO] Output mare: /home/user/Downloads/spiagge_marine.csv
2025-01-15 10:30:00 [INFO] Output fiume/lago: /home/user/Downloads/spiagge_fiume_lago.csv
2025-01-15 10:30:00 [INFO] Cache: /home/user/.cache/yeah-science-beach/nominatim_cache.json
2025-01-15 10:30:01 [INFO] Scaricamento elenco regioni italiane...
2025-01-15 10:30:02 [INFO] Trovate 20 regioni
2025-01-15 10:30:02 [INFO] [1/20] Abruzzo (rimanenti: 19, ETA: ?)
2025-01-15 10:30:05 [INFO]   -> 107 spiagge (totale: 107)
2025-01-15 10:30:05 [INFO] [2/20] Puglia (rimanenti: 18, ETA: 3m 15s)
2025-01-15 10:30:08 [INFO]   -> 502 spiagge (totale: 609)
...
2025-01-15 11:45:00 [INFO] Elaborazione spiagge marine...
2025-01-15 11:45:30 [DEBUG] Nominatim (zoom 10) incompleto, provo zoom 18...
2025-01-15 11:45:32 [DEBUG]   -> Provincia da Nominatim zoom 18: BT
2025-01-15 11:45:32 [DEBUG]   -> Comune da Nominatim zoom 18: Barletta
...
2025-01-15 12:45:00 [INFO] ============================================================
2025-01-15 12:45:00 [INFO] COMPLETATO
2025-01-15 12:45:00 [INFO] Regioni: 20/20 OK, 0 fallite | Spiagge: 2847 | Nominatim: 2100 chiamate, 747 cache hit, 3 errori, 156 fallback (zoom 18), 312 successi | Tempo: 7500.2s
2025-01-15 12:45:00 [INFO] File mare: /home/user/Downloads/spiagge_marine.csv (2640 righe)
2025-01-15 12:45:00 [INFO] File fiume/lago: /home/user/Downloads/spiagge_fiume_lago.csv (207 righe)
```

## Contribuire

1. Fork del repository
2. Crea un branch (`git checkout -b feature/nuova-feature`)
3. Commit (`git commit -am 'Aggiunge nuova feature'`)
4. Push (`git push origin feature/nuova-feature`)
5. Apri una Pull Request

## License

MIT License - vedi [LICENSE](LICENSE)

## Crediti

- Dati: [OpenStreetMap](https://www.openstreetmap.org/) contributors
- Geocoding: [Nominatim](https://nominatim.org/)
