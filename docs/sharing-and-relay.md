# Groups (shared sightings), relays, and updates

> **Unofficial third-party app.** DataLink is not made by, affiliated with, endorsed or supported by Cloud Imperium
> Games or Roberts Space Industries. How it stays inside Star Citizen's Terms of Service and CIG's Developer Terms
> (one click = one action, no macros, telemetry stays local): [terms-of-service.md](terms-of-service.md).

## Groups
Sharing sightings works between everyone who has the same **group code**. Joining takes two fields, **Group code** and **Relay address**:
- **The public Nostr relays** (the default): only the code (`DL-XXXX-…`), with the relay address left empty.
- **The group's own relay server:** the code plus the server's address (e.g. `ws://203.0.113.7:8787`).
  - The server is the separate repo **[DataLink-RelayServer](https://github.com/NoPaycheque/DataLink-RelayServer)**: one-file Python for any OS or Raspberry Pi, Docker, or the Cloudflare Worker version.
  - Its host runs `new-group` and sends both.
- **How joining is read:** `party.parse_invite(text, relay)` accepts the code as typed. It also takes a whole invite message pasted into the code field, or the older `code@address` form, and pulls the address out of it. An address typed into the address field wins.
- **What's stored:** joining saves `group_code` and `relay_url`.
- **Copying:** the Group tab has **Copy** for the code and for the address. **Copy invite** (`make_invite`) copies a message with both, ready for Discord.
- **Creating:** **Create group** always makes a group on the public relays.

**On every start the app reconnects to the last group**: `group_code` and `relay_url` are saved settings.

**When to stop trying** (`party.RelayTransport`, `nostr._RelayConn`). The Group tab and the control window then show the reason and a **Retry** button (`/api/group {action: "retry"}`):
- **HTTP 403** from the group's relay means the group isn't hosted there (closed, or the code changed). It stops at once and asks for a new invite.
- **Close code 4000** means the host closed the group with `datalink_relay.py close-group`. It stops at once.
- **`MAX_FAILS` (8) failed connects in a row** (about 4 min with backoff) means the relay is unreachable. It stops until Retry. On Nostr this applies to each relay, and the group stops only when every relay has given up.
- **HTTP 426** (app too old) waits 30 min, because an update is coming.
- **Anything else**, e.g. the relay restarting: reconnect with backoff.

The wire protocol is shared with the relay server and documented in its `docs/protocol.md`. **Keep the three compatible:** the app, `datalink_relay.py` and `cloudflare-worker/`.
- **Creating a group:** the Group tab or the control window's **Create group** makes a code with `party.new_code()`: `DL-` plus 5 blocks of 4 characters from a 32-character alphabet, which is 100 random bits.
- **Joining:** friends paste the code into **Join a group**. `normalize_code()` accepts lower case, spaces and missing dashes.
- **Format check:** codes must match `CODE_RE` (4 to 6 blocks). Weak typed codes like "mygroup" are refused, because the code *is* the encryption secret.
- **Where it's stored:** setting `group_code`. `None` means "never set": on first start it's copied once from `update_code`. That moved the original group over in 0.14.0. `""` means "no group".

### What's derived from the code (`party.GroupKeys`)
- **master key:** `scrypt(code, salt="verseledger-group-v2", n=2^15, r=8, p=1)`. It's slow on purpose, so the public tag can't be used to test guesses quickly.
- **`tag`** = HKDF(master, "tag"), 16 bytes in hex. This is all relays route on.
- **`key`** = HKDF(master, "content"), the ChaCha20-Poly1305 key.
- **`room_v1`** = `sha256("verseledger-group-v1|room|<code>")`. Only used with a group's own relay, which checks it against the groups it hosts. (The `verseledger-…` protocol ids are the app's original name. They're kept so existing groups keep their keys.)

### Envelope v2: what relays and eavesdroppers see
```
outer (visible): {"v": 2, "n": <12-byte nonce>, "c": <ciphertext>}      AAD = "vl2|<tag>"
inner (encrypted): {"f": handle, "p": ed25519 pubkey, "t": unix time, "b": payload JSON, "s": signature}
signature = Ed25519(AAD | t | handle.lower() | payload JSON)  with the sender's own key (identity.json)
```
- **Hidden from relays:** handles, keys and content. Relays and listeners see only the tag, the ciphertext size and timing, and IP addresses at the relay.
- **Checks on receipt:**
  - The message must decrypt, which means the sender has the code.
  - The signature must verify.
  - It must be no older than `MAX_AGE` (10 min).
  - The nonce must not have been seen before (replays).
  - The handle's key is pinned on first use in `party_peers.json`. A different key later shows **KEY CHANGED**, and "Trust new key" resets the pin.
- **Old messages:** v1 messages (0.13.x, with the handle in plaintext) are ignored.

### Payloads
- `hello` carries the app version (for party chips and presence).
- `batch` carries `items`:
  - `sight` (until 0.19.3, now neither sent nor accepted): who a member saw. Removed to stay inside the Terms of
    Service: the group only gets what a member would say out loud. See [terms-of-service.md](terms-of-service.md);
  - `incident`: your death, down or injury: what happened and on which server (the "who was nearby" list was dropped
    in 0.19.4);
  - `mine` (0.17.5+): a group mining record, `e: "haul"`: how much you mined from one rock (SCU per ore), with the
    rock's best ore and quality from its scan; quality 700+ makes it a "quality rock" in the group's log. Each has a stable `id`; receivers keep it once
    (`MiningLedger.add_group`). Older apps ignore the kind, and relays can't see it, so the relay server needs no
    change. See [mining.md](mining.md#group-tally).
  - `intel` (0.17.6+): a player destroyed or disabled your ship (`e: "lost"`), or you did theirs (`e: "kill"`), with
    ship, place and server. Same `id` rules as `mine`. See [intel.md](intel.md).
  - `ship` (0.18.6 - 0.19.3, now neither sent nor accepted): nearby ships. Removed with the line it came from.

The handling code is `AppState.apply_remote`.

**Presence:**
- a `hello` 3 s after connecting, then every `HELLO_EVERY` (10 min);
- a reply `hello` when a member comes online, sent after a random 0.5-4 s delay and at most once a minute;
- members count as online for 15 min after their last message.

**Traffic (`ShareQueue`):**
- never re-sends a sighting the group already has, including ones someone else shared first;
- re-shares an unchanged sighting at most every 15 min;
- sends at most one bundled message per ~5 s;
- keeps `mine` and `intel` records while disconnected (they're records; everything else is dropped), up to 300;
- re-sends your own `mine` records of the last 12 h every 30 min and when a member comes online, in chunks of 40
  per message, so members who were offline end up with the same tally; the same for your `intel` records of the
  last 24 h.

## Transports
`GroupNet` chooses the transport from the settings:

### Public Nostr relays: the default (`app/nostr.py`)
- **Why Nostr:** the public release must not depend on a server anyone owns. Hosting a relay inside the app would need port forwarding, which carrier-grade NAT often makes impossible. Nostr is an open network of public relays that anyone may use. Apps connect *out*, which works behind any router.
- **How:**
  - Each app connects to every relay in `nostr_relays`, or to `nostr.DEFAULT_RELAYS` if that's empty.
  - It subscribes to `{"kinds": [25917], "#t": [tag]}`.
  - It publishes each message to all connected relays as an **ephemeral** event (kind 20000-29999), which relays forward but don't store.
  - Events are de-duplicated by id across relays, and events older than 10 min are dropped.
  - The Nostr signing key (BIP-340 Schnorr, pure Python, checked against the official test vector) is **random per session**. Relays need a valid signature, but trust comes from the Ed25519 signature inside the envelope.
- **Default relays.** On 2026-12-12 these were probed with `tools/probe_nostr_relays.py`: two sockets, subscribe on one, publish on the other.
  - **Passed** (130-260 ms delivery): nos.lol, relay.primal.net, nostr.mom, offchain.pub, relay.snort.social, nostr.bitcoiner.social.
  - **Down or refusing:** damus (503), nostr.band (timeout), and some others.

  Public relays come and go. **Re-probe them before a release and update `DEFAULT_RELAYS`.** Members only need **one** relay in common. Users can edit the list on the Group tab (Advanced).
- **Limits:**
  - Relays may rate-limit; one message per 5 s per client is well under typical limits.
  - Some relays require login (NIP-42) or proof-of-work; the Group tab shows their errors.
  - Message size limits are usually 64 KB or more, and our batches are a few KB.

### A group's own relay (optional)
If `relay_url` is set, from the **Relay address** field when joining or under Advanced on the Group tab, `party.RelayTransport` connects to `<relay_url>/ws/<room_v1>`. The relay can be:
- `datalink_relay.py` from DataLink-RelayServer, on the group's own hardware;
- that repo's `cloudflare-worker/`.

Any of these:
- It answers `ping` itself.
- It can refuse old apps through `MIN_APP_VERSION` (HTTP 426).
- It only accepts the room computed from its `GROUP_CODE` secret.

## Updates (`app/update.py`)
- **Source:** `GET https://api.github.com/repos/<PUBLIC_REPO>/releases/latest` returns the assets `manifest.json` and `DataLink.exe`. Both are downloaded straight from GitHub; no login is needed, and the limit is 60 requests per hour per IP.
- **Checks:**
  - The manifest's Ed25519 signature must verify against `RELEASE_PUBLIC_KEY`.
  - Its `app` must be `DataLink`, or `SCDataLink` / `VerseLedger` for the app's earlier names. Releases still say `SCDataLink`, because apps up to 0.30.0 accept nothing newer.
  - The exe's SHA-256 and size must match the manifest.
  - A `min_version` newer than the running app makes the update required, and it installs on its own.
- **Install:**
  1. Rename the running exe to `.old.exe`.
  2. Put the new exe in place.
  3. Start it with `--wait-pid`. The new process waits for the old one to exit *before* it touches the data folder.
  4. The old one closes. Its window position is restored by the new one.