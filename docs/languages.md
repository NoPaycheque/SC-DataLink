# Languages (app/static/lang)

> **Unofficial third-party app.** SC DataLink is not made by, affiliated with, endorsed or supported by Cloud Imperium
> Games or Roberts Space Industries. How it stays inside Star Citizen's Terms of Service and CIG's Developer Terms
> (one click = one action, no macros, telemetry stays local): [terms-of-service.md](terms-of-service.md).

Settings > General > **Language** offers English, German, French and Spanish. The translations cover the menu, page titles,
settings and common labels. Anything without a translation stays in English.

**They're first drafts, not checked by native speakers.** Corrections are welcome.

## Improving or adding one
Each file in `app/static/lang` maps the exact English text to its translation. Change the right-hand side. For a new
language, copy a file, translate it, and add its code to `LANGS` in `app/static/live.js` and to the list in
`Companion.update_settings`. No HTML in translations.

`live.js` replaces whole text pieces after the page draws them, and only when a language other than English is chosen. Names,
numbers and what the game wrote aren't touched.
