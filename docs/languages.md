# Languages (app/static/lang)

> **Unofficial third-party app.** SC DataLink is not made by, affiliated with, endorsed or supported by Cloud Imperium
> Games or Roberts Space Industries. How it stays inside Star Citizen's Terms of Service and CIG's Developer Terms
> (one click = one action, no macros, telemetry stays local): [terms-of-service.md](terms-of-service.md).

**Translations are made by the community.** The app ships in English. German, French and Spanish starting points come with
it, marked *draft*, and nobody has checked them.

## Making or fixing one
1. **Settings > General > Translate it yourself.** This puts `my-language.json` in the `languages` folder of your data folder
   and opens it. It holds every English text the app knows how to replace, with an empty space for yours.
2. Fill in as much as you like. Anything left empty stays in English. Put the language's own name in `name`.
3. Pick it under Settings > General > Language. After a change, reload the page. No build needed.
4. **To share it:** rename the file to the language's code (`it.json`, `pt-BR.json`) and add it to `app/static/lang` in a pull
   request on GitHub. Nothing else has to change: the app lists whatever is in that folder.

To fix a bundled one, copy it from `app/static/lang` into your `languages` folder: your copy wins.

## For developers
- `FeatureMixin.languages` / `language_file` (`app/features.py`) read both folders. `GET /api/languages`, `GET /lang/<code>.json`.
- `live.js` replaces whole text pieces after the page draws them, and only when a language other than English is chosen.
  Names, numbers and what the game wrote aren't touched. Translations go in as text, so HTML in a file shows as typed.
