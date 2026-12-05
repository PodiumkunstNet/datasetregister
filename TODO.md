# Todo

- [x] Add registration of a dataset in the NDE Dataset Register to the script
      (`uv run datasets.py register`, with `--update` to re-register).
- [ ] First real registration with `register --update`, after publishing the current catalogs.
      Not yet done: on 2026-11-10 `https://data.muziekschatten.nl/sparql` (the contentUrl of all
      distributions) was unreachable, and the register's validator counts that as a violation.
      Check with `uv run datasets.py validate --online <catalog url>` first.
- [x] Move the IRIs from data.podiumkunst.net to lod.podiumkunst.net (`/dataset/<slug>`,
      `/datacatalog/<org>`), with `output/` in the same layout as the site there.
- [ ] Publish on lod.podiumkunst.net (see `data-catalogs.md` in the `lod.podiumkunst.net`
      repository): static files for the IRIs, and the catalogs in their own QLever index
      (`/sparql/catalog`, one named graph per catalog IRI), both from one delivery:
  - [x] HTML pages for each dataset and catalog, and the overview page `/datasets`.
  - [x] ~~`uv run datasets.py package`~~ not needed: `output/` is the delivery
        (`tar -czf - -C output .`).
  - [x] A GitHub Action that delivers `output/` on every push to `main` that changes it
        (`.github/workflows/publish.yml`).
  - [ ] Set up the server side (deploy key, secrets, NGINX; see `data-catalogs.md` in the
        `lod.podiumkunst.net` repository), then the first delivery.
