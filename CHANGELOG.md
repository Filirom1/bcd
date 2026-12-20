# Changelog

All notable changes to this project will be documented in this file.

## [Unreleased]

- **Breaking:** catalogue search now uses the CQL POST API instead of the removed legacy GET search and search parameters; legacy CLI search options and `catalog transform` were removed, and BCD catalogue CSV files use canonical CQL field headers.
- **Breaking:** Usage report requests with unsupported legacy query parameters now return HTTP 422 instead of silently ignoring those filters. Rebuild usage snapshots after upgrading if their schema is older than the current version.
- Added CQL search to the catalogue and inventory, including POST inventory search for long queries and barcode lists.
- CQL boolean operators are `AND`, `OR`, and `NOT`; French words remain ordinary search text, including next to CQL clauses.
- Catalogue and Usage CQL now share field metadata and hybrid-query preparation; the Usage UI keeps CQL together with the derived filter metadata used by its controls.
- Catalogue CSV import requires canonical column names and ignores empty headers without shifting later columns.
- Older BCD catalog exports remain importable through a separately selected format; the native CSV importer stays strict.
- Added Koha MARC21/UNIMARC import for MARCXML and ISO 2709 exports, preserving copy barcodes, shelf locations, and call numbers.
- Catalogue CSV exports include the configured barcode prefix in `bcd.barcode` values.
- Usage CQL now supports independent repeated text-field conditions and discrete publication-year alternatives joined with `OR`.
- Export selected catalog records.
- Added asynchronous SRU/Z39.50 catalog clients and shared MARC parsing for BnF and SUDOC.
- Added configurable external providers, ISSN Portal lookup, and catalog reference links.
- New catalog forms leave the language unset.
- Added configurable SPARQL catalog search for BnF and Wikidata.
- Google Books title searches use the configured language.
- Added CQL search support to the usage report, with field suggestions and shareable queries.
- Usage CQL requires `OR` to include records with missing dates alongside a date range; `AND` is rejected because it cannot express that selection.
- Catalog imports now report when a bibliographic record is imported without a copy because `bcd.barcode` is missing.

## [1.8.0]

- Linux release builds target Ubuntu 24.04 LTS, matching PrimTux 9.
- Windows logging now falls back safely when another process locks the active log.
- Unified reports with usage trends and chronological comparisons.
- Added BCDI/Biblioboost catalog imports and reviewed notice enrichment.
- Faster accent-insensitive catalog search and smarter field suggestions.
- Streamlined periodical entry; corrected issue and timeout controls.
- Clearer hold placement, feedback, and workflows.
- OpenAPI-driven field validation and persistent API error logs.
- Cover archive import/export.
- Kids client: 15-second idle prompt, seasonal themes, and refreshed catalog.
- Full-page seasonal themes in the Web UI.
- Direct navigation from classes to filtered borrowers.

## [1.7.0]

- Improved rapid cataloging with configurable external-source and cover-provider settings (2 s default for covers, configurable bulk-download pause), local-first text search across BnF, Google Books, and SUDOC, separate local and remote results with covers, URL-based navigation, keyboard shortcuts, and faster copy entry.
- Optimized catalog searches for prefixed item barcodes and numeric-only queries by avoiding unnecessary metadata and accent-folding scans.
- Portable release archives include rollback scripts, and rollback-enabled updates keep one previous application, configuration, and data snapshot.
- Fixed the portable Linux launcher passing PyInstaller's bundled library path to the Kids client, which could prevent it from opening.
- General catalog search now ignores accents across bibliographic text fields.
- Fixed cataloging author and illustrator fields so spaces and commas remain editable while typing.
- Added shared pagination to active-loan, overdue, and holds reports, with 10 results per page by default.
- Added a circulation activity timeline with class and date navigation, plus support for simulating activity against the current date.
- Added a configurable inactivity prompt in the Kids client to check whether a student is still present.
- Kids server authentication now negotiates Basic or Digest automatically and saves credentials per server.
- Refreshed the Web and Kids interfaces with updated styling and clearer interaction feedback.
- Simplified the hold-ready popup and added the book cover.
- Catalog and loan reports now show record subtitles, series details, barcodes, shelf locations, and call numbers.
- Added a Kids checkout button to end a student's session and return to class selection.
- Fixed Kids server discovery so the CLIENT_ONLY mDNS proxy is not listed as a library server.
- Fixed the Kids reading intro to remain visible for at least three seconds so book titles can be read.

## [1.6.0]

- Added a Settings page for viewing recent application logs with a manual refresh button.
- Added an optional configurable ISBN-based cover URL pattern, tried before other cover providers.
- Checkout borrower search is scoped to the selected class, or searches all classes when none is selected.
- Added a blocking, queued hold-ready alert across all Web UI return workflows so reserved books are not missed.
- Standardized error-code translations across the Web and Kids clients while preserving server details for untranslated errors.
- Borrower block, unblock, and renewal actions now refresh the student list through the shared event bus.
- Restored databases are migrated immediately with Alembic, with the previous database reinstated if migration fails.
- Godot Kids class selection now supports book returns by scanning a prefixed barcode or typing an unprefixed item code.
- Added native Godot and CLIENT_ONLY mDNS discovery with live integration tests.
- Checkout class filter now displays the assigned homeroom teacher after the class name.
- Added direct checkout navigation from borrower and copy details through the existing checkout workflow.
- Added a checkout action to newly cataloged copies, opening checkout with the copy preselected.
- Updated item-label printing to a 40-label (4 × 10, no-margin) A4 format with auto-saved custom layouts and same-tab language-aware navigation.
- Cover maintenance now clears broken database references to deleted image files and lets the missing-cover downloader retry them, including configured cover directories.

## [1.5.0]

### Added

- Reworked Web UI navigation and settings pages with short menu labels and dedicated routes.
- Added bulk catalog administration and bibliographic-record merging
- Added catalog filters for copy status, condition, loanability, acquisition date, and publication year.
- Added notice-first cataloging: librarians can search the local catalog before consulting configured external sources (BnF, Google Books, and SUDOC), then create physical copies from an existing notice.
- Added configurable external catalog source enablement and request timeouts in the Web UI settings.
- Added copy recaps during cataloging

### Fixed

- Improved periodical detection from bibliographic metadata and normalized identifier types.

## [1.4.0]

### Fixed

- Fixed shelf-location and Dewey badge colors in the Godot Kids client by using the array format returned by the settings API.
- Periodical detection now uses the bibliographic identifier type consistently across cataloging, reports, and collection statistics.
- Periodical item displays now preserve shelf locations while correctly handling issue numbers and call numbers.
- Never-borrowed report entries now include the bibliographic identifier type.

### Added

- Added synchronous automatic shelf suggestions during cataloging, using a lightweight pure-Python model trained from titles, subtitles, collections, authors, and unambiguous existing shelf assignments.

## [1.3.2]

### Fixed

- Added autocomplete suggestions for configured shelf locations in cataloging forms.
- Fixed automatic call-number recalculation from shelf rules across catalog and inventory editing forms.
- Fixed book barcode scanning in the Kids client by ignoring spaces in entered or scanned barcodes.
- The Kids client now restores the last server URL that connected successfully in the manual connection field after restarting.
- Added a confirmation dialog before closing the Kids client to prevent accidental exits.
- The Web UI catalog now shows all items by default.
- Added navigation from notices to cataloging for creating, editing, and deleting physical items.
- Fixed catalog searches for item barcodes entered with or without the configured prefix.

## [1.3.1]

### Fixed

- Fixed book links in the holds report by including the bibliographic record ID in the report response.
- Fixed borrower barcode printing to use the configured borrower prefix and ID on reference sheets and student cards.

## [1.3.0]

### Added

- Borrower `external_id` support: optional unique external identifiers (such as INE) can match existing borrowers during imports while preserving their reusable BCD IDs; CSV import and ONDE conversion support has also been improved.
- Organized converter packages with ONDE fixtures, tests, and borrower documentation updates.
- Inventory CLI commands for applying grouped inventory data, clearing call numbers, deleting unlisted items, and generating operation reports.
- CLI support for creating and replacing configured shelf locations.
- A `loanable` inventory search filter in the API and Web UI.
- `{TIT}` full normalized-title support for automatic call-number rules, including periodical cataloging updates.

### Changed

- Improved inventory column selection with a responsive two-column menu.
- Updated English and French translations and help documentation for inventory and catalog settings.

### Tests

- Added coverage for inventory CLI workflows, settings commands, loanable filtering, explicit call-number clearing, and full-title call-number generation.

## [1.2.0]

### Added

- Export / Import databse feature
- **Antivirus Analysis**: Integrated automated Windows Defender scanning into the release workflow for PyInstaller binaries.

### Changed

- Code cleanup

## [1.1.0]

### Added
- **Configuration**: Added `.env` configuration editor directly in the Web UI settings.
- **Configurable Directories**: Made application directories (data, config, logs, covers, backups) fully configurable via environment variables.
- **Cover Art**: Implemented background cover art downloads with slow rate limiting and real-time ETA progress display in the Web UI.
- **Cataloging & Call Numbers**: Added wildcard support to shelf-based call number rules.
- **Circulation & Holds**: Added a "soft loan warning limit" setting, integrated across the Web UI and the Godot kids client.
- **Kids Client**: Show shelving location details upon successful book return to guide student tidy-up.

### Fixed
- **Portable Mode**: Fixed startup failure caused by a circular import between configuration and portable path helpers.
- **Reports**: Applied publication year filters correctly to books missing publication year data.
- **API**: Configured verification endpoint to use the backup service directory helper.
- **Internationalization**: Added missing `status_not_loanable` keys in both French and English.
- **Kids Client**: Fixed button text color contrast on keyboard focus in the `chaperon-rouge` theme.

### Changed
- **UI Refactoring**: Unified borrower and bibliographic record view/edit modes, removing duplicated template code.
- **UI UX**: Increased `startId` debounce delay on item barcode label generation to prevent accidental submissions.

## [1.0.1]

### Added
- **Cataloging**: Added support for series, illustrators, and title fragments in automatic call number generation rules.

### Fixed
- **Updater**: Prevented "Text file busy" errors during Linux auto-update by unlinking the old binary before writing.
- **Cataloging**: Correctly set medium type to "periodical" for ISSN records parsed from SUDOC/BNF.

### Changed
- **E2E Tests**: Fixed and updated end-to-end tests for the v1.0.1 environment.
