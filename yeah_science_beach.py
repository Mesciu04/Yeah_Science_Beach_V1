#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Spiagge Libere Italia - OSM Extractor
======================================

Estrae le spiagge libere italiane da OpenStreetMap via Overpass API,
arricchisce i dati con geocoding inverso via Nominatim e produce un CSV.

La query OSM filtra per:
- natural=beach
- Esclude: beach_resort, fee=yes, access=private/no

Output CSV con campi: id, title, slug, maps_url_raw, embed_google_maps_link,
                      lat, lng, region, province, comune, description, image_urls

Repository: https://github.com/Mesciu04/Yeah_Science_Beach
License: MIT
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import logging
import os
import re
import signal
import sys
import time
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple, Set
from urllib.parse import urlparse

try:
    import requests
except ImportError:
    print("Errore: requests non installato. Esegui: pip install requests")
    sys.exit(1)

# ==============================================================================
# CONFIGURAZIONE
# ==============================================================================

__version__ = "2.0.0"
__author__ = "Your Name <your.email@example.com>"

# Template CSV integrato (colonne nell'ordine corretto)
TEMPLATE_COLUMNS: List[str] = [
    "id",
    "title",
    "slug",
    "maps_url_raw",
    "embed_google_maps_link",
    "lat",
    "lng",
    "region",
    "province",
    "comune",
    "description",
    "image_urls",
]

# Endpoints Overpass (fallback chain)
DEFAULT_OVERPASS_ENDPOINTS: List[str] = [
    "https://overpass-api.de/api/interpreter",
    "https://overpass.kumi.systems/api/interpreter",
    "https://overpass.openstreetmap.ru/api/interpreter",
]

NOMINATIM_REVERSE_URL = "https://nominatim.openstreetmap.org/reverse"

# User-Agent conforme alle policy OSM
DEFAULT_USER_AGENT = "yeah-science-beach/2.0 (https://github.com/Mesciu04/Yeah_Science_Beach)"

# Regex per validare sigle province
SIGLA_PROVINCIA_RE = re.compile(r"^[A-Z]{2}$")

# Regex per validare email (semplice)
EMAIL_RE = re.compile(r"^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$")

# Range validi per coordinate geografiche
VALID_LAT_RANGE = (-90.0, 90.0)
VALID_LNG_RANGE = (-180.0, 180.0)

# Limiti validazione parametri
MAX_CACHE_SIZE_MB = 500
MIN_DISK_SPACE_MB = 100

# Circuit breaker configuration
CIRCUIT_BREAKER_THRESHOLD = 5  # Fallimenti consecutivi prima di aprire il circuito
CIRCUIT_BREAKER_TIMEOUT = 300  # Secondi prima di ritentare un endpoint fallito

# Regioni italiane senza sbocco sul mare (landlocked)
LANDLOCKED_REGIONS = {
    "Piemonte",
    "Valle d'Aosta",
    "Vallée d'Aoste",
    "Lombardia",
    "Trentino-Alto Adige",
    "Südtirol",
    "Trentino-Alto Adige/Südtirol",
    "Umbria",
}

# Mapping nome provincia -> sigla (incluse varianti)
PROVINCE_NAME_TO_SIGLA: Dict[str, str] = {
    "Agrigento": "AG", "Alessandria": "AL", "Ancona": "AN", "Aosta": "AO",
    "Valle d'Aosta": "AO", "Arezzo": "AR", "Ascoli Piceno": "AP", "Asti": "AT",
    "Avellino": "AV", "Bari": "BA", "Barletta-Andria-Trani": "BT",
    "Belluno": "BL", "Benevento": "BN", "Bergamo": "BG", "Biella": "BI",
    "Bologna": "BO", "Bolzano": "BZ", "Bozen": "BZ", "Südtirol": "BZ",
    "Brescia": "BS", "Brindisi": "BR", "Cagliari": "CA", "Caltanissetta": "CL",
    "Campobasso": "CB", "Caserta": "CE", "Catania": "CT", "Catanzaro": "CZ",
    "Chieti": "CH", "Como": "CO", "Cosenza": "CS", "Cremona": "CR",
    "Crotone": "KR", "Cuneo": "CN", "Enna": "EN", "Fermo": "FM",
    "Ferrara": "FE", "Firenze": "FI", "Florence": "FI", "Foggia": "FG",
    "Forlì-Cesena": "FC", "Frosinone": "FR", "Genova": "GE", "Genoa": "GE",
    "Gorizia": "GO", "Grosseto": "GR", "Imperia": "IM", "Isernia": "IS",
    "L'Aquila": "AQ", "La Spezia": "SP", "Latina": "LT", "Lecce": "LE",
    "Lecco": "LC", "Livorno": "LI", "Lodi": "LO", "Lucca": "LU",
    "Macerata": "MC", "Mantova": "MN", "Massa-Carrara": "MS", "Matera": "MT",
    "Messina": "ME", "Milano": "MI", "Milan": "MI", "Modena": "MO",
    "Monza e Brianza": "MB", "Monza and Brianza": "MB", "Napoli": "NA",
    "Naples": "NA", "Novara": "NO", "Nuoro": "NU", "Oristano": "OR",
    "Padova": "PD", "Palermo": "PA", "Parma": "PR", "Pavia": "PV",
    "Perugia": "PG", "Pesaro e Urbino": "PU", "Pescara": "PE",
    "Piacenza": "PC", "Pisa": "PI", "Pistoia": "PT", "Pordenone": "PN",
    "Potenza": "PZ", "Prato": "PO", "Ragusa": "RG", "Ravenna": "RA",
    "Reggio Calabria": "RC", "Reggio Emilia": "RE", "Reggio nell'Emilia": "RE",
    "Rieti": "RI", "Rimini": "RN", "Roma": "RM", "Rome": "RM",
    "Rovigo": "RO", "Salerno": "SA", "Sassari": "SS", "Savona": "SV",
    "Siena": "SI", "Siracusa": "SR", "Syracuse": "SR", "Sondrio": "SO",
    "Sud Sardegna": "SU", "Taranto": "TA", "Teramo": "TE", "Terni": "TR",
    "Torino": "TO", "Turin": "TO", "Trapani": "TP", "Trento": "TN",
    "Treviso": "TV", "Trieste": "TS", "Udine": "UD", "Varese": "VA",
    "Venezia": "VE", "Venice": "VE", "Verbano-Cusio-Ossola": "VB",
    "Vercelli": "VC", "Verona": "VR", "Vibo Valentia": "VV", "Vicenza": "VI",
    "Viterbo": "VT",
}

# ==============================================================================
# LOGGING
# ==============================================================================

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger(__name__)

# Graceful shutdown flag
_shutdown_requested = False


# ==============================================================================
# DATA CLASSES
# ==============================================================================

@dataclass(frozen=True)
class BeachOSM:
    """Rappresenta una spiaggia estratta da OSM."""
    osm_type: str   # "way" | "relation"
    osm_id: int
    lat: float
    lng: float
    name: Optional[str]
    region_hint: str  # Nome regione dalla relation admin
    water_type: str  # "sea", "river", "lake", "unknown"

    @property
    def unique_key(self) -> Tuple[str, int]:
        """Chiave univoca per deduplicazione."""
        return (self.osm_type, self.osm_id)

    @property
    def is_marine(self) -> bool:
        """Determina se la spiaggia è marina."""
        return self.water_type == "sea"

    @property
    def is_inland_water(self) -> bool:
        """Determina se la spiaggia è su acque interne (fiume/lago)."""
        return self.water_type in ("river", "lake")


@dataclass(frozen=True)
class RegionArea:
    """Rappresenta una regione italiana (admin_level=4)."""
    name: str
    rel_id: int

    @property
    def area_id(self) -> int:
        """ID area Overpass (3600000000 + relation_id)."""
        return 3600000000 + self.rel_id


@dataclass
class ProcessingStats:
    """Statistiche di elaborazione."""
    regions_total: int = 0
    regions_ok: int = 0
    regions_failed: int = 0
    beaches_found: int = 0
    nominatim_calls: int = 0
    nominatim_cached: int = 0
    nominatim_errors: int = 0
    nominatim_fallback_calls: int = 0
    nominatim_fallback_success: int = 0
    overpass_retries: int = 0
    nominatim_retries: int = 0
    start_time: float = field(default_factory=time.time)
    error_details: List[str] = field(default_factory=list)

    def elapsed(self) -> float:
        return time.time() - self.start_time

    def add_error(self, error_msg: str) -> None:
        """Aggiunge un errore al log dettagliato."""
        self.error_details.append(f"[{time.strftime('%H:%M:%S')}] {error_msg}")

    def summary(self) -> str:
        return (
            f"Regioni: {self.regions_ok}/{self.regions_total} OK, "
            f"{self.regions_failed} fallite | "
            f"Spiagge: {self.beaches_found} | "
            f"Nominatim: {self.nominatim_calls} chiamate, "
            f"{self.nominatim_cached} cache hit, "
            f"{self.nominatim_errors} errori, "
            f"{self.nominatim_fallback_calls} fallback (zoom 18), "
            f"{self.nominatim_fallback_success} successi | "
            f"Retry: Overpass={self.overpass_retries}, Nominatim={self.nominatim_retries} | "
            f"Tempo: {self.elapsed():.1f}s"
        )


@dataclass
class CircuitBreakerState:
    """Stato del circuit breaker per un endpoint."""
    failures: int = 0
    last_failure_time: float = 0.0
    is_open: bool = False

    def record_failure(self) -> None:
        """Registra un fallimento."""
        self.failures += 1
        self.last_failure_time = time.time()
        if self.failures >= CIRCUIT_BREAKER_THRESHOLD:
            self.is_open = True
            logger.warning(f"Circuit breaker aperto dopo {self.failures} fallimenti")

    def record_success(self) -> None:
        """Registra un successo e resetta il contatore."""
        self.failures = 0
        self.is_open = False

    def can_attempt(self) -> bool:
        """Verifica se è possibile tentare una richiesta."""
        if not self.is_open:
            return True

        # Verifica se è passato abbastanza tempo per ritentare
        if time.time() - self.last_failure_time >= CIRCUIT_BREAKER_TIMEOUT:
            logger.info("Circuit breaker: tentativo di recovery")
            self.is_open = False
            self.failures = 0
            return True

        return False


class CircuitBreakerManager:
    """Gestisce i circuit breaker per tutti gli endpoint."""

    def __init__(self):
        self.breakers: Dict[str, CircuitBreakerState] = {}

    def get_breaker(self, endpoint: str) -> CircuitBreakerState:
        """Ottiene o crea un circuit breaker per l'endpoint."""
        if endpoint not in self.breakers:
            self.breakers[endpoint] = CircuitBreakerState()
        return self.breakers[endpoint]

    def filter_available_endpoints(self, endpoints: List[str]) -> List[str]:
        """Filtra gli endpoint disponibili (circuito chiuso)."""
        available = []
        for endpoint in endpoints:
            breaker = self.get_breaker(endpoint)
            if breaker.can_attempt():
                available.append(endpoint)
        return available


# ==============================================================================
# UTILITY FUNCTIONS
# ==============================================================================

def setup_signal_handlers() -> None:
    """Configura i gestori di segnale per shutdown graceful."""
    def signal_handler(signum, frame):
        global _shutdown_requested
        sig_name = signal.Signals(signum).name
        logger.warning(f"Ricevuto segnale {sig_name}, terminazione in corso...")
        _shutdown_requested = True

    signal.signal(signal.SIGINT, signal_handler)
    signal.signal(signal.SIGTERM, signal_handler)


def check_shutdown() -> bool:
    """Verifica se è stato richiesto lo shutdown."""
    return _shutdown_requested


def validate_email(email: str) -> bool:
    """Valida un indirizzo email."""
    return bool(EMAIL_RE.match(email))


def validate_url(url: str) -> bool:
    """Valida un URL."""
    try:
        result = urlparse(url)
        return all([result.scheme in ('http', 'https'), result.netloc])
    except Exception:
        return False


def validate_coordinates(lat: float, lng: float) -> bool:
    """Valida coordinate geografiche."""
    if not isinstance(lat, (int, float)) or not isinstance(lng, (int, float)):
        return False

    # Controlla NaN e infiniti
    if not (float('-inf') < lat < float('inf')) or not (float('-inf') < lng < float('inf')):
        return False

    return (VALID_LAT_RANGE[0] <= lat <= VALID_LAT_RANGE[1] and
            VALID_LNG_RANGE[0] <= lng <= VALID_LNG_RANGE[1])


def check_disk_space(path: Path, required_mb: int = MIN_DISK_SPACE_MB) -> bool:
    """Verifica che ci sia spazio disco sufficiente."""
    try:
        import shutil
        stat = shutil.disk_usage(path.parent if path.is_file() else path)
        available_mb = stat.free / (1024 * 1024)
        return available_mb >= required_mb
    except Exception as e:
        logger.warning(f"Impossibile verificare spazio disco: {e}")
        return True  # Procedi comunque in caso di errore


def get_file_size_mb(path: Path) -> float:
    """Ritorna la dimensione di un file in MB."""
    try:
        if path.exists():
            return path.stat().st_size / (1024 * 1024)
        return 0.0
    except Exception:
        return 0.0


def sanitize_csv_field(value: str) -> str:
    """Sanitizza un campo CSV per prevenire injection."""
    if not value:
        return value

    # Rimuovi caratteri potenzialmente pericolosi all'inizio
    dangerous_prefixes = ('=', '+', '-', '@', '\t', '\r')
    if value.startswith(dangerous_prefixes):
        value = "'" + value

    # Escape quote doppie
    value = value.replace('"', '""')

    return value


def slugify(text: str, max_length: int = 100) -> str:
    """
    Genera uno slug URL-safe da un testo.
    
    Args:
        text: Testo da convertire
        max_length: Lunghezza massima dello slug
    
    Returns:
        Slug normalizzato
    """
    text = text.strip().lower()
    # Normalizza unicode e rimuovi diacritici
    text = unicodedata.normalize("NFKD", text)
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    # Mantieni solo alfanumerici e spazi/trattini
    text = re.sub(r"[^a-z0-9\s-]", "", text)
    # Sostituisci spazi multipli con singolo trattino
    text = re.sub(r"[\s_-]+", "-", text).strip("-")
    # Tronca se necessario
    if len(text) > max_length:
        text = text[:max_length].rsplit("-", 1)[0]
    return text


def generate_unique_slug(base_slug: str, osm_type: str, osm_id: int) -> str:
    """
    Genera uno slug garantito unico appendendo un hash delle coordinate OSM.
    
    Args:
        base_slug: Slug base generato dal nome
        osm_type: Tipo OSM (way/relation)
        osm_id: ID OSM
    
    Returns:
        Slug con suffisso hash per unicità
    """
    # Genera hash corto ma unico
    unique_str = f"{osm_type}-{osm_id}"
    hash_suffix = hashlib.md5(unique_str.encode()).hexdigest()[:6]
    return f"{base_slug}-{hash_suffix}"


def format_eta(seconds: Optional[float]) -> str:
    """Formatta secondi in stringa leggibile (es. '2h 15m')."""
    if seconds is None or seconds < 0:
        return "?"
    seconds = int(seconds + 0.5)
    if seconds < 60:
        return f"{seconds}s"
    minutes, secs = divmod(seconds, 60)
    if minutes < 60:
        return f"{minutes}m {secs}s"
    hours, mins = divmod(minutes, 60)
    return f"{hours}h {mins}m"


def get_default_output_path() -> Path:
    """Ritorna il path di output di default (cross-platform)."""
    # Prova Downloads, altrimenti home directory
    downloads = Path.home() / "Downloads"
    if downloads.exists():
        return downloads / "spiagge_libere.csv"
    return Path.home() / "spiagge_libere.csv"


def get_default_output_paths() -> Tuple[Path, Path]:
    """Ritorna i path di output di default per i due file (mare e acque interne)."""
    # Prova Downloads, altrimenti home directory
    downloads = Path.home() / "Downloads"
    if downloads.exists():
        return (
            downloads / "spiagge_marine.csv",
            downloads / "spiagge_fiume_lago.csv"
        )
    return (
        Path.home() / "spiagge_marine.csv",
        Path.home() / "spiagge_fiume_lago.csv"
    )


def get_default_cache_path() -> Path:
    """Ritorna il path della cache di default."""
    # Usa directory XDG-compliant se disponibile
    cache_dir = os.environ.get("XDG_CACHE_HOME")
    if cache_dir:
        base = Path(cache_dir)
    else:
        base = Path.home() / ".cache"

    app_cache = base / "yeah-science-beach"
    app_cache.mkdir(parents=True, exist_ok=True)
    return app_cache / "nominatim_cache.json"


def validate_output_path(path: Path) -> Path:
    """
    Valida e normalizza il path di output.
    
    Raises:
        ValueError: Se il path non è valido
    """
    path = path.resolve()
    
    if path.is_dir():
        raise ValueError(f"Il path è una directory, non un file: {path}")
    
    if path.suffix.lower() != ".csv":
        raise ValueError(f"L'estensione deve essere .csv: {path}")
    
    # Verifica che la directory parent esista
    if not path.parent.exists():
        raise ValueError(f"La directory non esiste: {path.parent}")
    
    return path


# ==============================================================================
# OVERPASS API
# ==============================================================================

def build_regions_query(timeout_s: int) -> str:
    """Costruisce la query Overpass per ottenere le regioni italiane."""
    return f"""
[out:json][timeout:{timeout_s}];
area["ISO3166-1"="IT"]["admin_level"="2"]->.italy;
(
  relation["boundary"="administrative"]["admin_level"="4"](area.italy);
);
out ids tags;
""".strip()


def build_beaches_query(area_id: int, timeout_s: int) -> str:
    """
    Costruisce la query Overpass per le spiagge libere in un'area.

    Filtri applicati:
    - natural=beach
    - Esclude leisure=beach_resort
    - Esclude tourism=beach_resort
    - Esclude fee=yes
    - Esclude access=private/no
    """
    return f"""
[out:json][timeout:{timeout_s}];
area({area_id})->.searchArea;
(
  way["natural"="beach"]
      ["leisure"!="beach_resort"]
      ["tourism"!="beach_resort"]
      ["fee"!="yes"]
      ["access"!="private"]
      ["access"!="no"](area.searchArea);
  relation["natural"="beach"]
      ["leisure"!="beach_resort"]
      ["tourism"!="beach_resort"]
      ["fee"!="yes"]
      ["access"!="private"]
      ["access"!="no"](area.searchArea);
);
out center tags;
""".strip()


def fetch_overpass(
    query: str,
    endpoints: List[str],
    timeout_s: int,
    max_retries: int = 3,
    circuit_breaker: Optional[CircuitBreakerManager] = None,
    stats: Optional[ProcessingStats] = None,
) -> Dict[str, Any]:
    """
    Esegue una query Overpass con fallback su più endpoint, exponential backoff e circuit breaker.

    Args:
        query: Query Overpass QL
        endpoints: Lista di URL endpoint
        timeout_s: Timeout HTTP in secondi
        max_retries: Numero massimo di retry per endpoint
        circuit_breaker: Manager per circuit breaker
        stats: Statistiche di elaborazione

    Returns:
        Risposta JSON parsata

    Raises:
        RuntimeError: Se tutti gli endpoint falliscono
    """
    errors: List[str] = []
    cb_manager = circuit_breaker or CircuitBreakerManager()

    # Filtra endpoint disponibili
    available_endpoints = cb_manager.filter_available_endpoints(endpoints)

    if not available_endpoints:
        # Tutti gli endpoint sono in circuit breaker aperto
        # Forza un tentativo sull'endpoint meno recentemente fallito
        logger.warning("Tutti gli endpoint in circuit breaker, tentativo di recovery...")
        oldest_failure = min(
            cb_manager.breakers.items(),
            key=lambda x: x[1].last_failure_time
        )
        available_endpoints = [oldest_failure[0]]

    for endpoint in available_endpoints:
        breaker = cb_manager.get_breaker(endpoint)

        for attempt in range(max_retries):
            # Controlla shutdown
            if check_shutdown():
                raise KeyboardInterrupt("Shutdown richiesto")

            try:
                # Exponential backoff: 2^attempt secondi
                if attempt > 0:
                    backoff = min(2 ** attempt, 60)  # Max 60 secondi
                    logger.debug(f"Backoff: attendo {backoff}s prima del retry...")
                    time.sleep(backoff)
                    if stats:
                        stats.overpass_retries += 1

                logger.debug(f"Overpass: {endpoint} (tentativo {attempt + 1}/{max_retries})")

                response = requests.post(
                    endpoint,
                    data={"data": query},
                    timeout=timeout_s,
                    headers={"User-Agent": DEFAULT_USER_AGENT},
                )

                if response.status_code == 429:
                    wait_time = 30 * (2 ** attempt)  # Exponential backoff
                    logger.warning(f"Rate limit, attendo {wait_time}s...")
                    time.sleep(wait_time)
                    continue

                if response.status_code == 504:
                    logger.warning("Gateway timeout, provo altro endpoint...")
                    break

                response.raise_for_status()
                data = response.json()

                # Validazione base della risposta
                if not isinstance(data, dict):
                    raise ValueError("Risposta non è un dizionario JSON")

                # Successo: resetta circuit breaker
                breaker.record_success()
                return data

            except requests.exceptions.Timeout:
                error_msg = f"{endpoint}: Timeout dopo {timeout_s}s"
                errors.append(error_msg)
                logger.debug(error_msg)
            except requests.exceptions.ConnectionError as e:
                error_msg = f"{endpoint}: Connessione fallita - {str(e)[:100]}"
                errors.append(error_msg)
                logger.debug(error_msg)
            except requests.exceptions.HTTPError as e:
                error_msg = f"{endpoint}: HTTP {response.status_code}"
                errors.append(error_msg)
                logger.debug(error_msg)
            except json.JSONDecodeError as e:
                error_msg = f"{endpoint}: Risposta JSON non valida - {str(e)[:100]}"
                errors.append(error_msg)
                logger.debug(error_msg)
            except Exception as e:
                error_msg = f"{endpoint}: {type(e).__name__}: {str(e)[:100]}"
                errors.append(error_msg)
                logger.debug(error_msg)

        # Tutti i retry falliti per questo endpoint
        breaker.record_failure()
        if stats:
            stats.add_error(f"Overpass endpoint fallito: {endpoint}")

    logger.error("Tutti gli endpoint Overpass hanno fallito:")
    for err in errors[-10:]:  # Mostra solo gli ultimi 10 errori
        logger.error(f"  - {err}")

    if stats:
        stats.add_error(f"Tutti gli endpoint Overpass falliti dopo {len(errors)} tentativi")

    raise RuntimeError("Nessun endpoint Overpass disponibile")


def parse_regions(data: Dict[str, Any]) -> List[RegionArea]:
    """Parsa la risposta Overpass e estrae le regioni italiane."""
    regions: List[RegionArea] = []

    for element in data.get("elements", []):
        if element.get("type") != "relation":
            continue

        rel_id = element.get("id")
        if not rel_id:
            continue

        tags = element.get("tags") or {}
        name = tags.get("name", "").strip()

        if not name:
            continue

        # Filtra solo regioni italiane verificando il codice ISO3166-2
        iso_code = tags.get("ISO3166-2", "").strip()

        # Le regioni italiane hanno codice ISO3166-2 che inizia con "IT-"
        if not iso_code.startswith("IT-"):
            logger.debug(f"Scartata regione non italiana: {name} (ISO: {iso_code})")
            continue

        regions.append(RegionArea(name=name, rel_id=int(rel_id)))

    # Ordina alfabeticamente per riproducibilità
    return sorted(regions, key=lambda r: r.name)


def determine_water_type_from_nominatim(nominatim_data: Dict[str, Any], region_hint: str = "") -> str:
    """
    Determina il tipo di acqua usando i dati di Nominatim.

    Args:
        nominatim_data: Risposta JSON di Nominatim
        region_hint: Nome della regione italiana

    Returns:
        Tipo di acqua: "sea", "river", "lake", o "unknown"
    """
    # Controlla il campo display_name per parole chiave
    display_name = nominatim_data.get("display_name", "").lower()

    # Cerca parole chiave per laghi
    lake_keywords = ["lago", "lake", "lac", "see"]
    for keyword in lake_keywords:
        if keyword in display_name:
            return "lake"

    # Cerca parole chiave per fiumi
    river_keywords = ["fiume", "river", "rivière", "fluss", "torrente", "stream"]
    for keyword in river_keywords:
        if keyword in display_name:
            return "river"

    # Controlla il campo "address" per water bodies
    address = nominatim_data.get("address", {})

    # Alcuni esempi di campi che Nominatim può restituire:
    # - water: nome del corpo d'acqua
    # - lake: nome del lago
    # - sea: nome del mare
    # - bay: nome della baia

    if "lake" in address or "water" in address:
        water_name = (address.get("lake") or address.get("water") or "").lower()
        # Se il nome contiene "lago" o "lake", è un lago
        if any(kw in water_name for kw in lake_keywords):
            return "lake"

    if "sea" in address or "bay" in address or "ocean" in address:
        return "sea"

    # Controlla se la regione è senza sbocco sul mare
    if region_hint in LANDLOCKED_REGIONS:
        # Le spiagge in regioni senza mare sono su laghi o fiumi
        return "lake"

    # Default: mare (la maggior parte delle spiagge italiane è marina)
    return "sea"


def determine_water_type(tags: Dict[str, str], lat: float, lng: float, region_hint: str = "") -> str:
    """
    Determina il tipo di acqua dalla spiaggia basandosi sui tag OSM.

    Questa funzione è usata durante il parsing OSM, prima di avere i dati Nominatim.
    Usa solo i tag espliciti OSM e la regione come fallback.

    Args:
        tags: Tag OSM dell'elemento
        lat: Latitudine
        lng: Longitudine
        region_hint: Nome della regione italiana

    Returns:
        Tipo di acqua: "sea", "river", "lake", o "unknown"
    """
    # Controlla tag espliciti (hanno priorità massima)
    water = tags.get("water", "").lower()
    if water in ("sea", "ocean"):
        return "sea"
    if water in ("river", "canal"):
        return "river"
    if water in ("lake", "reservoir", "pond", "lagoon"):
        return "lake"

    # Controlla tag tidal (solo il mare ha maree)
    tidal = tags.get("tidal", "").lower()
    if tidal == "yes":
        return "sea"

    # Controlla tag saltwater
    saltwater = tags.get("saltwater", "").lower()
    if saltwater == "yes":
        return "sea"

    # Controlla se la regione è senza sbocco sul mare
    if region_hint in LANDLOCKED_REGIONS:
        # Le spiagge in regioni senza mare sono su laghi o fiumi
        return "lake"

    # Classificazione iniziale come "unknown" - sarà determinata con Nominatim
    return "unknown"


def parse_beaches(data: Dict[str, Any], region_hint: str) -> List[BeachOSM]:
    """Parsa la risposta Overpass e estrae le spiagge."""
    beaches: List[BeachOSM] = []

    # Validazione struttura dati
    if not isinstance(data, dict):
        logger.warning("Risposta Overpass non è un dizionario")
        return beaches

    elements = data.get("elements")
    if not isinstance(elements, list):
        logger.warning("Campo 'elements' mancante o non valido")
        return beaches

    for element in elements:
        if not isinstance(element, dict):
            continue

        osm_type = element.get("type")
        if osm_type not in ("way", "relation"):
            continue

        osm_id = element.get("id")
        if not osm_id:
            continue

        # Coordinate dal centro
        center = element.get("center") or {}
        lat = center.get("lat")
        lng = center.get("lon")

        if lat is None or lng is None:
            logger.debug(f"Spiaggia senza coordinate: {osm_type}/{osm_id}")
            continue

        # Validazione coordinate
        try:
            lat_f = float(lat)
            lng_f = float(lng)
        except (ValueError, TypeError):
            logger.warning(f"Coordinate non valide per {osm_type}/{osm_id}: lat={lat}, lng={lng}")
            continue

        if not validate_coordinates(lat_f, lng_f):
            logger.warning(f"Coordinate fuori range per {osm_type}/{osm_id}: {lat_f}, {lng_f}")
            continue

        tags = element.get("tags") or {}
        name = tags.get("name")
        if isinstance(name, str):
            name = name.strip() or None

        # Determina il tipo di acqua (passando region_hint per regioni senza mare)
        water_type = determine_water_type(tags, lat_f, lng_f, region_hint)

        beaches.append(BeachOSM(
            osm_type=osm_type,
            osm_id=int(osm_id),
            lat=lat_f,
            lng=lng_f,
            name=name,
            region_hint=region_hint,
            water_type=water_type,
        ))

    return beaches


# ==============================================================================
# NOMINATIM API
# ==============================================================================

class NominatimCache:
    """Cache persistente per le chiamate Nominatim con atomic writes."""

    def __init__(self, cache_path: Path, save_interval: int = 20):
        self.cache_path = cache_path
        self.save_interval = save_interval
        self.data: Dict[str, Any] = {}
        self.dirty_count = 0
        self._load()

    def _load(self) -> None:
        """Carica la cache da disco."""
        if not self.cache_path.exists():
            logger.debug("Cache non presente, inizializzazione nuova cache")
            return

        # Verifica dimensione cache
        cache_size_mb = get_file_size_mb(self.cache_path)
        if cache_size_mb > MAX_CACHE_SIZE_MB:
            logger.warning(
                f"Cache troppo grande ({cache_size_mb:.1f}MB), verrà ricreata. "
                f"Limite: {MAX_CACHE_SIZE_MB}MB"
            )
            # Backup della vecchia cache
            backup_path = self.cache_path.with_suffix(".bak")
            try:
                self.cache_path.rename(backup_path)
                logger.info(f"Cache precedente salvata in: {backup_path}")
            except Exception as e:
                logger.warning(f"Impossibile creare backup cache: {e}")
            return

        try:
            with open(self.cache_path, "r", encoding="utf-8") as f:
                loaded_data = json.load(f)

            # Validazione struttura
            if not isinstance(loaded_data, dict):
                raise ValueError("Cache non è un dizionario")

            self.data = loaded_data
            logger.info(f"Cache caricata: {len(self.data)} entries ({cache_size_mb:.1f}MB)")

        except (json.JSONDecodeError, IOError, ValueError) as e:
            logger.warning(f"Cache corrotta, ricreo: {e}")
            # Backup della cache corrotta
            if self.cache_path.exists():
                backup_path = self.cache_path.with_suffix(".corrupted")
                try:
                    self.cache_path.rename(backup_path)
                    logger.info(f"Cache corrotta salvata in: {backup_path}")
                except Exception:
                    pass
            self.data = {}

    def save(self, force: bool = False) -> None:
        """Salva la cache su disco con atomic write."""
        if not force and self.dirty_count < self.save_interval:
            return

        # Verifica spazio disco
        if not check_disk_space(self.cache_path):
            logger.error(f"Spazio disco insufficiente per salvare cache (minimo {MIN_DISK_SPACE_MB}MB)")
            return

        try:
            # Atomic write: scrivi su file temporaneo e poi rinomina
            temp_path = self.cache_path.with_suffix(".tmp")

            with open(temp_path, "w", encoding="utf-8") as f:
                json.dump(self.data, f, ensure_ascii=False, indent=2)

            # Atomic replace
            temp_path.replace(self.cache_path)

            self.dirty_count = 0
            logger.debug(f"Cache salvata: {len(self.data)} entries")

        except IOError as e:
            logger.error(f"Errore salvataggio cache: {e}")
            # Rimuovi file temporaneo se esiste
            if temp_path.exists():
                try:
                    temp_path.unlink()
                except Exception:
                    pass

    def get(self, lat: float, lng: float) -> Optional[Dict[str, Any]]:
        """Recupera un risultato dalla cache."""
        key = f"{lat:.5f},{lng:.5f}"
        return self.data.get(key)

    def set(self, lat: float, lng: float, value: Dict[str, Any]) -> None:
        """Memorizza un risultato nella cache."""
        key = f"{lat:.5f},{lng:.5f}"
        self.data[key] = value
        self.dirty_count += 1
        self.save()


def nominatim_reverse(
    lat: float,
    lng: float,
    user_agent: str,
    email: Optional[str] = None,
    pause_s: float = 1.1,
    zoom: int = 10,
    stats: Optional[ProcessingStats] = None,
) -> Dict[str, Any]:
    """
    Esegue geocoding inverso via Nominatim con exponential backoff.

    Args:
        lat: Latitudine
        lng: Longitudine
        user_agent: User-Agent per le richieste
        email: Email di contatto (opzionale ma consigliata)
        pause_s: Pausa tra richieste (policy OSM: min 1s)
        zoom: Livello di zoom (10=città, 18=edificio) - valori più alti = più dettagli
        stats: Statistiche di elaborazione

    Returns:
        Risposta JSON di Nominatim
    """
    # Validazione coordinate
    if not validate_coordinates(lat, lng):
        raise ValueError(f"Coordinate non valide: {lat}, {lng}")

    params: Dict[str, Any] = {
        "format": "jsonv2",
        "lat": f"{lat:.7f}",
        "lon": f"{lng:.7f}",
        "accept-language": "it",
        "zoom": zoom,
        "addressdetails": 1,
    }

    if email:
        params["email"] = email

    headers = {"User-Agent": user_agent}

    max_retries = 4

    for attempt in range(max_retries):
        # Controlla shutdown
        if check_shutdown():
            raise KeyboardInterrupt("Shutdown richiesto")

        try:
            # Exponential backoff per retry
            if attempt > 0:
                backoff = min(pause_s * (2 ** attempt), 30)  # Max 30 secondi
                logger.debug(f"Nominatim retry {attempt}: attendo {backoff:.1f}s...")
                time.sleep(backoff)
                if stats:
                    stats.nominatim_retries += 1

            response = requests.get(
                NOMINATIM_REVERSE_URL,
                params=params,
                headers=headers,
                timeout=30,
            )

            if response.status_code == 429:
                # Rate limit: backoff esponenziale aggressivo
                wait_time = pause_s * (3 ** (attempt + 1))
                logger.warning(f"Nominatim rate limit, attendo {wait_time:.1f}s...")
                time.sleep(wait_time)
                continue

            if response.status_code == 404:
                # Nessun risultato trovato - non è un errore, ritorna oggetto vuoto
                logger.debug(f"Nominatim: nessun risultato per {lat},{lng}")
                time.sleep(pause_s)  # Rispetta comunque rate limit
                return {}

            response.raise_for_status()

            # Parse JSON
            data = response.json()

            # Validazione base risposta
            if not isinstance(data, dict):
                raise ValueError("Risposta Nominatim non è un dizionario")

            # Rispetta rate limit
            time.sleep(pause_s)
            return data

        except requests.exceptions.Timeout:
            logger.debug(f"Nominatim timeout (tentativo {attempt + 1}/{max_retries})")
            if attempt == max_retries - 1:
                if stats:
                    stats.add_error(f"Nominatim timeout per {lat},{lng}")
                raise

        except requests.exceptions.ConnectionError as e:
            logger.debug(f"Nominatim connection error (tentativo {attempt + 1}/{max_retries}): {e}")
            if attempt == max_retries - 1:
                if stats:
                    stats.add_error(f"Nominatim connection error per {lat},{lng}")
                raise

        except json.JSONDecodeError as e:
            logger.warning(f"Nominatim JSON decode error: {e}")
            if attempt == max_retries - 1:
                if stats:
                    stats.add_error(f"Nominatim JSON error per {lat},{lng}")
                raise

        except requests.exceptions.RequestException as e:
            logger.debug(f"Nominatim request error (tentativo {attempt + 1}/{max_retries}): {e}")
            if attempt == max_retries - 1:
                if stats:
                    stats.add_error(f"Nominatim request error per {lat},{lng}: {str(e)[:100]}")
                raise

    raise RuntimeError("Nominatim: max retry raggiunti")


def extract_admin_fields(nominatim_response: Dict[str, Any]) -> Tuple[str, str, str]:
    """
    Estrae regione, provincia e comune dalla risposta Nominatim.
    
    Returns:
        Tupla (region, province_sigla, comune)
    """
    address = nominatim_response.get("address") or {}
    
    # Regione
    region = address.get("state") or address.get("region") or ""
    
    # Comune (vari livelli possibili)
    comune = (
        address.get("city")
        or address.get("town")
        or address.get("village")
        or address.get("municipality")
        or address.get("hamlet")
        or address.get("locality")
        or ""
    )
    
    # Provincia -> sigla
    province_raw = address.get("province") or address.get("county") or ""
    province_sigla = ""
    
    if province_raw:
        province_raw = province_raw.strip()
        
        # Se è già una sigla
        if SIGLA_PROVINCIA_RE.match(province_raw.upper()):
            province_sigla = province_raw.upper()
        else:
            # Rimuovi prefisso "Provincia di"
            cleaned = re.sub(
                r"^(Provincia|Province)\s+(di|of)\s+",
                "",
                province_raw,
                flags=re.IGNORECASE
            ).strip()
            
            # Cerca nel mapping
            province_sigla = (
                PROVINCE_NAME_TO_SIGLA.get(cleaned)
                or PROVINCE_NAME_TO_SIGLA.get(province_raw)
                or ""
            )
    
    return region, province_sigla, comune


# ==============================================================================
# OUTPUT GENERATION
# ==============================================================================

def build_google_maps_urls(lat: float, lng: float) -> Tuple[str, str]:
    """
    Genera URL Google Maps per una coordinata.
    
    Returns:
        Tupla (maps_url_raw, embed_url)
    """
    maps_url = f"https://www.google.com/maps?q={lat:.7f},{lng:.7f}"
    embed_url = f"https://maps.google.com/maps?q={lat:.7f},{lng:.7f}&hl=it&z=16&output=embed"
    return maps_url, embed_url


def generate_csv_row(
    beach: BeachOSM,
    region: str,
    province: str,
    comune: str,
    comune_counter: Dict[str, int],
) -> Dict[str, str]:
    """
    Genera una riga CSV per una spiaggia con sanitizzazione dei campi.

    Args:
        beach: Dati spiaggia da OSM
        region: Nome regione
        province: Sigla provincia
        comune: Nome comune
        comune_counter: Counter per generare nomi univoci

    Returns:
        Dizionario con i campi CSV sanitizzati
    """
    # Genera titolo
    if beach.name:
        title = beach.name
    else:
        base = comune.strip() if comune else "Spiaggia"
        comune_counter.setdefault(base, 0)
        comune_counter[base] += 1
        title = f"{base} {comune_counter[base]}"

    # Genera slug univoco (con hash per evitare collisioni)
    base_slug = slugify(title)
    slug = generate_unique_slug(base_slug, beach.osm_type, beach.osm_id)

    # URL Google Maps
    maps_url, embed_url = build_google_maps_urls(beach.lat, beach.lng)

    # Sanitizza tutti i campi testuali
    return {
        "id": "",  # Vuoto, generato dal sistema di destinazione
        "title": sanitize_csv_field(title),
        "slug": slug,  # Slug è già safe per design
        "maps_url_raw": maps_url,
        "embed_google_maps_link": embed_url,
        "lat": f"{beach.lat:.7f}",
        "lng": f"{beach.lng:.7f}",
        "region": sanitize_csv_field(region),
        "province": sanitize_csv_field(province),
        "comune": sanitize_csv_field(comune),
        "description": "",
        "image_urls": "[]",
    }


def validate_csv_row(row: Dict[str, str], columns: List[str]) -> bool:
    """Verifica che una riga abbia tutte le colonne richieste."""
    missing = set(columns) - set(row.keys())
    if missing:
        logger.warning(f"Colonne mancanti nella riga: {missing}")
        return False
    return True


def write_csv(
    rows: List[Dict[str, str]],
    output_path: Path,
    columns: List[str],
) -> None:
    """
    Scrive le righe in un file CSV con backup automatico e atomic write.

    Args:
        rows: Lista di dizionari (righe)
        output_path: Path del file di output
        columns: Lista ordinata delle colonne
    """
    # Valida tutte le righe
    valid_rows = [r for r in rows if validate_csv_row(r, columns)]

    if len(valid_rows) != len(rows):
        logger.warning(
            f"Scartate {len(rows) - len(valid_rows)} righe non valide"
        )

    if not valid_rows:
        logger.warning(f"Nessuna riga valida da scrivere in {output_path}")
        return

    # Verifica spazio disco
    if not check_disk_space(output_path):
        raise RuntimeError(f"Spazio disco insufficiente (minimo {MIN_DISK_SPACE_MB}MB)")

    # Backup del file esistente
    if output_path.exists():
        backup_path = output_path.with_suffix(".csv.bak")
        try:
            # Usa copy invece di rename per evitare problemi cross-filesystem
            import shutil
            shutil.copy2(output_path, backup_path)
            logger.info(f"Backup creato: {backup_path}")
        except Exception as e:
            logger.warning(f"Impossibile creare backup: {e}")

    # Atomic write: scrivi su file temporaneo
    temp_path = output_path.with_suffix(".tmp")

    try:
        with open(temp_path, "w", encoding="utf-8", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=columns, extrasaction="ignore")
            writer.writeheader()
            writer.writerows(valid_rows)

        # Atomic replace
        temp_path.replace(output_path)

        logger.info(f"CSV scritto: {len(valid_rows)} righe in {output_path}")

    except Exception as e:
        # Cleanup in caso di errore
        if temp_path.exists():
            try:
                temp_path.unlink()
            except Exception:
                pass
        raise RuntimeError(f"Errore scrittura CSV: {e}") from e


# ==============================================================================
# MAIN WORKFLOW
# ==============================================================================

def fetch_all_regions(
    endpoints: List[str],
    timeout_s: int,
    circuit_breaker: CircuitBreakerManager,
    stats: ProcessingStats,
) -> List[RegionArea]:
    """Scarica l'elenco delle regioni italiane."""
    logger.info("Scaricamento elenco regioni italiane...")

    query = build_regions_query(timeout_s)
    data = fetch_overpass(query, endpoints, timeout_s, circuit_breaker=circuit_breaker, stats=stats)
    regions = parse_regions(data)

    if not regions:
        error_msg = "Nessuna regione trovata (verifica connettività)"
        stats.add_error(error_msg)
        raise RuntimeError(error_msg)

    logger.info(f"Trovate {len(regions)} regioni")
    return regions


def fetch_beaches_for_regions(
    regions: List[RegionArea],
    endpoints: List[str],
    timeout_s: int,
    request_timeout_s: int,
    retry_sleep_s: int,
    circuit_breaker: CircuitBreakerManager,
    stats: ProcessingStats,
) -> List[BeachOSM]:
    """
    Scarica le spiagge per tutte le regioni con supporto graceful shutdown.

    Returns:
        Lista di spiagge deduplicate
    """
    unique_beaches: Dict[Tuple[str, int], BeachOSM] = {}
    stats.regions_total = len(regions)

    for i, region in enumerate(regions, start=1):
        # Controlla shutdown
        if check_shutdown():
            logger.warning(f"Shutdown richiesto - processate {i-1}/{len(regions)} regioni")
            break

        remaining = len(regions) - i

        # Calcola ETA
        if stats.regions_ok > 0:
            avg_time = stats.elapsed() / stats.regions_ok
            eta = avg_time * remaining
        else:
            eta = None

        logger.info(
            f"[{i}/{len(regions)}] {region.name} "
            f"(rimanenti: {remaining}, ETA: {format_eta(eta)})"
        )

        query = build_beaches_query(region.area_id, timeout_s)

        try:
            data = fetch_overpass(query, endpoints, request_timeout_s, circuit_breaker=circuit_breaker, stats=stats)
            beaches = parse_beaches(data, region.name)

            for beach in beaches:
                unique_beaches[beach.unique_key] = beach

            stats.regions_ok += 1
            logger.info(f"  -> {len(beaches)} spiagge (totale: {len(unique_beaches)})")

        except KeyboardInterrupt:
            # Propagate shutdown
            raise

        except Exception as e:
            logger.warning(f"  -> Errore: {e}")
            stats.add_error(f"Errore regione {region.name}: {str(e)[:100]}")
            logger.info(f"  -> Attendo {retry_sleep_s}s e riprovo...")
            time.sleep(retry_sleep_s)

            try:
                data = fetch_overpass(query, endpoints, request_timeout_s, circuit_breaker=circuit_breaker, stats=stats)
                beaches = parse_beaches(data, region.name)

                for beach in beaches:
                    unique_beaches[beach.unique_key] = beach

                stats.regions_ok += 1
                logger.info(f"  -> Retry OK: {len(beaches)} spiagge")

            except KeyboardInterrupt:
                raise

            except Exception as e2:
                stats.regions_failed += 1
                error_msg = f"Retry fallito per {region.name}: {str(e2)[:100]}"
                logger.error(f"  -> {error_msg}")
                stats.add_error(error_msg)

    stats.beaches_found = len(unique_beaches)

    # Ordina per regione, tipo e ID per riproducibilità
    return sorted(
        unique_beaches.values(),
        key=lambda b: (b.region_hint, b.osm_type, b.osm_id)
    )


def enrich_with_nominatim(
    beaches: List[BeachOSM],
    cache: NominatimCache,
    user_agent: str,
    email: Optional[str],
    pause_s: float,
    stats: ProcessingStats,
) -> List[Tuple[Dict[str, str], str]]:
    """
    Arricchisce le spiagge con dati Nominatim e genera le righe CSV.

    Returns:
        Lista di tuple (row, water_type) dove row è il dizionario CSV
        e water_type è il tipo di acqua determinato ("sea", "lake", "river")
    """
    results: List[Tuple[Dict[str, str], str]] = []
    comune_counter: Dict[str, int] = {}

    total = len(beaches)

    for i, beach in enumerate(beaches, start=1):
        # Controlla shutdown
        if check_shutdown():
            logger.warning(f"Shutdown richiesto - processate {i-1}/{total} spiagge")
            break

        remaining = total - i

        # Calcola ETA
        if i > 1:
            avg_time = stats.elapsed() / (i - 1)
            eta = avg_time * remaining
        else:
            eta = None

        if i % 50 == 0 or i == 1:
            logger.info(
                f"[Nominatim] {i}/{total} (rimanenti: {remaining}, "
                f"ETA: {format_eta(eta)})"
            )

        # Prova cache
        cached = cache.get(beach.lat, beach.lng)

        if cached:
            stats.nominatim_cached += 1
            nominatim_data = cached
        else:
            try:
                nominatim_data = nominatim_reverse(
                    beach.lat,
                    beach.lng,
                    user_agent,
                    email,
                    pause_s,
                    stats=stats,
                )
                cache.set(beach.lat, beach.lng, nominatim_data)
                stats.nominatim_calls += 1
            except KeyboardInterrupt:
                raise
            except Exception as e:
                logger.debug(f"Nominatim error per {beach.lat},{beach.lng}: {e}")
                stats.nominatim_errors += 1
                nominatim_data = {}

        # Estrai campi admin
        try:
            region, province, comune = extract_admin_fields(nominatim_data)
        except Exception:
            region, province, comune = "", "", ""

        # Fallback regione da OSM
        if not region:
            region = beach.region_hint

        # Determina il tipo di acqua usando i dati Nominatim
        # Se beach.water_type è già definito dai tag OSM (non "unknown"), usalo
        if beach.water_type != "unknown":
            water_type = beach.water_type
        else:
            # Usa Nominatim per determinare il tipo
            water_type = determine_water_type_from_nominatim(nominatim_data, region)

        # Fallback Nominatim con zoom 18 se manca provincia o comune
        if not province or not comune:
            logger.debug(
                f"Nominatim (zoom 10) incompleto per {beach.lat},{beach.lng} "
                f"(provincia={province}, comune={comune}), provo zoom 18..."
            )

            try:
                nominatim_data_zoom18 = nominatim_reverse(
                    beach.lat,
                    beach.lng,
                    user_agent,
                    email,
                    pause_s,
                    zoom=18,  # Zoom massimo per dettagli edificio
                    stats=stats,
                )

                fallback_region, fallback_province, fallback_comune = extract_admin_fields(nominatim_data_zoom18)

                stats.nominatim_fallback_calls += 1

                # Usa i dati di Nominatim zoom 18 solo per i campi mancanti
                if not province and fallback_province:
                    province = fallback_province
                    logger.debug(f"  -> Provincia da Nominatim zoom 18: {province}")
                    stats.nominatim_fallback_success += 1

                if not comune and fallback_comune:
                    comune = fallback_comune
                    logger.debug(f"  -> Comune da Nominatim zoom 18: {comune}")
                    stats.nominatim_fallback_success += 1

                if not region and fallback_region:
                    region = fallback_region

            except KeyboardInterrupt:
                raise
            except Exception as e:
                logger.debug(f"Nominatim zoom 18 error per {beach.lat},{beach.lng}: {e}")

        # Genera riga CSV
        row = generate_csv_row(beach, region, province, comune, comune_counter)
        results.append((row, water_type))

    return results


def main() -> int:
    """Entry point principale."""
    parser = argparse.ArgumentParser(
        description="Estrae spiagge libere italiane da OpenStreetMap e le separa per tipo di acqua",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Esempi:
  %(prog)s                                    # Output in ~/Downloads/spiagge_marine.csv e spiagge_fiume_lago.csv
  %(prog)s -o mare.csv -i fiume_lago.csv     # Output personalizzato
  %(prog)s --dry-run                          # Test con 1 sola regione
  %(prog)s --limit 100                        # Limita a 100 spiagge
  %(prog)s -v                                 # Output verboso
        """,
    )

    parser.add_argument(
        "-o", "--output-marine",
        type=Path,
        default=None,
        dest="output_marine",
        help="File CSV per spiagge marine (default: ~/Downloads/spiagge_marine.csv)",
    )

    parser.add_argument(
        "-i", "--output-inland",
        type=Path,
        default=None,
        dest="output_inland",
        help="File CSV per spiagge di fiume/lago (default: ~/Downloads/spiagge_fiume_lago.csv)",
    )
    
    parser.add_argument(
        "--cache",
        type=Path,
        default=None,
        help=f"File cache Nominatim (default: {get_default_cache_path()})",
    )
    
    parser.add_argument(
        "--email",
        type=str,
        default=None,
        help="Email per Nominatim (consigliata per rate limit)",
    )
    
    parser.add_argument(
        "--pause",
        type=float,
        default=1.1,
        help="Pausa tra chiamate Nominatim in secondi (default: 1.1)",
    )
    
    parser.add_argument(
        "--overpass-timeout",
        type=int,
        default=180,
        help="Timeout query Overpass server-side in secondi (default: 180)",
    )
    
    parser.add_argument(
        "--request-timeout",
        type=int,
        default=200,
        help="Timeout HTTP client in secondi (default: 200)",
    )
    
    parser.add_argument(
        "--retry-sleep",
        type=int,
        default=30,
        help="Pausa prima di retry in secondi (default: 30)",
    )
    
    parser.add_argument(
        "--overpass-url",
        type=str,
        default=None,
        help="Forza un singolo endpoint Overpass",
    )
    
    parser.add_argument(
        "--limit",
        type=int,
        default=0,
        help="Limita il numero di spiagge processate (0 = nessun limite)",
    )
    
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Esegue solo 1 regione (test veloce)",
    )
    
    parser.add_argument(
        "-v", "--verbose",
        action="store_true",
        help="Output verboso (debug)",
    )
    
    parser.add_argument(
        "--version",
        action="version",
        version=f"%(prog)s {__version__}",
    )
    
    args = parser.parse_args()

    # Configura signal handlers per graceful shutdown
    setup_signal_handlers()

    # Configura logging
    if args.verbose:
        logging.getLogger().setLevel(logging.DEBUG)

    logger.info(f"Spiagge Libere Italia v{__version__}")

    # ===== VALIDAZIONE PARAMETRI =====

    # Validazione timeout
    if args.overpass_timeout <= 0 or args.request_timeout <= 0:
        logger.error("I timeout devono essere > 0")
        return 1

    if args.pause < 1.0:
        logger.error("La pausa tra chiamate Nominatim deve essere >= 1.0s (policy OSM)")
        return 1

    if args.retry_sleep < 0:
        logger.error("Il retry sleep deve essere >= 0")
        return 1

    # Validazione email
    if args.email and not validate_email(args.email):
        logger.error(f"Email non valida: {args.email}")
        return 1

    # Validazione URL Overpass personalizzato
    if args.overpass_url and not validate_url(args.overpass_url):
        logger.error(f"URL Overpass non valido: {args.overpass_url}")
        return 1

    # Path di output
    default_marine, default_inland = get_default_output_paths()
    output_marine = args.output_marine or default_marine
    output_inland = args.output_inland or default_inland

    try:
        output_marine = validate_output_path(output_marine)
        output_inland = validate_output_path(output_inland)
    except ValueError as e:
        logger.error(f"Path di output non valido: {e}")
        return 1

    # Verifica spazio disco
    if not check_disk_space(output_marine.parent):
        logger.error(f"Spazio disco insufficiente in {output_marine.parent} (minimo {MIN_DISK_SPACE_MB}MB)")
        return 1

    # Path cache
    cache_path = args.cache or get_default_cache_path()

    # Endpoints
    endpoints = [args.overpass_url] if args.overpass_url else DEFAULT_OVERPASS_ENDPOINTS

    # User agent
    user_agent = DEFAULT_USER_AGENT

    # Stats e circuit breaker
    stats = ProcessingStats()
    circuit_breaker = CircuitBreakerManager()

    logger.info(f"Output mare: {output_marine}")
    logger.info(f"Output fiume/lago: {output_inland}")
    logger.info(f"Cache: {cache_path}")
    logger.info("=" * 60)

    # Variabili per dati parziali (graceful shutdown)
    cache = None
    enriched_data: List[Tuple[Dict[str, str], str]] = []

    try:
        # 1. Scarica elenco regioni
        regions = fetch_all_regions(endpoints, args.overpass_timeout, circuit_breaker, stats)
        
        if args.dry_run:
            logger.info("Modalità dry-run: processo solo 1 regione")
            regions = regions[:1]
        
        # 2. Scarica spiagge per ogni regione
        beaches = fetch_beaches_for_regions(
            regions,
            endpoints,
            args.overpass_timeout,
            args.request_timeout,
            args.retry_sleep,
            circuit_breaker,
            stats,
        )

        if args.limit and args.limit > 0:
            beaches = beaches[:args.limit]
            logger.info(f"Limitato a {args.limit} spiagge")

        logger.info(f"Totale spiagge da processare: {len(beaches)}")

        # 3. Arricchisci tutte le spiagge con Nominatim
        # Durante l'enrichment viene determinato il tipo di acqua (mare/lago/fiume)
        cache = NominatimCache(cache_path)

        logger.info("Elaborazione spiagge con Nominatim...")
        enriched_data = enrich_with_nominatim(
            beaches,
            cache,
            user_agent,
            args.email,
            args.pause,
            stats,
        )

        # Salva cache finale
        cache.save(force=True)

        # 4. Separa spiagge per tipo di acqua
        marine_rows = []
        inland_rows = []

        for row, water_type in enriched_data:
            if water_type == "sea":
                marine_rows.append(row)
            else:  # "lake" or "river"
                inland_rows.append(row)

        logger.info(f"Spiagge marine: {len(marine_rows)}")
        logger.info(f"Spiagge fiume/lago: {len(inland_rows)}")

        # 5. Scrivi CSV separati
        if marine_rows:
            write_csv(marine_rows, output_marine, TEMPLATE_COLUMNS)
        else:
            logger.warning("Nessuna spiaggia marina trovata, file non creato")

        if inland_rows:
            write_csv(inland_rows, output_inland, TEMPLATE_COLUMNS)
        else:
            logger.warning("Nessuna spiaggia fiume/lago trovata, file non creato")

        logger.info("=" * 60)
        logger.info("COMPLETATO CON SUCCESSO")
        logger.info(stats.summary())

        # Report dettagliato errori
        if stats.error_details:
            logger.info(f"\nErrori rilevati ({len(stats.error_details)}):")
            for error in stats.error_details[:20]:  # Mostra max 20 errori
                logger.info(f"  - {error}")
            if len(stats.error_details) > 20:
                logger.info(f"  ... e altri {len(stats.error_details) - 20} errori")

        logger.info(f"\nFile mare: {output_marine} ({len(marine_rows)} righe)")
        logger.info(f"File fiume/lago: {output_inland} ({len(inland_rows)} righe)")

        return 0

    except KeyboardInterrupt:
        logger.warning("\n" + "=" * 60)
        logger.warning("INTERRUZIONE RICHIESTA - Salvataggio dati parziali...")

        # Salva cache se disponibile
        if cache:
            try:
                cache.save(force=True)
                logger.info("Cache salvata con successo")
            except Exception as e:
                logger.error(f"Errore salvataggio cache: {e}")

        # Salva dati parziali se disponibili
        if enriched_data:
            try:
                marine_rows = []
                inland_rows = []

                for row, water_type in enriched_data:
                    if water_type == "sea":
                        marine_rows.append(row)
                    else:
                        inland_rows.append(row)

                # Salva con suffisso .partial
                partial_marine = output_marine.with_suffix(".partial.csv")
                partial_inland = output_inland.with_suffix(".partial.csv")

                if marine_rows:
                    write_csv(marine_rows, partial_marine, TEMPLATE_COLUMNS)
                    logger.info(f"Dati parziali mare salvati: {partial_marine} ({len(marine_rows)} righe)")

                if inland_rows:
                    write_csv(inland_rows, partial_inland, TEMPLATE_COLUMNS)
                    logger.info(f"Dati parziali fiume/lago salvati: {partial_inland} ({len(inland_rows)} righe)")

            except Exception as e:
                logger.error(f"Errore salvataggio dati parziali: {e}")

        # Report finale
        logger.info("\n" + stats.summary())
        if stats.error_details:
            logger.info(f"\nErrori durante elaborazione ({len(stats.error_details)}):")
            for error in stats.error_details[:10]:
                logger.info(f"  - {error}")

        logger.warning("\nElaborazione interrotta dall'utente")
        return 130

    except Exception as e:
        logger.error("\n" + "=" * 60)
        logger.error("ERRORE FATALE")
        logger.exception(f"Errore: {e}")

        # Salva cache se disponibile
        if cache:
            try:
                cache.save(force=True)
                logger.info("Cache salvata")
            except Exception:
                pass

        # Report errori
        logger.error("\n" + stats.summary())
        if stats.error_details:
            logger.error(f"\nErrori rilevati ({len(stats.error_details)}):")
            for error in stats.error_details[:10]:
                logger.error(f"  - {error}")

        return 1


if __name__ == "__main__":
    sys.exit(main())
