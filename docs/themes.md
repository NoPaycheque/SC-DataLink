# Make your own look (the stylesheet guide)

> **Unofficial third-party app.** SC DataLink is not made by, affiliated with, endorsed or supported by Cloud Imperium
> Games or Roberts Space Industries. How it stays inside Star Citizen's Terms of Service and CIG's Developer Terms
> (one click = one action, no macros, telemetry stays local): [terms-of-service.md](terms-of-service.md).

SC DataLink's dashboard is a web page, so a CSS file can change everything about how it looks. This page is the whole
guide. You don't need to know CSS to change colours, corners and fonts.

## Start here
1. Open **Settings > General** and click **Make my own look**. SC DataLink puts a file called `my theme.css` in your themes
   folder (`%LOCALAPPDATA%\SCDataLink\themes`), opens the folder and switches to it.
2. Open the file in any text editor, Notepad is fine. Change a value, for example `--accent: #26C6FF;` to
   `--accent: #FF4FD8;`, and save.
3. Click **Reload it** in Settings.

Copy the file under another name to keep several looks. Every `.css` file in that folder shows up under **Your own** in
the Look list. Names can use letters, digits, spaces, `-` and `_`.

**Went too far?** Pick any built-in look in the list. Yours stays in its file.

## Look and colours are two choices
- **Look:** shape, type and style. Built in: Tactical, Bridge, Cockpit, Racer, Velvet, Phosphor, Glass and Ledger.
- **Colours:** Dark, OLED (true black), Light, or follow Windows. The page puts the mode on its root element as
  `data-theme="dark"`, `"oled"` or `"light"`.

So a look has one block of shapes that always counts, and one block of colours for each mode. Leave out whatever you
don't want to change; the original value is used.

## The settings you can change
Shapes and type, in `:root { ... }`:

| Name | What it changes | Normal |
|---|---|---|
| `--font` | running text, buttons, tables. Fonts must be installed on your PC | Segoe UI |
| `--font-head` | card titles and the name in the top bar | same as `--font` |
| `--font-num` | the big numbers on tiles | same as `--font` |
| `--font-mono` | the raw log and codes | Consolas |
| `--radius` | corners of cards and panels. `0` is square | `10px` |
| `--radius-s` | corners of buttons, fields and tags | `6px` |
| `--radius-pill` | the round chips and status pills | `999px` |
| `--line` | thickness of the frame around cards. `0px` for none | `1px` |
| `--gap` | space between cards | `16px` |
| `--pad` | space inside cards | `16px 18px` |
| `--shadow` | a shadow under cards, like `0 8px 24px #0004` | none |
| `--nav-w` | width of the side menu | `196px` |
| `--head-h` | height of the top bar | `52px` |

Colours, in `[data-theme="dark"] { ... }` and the same for `oled` and `light`:

| Name | What it colours |
|---|---|
| `--page` | behind everything |
| `--surface` | cards, the menu, the top bar |
| `--surface-2` | fields, buttons and rows that stand out |
| `--border` | lines |
| `--text`, `--text-2` | main text; labels and notes |
| `--accent`, `--on-accent` | what's selected, links and main buttons; the text on top of that |
| `--accent-2` | a second colour, used sparingly |
| `--series` | lines and bars in charts |
| `--grid` | the faint grid behind the page in Dark. `transparent` turns it off |
| `--good`, `--warn`, `--bad` | fine, careful, danger. Keep these three easy to tell apart: they're what you read in a fight |

## Going further
Below the settings you can write any CSS. These are the parts people want most:

| Selector | Part |
|---|---|
| `.topbar`, `.tabs button`, `.tabs button.active` | the top bar, the menu, the page you're on |
| `.card`, `.card h2` | every panel, and its title |
| `.tile .label`, `.tile .value`, `.tile .sub` | the number tiles |
| `.tbl th`, `.tbl td` | tables |
| `button`, `button.primary`, `.chip`, `.chip.on` | buttons and the round choices |
| `.pill.good`, `.pill.warn`, `.pill.bad` | the status pills |
| `.ship-gauge .big`, `.ship-alert`, `.ship-alert.bad` | hull and shield gauges, warnings |
| `.bd`, `.mfd` | panels on the Board, MFD screens |
| `.sy-card`, `.sy-bar` | Shipyard parts and its summary bar |

Two small examples:
```css
/* a double line on top of every card */
.card { border-top: 4px double var(--accent); }

/* a gradient behind the page in Dark */
[data-theme="dark"] body { background: linear-gradient(#0a0f14, #1b1030) fixed; }
```

## What a look can't do
A look someone sends you is only ever a look. Before SC DataLink shows it, it takes out everything that could load
something: `@import`, and `url()` unless it's a picture or font built into the file (`data:image/...`,
`data:font/...`). The page can't be made to contact another site. A file can be up to 200 KB.

## Sharing one
Send the `.css` file. The other player drops it into their themes folder and clicks **Reload it**.

## For developers
- Built-in looks are `app/static/themes/<name>.css`, named in `SKINS` in `live.js`. Every rule starts with
  `[data-skin="<name>"]`, and each look sets colours for all three modes (`tests/test_features.py` checks it).
- `applySkin()` puts the file after `style.css`, so equal selectors win. The player's files are served at `/themes/`
  through `features.py::clean_css`. A phone keeps its own colour mode and always uses the original look.
- New CSS in `style.css` uses the settings above, never fixed colours. `template.css` and this page must name every one
  (tested).
