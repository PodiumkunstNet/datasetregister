# Todo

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
