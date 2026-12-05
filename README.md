# Datasets Podiumkunst.net

Deze repository bevat python scripts om verschillende dataset-beschrijvingen te maken, valideren en publiceren in het [NDE datasetregister](https://datasetregister.netwerkdigitaalerfgoed.nl/).
Geïnspireerd door de code van [Hay Kranen](https://github.com/hay) in [deze repository van het NADD](https://github.com/naddnetwork/datasetregister).  

## Gebruik

Installeer [`uv`](https://docs.astral.sh/uv/) en doe eenmalig een `uv sync` in de root van dit project.

| Commando | Wat het doet |
| --- | --- |
| `uv run datasets.py build` | Maakt en valideert de beschrijvingen van alle organisaties |
| `uv run datasets.py build som pknet` | Doet hetzelfde voor alleen deze organisaties |
| `uv run datasets.py validate bestand.jsonld` | Valideert bestaande bestanden (JSON-LD of Turtle), zonder iets te schrijven |
| `uv run datasets.py validate --online bestand.ttl` of `... --online <url>` | Valideert met de validator van het NDE-datasetregister zelf. Die controleert ook of URL's bereikbaar zijn. Let op: dit stuurt het bestand naar het register (zonder het te registreren) |
| `uv run datasets.py register` | Registreert de gepubliceerde datacatalogus van elke organisatie, als die nog niet geregistreerd is. Vraagt eerst om bevestiging |
| `uv run datasets.py register --update` | Registreert ook catalogi die al geregistreerd zijn opnieuw, zodat het register ze meteen opnieuw ophaalt |
| `uv run datasets.py refresh-profile` | Downloadt het NDE-profiel dat het register zelf gebruikt |

De gemaakte beschrijvingen komen in `output/` te staan. Een slug moet uniek zijn over alle organisaties heen; de build controleert dat. Bestanden van datasets of catalogi die in geen enkele `datasets.toml` meer staan, worden na de build verwijderd, zodat ze niet mee gepubliceerd worden.
Velden met een URL (zoals `content_url`, `usage_info`, `license`, `about`) moeten een volledige URL zijn (`https://...`); anders stopt de build.

**Let op:** voor publicatie moet elke datacatalogus én dataset altijd zowel een Turtle (`.ttl`) als JSON-LD (`.jsonld`) versie hebben.

### HTML-pagina's

De build maakt naast elke `.jsonld` ook een `.html`-pagina, en de overzichtspagina `output/datasets/index.html` (op de site: `/datasets`) met alle catalogi.
De pagina's worden gemaakt uit dezelfde JSON-LD als de bestanden, dus ze tonen altijd precies wat er in de RDF staat (zo vraagt NDE het), en de JSON-LD zit er ook in voor Google Dataset Search.
Een veld zonder Nederlandse naam in `LABELS` in `datasets.py` verschijnt onder zijn schema.org-naam.

- `site/templates/`: de Jinja-templates (`base.html` met kop en voet, `dataset.html`, `catalog.html`, `overview.html`, en `macros.html`)
- `site/assets/`: stylesheet, logo en lettertype; de build kopieert ze naar `output/datasets/assets/`

Bekijken kan lokaal met de `lod.podiumkunst.net`-repository: lever `output/` daar af met `receive-catalog.sh` (zie `data-catalogs.md` daar) en open http://localhost:8000/datasets.

### Een organisatie of dataset toevoegen

Elke organisatie heeft een eigen map met een `organisations/<organisatie>/datasets.toml`. 
Zie `organisations/som/datasets.toml` als voorbeeld. Wat daarin staat wordt gebruikt bij de generatie van de RDF-bestanden.
Het bestaat uit:

- `[organisation]` met de gegevens van de organisatie, die als maker en uitgever worden gebruikt, en `[organisation.contact_point]` met het contactpunt.
- `[catalog]` met de `id`, naam en beschrijving van de datacatalogus. De datasets verwijzen hier automatisch naar. Zonder deze sectie wordt er geen datacatalogus gemaakt.
- `[defaults]` met waarden die voor alle datasets van de organisatie gelden. Een dataset kan deze overschrijven.
- `[[datasets]]` per dataset, met daaronder `[[datasets.distributions]]` per distributie.

Teksten schrijf je per taal als `name.nl = "..."` en `name.en = "..."`. Is een tekst in beide talen gelijk, dan schrijf je die één keer als `name = "..."` en krijgt hij zowel de taal nl als en. Dit geldt voor namen, beschrijvingen, trefwoorden, genres en de url van de organisatie. 
Distributies nemen `license`, `in_language` en de datums over van hun dataset, tenzij ze een eigen waarde hebben. 
Zonder `date_modified` wordt de datum van vandaag gebruikt.

De `id` van een catalogus is altijd `https://lod.podiumkunst.net/datacatalog/<organisatie>` (de naam van de map in `organisations/`), en die van een dataset `https://lod.podiumkunst.net/dataset/<slug>`.
`lod.podiumkunst.net` serveert de IRI's uit de bestanden in `output/`, dus de IRI moet bij de bestandsnaam passen; de build stopt als dat niet zo is.

### Validatie

De beschrijvingen worden lokaal gevalideerd tegen de SHACL-shapes van het NDE-datasetregister, opgeslagen in `profile/nde-dataset-register.ttl`. De exit code is 1 als er violations zijn. Warnings en infos worden alleen getoond.

Deze validatie controleert niet of URL's bereikbaar zijn. Dat doet het register zelf in een aparte stap. Gebruik `validate --online` om ook dat te controleren.

### Publiceren

`output/` wordt gepubliceerd op `lod.podiumkunst.net`: daar staan de IRI's (`/dataset/<slug>`, `/datacatalog/<organisatie>`, `/datasets`), en de catalogi zijn er te bevragen via `/sparql/catalog`.
Dat gaat automatisch: bij elke push naar `main` die iets in `output/` verandert, levert de GitHub Action `.github/workflows/publish.yml` de map af bij `receive-catalog.sh` op de server. Met de hand kan ook: Actions → "Publish on lod.podiumkunst.net" → Run workflow.

- De Action levert `output/` af zoals die gecommit is; hij bouwt niet opnieuw. Draai dus eerst `uv run datasets.py build` en commit het resultaat.
- Een levering vervangt de vorige helemaal. De server controleert hem eerst; keurt hij hem af, dan blijft de vorige versie online en faalt de Action, met de reden in de log.
- De Action heeft in Settings → Secrets and variables → Actions nodig: de secrets `LOD_DEPLOY_KEY` (een SSH-sleutel die alleen `receive-catalog.sh` mag uitvoeren) en `LOD_KNOWN_HOSTS`, en de variabele `LOD_SSH_USER` (en eventueel `LOD_SSH_PORT`). Zonder `LOD_DEPLOY_KEY` doet hij niets.

Hoe je dat instelt, en hoe je met de hand publiceert (met `scp` en je eigen SSH-login): `data-catalogs.md` in de repository `lod.podiumkunst.net`.

### Registreren

Het register haalt een datacatalogus op van de URL in `[catalog] id`, niet uit `output/`. Publiceer de catalogus dus eerst, en registreer daarna. De datasets in de catalogus worden daarmee ook geregistreerd. Bij opnieuw registreren blijft de oorspronkelijke registratiedatum staan, en verdwijnen datasets die niet meer in de catalogus staan. Een catalogus die niet geldig is, wordt geweigerd, en de bestaande registratie blijft dan ongewijzigd.
