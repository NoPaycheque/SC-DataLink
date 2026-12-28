# SC DataLink in the Microsoft Store: what it would take

> **Unofficial third-party app.** SC DataLink is not made by, affiliated with, endorsed or supported by Cloud Imperium
> Games or Roberts Space Industries. How it stays inside Star Citizen's Terms of Service and CIG's Developer Terms
> (one click = one action, no macros, telemetry stays local): [terms-of-service.md](terms-of-service.md).

Researched on 27 December 2026 from Microsoft's own pages. **Verdict: doable, about medium-sized work. The one real
obstacle is that the app runs as administrator.** Nothing has been submitted.

## What it costs
Nothing. Microsoft's current page says there are "no registration fees" for individual or company accounts, starting from
storedeveloper.microsoft.com. An individual needs a personal Microsoft account, a government ID and a selfie. An account
can't be changed from individual to company later.

## Two ways in
| | MSIX package | The normal installer (EXE or MSI) |
|---|---|---|
| Signing | **Microsoft signs it.** The Windows warning is gone | You buy a code signing certificate |
| Updates | The Store installs them | The app updates itself, as now |
| Hosting | Microsoft | You, at an address whose file never changes |
| Work | A Store build without administrator rights | An installer that runs silently |

**MSIX is the better fit:** free signing, and it solves the warning new users see.

## What has to change for MSIX
1. **Run without administrator rights.** The exe asks for them for the FPS counter. Store apps may only do that with the
   `allowElevation` capability, "subject to approval under strict criteria", and developers report being turned down. The
   Store version would leave out the FPS counter. Voice and clip hotkeys may not work while the game itself runs as administrator.
   That needs a test on a real session.
2. **Switch off the built-in updater** in that build. The Store does the updating.
3. **A privacy policy page.** Desktop apps "must always have privacy policies". The README's *Your data* section is most of it.
4. **Say "Requires Star Citizen" first in the description.** Policy 10.2.4 wants a dependency disclosed at the start.
5. **Look at the name.** A product mustn't be mistaken for another company's. "SC DataLink" with the unofficial notice
   on top is probably fine, but it's Microsoft's reviewers who decide.
6. **Justify `runFullTrust`,** the normal capability for desktop programs. It's asked for on every such submission.

## From GitHub to the Store
Microsoft has a command line tool and a GitHub Action for it. The first version must be submitted by hand and be live. After
that, a tagged release can build the package and send it in. It needs four secrets from an Entra tenant linked to the Store
account. Microsoft's page doesn't say whether an individual account can get those, so plan on uploading each version by hand
until that's proven.

## CIG's terms
The Developer Terms ask for free, no ads, and "unofficial" stated clearly. A free Store listing fits that. Don't use
CIG's logos or game art in the listing.

## Suggested order
1. A `--store` build: no administrator rights, no updater, FPS counter hidden. Play a session with it.
2. Package it as MSIX and install it on this PC as a test.
3. Privacy policy page, screenshots, listing text.
4. Open the account, submit by hand, wait for certification.
5. Only then automate it from GitHub.

Steps 1 and 2 are the ones that can still turn up a surprise.
