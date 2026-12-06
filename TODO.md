# Todo

- [x] Add registration of a dataset in the NDE Dataset Register to the script
      (`uv run datasets.py register`, with `--update` to re-register).
- [ ] First real registration with `register --update`. The catalogs are published since
      2026-12-06 (`https://lod.podiumkunst.net/datacatalog/som` and `/pknet`). On 2026-11-10 `https://data.muziekschatten.nl/sparql` (the contentUrl of all
      distributions) was unreachable, and the register's validator counts that as a violation.
      Check with `uv run datasets.py validate --online <catalog url>` first.
- [x] Move the IRIs from data.podiumkunst.net to lod.podiumkunst.net (`/dataset/<slug>`,
      `/datacatalog/<org>`), with `output/` in the same layout as the site there.
- [x] Publish on lod.podiumkunst.net (see `data-catalogs.md` in the `lod.podiumkunst.net`
      repository): static files for the IRIs, and the catalogs in their own QLever index
      (`/sparql/catalog`, one named graph per catalog IRI), both from one delivery:
  - [x] HTML pages for each dataset and catalog, and the overview page `/datasets`.
  - [x] ~~`uv run datasets.py package`~~ not needed: `output/` is the delivery
        (`tar -czf - -C output .`).
  - [x] A GitHub Action that delivers `output/` on every push to `main` that changes it
        (`.github/workflows/publish.yml`).
  - [x] Set up the server side (deploy key, secrets, NGINX; see `data-catalogs.md` in the
        `lod.podiumkunst.net` repository), then the first delivery: live since 2026-12-06.
- [ ] Decide whether the GitHub Action should also run `uv run datasets.py build` (now it only
      delivers the committed `output/`, so someone has to build locally first):
  - A. The Action builds, commits `output/` back, then delivers. Then a `datasets.toml` change,
       also one made on github.com, is published without anyone running `uv`; a build with
       violations stops it. Needs write permission for the Action and gives commits by
       `github-actions[bot]`; pull before editing locally.
  - B. The Action builds only to check that the committed `output/` is up to date, and refuses
       to deliver if not. Stays read-only; a toml edit on github.com is then refused, not
       published.
  - Either way: a rebuild only gives the same output if every dataset has its own
    `date_modified` (now all 6 do); the build in the Action could require it.
  - Recommended on 2026-12-06: A, because others edit the toml files too (e.g. on github.com).
