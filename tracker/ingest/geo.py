"""County and coordinates derived from US Census reference data.

These three fields are not a research problem, they are a lookup. An article
writes "Mount Pleasant, Wisconsin" and almost never adds "Racine County", so
asking an LLM to search harder cannot fix `county` — but the Census publishes the
place-to-county mapping, and `lat`/`lon` were 0% covered because articles do not
print coordinates at all, so the evidence gate correctly discarded every one the
model ever guessed. Derivation is the only honest route to either.

Two files, both free, no API key, no rate limit:

* ``national_place_by_county2020.txt`` — pipe-delimited place → county. A place
  appears once per county it touches.
* ``2024_Gaz_place_national.zip`` — tab-delimited gazetteer carrying each place's
  internal point (``INTPTLAT``/``INTPTLONG``).

Three honesty constraints shape the design:

1. **A place centroid is not the site.** "Abilene, TX" resolves to the middle of
   Abilene, several kilometres from the campus. Good enough to put a dot on a
   national map, wrong for anything else, so every derived coordinate records that
   its precision is the place and not the project.
2. **A place spanning several counties has no derivable county.** Kansas City
   touches four. Picking one would invent a fact, so `county` is left NULL and the
   ambiguity is reported.
3. **A township is not the town of its name.** Neither file lists townships, so "Perry
   Township" is found under a village called Perry, which may be in another county
   (:func:`is_namesake`).
"""

from __future__ import annotations

import csv
import io
import json
import logging
import re
import zipfile
from dataclasses import dataclass
from dataclasses import field as dc_field
from pathlib import Path
from typing import Final

from sqlalchemy import select
from sqlalchemy.orm import Session

log = logging.getLogger(__name__)

#: Where `tracker enrich geo` expects the Census files.
COUNTY_FILE: Final = "place_by_county2020.txt"
GAZETTEER_FILE: Final = "gaz_place.zip"

#: Stable Census URLs, printed when a file is missing so the operator can fetch it.
SOURCE_URLS: Final[dict[str, str]] = {
    COUNTY_FILE: (
        "https://www2.census.gov/geo/docs/reference/codes2020/national_place_by_county2020.txt"
    ),
    GAZETTEER_FILE: (
        "https://www2.census.gov/geo/docs/maps-data/data/gazetteer/"
        "2024_Gazetteer/2024_Gaz_place_national.zip"
    ),
}

#: Citable URL recorded on a derived source row. Points at the reference data
#: itself, so a reviewer can check the mapping by hand.
CITATION_URL: Final = SOURCE_URLS[COUNTY_FILE]

#: Marks a source row as derived rather than reported. `confidence` excludes these
#: from scoring: the Census confirms a city exists, and says nothing whatever about
#: whether this data center is real or how large it is.
EXTRACTOR: Final = "derived:census-place-2020"

#: Census appends a legal-entity type to every place name ("Abbeville city",
#: "Autaugaville town", "Abanda CDP"). Articles never do, so both sides are folded
#: to a bare name before matching.
_PLACE_TYPES: Final[tuple[str, ...]] = (
    "consolidated government",
    "metropolitan government",
    "metro government",
    "unified government",
    "city and borough",
    "city and county",
    "municipality",
    "municipality of",
    "corporation",
    "urban county",
    "township",
    "borough",
    "village",
    "county",
    "city",
    "town",
    "cdp",
    "comunidad",
    "zona urbana",
    "plantation",
    "gore",
    "grant",
    "location",
    "reservation",
    "purchase",
)

_PLACE_TYPE_RE: Final = re.compile(
    r"\s+(?:" + "|".join(re.escape(t) for t in _PLACE_TYPES) + r")$", re.I
)


#: A township, as an article names it. The place file lists five in the whole country.
_TOWNSHIP_RE: Final = re.compile(r"\btownship$", re.I)

#: The township a derived citation is about, out of what :func:`_excerpt` wrote.
_TOWNSHIP_CITED_RE: Final = re.compile(
    r"(?:for|place-to-county:) ([^.:]+? township), ([A-Z]{2})(?::| is in)", re.I
)


class GeoDataMissing(RuntimeError):
    """A required Census file is not on disk."""


#: Markers of a consolidated city-county, which Census names after *both* the city
#: and the county: "Augusta-Richmond County consolidated government (balance)",
#: "Nashville-Davidson metropolitan government", "Louisville/Jefferson County metro
#: government". An article says "Augusta". Without an alias on the leading
#: component these places are simply unfindable — Augusta GA and Indianapolis IN
#: were the only two project cities the first version failed to resolve.
_CONSOLIDATED_RE: Final = re.compile(
    r"consolidated government|metropolitan government|metro government"
    r"|unified government|city and county|city and borough",
    re.I,
)

#: "(balance)" and "(part)" qualify the Census entity, never the place name.
_PARENTHETICAL_RE: Final = re.compile(r"\s*\([^)]*\)")

#: Periods and both apostrophe forms (ASCII and typographic), dropped so every
#: spelling of "O'Fallon" folds together -- articles use the straight quote,
#: Census data the curly one. The curly form is an escape to keep this file ASCII.
_PUNCT_RE: Final = re.compile("[.'\u2019]")


def place_key(name: str | None) -> str:
    """Fold a place name so an article's spelling matches the Census spelling.

    Strips parentheticals, the trailing legal-entity type, punctuation and case.
    Applied to *both* sides, so "St. Charles" and "St Charles city" agree.
    """
    if not name:
        return ""
    folded = _PARENTHETICAL_RE.sub("", name).strip()
    # Repeat: "Athens-Clarke County unified government" carries two type words.
    for _ in range(3):
        stripped = _PLACE_TYPE_RE.sub("", folded)
        if stripped == folded:
            break
        folded = stripped
    folded = folded.lower().replace("&", "and")
    folded = _PUNCT_RE.sub("", folded)
    folded = re.sub(r"[^a-z0-9]+", " ", folded)
    return re.sub(r"\s+", " ", folded).strip()


def place_aliases(name: str | None) -> tuple[str, ...]:
    """Extra keys a place should also be findable under. Never the primary key.

    Only consolidated city-counties get one, and only on the component before the
    separator — the part that is the city's actual name.
    """
    if not name or not _CONSOLIDATED_RE.search(name):
        return ()
    bare = _PARENTHETICAL_RE.sub("", name).strip()
    head = re.split(r"[-/]", bare, maxsplit=1)[0]
    alias = place_key(head)
    return (alias,) if alias and alias != place_key(name) else ()


@dataclass(frozen=True)
class Place:
    """One Census place: which counties it touches, and its internal point."""

    state: str
    #: The *folded* lookup key, not a display name — Census spellings like
    #: "Mount Pleasant village" are normalized away. Anything shown to an operator
    #: should use the project's own city spelling instead.
    key: str
    counties: tuple[str, ...] = ()
    lat: float | None = None
    lon: float | None = None

    @property
    def county(self) -> str | None:
        """The county, only when the place lies in exactly one.

        A place spanning several has no derivable county — choosing among them
        would be inventing the answer.
        """
        return self.counties[0] if len(self.counties) == 1 else None

    @property
    def spans_counties(self) -> bool:
        return len(self.counties) > 1


def _decode(raw: bytes) -> str:
    """Census text, which is UTF-8 — read as Latin-1 it garbled every accented name.

    Both reference files were read as Latin-1, so "Doña Ana County" (NM) came out as
    "DoÃ±a Ana County" and matched nothing: the county canonicalisation could not
    reach Project Jupiter's two rows, which store "Doña Ana County" and "Doña Ana".
    Latin-1 stays as the fallback, since it decodes any byte, for a file that is
    ever not UTF-8.
    """
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode("latin-1")


def load_counties(path: Path) -> dict[tuple[str, str], list[str]]:
    """(state, place_key) → every county the place touches, in file order.

    Aliases are applied in a second pass so a place whose real name matches can
    never be displaced by another place's alias.
    """
    out: dict[tuple[str, str], list[str]] = {}
    aliased: list[tuple[tuple[str, str], str]] = []

    with io.StringIO(_decode(path.read_bytes()), newline="") as handle:
        for row in csv.DictReader(handle, delimiter="|"):
            state = (row.get("STATE") or "").strip().upper()
            name = row.get("PLACENAME")
            key = place_key(name)
            county = (row.get("COUNTYNAME") or "").strip()
            if not state or not key or not county:
                continue
            counties = out.setdefault((state, key), [])
            if county not in counties:
                counties.append(county)
            for alias in place_aliases(name):
                aliased.append(((state, alias), county))

    for key, county in aliased:
        if key in out:
            continue
        out.setdefault(key, []).append(county)
    return out


def load_points(path: Path) -> dict[tuple[str, str], tuple[float, float]]:
    """(state, place_key) → (lat, lon) internal point from the gazetteer."""
    raw = _read_gazetteer(path)
    out: dict[tuple[str, str], tuple[float, float]] = {}
    aliased: list[tuple[tuple[str, str], tuple[float, float]]] = []

    for row in csv.DictReader(io.StringIO(raw), delimiter="\t"):
        # The gazetteer pads every line, so both keys and values need stripping.
        clean = {(k or "").strip(): (v or "").strip() for k, v in row.items()}
        state = clean.get("USPS", "").upper()
        name = clean.get("NAME")
        key = place_key(name)
        try:
            point = (float(clean["INTPTLAT"]), float(clean["INTPTLONG"]))
        except (KeyError, TypeError, ValueError):
            continue
        if not state or not key:
            continue
        out.setdefault((state, key), point)
        for alias in place_aliases(name):
            aliased.append(((state, alias), point))

    for key, point in aliased:
        out.setdefault(key, point)
    return out


def _read_gazetteer(path: Path) -> str:
    """Text of the gazetteer, whether it is the .zip or the extracted .txt."""
    if path.suffix.lower() == ".zip":
        with zipfile.ZipFile(path) as archive:
            members = [n for n in archive.namelist() if n.lower().endswith(".txt")]
            if not members:
                raise GeoDataMissing(f"{path} contains no .txt member")
            return _decode(archive.read(members[0]))
    return _decode(path.read_bytes())


def load_places(data_dir: Path) -> dict[tuple[str, str], Place]:
    """Build the lookup table from both Census files in `data_dir`."""
    county_path = data_dir / COUNTY_FILE
    gaz_path = data_dir / GAZETTEER_FILE
    missing = [p for p in (county_path, gaz_path) if not p.exists()]
    if missing:
        lines = [f"missing Census reference data in {data_dir}:"]
        for path in missing:
            lines.append(f"  {path.name}  <-  {SOURCE_URLS[path.name]}")
        lines.append("Download both, then re-run. They are free and need no API key.")
        raise GeoDataMissing("\n".join(lines))

    counties = load_counties(county_path)
    points = load_points(gaz_path)

    places: dict[tuple[str, str], Place] = {}
    for key in counties.keys() | points.keys():
        state, folded = key
        lat_lon = points.get(key)
        places[key] = Place(
            state=state,
            key=folded,
            counties=tuple(counties.get(key, ())),
            lat=lat_lon[0] if lat_lon else None,
            lon=lat_lon[1] if lat_lon else None,
        )
    log.debug("loaded %d Census places", len(places))
    return places


def lookup(
    city: str | None, state: str | None, places: dict[tuple[str, str], Place]
) -> Place | None:
    """Find a place by city and two-letter state."""
    if not city or not state:
        return None
    return places.get((state.strip().upper(), place_key(city)))


def is_namesake(city: str | None, county: str | None, place: Place) -> bool:
    """Whether the place found for a township may be another town of the same name.

    It is taken for the township's own only in the county the row is known to be in,
    where the two are neighbours: Ypsilanti and Ypsilanti Township, Muncy and Muncy
    Township. Of the 27 rows placed by a township's name on 2026-12-23, 12 sat on a
    village in another county: three at Augusta Township (Washtenaw, MI) were on Augusta
    in Kalamazoo County, 140 km west. With no county known there is nothing to tell by,
    and the namesake's own county would be a guess: Microsoft's campus at Gaines Township
    was filed in Genesee County, while its articles say Kent.
    """
    from tracker.dedup import county_key

    if not _TOWNSHIP_RE.search((city or "").strip()):
        return False
    return not county or county_key(county) not in {county_key(c) for c in place.counties}


def county_names(data_dir: Path) -> dict[tuple[str, str], str]:
    """(state, county_key) -> the county's official Census name.

    Stored county values arrive from whatever an article happened to write, so the
    same place appears several ways: "Loudoun, VA" ten times and "Loudoun County,
    VA" six. That splits every GROUP BY and breaks any join from a project to a
    county planning portal.

    Census is the authority worth canonicalising against because it carries the
    *correct* suffix per jurisdiction, which no rule can infer: Louisiana has
    parishes, Alaska has boroughs and census areas, and Virginia has independent
    cities that are county equivalents ("Manassas city").
    """
    from tracker.dedup import county_key

    path = data_dir / COUNTY_FILE
    if not path.exists():
        raise GeoDataMissing(f"missing {path.name} in {data_dir}\n  <-  {SOURCE_URLS[COUNTY_FILE]}")

    out: dict[tuple[str, str], str] = {}
    with io.StringIO(_decode(path.read_bytes()), newline="") as handle:
        for row in csv.DictReader(handle, delimiter="|"):
            state = (row.get("STATE") or "").strip().upper()
            name = (row.get("COUNTYNAME") or "").strip()
            if state and name:
                out.setdefault((state, county_key(name)), name)
    return out


def canonicalise_counties(
    session: Session, data_dir: Path, *, dry_run: bool = False
) -> list[tuple[str, str]]:
    """Rewrite stored county values to their official Census spelling.

    Returns the (before, after) pairs changed. Touches only the spelling, never
    which county a project is in: the match is on `county_key`, which already
    strips the suffix, so "Loudoun" and "Loudoun County" resolve to the same row
    and only the display form moves.
    """
    from sqlalchemy import select as _select

    from tracker.dedup import county_key
    from tracker.models import Project

    official = county_names(data_dir)
    changed: list[tuple[str, str]] = []
    for project in session.scalars(_select(Project).where(Project.county.is_not(None))):
        want = official.get((project.state, county_key(project.county)))
        if want and want != project.county:
            changed.append((project.county, want))
            if not dry_run:
                project.county = want
    return changed


@dataclass
class GeoReport:
    """What one `enrich geo` pass did, and what it deliberately did not do."""

    considered: int = 0
    county_filled: int = 0
    coords_filled: int = 0
    already_complete: int = 0
    spans_counties: int = 0
    unmatched: int = 0
    no_city: int = 0
    unmatched_places: list[str] = dc_field(default_factory=list)
    #: Townships the files know only by a town of the same name, perhaps elsewhere.
    namesakes: list[str] = dc_field(default_factory=list)
    #: The rows placed on such a town by an earlier pass, and now without a point.
    namesakes_retired: list[str] = dc_field(default_factory=list)
    #: (before, after) county spellings canonicalised against Census.
    county_renames: list[tuple[str, str]] = dc_field(default_factory=list)
    multi_county_places: list[str] = dc_field(default_factory=list)


def _excerpt(
    where: str, place: Place, county: str | None, point: tuple[float, float] | None
) -> str:
    """A human-checkable statement of what was derived, and from what.

    `where` is the project's own "City, ST" spelling. `Place.key` is folded for
    matching, so quoting it back produced excerpts reading "mount pleasant (WI)".
    """
    parts = []
    if county:
        parts.append(f"Census 2020 place-to-county: {where} is in {county}.")
    if point:
        parts.append(
            f"Census 2024 gazetteer internal point for {where}: "
            f"{point[0]}, {point[1]} — the centre of the place, NOT the project site."
        )
    if place.spans_counties:
        parts.append(
            f"County left unset: this place spans {len(place.counties)} counties "
            f"({', '.join(place.counties)}), so it cannot be derived from the city alone."
        )
    return " ".join(parts)


def _retire_namesakes(
    session: Session,
    places: dict[tuple[str, str], Place],
    *,
    dry_run: bool,
    only_project_id: int | None,
) -> list[str]:
    """Take back what an earlier pass derived for a township from its namesake.

    A county that came from the namesake cannot vouch for it: then the row's county is
    known only if another citation states it.
    """
    from tracker.dedup import county_key
    from tracker.models import Source
    from tracker.upsert import recompute_from_sources

    query = select(Source).where(
        Source.extractor == EXTRACTOR, Source.excerpt.ilike("% township, %")
    )
    if only_project_id is not None:
        query = query.where(Source.project_id == only_project_id)
    retired = []
    for source in session.scalars(query).all():
        named = _TOWNSHIP_CITED_RE.search(source.excerpt or "")
        place = lookup(named[1], named[2], places) if named else None
        if named is None or place is None:
            continue
        project = source.project
        derived = json.loads(source.claims or "{}")
        county = project.county
        if "county" in derived:
            others = [json.loads(s.claims or "{}") for s in project.sources if s.id != source.id]
            stated = {county_key(c["county"]) for c in others if c.get("county")}
            county = county if county_key(county) in stated else None
        if not is_namesake(named[1], county, place):
            continue
        retired.append(f"{named[1]}, {named[2]} (#{project.id})")
        if dry_run:
            continue
        if (project.lat, project.lon) == (derived.get("lat"), derived.get("lon")):
            project.lat = project.lon = None
        if county is None and project.county == derived.get("county"):
            project.county = None
        project.sources.remove(source)
        session.delete(source)
        session.flush()
        recompute_from_sources(session, project)
    return retired


def run(
    session: Session,
    *,
    data_dir: Path,
    dry_run: bool = False,
    only_project_id: int | None = None,
) -> GeoReport:
    """Fill `county`, `lat` and `lon` from Census reference data.

    Goes through `upsert_record` like every other ingest path, so the derived
    values land as claims on a citable source row and `source.fields` stays
    derived rather than asserted. All three columns are FILL_ONLY, so a value an
    article actually stated is never overwritten by a lookup.

    `only_project_id` narrows the pass to one row, so a single-project command does
    not silently rewrite the whole database as a side effect.
    """
    from tracker.ingest.records import IngestRecord, SourceRecord
    from tracker.models import Project, utcnow
    from tracker.upsert import upsert_record

    places = load_places(data_dir)
    report = GeoReport()

    report.namesakes_retired = _retire_namesakes(
        session, places, dry_run=dry_run, only_project_id=only_project_id
    )
    # Canonicalise before deriving: the derived values use Census spellings, so
    # leaving the existing ones alone would mean one database holding both forms.
    report.county_renames = canonicalise_counties(session, data_dir, dry_run=dry_run)

    stmt = select(Project).order_by(Project.id)
    if only_project_id is not None:
        stmt = stmt.where(Project.id == only_project_id)
    projects = list(session.scalars(stmt))
    for project in projects:
        if project.county is not None and project.lat is not None:
            report.already_complete += 1
            continue
        if not project.city:
            # Only a county is known, so there is no place name to look up.
            report.no_city += 1
            continue

        report.considered += 1
        place = lookup(project.city, project.state, places)
        if place is None:
            report.unmatched += 1
            report.unmatched_places.append(f"{project.city}, {project.state}")
            continue
        if is_namesake(project.city, project.county, place):
            report.namesakes.append(f"{project.city}, {project.state}")
            continue

        claims: dict[str, object] = {}
        county = place.county if project.county is None else None
        point = (place.lat, place.lon) if project.lat is None and place.lat is not None else None

        if county:
            claims["county"] = county
        if point:
            claims["lat"], claims["lon"] = point
        if place.spans_counties and project.county is None:
            report.spans_counties += 1
            report.multi_county_places.append(
                f"{project.city}, {project.state} ({len(place.counties)} counties)"
            )
        if not claims:
            continue

        if county:
            report.county_filled += 1
        if point:
            report.coords_filled += 1
        if dry_run:
            continue

        record = IngestRecord(
            project={
                "company": project.company,
                "city": project.city,
                "county": project.county,
                "state": project.state,
                "country": project.country,
                **claims,
            },
            sources=[
                SourceRecord(
                    url=CITATION_URL,
                    source_type="government_doc",
                    fetched_at=utcnow(),
                    excerpt=_excerpt(f"{project.city}, {project.state}", place, county, point),
                    claims=dict(claims),
                    extractor=EXTRACTOR,
                )
            ],
        )
        # To this row, not to whichever the key finds: with two rows of one operator in one
        # town the other took it, and this one was looked up again every night.
        upsert_record(session, record, route_to=project.id)

    return report


__all__ = [
    "CITATION_URL",
    "COUNTY_FILE",
    "EXTRACTOR",
    "GAZETTEER_FILE",
    "SOURCE_URLS",
    "GeoDataMissing",
    "GeoReport",
    "Place",
    "canonicalise_counties",
    "county_names",
    "is_namesake",
    "load_places",
    "lookup",
    "place_aliases",
    "place_key",
    "run",
]
