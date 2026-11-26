# Changelog

## [Unreleased]

## [0.6.1]

- The repository has a simpler layout. The application is under `app/`, the sample organizations and scenarios are under `samples/`, and the bundled connector is under `vendor/`. `python start.py` at the root is the one start command.
- New front documents: a README with a screenshot and a numbered start, an architecture overview, the product plan and the contributing guide.
- The local trial guide gives the OpenCode install command in the section the README links to.
- The standards input report is exported as a Standards Input Report, draft 0.1: a draft standard of its own,
  specified in `docs/standards-input-report/`. Its JSON changed (new marker, `entries` for `rows`, kinds as short names).
- Fixed: a source's countdown no longer shows "60 min"; Use lists each information need once, with the wording Share uses; an incident's elapsed time ticks in its panel as in its tile; the export note names where the record is kept.

## [0.6.0]

- Connect OpenCode or another compatible Agent Client Protocol harness to analyze sample organizations with your own model.
- Orrery reads public sources on this computer and checks new records against the packages in your files. Without a connected agent it shows the sources and no findings, and its fixed replies carry a mock label.
- Review selected security advisories and incidents for a sample organization, and see the evidence behind each finding.
- Preview local sharing and check **This installation** to see which capabilities the selected mode provides. Use sample or public information for the trial.
