# Web UI themes

The web UI uses a small, token-based theme system. The existing appearance is named `default`; seasonal variants include `noel` (mint, a pixel-art winter village with Santa, a sleigh and presents, plus drifting snow), `halloween` (violet sidebar, warm pumpkin surfaces, vivid orange accents, and a subtle full-page pixel-art background), `spring` (fresh green with a flower meadow), `carnival` (violet, fuchsia, gold, and pixel-art masks), `back-to-school` (bookish blue with a backpack and books), and `summer-holidays` (sunny sand with turquoise accents and a pixel-art beach). All seasonal SVG scenes are transparent, low-opacity, proportionally scaled, and non-repeating across the main content; main scenes are offset to different margins and vertical positions to remain visible around forms. The classic default appearance stays unchanged. Noël retains its separate snowfall overlay. Halloween and Summer use light palette-role inversions, not dark mode. A saved `noel-rouge` preference is migrated to `halloween`.

## Architecture

- `src/bcd_web_vue/js/composables/useTheme.js` owns the theme registry, current selection, validation, and browser-local persistence. `bcd_theme` retains the manual choice; `bcd_theme_mode` records whether selection is manual or automatic.
- `html[data-bcd-theme="<id>"]` is the only theme selector contract. It is applied before Vue mounts.
- `src/bcd_web_vue/css/theme.css` defines shared design tokens. `src/bcd_web_vue/css/themes.css` contains theme-specific token overrides and narrowly-scoped decorative differences.
- The selector lives in General Settings. A theme is a browser preference, not a shared library setting, and is intentionally excluded from the API settings payload.
- Source and production builds must load styles in this order: Bootstrap, `theme.css`, `themes.css`, then `main.css`.
- Automatic mode uses the browser's local calendar month and updates at the start of a month (or when returning to a suspended tab):

| Month(s) | Theme |
|----------|-------|
| January, March, May, November | Classic |
| February | Carnival |
| April | Spring |
| June–August | Summer holidays |
| September | Back to school |
| October | Halloween |
| December | Christmas |

## Adding a theme

1. Add a stable, lowercase ID and bilingual label in `WEB_THEMES` and both locale files.
2. Add root-level token overrides to `css/themes.css` using `html[data-bcd-theme="<id>"]`.
3. Add only small, theme-specific visual details using stable component classes. Keep the theme registry independent of page markup.
4. Test the theme choice, persistence, default fallback, production build, responsiveness, keyboard focus, and readable color contrast.

## HTML/CSS component rules

- Vue templates express semantic structure and behavior; visual presentation belongs in CSS files, not `style` attributes or large inline style objects.
- Use a component-specific class for a visual hook. Avoid styling through deep structural selectors, page text, or theme IDs embedded in markup.
- Components consume semantic design tokens (`--bcd-primary`, `--bcd-surface`, `--bcd-border`, spacing, radius, and shadow tokens). Theme files may override tokens but should not duplicate whole component styles.
- Keep status colors semantic (`success`, `warning`, `danger`); a seasonal palette must not make status meaning ambiguous.
- All user-facing labels/help text must be translated in both `fr.json` and `en.json`.
- Preserve visible focus, sufficient contrast, responsive behavior, and reduced-motion preferences. Avoid decoration that competes with data or controls.
