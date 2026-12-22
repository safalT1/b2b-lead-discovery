"""Concrete discovery sources: manual/CSV seeds, OpenStreetMap (free), Google Places (API key), Geoapify Places (API key)."""

from __future__ import annotations

import logging
import re
import time

import httpx

from app.config import get_settings
from app.services.discovery import http
from app.services.discovery.base import DiscoveredCompany, DiscoverySource, Target, dedupe

log = logging.getLogger(__name__)


class DiscoveryError(RuntimeError):
    pass


# ----------------------------------------------------------------------------- manual


class ManualSource:
    """Seed URLs typed in the campaign form or imported from CSV."""

    name = "manual"

    def is_configured(self) -> bool:
        return True

    def discover(self, target: Target, client: httpx.Client) -> list[DiscoveredCompany]:
        return [
            DiscoveredCompany(website=u.strip(), source=self.name, country=target.country, city=target.city)
            for u in target.seed_urls
            if u and u.strip()
        ]


# ----------------------------------------------------------------------------- OpenStreetMap

# Map campaign industries to OSM tag filters. Values are Overpass tag selectors.
OSM_INDUSTRY_TAGS: dict[str, list[str]] = {
    "IT & Software": ['["office"~"^(it|company|telecommunication|software|web_design)$"]', '["craft"="computer"]'],
    "Marketing & Advertising": ['["office"~"^(advertising_agency|marketing|company)$"]'],
    "Finance & Accounting": ['["office"~"^(accountant|financial|financial_advisor|insurance|tax_advisor)$"]', '["amenity"="bank"]'],
    "Healthcare": ['["amenity"~"^(hospital|clinic|dentist|doctors|pharmacy)$"]', '["healthcare"]'],
    "Education": ['["amenity"~"^(school|college|university|language_school|training)$"]'],
    "Hospitality & Travel": ['["tourism"~"^(hotel|guest_house|hostel)$"]', '["shop"="travel_agency"]', '["office"="travel_agent"]'],
    "Retail & E-commerce": ['["shop"]'],
    "Manufacturing & Industrial": ['["industrial"]', '["man_made"="works"]', '["craft"]'],
    "Construction & Real Estate": ['["office"~"^(estate_agent|architect|construction_company)$"]', '["craft"~"^(builder|carpenter)$"]'],
    "Legal": ['["office"~"^(lawyer|notary)$"]'],
    "Logistics & Transport": ['["office"~"^(logistics|moving_company|courier)$"]'],
    "Consulting": ['["office"~"^(consulting|company)$"]'],
    "Non-profit": ['["office"~"^(ngo|association|foundation|charity)$"]'],
}
DEFAULT_OSM_TAGS = ['["office"]', '["craft"]']


def _rx(s: str) -> str:
    """Escape a keyword for an Overpass regex inside double quotes."""
    return re.sub(r'([\\.^$|?*+()\[\]{}"])', r"\\\1", s)


class OSMSource:
    name = "osm"

    def is_configured(self) -> bool:
        return True

    def _area_id(self, target: Target, client: httpx.Client) -> int | None:
        s = get_settings()
        params: dict[str, str | int] = {"format": "jsonv2", "limit": 5, "addressdetails": 0}
        if target.city:
            params["city"] = target.city
            if target.country:
                params["countrycodes"] = target.country.lower()
        elif target.country:
            params["country"] = target.country
        else:
            return None
        try:
            r = http.request(client, "GET", s.nominatim_url, params=params,
                             headers={"User-Agent": s.user_agent}, timeout=20, attempts=s.discovery_attempts)
            r.raise_for_status()
            for item in r.json():
                if item.get("osm_type") == "relation":
                    return 3_600_000_000 + int(item["osm_id"])
        except Exception as e:
            log.warning("OSM Nominatim lookup failed for %r/%r: %s", target.city, target.country, e)
            # Fallback to Photon (Komoot) geocoder for city relation lookup
            if target.city and s.photon_url:
                try:
                    q = f"{target.city} {target.country}".strip() if target.country else target.city
                    pr = http.request(client, "GET", s.photon_url, params={"q": q, "limit": 5},
                                      headers={"User-Agent": s.user_agent}, timeout=15,
                                      attempts=s.discovery_attempts)
                    if pr.status_code == 200:
                        for feat in pr.json().get("features", []):
                            props = feat.get("properties", {})
                            if props.get("osm_type") == "R" and props.get("osm_id"):
                                return 3_600_000_000 + int(props["osm_id"])
                except Exception as pe:
                    log.debug("Photon fallback failed: %s", pe)
        return None

    def _overpass(self, client: httpx.Client, query: str) -> dict:
        """POST the query to each mirror in turn, with retries and readable errors.

        Overpass answers HTTP 200 with an HTML error page when its database is
        broken, so a JSON body (with an ``elements`` key) is what counts as success.
        """
        s = get_settings()
        mirrors = [u for u in s.overpass_urls if u]
        if not mirrors:
            raise DiscoveryError("no OpenStreetMap (Overpass) servers are configured")
        errors: list[str] = []
        attempts = max(int(s.discovery_attempts), 1)
        for round_no in range(attempts):
            for url in mirrors:
                host = httpx.URL(url).host
                try:
                    r = http.request(client, "POST", url, data={"data": query},
                                     headers={"User-Agent": s.user_agent},
                                     timeout=s.discovery_timeout, attempts=1)
                except httpx.TransportError as e:
                    errors.append(f"{host}: {http.describe_exception(e)}")
                    continue
                data = http.json_body(r)
                if data is not None and "elements" in data:
                    return data
                if r.status_code in http.TRANSIENT_STATUS:
                    errors.append(f"{host}: HTTP {r.status_code} (server busy)")
                else:
                    errors.append(f"{host}: {http.error_text(r, 120)}")
            if round_no + 1 < attempts and errors:
                time.sleep(http.backoff_delay(round_no))
        raise DiscoveryError(
            "no OpenStreetMap server could answer (" + "; ".join(errors[:4]) + ")"
        )

    def build_query(self, area_id: int | None, target: Target, limit: int) -> str:
        if area_id is not None:
            area = f"area(id:{area_id})->.a;"
        elif target.country:
            area = f'area["ISO3166-1"="{target.country.upper()}"][admin_level=2]->.a;'
        else:
            raise DiscoveryError("OSM discovery needs a country or city")
        selectors = OSM_INDUSTRY_TAGS.get(target.industry or "", DEFAULT_OSM_TAGS)
        clauses: list[str] = []
        kw = "|".join(_rx(k.strip()) for k in target.keywords if k.strip())
        for web_tag in ('["website"]', '["contact:website"]'):
            if kw:
                clauses.append(f'nwr["name"~"{kw}",i]{web_tag}(area.a);')
                if area_id is not None:
                    clauses.append(f'nwr["description"~"{kw}",i]{web_tag}(area.a);')
            if not kw or target.industry:
                for sel in selectors:
                    clauses.append(f"nwr{sel}{web_tag}(area.a);")
        # Keep the server-side budget below our client timeout so it answers us
        # with an error instead of leaving the connection hanging.
        server_timeout = max(10, int(min(get_settings().discovery_timeout - 15, 30)))
        return f"[out:json][timeout:{server_timeout}];{area}({''.join(clauses)});out tags center {int(limit * 2)};"

    def discover(self, target: Target, client: httpx.Client) -> list[DiscoveredCompany]:
        area_id = None
        if target.city:
            area_id = self._area_id(target, client)
            if area_id is None:
                log.warning("OSM: could not resolve city %r, falling back to country", target.city)
            time.sleep(1)  # Nominatim usage policy: max 1 req/sec
        q = self.build_query(area_id, target, target.max_results)
        data = self._overpass(client, q)
        out = []
        for el in data.get("elements", []):
            t = el.get("tags", {})
            web = t.get("website") or t.get("contact:website") or t.get("url")
            if not web:
                continue
            addr = ", ".join(
                x for x in (t.get("addr:housenumber"), t.get("addr:street"), t.get("addr:city"),
                            t.get("addr:postcode"), t.get("addr:country")) if x
            )
            out.append(
                DiscoveredCompany(
                    website=web.split(";")[0].strip(), source=self.name, name=t.get("name"),
                    phone=t.get("phone") or t.get("contact:phone"),
                    email=t.get("email") or t.get("contact:email"),
                    address=addr or None, city=t.get("addr:city") or target.city,
                    country=(t.get("addr:country") or target.country or "")[:2].upper() or None,
                    source_ref=f"{el.get('type')}/{el.get('id')}",
                )
            )
        return out


# ----------------------------------------------------------------------------- Google Places


class GooglePlacesSource:
    """Google Places API (New) Text Search. Requires GOOGLE_PLACES_API_KEY. Paid per request."""

    name = "google_places"
    URL = "https://places.googleapis.com/v1/places:searchText"
    FIELDS = (
        "places.id,places.displayName,places.websiteUri,places.internationalPhoneNumber,"
        "places.formattedAddress,places.businessStatus,places.addressComponents,nextPageToken"
    )

    def is_configured(self) -> bool:
        return bool(get_settings().google_places_api_key)

    def discover(self, target: Target, client: httpx.Client) -> list[DiscoveredCompany]:
        s = get_settings()
        if not self.is_configured():
            raise DiscoveryError("Google Places source selected but GOOGLE_PLACES_API_KEY is not set")
        what = " ".join(target.keywords) or target.industry or "companies"
        where = ", ".join(x for x in (target.city, target.country) if x)
        query = f"{what} in {where}" if where else what
        headers = {"X-Goog-Api-Key": s.google_places_api_key, "X-Goog-FieldMask": self.FIELDS}
        body: dict = {"textQuery": query, "pageSize": 20}
        if target.country:
            body["regionCode"] = target.country.upper()
        out: list[DiscoveredCompany] = []
        for _ in range(3):  # API returns max 60 results (3 pages) per query
            r = http.request(client, "POST", self.URL, json=body, headers=headers,
                             timeout=s.discovery_timeout, attempts=s.discovery_attempts)
            if r.status_code >= 400:
                raise DiscoveryError(f"Google Places error {r.status_code}: {http.error_text(r, 160)}")
            data = http.json_body(r) or {}
            for p in data.get("places", []):
                if not p.get("websiteUri"):
                    continue
                city = country = None
                for c in p.get("addressComponents", []):
                    if "locality" in c.get("types", []):
                        city = c.get("longText")
                    if "country" in c.get("types", []):
                        country = c.get("shortText")
                out.append(
                    DiscoveredCompany(
                        website=p["websiteUri"], source=self.name,
                        name=(p.get("displayName") or {}).get("text"),
                        phone=p.get("internationalPhoneNumber"), address=p.get("formattedAddress"),
                        city=city or target.city, country=country or target.country,
                        business_status=p.get("businessStatus"), source_ref=p.get("id"),
                    )
                )
            token = data.get("nextPageToken")
            if not token or len(out) >= target.max_results:
                break
            body["pageToken"] = token
            time.sleep(2)  # next page token needs a moment to become valid
        return out


# ----------------------------------------------------------------------------- Geoapify Places


# Map campaign industries to Geoapify category filters.
# Full category tree: https://apidocs.geoapify.com/docs/places/
GEOAPIFY_INDUSTRY_CATEGORIES: dict[str, list[str]] = {
    "IT & Software": ["office.company", "office.government"],
    "Marketing & Advertising": ["office.company"],
    "Finance & Accounting": ["office.financial", "office.insurance"],
    # Geoapify has no "healthcare.clinic": the valid id is "clinic_or_praxis".
    "Healthcare": ["healthcare.hospital", "healthcare.clinic_or_praxis", "healthcare.pharmacy",
                   "healthcare.dentist"],
    "Education": ["education.school", "education.college", "education.university"],
    "Hospitality & Travel": ["accommodation.hotel", "accommodation.guest_house", "service.travel_agency"],
    "Retail & E-commerce": ["commercial.shopping_mall", "commercial.supermarket", "commercial"],
    "Manufacturing & Industrial": ["office.company"],
    "Construction & Real Estate": ["office.estate_agent", "office.company"],
    "Legal": ["office.lawyer"],
    "Logistics & Transport": ["service"],
    "Consulting": ["office.consulting", "office.company"],
    "Non-profit": ["office.non_profit", "office.association"],
}
DEFAULT_GEOAPIFY_CATEGORIES = ["office", "commercial"]


class GeoapifySource:
    """Geoapify Places API v2. Requires GEOAPIFY_API_KEY. Free tier: 3 000 credits/day."""

    name = "geoapify"
    URL = "https://api.geoapify.com/v2/places"
    # Geocoding endpoint to resolve city/country to a bounding circle.
    GEOCODE_URL = "https://api.geoapify.com/v1/geocode/search"

    def is_configured(self) -> bool:
        return bool(get_settings().geoapify_api_key)

    def _geocode(self, target: Target, client: httpx.Client, api_key: str) -> tuple[float, float, float] | None:
        """Return (lat, lon, radius_metres) for the target location, or None."""
        parts: list[str] = []
        if target.city:
            parts.append(target.city)
        if target.country:
            parts.append(target.country)
        if not parts:
            return None
        params: dict = {
            "text": ", ".join(parts),
            "apiKey": api_key,
            "limit": 1,
            "format": "json",
        }
        if target.country:
            params["filter"] = f"countrycode:{target.country.lower()}"
        try:
            r = http.request(client, "GET", self.GEOCODE_URL, params=params, timeout=30,
                             attempts=get_settings().discovery_attempts)
            r.raise_for_status()
            results = r.json().get("results", [])
            if not results:
                return None
            best = results[0]
            lat = best["lat"]
            lon = best["lon"]
            # Use a generous radius: 50 km for a city search, 300 km for country-only.
            radius = 50_000 if target.city else 300_000
            return float(lat), float(lon), radius
        except httpx.HTTPError as e:
            log.warning("Geoapify geocode failed: %s", e)
            raise DiscoveryError(f"Geoapify geocoding network error: {e}") from e
        except Exception as e:
            log.warning("Geoapify geocode failed: %s", e)
            return None

    def discover(self, target: Target, client: httpx.Client) -> list[DiscoveredCompany]:
        s = get_settings()
        if not self.is_configured():
            raise DiscoveryError("Geoapify source selected but GEOAPIFY_API_KEY is not set")
        api_key = s.geoapify_api_key

        # --- resolve location to a bounding circle ---
        loc = self._geocode(target, client, api_key)
        if loc is None:
            raise DiscoveryError(
                "Geoapify discovery needs a country or city, and geocoding must succeed for the location."
            )
        lat, lon, radius = loc

        # --- build category list ---
        categories = list(GEOAPIFY_INDUSTRY_CATEGORIES.get(target.industry or "", DEFAULT_GEOAPIFY_CATEGORIES))

        # --- keyword filter (name prefix / text search not available in basic places;
        #     we filter by keyword in the name/categories post-fetch if keywords are set) ---
        kw_lower = [k.strip().lower() for k in target.keywords if k.strip()]

        out: list[DiscoveredCompany] = []
        limit_per_page = 500  # Geoapify max per request
        offset = 0
        max_pages = 10

        for _page in range(max_pages):
            if not categories:
                raise DiscoveryError("Geoapify rejected every configured category for this industry")
            params: dict = {
                "categories": ",".join(categories),
                "filter": f"circle:{lon},{lat},{int(radius)}",
                "limit": limit_per_page,
                "offset": offset,
                "apiKey": api_key,
            }
            try:
                r = http.request(client, "GET", self.URL, params=params, timeout=s.discovery_timeout,
                                 attempts=s.discovery_attempts)
            except httpx.TransportError as e:
                raise DiscoveryError(f"Geoapify {http.describe_exception(e)}") from e
            if r.status_code >= 400:
                # One unknown category id makes the whole call fail: drop it and retry.
                bad = re.search(r'Category \\?"([^"\\]+)\\?" is not supported', r.text or "")
                if r.status_code == 400 and bad and bad.group(1) in categories:
                    log.warning("Geoapify rejected category %r; retrying without it", bad.group(1))
                    categories = [c for c in categories if c != bad.group(1)]
                    continue
                raise DiscoveryError(f"Geoapify Places error {r.status_code}: {http.error_text(r, 160)}")
            data = http.json_body(r)
            if data is None:
                raise DiscoveryError("Geoapify returned an invalid response")

            features = data.get("features", [])
            if not features:
                break

            for feat in features:
                props = feat.get("properties", {})
                # We only want places that have a website
                website = props.get("website") or props.get("contact", {}).get("website")
                if not website:
                    continue
                name = props.get("name")
                # Optional keyword filtering
                if kw_lower:
                    haystack = (name or "").lower() + " " + " ".join(
                        props.get("categories", [])
                    ).lower()
                    if not any(kw in haystack for kw in kw_lower):
                        continue
                address_line2 = props.get("address_line2", "")
                full_address = props.get("formatted") or address_line2 or None
                city = props.get("city") or props.get("county") or target.city
                country_code = (props.get("country_code") or target.country or "").upper() or None
                phone = props.get("contact", {}).get("phone") or props.get("phone")
                place_id = props.get("place_id")
                out.append(
                    DiscoveredCompany(
                        website=website.split(";")[0].strip(),
                        source=self.name,
                        name=name,
                        phone=phone,
                        address=full_address,
                        city=city,
                        country=country_code,
                        source_ref=place_id,
                    )
                )
                if len(out) >= target.max_results * 3:  # gather extras for dedupe to trim
                    break

            if len(features) < limit_per_page or len(out) >= target.max_results * 3:
                break
            offset += limit_per_page
            time.sleep(0.5)  # be polite to Geoapify servers

        return out


# ----------------------------------------------------------------------------- Wikidata (Free SPARQL)


def _sparql_escape(val: str) -> str:
    return val.replace("\\", "\\\\").replace('"', '\\"').strip()


class WikidataSource:
    """Free open company/organization discovery via Wikidata SPARQL (no API key needed)."""

    name = "wikidata"

    def is_configured(self) -> bool:
        return True

    # Wikidata item ids for "business", "enterprise" and "company".
    COMPANY_CLASSES = ("wd:Q4830453", "wd:Q6881511", "wd:Q783794")

    def build_query(self, target: Target, limit: int) -> str:
        """Cheap SPARQL: country + website + company class, labels by OPTIONAL.

        The old query walked ``wdt:P31/wdt:P279*`` and used the label service for
        every row. That took over a minute — the WDQS gateway answered 502 or
        dropped the connection — so the query now stays within a few seconds.
        """
        country_code = _sparql_escape((target.country or "").strip().upper())
        if not country_code:
            raise DiscoveryError("Wikidata discovery needs a country")
        classes = " ".join(self.COMPANY_CLASSES)
        return f"""
SELECT ?item ?itemLabel ?website ?hqLabel WHERE {{
  ?country wdt:P297 "{country_code}" .
  ?item wdt:P17 ?country ;
        wdt:P856 ?website ;
        wdt:P31 ?type .
  VALUES ?type {{ {classes} }}
  OPTIONAL {{ ?item rdfs:label ?itemLabel . FILTER(LANG(?itemLabel) = "en") }}
  OPTIONAL {{ ?item wdt:P159 ?hq . ?hq rdfs:label ?hqLabel . FILTER(LANG(?hqLabel) = "en") }}
}}
LIMIT {int(limit)}
""".strip()

    def discover(self, target: Target, client: httpx.Client) -> list[DiscoveredCompany]:
        s = get_settings()
        country_code = (target.country or "").strip().upper()
        # Filtering happens here, in Python: SPARQL text filters force full scans
        # of every label and were the slowest part of the old query.
        kw_terms = [k.strip().lower() for k in target.keywords if k and k.strip()]
        if not kw_terms and target.industry:
            kw_terms = [w.strip().lower() for w in re.split(r"[&,/]+", target.industry) if len(w.strip()) > 2]
        city_term = (target.city or "").strip().lower()

        limit = min(max(int(target.max_results * 20), 200), 800)
        sparql = self.build_query(target, limit)
        r = http.request(
            client,
            "GET",
            s.wikidata_url,
            params={"query": sparql, "format": "json"},
            headers={"User-Agent": s.user_agent, "Accept": "application/sparql-results+json"},
            timeout=min(s.discovery_timeout, 40.0),
            attempts=s.discovery_attempts,
        )
        data = http.json_body(r)
        if r.status_code >= 400 or data is None:
            reason = f"HTTP {r.status_code}" if r.status_code >= 400 else "invalid response"
            raise DiscoveryError(f"Wikidata SPARQL {reason}")
        out: list[DiscoveredCompany] = []
        for row in data.get("results", {}).get("bindings", []):
            web = (row.get("website") or {}).get("value")
            if not web:
                continue
            name = (row.get("itemLabel") or {}).get("value")
            hq = (row.get("hqLabel") or {}).get("value")
            label = (name or "").lower()
            if kw_terms and not any(k in label for k in kw_terms):
                continue
            if city_term and hq and city_term not in hq.lower():
                continue
            city = hq or target.city
            ref = (row.get("item") or {}).get("value", "").rsplit("/", 1)[-1] or None
            out.append(
                DiscoveredCompany(
                    website=web.strip(),
                    source=self.name,
                    name=name if name and not name.startswith("Q") else None,
                    city=city,
                    country=country_code or None,
                    source_ref=ref,
                )
            )
        return out


SOURCES: dict[str, DiscoverySource] = {
    "manual": ManualSource(),
    "osm": OSMSource(),
    "wikidata": WikidataSource(),
    "google_places": GooglePlacesSource(),
    "geoapify": GeoapifySource(),
}


def run_discovery(source_names: list[str], target: Target, client: httpx.Client | None = None
                  ) -> tuple[list[DiscoveredCompany], list[str]]:
    """Run all requested sources; return (deduped companies, list of per-source errors)."""
    own = client is None
    if client is None:
        from app.services import fetcher

        s = get_settings()
        client = httpx.Client(
            timeout=httpx.Timeout(s.discovery_timeout, connect=s.discovery_connect_timeout),
            follow_redirects=True,
            transport=fetcher.TRANSPORT_OVERRIDE,
        )
    items: list[DiscoveredCompany] = []
    errors: list[str] = []
    try:
        for name in source_names or ["manual"]:
            src = SOURCES.get(name)
            if src is None:
                errors.append(f"unknown source '{name}'")
                continue
            if not src.is_configured():
                errors.append(f"source '{name}' is not configured")
                continue
            # One broken provider must never stop the others or the run itself.
            try:
                items.extend(src.discover(target, client))
            except httpx.TransportError as e:
                log.warning("discovery source %s failed: %s", name, e)
                errors.append(f"{name}: {http.describe_exception(e)}")
            except Exception as e:  # noqa: BLE001 - isolate every provider failure
                log.warning("discovery source %s failed: %s", name, e)
                errors.append(f"{name}: {str(e)[:200]}")
    finally:
        if own:
            client.close()
    return dedupe(items, target.max_results), errors
