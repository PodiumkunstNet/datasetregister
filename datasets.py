"""
Creates dataset descriptions and a data catalog per organisation from
organisations/<org>/datasets.toml, writes them as .jsonld and .ttl, and
validates them against the NDE profile.

output/ has the same layout as the site on lod.podiumkunst.net, so it can be
delivered as it is: output/dataset/<slug>.* and output/datacatalog/<org>.*.

    uv run datasets.py build                    # all organisations
    uv run datasets.py build som pknet          # only these organisations
    uv run datasets.py validate a.jsonld        # only validate existing files
    uv run datasets.py validate --online URL    # use the register's own validator
    uv run datasets.py register                 # register the published catalogs
    uv run datasets.py register --update        # also re-register registered ones
    uv run datasets.py refresh-profile          # download the latest profile

The exit code is 1 if any description has a SHACL violation, or a registration
fails. Warnings and infos are printed but do not fail the run.
"""
import argparse
import json
import shutil
import sys
import tomllib
import urllib.error
import urllib.parse
import urllib.request
from datetime import date
from pathlib import Path

import pyshacl
from jinja2 import Environment, FileSystemLoader
from rdflib import RDF, Graph, URIRef
from rdflib.namespace import SH
from rdflib.util import guess_format

ROOT = Path(__file__).parent
ORGANISATIONS_DIR = ROOT / "organisations"
OUTPUT_DIR = ROOT / "output"
DATASET_DIR = OUTPUT_DIR / "dataset"          # served as /dataset/<slug>
CATALOG_DIR = OUTPUT_DIR / "datacatalog"      # served as /datacatalog/<org>
OVERVIEW_DIR = OUTPUT_DIR / "datasets"        # served as /datasets, with assets/
OUTPUT_SUFFIXES = (".jsonld", ".ttl", ".html")
SITE_DIR = ROOT / "site"                      # templates/ and assets/ of the HTML pages
# The IRIs are served from the files in output/, so they must match the file names.
IRI_BASE = "https://data.podiumkunst.net"
PROFILE_PATH = ROOT / "profile" / "nde-dataset-register.ttl"
API_URL = "https://datasetregister.netwerkdigitaalerfgoed.nl/api"
PROFILE_URL = API_URL + "/shacl"  # The shapes the live register validates with.

API_ERRORS = {
    403: "The URL's domain is not on the register's allow list",
    404: "The register cannot resolve the URL (is it published?)",
    406: "The register found no dataset at the URL, or could not fetch it",
}

SCHEMA = "https://schema.org/"
CONTEXT = {"@vocab": SCHEMA}
LANGUAGES = ("nl", "en")

# Distributions take these values from their dataset unless they set their own.
INHERITED_BY_DISTRIBUTION = (
    "license", "in_language", "date_created", "date_published", "date_modified",
)


def _as_list(value) -> list:
    return value if isinstance(value, list) else [value]


def _one_or_many(values: list):
    return values[0] if len(values) == 1 else values


def plain(value):
    return _one_or_many(_as_list(value))


def lang_text(value):
    """A table keyed by language (name.nl = "..."), or a string or list that
    is the same in all LANGUAGES and gets each of their tags."""
    if not isinstance(value, dict):
        value = {lang: value for lang in LANGUAGES}
    return _one_or_many([
        {"@language": lang, "@value": val}
        for lang, vals in value.items()
        for val in _as_list(vals)
    ])


def iri(value):
    for item in _as_list(value):
        # A relative value ("onbekend") would be resolved against the local
        # file path and published as file:///... .
        if not urllib.parse.urlsplit(item).scheme:
            raise ValueError(f"{item!r} is not a full URL (https://...)")
    return _one_or_many([{"@id": item} for item in _as_list(value)])


def schema_date(value):
    # Unquoted TOML dates arrive as date objects.
    iso = value.isoformat() if hasattr(value, "isoformat") else value
    return {"@value": iso, "@type": "Date"}


def _map_fields(source: dict, fields: list[tuple]) -> dict:
    """Omits absent fields, so that missing ones are reported by the profile."""
    mapped = {}
    for key, prop, convert in fields:
        if key in source:
            try:
                mapped[prop] = convert(source[key])
            except ValueError as error:
                where = source.get("slug") or source.get("id") or ""
                sys.exit(f"{key} of {where}: {error}" if where else f"{key}: {error}")
    return mapped


ORGANISATION_FIELDS = [
    ("name", "name", lang_text),
    ("url", "url", lang_text),
    ("same_as", "sameAs", iri),
    ("identifier", "identifier", plain),
]

CONTACT_POINT_FIELDS = [
    ("name", "name", lang_text),
    ("email", "email", plain),
]

CATALOG_FIELDS = [
    ("name", "name", lang_text),
    ("description", "description", lang_text),
]

DISTRIBUTION_FIELDS = [
    ("name", "name", lang_text),
    ("description", "description", lang_text),
    ("content_url", "contentUrl", iri),
    ("encoding_format", "encodingFormat", plain),
    ("date_created", "dateCreated", schema_date),
    ("date_modified", "dateModified", schema_date),
    ("date_published", "datePublished", schema_date),
    ("in_language", "inLanguage", plain),
    ("usage_info", "usageInfo", iri),
    ("license", "license", iri),
    ("main_entity_of_page", "mainEntityOfPage", iri),
    ("documentation", "documentation", iri),
]

DATASET_FIELDS = [
    ("identifier", "identifier", plain),
    ("name", "name", lang_text),
    ("description", "description", lang_text),
    ("date_created", "dateCreated", schema_date),
    ("date_modified", "dateModified", schema_date),
    ("date_published", "datePublished", schema_date),
    ("in_language", "inLanguage", plain),
    ("version", "version", plain),
    ("data_catalog", "includedInDataCatalog", iri),
    ("keywords", "keywords", lang_text),
    ("genre", "genre", lang_text),
    ("about", "about", iri),
    ("license", "license", iri),
    ("spatial_coverage", "spatialCoverage", iri),
    ("temporal_coverage", "temporalCoverage", plain),
    ("url", "url", iri),
    ("main_entity_of_page", "mainEntityOfPage", iri),
]


def build_organisation(organisation: dict) -> dict:
    node = {"@type": "Organization", "@id": organisation["id"]}
    node |= _map_fields(organisation, ORGANISATION_FIELDS)
    if "contact_point" in organisation:
        node["contactPoint"] = {
            "@type": "ContactPoint",
            **_map_fields(organisation["contact_point"], CONTACT_POINT_FIELDS),
        }
    return node


def build_distribution(distribution: dict, dataset: dict) -> dict:
    inherited = {k: dataset[k] for k in INHERITED_BY_DISTRIBUTION if k in dataset}
    # The slug is not mapped; it only names the dataset in error messages.
    source = inherited | distribution | {"slug": f"a distribution of {dataset.get('slug')}"}
    return {
        "@type": "DataDownload",
        **_map_fields(source, DISTRIBUTION_FIELDS),
    }


def build_description(organisation: dict, dataset: dict, catalog_id: str | None) -> dict:
    fields = {
        "identifier": dataset["id"],
        "date_modified": date.today(),
        "data_catalog": catalog_id,
    }
    fields = {k: v for k, v in fields.items() if v is not None} | dataset

    return {
        "@context": CONTEXT,
        "@type": "Dataset",
        "@id": dataset["id"],
        **_map_fields(fields, DATASET_FIELDS),
        # One full node plus a reference, so the contact point stays a single
        # blank node in the resulting graph.
        "creator": {"@id": organisation["id"]},
        "publisher": build_organisation(organisation),
        "distribution": [
            build_distribution(d, fields) for d in dataset.get("distributions", [])
        ],
    }


def write_turtle(jsonld_path: Path):
    graph = Graph().parse(jsonld_path, format="json-ld")
    graph.bind("schema", SCHEMA)
    graph.serialize(destination=jsonld_path.with_suffix(".ttl"), format="turtle")


def build_catalog(organisation: dict, catalog: dict, descriptions: list[dict]) -> dict:
    return {
        "@context": CONTEXT,
        "@type": "DataCatalog",
        "@id": catalog["id"],
        **_map_fields(catalog, CATALOG_FIELDS),
        "publisher": build_organisation(organisation),
        # The organisation is embedded once above; datasets only refer to it,
        # so its contact point stays a single blank node.
        "dataset": [
            {k: v for k, v in description.items() if k != "@context"}
            | {"publisher": {"@id": organisation["id"]}}
            for description in descriptions
        ],
    }


def write_jsonld(path: Path, data: dict) -> Path:
    """Writes the JSON-LD and a Turtle version next to it."""
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
        f.write("\n")
    write_turtle(path)
    return path


def load_config(config_path: Path) -> dict:
    with open(config_path, "rb") as f:
        return tomllib.load(f)


def write_organisation(config_path: Path) -> list[Path]:
    config = load_config(config_path)
    organisation = config["organisation"]
    catalog = config.get("catalog")
    catalog_id = catalog["id"] if catalog else None
    DATASET_DIR.mkdir(parents=True, exist_ok=True)
    CATALOG_DIR.mkdir(parents=True, exist_ok=True)

    datasets = [config.get("defaults", {}) | dataset for dataset in config.get("datasets", [])]
    descriptions = [build_description(organisation, dataset, catalog_id) for dataset in datasets]
    catalog_data = build_catalog(organisation, catalog, descriptions) if catalog else None

    written = []
    for dataset, description in zip(datasets, descriptions):
        path = write_jsonld(DATASET_DIR / f"{dataset['slug']}.jsonld", description)
        write_html(path, render_dataset(description, catalog_data))
        written.append(path)

    if catalog_data:
        path = write_jsonld(CATALOG_DIR / f"{config_path.parent.name}.jsonld", catalog_data)
        write_html(path, render_catalog(catalog_data))
        written.append(path)

    return written


def check_configs(configs: list[Path]):
    """Stops if an id doesn't match where its files are served from
    (IRI_BASE/dataset/<slug>, IRI_BASE/datacatalog/<org>), or if two datasets
    share a slug, so that in output/dataset/ one would overwrite the other.
    Checks all organisations, also when building one."""
    problems, seen = [], {}
    for config_path in configs:
        org = config_path.parent.name
        config = load_config(config_path)
        catalog = config.get("catalog")
        if catalog and catalog["id"] != f"{IRI_BASE}/datacatalog/{org}":
            problems.append(f"{org}: [catalog] id must be {IRI_BASE}/datacatalog/{org},"
                            f" not {catalog['id']}")
        for dataset in config.get("datasets", []):
            slug = dataset["slug"]
            if slug in seen:
                problems.append(f"Slug {slug!r} is used by both {seen[slug]} and {org}")
            seen[slug] = org
            if dataset.get("id") != f"{IRI_BASE}/dataset/{slug}":
                problems.append(f"{org}: id of {slug} must be {IRI_BASE}/dataset/{slug},"
                                f" not {dataset.get('id')}")
    if problems:
        sys.exit("\n".join(problems))


def prune_output(configs: list[Path]):
    """Removes the output files of datasets and catalogs that are in no
    datasets.toml any more, so they are not published with the rest."""
    slugs, orgs = set(), set()
    for config_path in configs:
        config = load_config(config_path)
        slugs |= {dataset["slug"] for dataset in config.get("datasets", [])}
        if config.get("catalog"):
            orgs.add(config_path.parent.name)

    for directory, keep in ((DATASET_DIR, slugs), (CATALOG_DIR, orgs)):
        if not directory.exists():
            continue
        for path in sorted(directory.iterdir()):
            if path.stem not in keep or path.suffix not in OUTPUT_SUFFIXES:
                print(f"Removing {path.relative_to(ROOT)}: not in any datasets.toml")
                path.unlink()


# --- HTML pages --------------------------------------------------------------
# Made from the same JSON-LD as the .jsonld and .ttl files, so a page shows
# everything its RDF holds (the NDE requirements ask for that). A property
# without a label below is shown under its schema.org name, never left out.

LABELS = {
    "name": "Naam", "description": "Omschrijving", "identifier": "Identifier",
    "dateCreated": "Gemaakt", "datePublished": "Gepubliceerd", "dateModified": "Bijgewerkt",
    "inLanguage": "Taal", "version": "Versie", "includedInDataCatalog": "Datacatalogus",
    "keywords": "Trefwoorden", "genre": "Genre", "about": "Onderwerp", "license": "Licentie",
    "spatialCoverage": "Ruimtelijke dekking", "temporalCoverage": "Tijdsdekking",
    "url": "Website", "mainEntityOfPage": "Meer info", "contentUrl": "URL",
    "encodingFormat": "Formaat", "usageInfo": "Protocol", "documentation": "Documentatie", "creator": "Maker",
    "publisher": "Uitgever", "sameAs": "Zie ook", "email": "E-mail",
    "contactPoint": "Contact",
}
BADGES = ("keywords", "genre")       # shown as labels
CODES = ("identifier",)              # shown as code
FIRST = ("name", "description")     # shown first; the rest in the order of the JSON-LD
SUMMARY_LENGTH = 220


def _env() -> Environment:
    return Environment(loader=FileSystemLoader(SITE_DIR / "templates"),
                       autoescape=True, trim_blocks=True, lstrip_blocks=True)


def _path(iri: str) -> str:
    """Our own IRIs as a path, so the links also work on a local test server."""
    return iri.removeprefix(IRI_BASE) if iri.startswith(IRI_BASE + "/") else iri


def _is_lang(value) -> bool:
    return isinstance(value, dict) and "@language" in value


def texts(value, lang: str = "nl") -> list[str]:
    """The texts of a value in one language (any language if it has none)."""
    values = _as_list(value)
    if not any(_is_lang(v) for v in values):
        return [str(v.get("@value", v)) if isinstance(v, dict) else str(v) for v in values]
    return [v["@value"] for v in values if _is_lang(v) and v["@language"] == lang]


def title(node: dict) -> str:
    return (texts(node.get("name", ""), "nl") or texts(node.get("name", ""), "en") or [node["@id"]])[0]


def summary(node: dict) -> str:
    text = (texts(node.get("description", ""), "nl") or [""])[0]
    return text if len(text) <= SUMMARY_LENGTH else text[:SUMMARY_LENGTH].rstrip() + "…"


# Properties whose values are our own dataset and catalog IRIs: their links are
# made relative (see _path). Every other link is used as written in datasets.toml,
# also when it is on IRI_BASE.
RELATIVE = {"identifier", "includedInDataCatalog"}


def _value(item, names: dict, relative: bool = False) -> dict:
    """One value for a template: text, and a link (href) where it has one."""
    href = _path if relative else (lambda iri: iri)
    if isinstance(item, dict) and "@id" in item:
        iri = item["@id"]
        return {"text": names.get(iri, iri), "href": href(iri)}
    text = str(item.get("@value", item)) if isinstance(item, dict) else str(item)
    if text.startswith(("http://", "https://")):
        return {"text": text, "href": href(text)}
    if "@" in text and " " not in text:
        return {"text": text, "href": f"mailto:{text}"}
    return {"text": text}


def rows(node: dict, names: dict, skip=()) -> list[dict]:
    """Label → values rows for every property of a JSON-LD node. Texts in more
    languages get a row per language: Dutch first, then English, then others;
    a language whose texts are the same as Dutch gets no row of its own."""
    result = []
    keys = sorted(node, key=lambda key: FIRST.index(key) if key in FIRST else len(FIRST))
    for key in keys:
        value = node[key]
        if key.startswith("@") or key in skip:
            continue
        label = LABELS.get(key, key)
        style = "badges" if key in BADGES else "code" if key in CODES else None
        values = _as_list(value)
        if any(_is_lang(v) for v in values):
            langs = sorted({v["@language"] for v in values if _is_lang(v)},
                           key=lambda lang: (lang != "nl", lang != "en", lang))
            for lang in langs:
                if lang != "nl" and "nl" in langs and texts(values, lang) == texts(values, "nl"):
                    continue
                result.append({
                    "label": label if lang == "nl" else f"{label} ({lang})",
                    "values": [{"text": t} for t in texts(values, lang)],
                    "style": style,
                })
        elif key == "contactPoint":
            for contact in values:
                parts = texts(contact.get("name", "")) + texts(contact.get("email", ""))
                result.append({"label": label, "values": [_value(p, names) for p in parts]})
        else:
            result.append({"label": label,
                           "values": [_value(v, names, key in RELATIVE) for v in values],
                           "style": style})
    return result


def _organisation(node: dict) -> dict:
    """The organisation node of a description or catalog."""
    return node["publisher"] if "name" in node.get("publisher", {}) else {}


def _names(*nodes: dict) -> dict:
    """IRI → name, to show names instead of IRIs in links."""
    return {node["@id"]: title(node) for node in nodes if node and "@id" in node}


def _page_jsonld(data: dict) -> str:
    # "</" would end the <script> element early.
    return json.dumps(data, indent=2, ensure_ascii=False).replace("</", "<\\/")


def render_dataset(description: dict, catalog: dict | None) -> str:
    organisation = _organisation(description)
    names = _names(organisation, catalog or {})
    return _env().get_template("dataset.html").render(
        title=title(description),
        summary=summary(description),
        iri=description["@id"],
        path=_path(description["@id"]),
        jsonld=_page_jsonld(description),
        catalog=_value({"@id": catalog["@id"]}, names, relative=True) if catalog else None,
        rows=rows(description, names, skip=("distribution",)),
        organisation=rows(organisation, names),
        distributions=[rows(d, names) for d in description.get("distribution", [])],
    )


def _dataset_item(description: dict, names: dict, details: bool) -> dict:
    item = {"title": title(description), "summary": summary(description),
            "path": _path(description["@id"])}
    if details:
        item["rows"] = rows(description, names, skip=("distribution",))
        item["distributions"] = [rows(d, names) for d in description.get("distribution", [])]
    return item


def render_catalog(catalog: dict) -> str:
    organisation = _organisation(catalog)
    names = _names(organisation, catalog)
    return _env().get_template("catalog.html").render(
        title=title(catalog),
        summary=summary(catalog),
        iri=catalog["@id"],
        path=_path(catalog["@id"]),
        jsonld=_page_jsonld(catalog),
        rows=rows(catalog, names, skip=("dataset", "publisher")),
        organisation=rows(organisation, names),
        # All details of each dataset are in the catalog's RDF, so also on its page.
        datasets=[_dataset_item(d, names, details=True) for d in catalog.get("dataset", [])],
    )


def write_html(jsonld_path: Path, html: str):
    jsonld_path.with_suffix(".html").write_text(html, encoding="utf-8")


def write_overview():
    """The overview page /datasets, from all catalogs in output/ (also those
    of organisations not built this time), and its assets."""
    catalogs = []
    for path in sorted(CATALOG_DIR.glob("*.jsonld")):
        catalog = json.loads(path.read_text(encoding="utf-8"))
        catalogs.append({
            "title": title(catalog),
            "path": _path(catalog["@id"]),
            "datasets": [_dataset_item(d, {}, details=False) for d in catalog.get("dataset", [])],
        })
    OVERVIEW_DIR.mkdir(parents=True, exist_ok=True)
    (OVERVIEW_DIR / "index.html").write_text(
        _env().get_template("overview.html").render(title="Datasets", catalogs=catalogs),
        encoding="utf-8")
    shutil.rmtree(OVERVIEW_DIR / "assets", ignore_errors=True)
    shutil.copytree(SITE_DIR / "assets", OVERVIEW_DIR / "assets")


def load_profile() -> Graph:
    profile = Graph().parse(PROFILE_PATH, format="turtle")
    # The register checks these two components in a separate HTTP probe. They
    # have no SHACL implementation, and pyshacl refuses to load them.
    for component in list(profile.subjects(RDF.type, SH.ConstraintComponent)):
        for parameter in list(profile.objects(component, SH.parameter)):
            profile.remove((parameter, None, None))
        profile.remove((component, None, None))
    return profile


def _english_message(report: Graph, result) -> str:
    messages = list(report.objects(result, SH.resultMessage))
    english = [m for m in messages if getattr(m, "language", None) == "en"]
    return str((english or messages or ["(no message)"])[0])


def validate(path: Path, profile: Graph) -> int:
    """Prints the validation results and returns the number of violations."""
    print(path.relative_to(ROOT) if path.is_relative_to(ROOT) else path)

    graph = Graph().parse(path, format=guess_format(str(path)) or "json-ld")
    if (None, RDF.type, URIRef(SCHEMA + "Dataset")) not in graph:
        # Without a schema:Dataset no shape applies and everything would pass.
        # The profile only targets https://schema.org/, not http://schema.org/.
        print(f"  Violation  no {SCHEMA}Dataset found in this file"
              " (http://schema.org/ is not supported)")
        return 1

    _, report, _ = pyshacl.validate(
        graph, shacl_graph=profile, inference="none", advanced=True
    )
    return print_report(report)


def print_report(report: Graph) -> int:
    """Prints the results of a SHACL report and returns the number of violations."""
    counts = {"Violation": 0, "Warning": 0, "Info": 0}
    for result in report.subjects(RDF.type, SH.ValidationResult):
        severity = str(report.value(result, SH.resultSeverity)).rpartition("#")[2]
        counts[severity] = counts.get(severity, 0) + 1
        path_term = report.value(result, SH.resultPath)
        where = str(path_term).removeprefix(SCHEMA) if path_term else "(node)"
        print(f"  {severity:<9}  {where}: {_english_message(report, result)}")

    print("  " + ", ".join(f"{n} {name.lower()}(s)" for name, n in counts.items()))
    return counts["Violation"]


def api_request(method: str, url: str, *, params: dict | None = None,
                body: bytes | None = None, content_type: str | None = None):
    """Returns the status code and body, also for error responses."""
    if params:
        url += "?" + urllib.parse.urlencode(params)
    headers = {"Accept": "text/turtle", "User-Agent": "podiumkunst-datasets-script"}
    if content_type:
        headers["Content-Type"] = content_type
    request = urllib.request.Request(url, data=body, method=method, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=300) as response:
            return response.status, response.read()
    except urllib.error.HTTPError as error:
        return error.code, error.read()


def print_api_response(status: int, body: bytes) -> int:
    """Prints the register's response and returns the number of problems."""
    if status in (200, 202, 400):
        violations = print_report(Graph().parse(data=body, format="turtle"))
        return max(violations, int(status == 400))

    print(f"  {API_ERRORS.get(status, f'Unexpected response {status} from the register')}")
    detail = body.decode("utf-8", errors="replace").strip()
    if detail:
        print(f"  {detail[:500]}")
    return 1


def _id_body(url: str) -> bytes:
    return json.dumps({"@id": url}).encode()


def validate_online(target: str) -> int:
    """Validates a published URL or a local file with the register's validator."""
    print(target)
    if target.startswith(("http://", "https://")):
        # Validates what the register fetches from the URL, as it does on registration.
        status, body = api_request("PUT", API_URL + "/datasets/validate",
                                   body=_id_body(target), content_type="application/ld+json")
    else:
        is_turtle = guess_format(target) == "turtle"
        status, body = api_request(
            "POST", API_URL + "/datasets/validate", body=Path(target).read_bytes(),
            content_type="text/turtle" if is_turtle else "application/ld+json",
        )
    return print_api_response(status, body)


def register(config_path: Path, update: bool, yes: bool) -> bool:
    """Registers the organisation's published catalog. Returns False on failure."""
    with open(config_path, "rb") as f:
        catalog = tomllib.load(f).get("catalog")
    if not catalog:
        print(f"Skipping {config_path.parent.name}: no [catalog] to register")
        return True

    url = catalog["id"]
    print(url)
    status, body = api_request("GET", API_URL + "/datasets", params={"url": url})
    if status not in (200, 404):
        return print_api_response(status, body) == 0

    registered = status == 200
    if registered and not update:
        print("  Already registered. The register fetches it again periodically;"
              " use --update to have it fetched now.")
        return True

    # The register fetches the catalog from its URL, not from output/.
    action = "Re-register" if registered else "Register"
    question = f"  {action} the version that is published at this URL now? [y/N] "
    if not yes and input(question).strip().lower() != "y":
        print("  Skipped")
        return True

    status, body = api_request("POST", API_URL + "/datasets",
                               body=_id_body(url), content_type="application/ld+json")
    if status == 202:
        print("  Accepted: the register is fetching the datasets now")
    return print_api_response(status, body) == 0


def refresh_profile():
    status, content = api_request("GET", PROFILE_URL)
    if status != 200:
        sys.exit(f"Could not download the profile: {status} from {PROFILE_URL}")
    Graph().parse(data=content, format="turtle")  # Refuse to store a broken file.
    PROFILE_PATH.write_bytes(content)
    print(f"Updated {PROFILE_PATH.relative_to(ROOT)}")


def organisation_configs(names: list[str], quiet: bool = False) -> list[Path]:
    if names:
        configs = [ORGANISATIONS_DIR / name / "datasets.toml" for name in names]
        missing = [str(path.relative_to(ROOT)) for path in configs if not path.exists()]
        if missing:
            sys.exit(f"Not found: {', '.join(missing)}")
        return configs

    configs = []
    for directory in sorted(p for p in ORGANISATIONS_DIR.iterdir() if p.is_dir()):
        config = directory / "datasets.toml"
        if config.exists():
            configs.append(config)
        elif not quiet:
            print(f"Skipping {directory.name}: no datasets.toml")
    return configs


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    commands = parser.add_subparsers(dest="command", required=True)

    build = commands.add_parser("build", help="create and validate the descriptions")
    build.add_argument("organisations", nargs="*", help="default: all organisations")

    validate_files = commands.add_parser(
        "validate", help="validate existing JSON-LD or Turtle files, without writing")
    validate_files.add_argument("files", nargs="+", metavar="FILE",
                                help="a file, or with --online also a published URL")
    validate_files.add_argument(
        "--online", action="store_true",
        help="validate with the register's own validator; this sends the files to it")

    register_catalogs = commands.add_parser(
        "register", help="register the published catalogs in the NDE Dataset Register")
    register_catalogs.add_argument("organisations", nargs="*",
                                   help="default: all organisations")
    register_catalogs.add_argument(
        "--update", action="store_true",
        help="also re-register catalogs that are already registered")
    register_catalogs.add_argument("--yes", action="store_true",
                                   help="do not ask for confirmation")

    commands.add_parser("refresh-profile", help="download the latest NDE profile")
    args = parser.parse_args()

    if args.command == "refresh-profile":
        refresh_profile()
        return

    if args.command == "register":
        results = [register(config, args.update, args.yes)
                   for config in organisation_configs(args.organisations)]
        sys.exit(0 if all(results) else 1)

    if args.command == "validate" and args.online:
        problems = sum(validate_online(target) for target in args.files)
        print(f"\nValidated {len(args.files)} description(s) online, {problems} problem(s)")
        sys.exit(1 if problems else 0)

    if args.command == "validate":
        urls = [f for f in args.files if f.startswith(("http://", "https://"))]
        if urls:
            sys.exit(f"URLs can only be validated with --online: {', '.join(urls)}")
        paths = [Path(f).resolve() for f in args.files]
    else:
        all_configs = organisation_configs([], quiet=True)
        check_configs(all_configs)
        paths = [
            path
            for config in organisation_configs(args.organisations)
            for path in write_organisation(config)
        ]
        prune_output(all_configs)
        write_overview()

    profile = load_profile()
    violations = sum(validate(path, profile) for path in paths)
    print(f"\nValidated {len(paths)} description(s), {violations} violation(s)")
    sys.exit(1 if violations else 0)


if __name__ == "__main__":
    main()
