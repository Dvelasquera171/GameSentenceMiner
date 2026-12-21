# Same setup on two PCs: distribution and sync

Owner's decisions (2026-10-08): the laptop (Windows 11) runs an **installer** built on the desktop,
updated **privately** (no public releases); **reading history** syncs like the Drossel pomodoro
(a relay on the owner's Cloudflare account); **settings keep syncing**, with paths per PC; first
Drossel integration: **reading counts in Drossel**.

Changed 2026-12-21 (owner's choice, no OneDrive): private builds are published as the fork's
`private-latest` GitHub **prerelease** instead of a OneDrive folder. The fork is public, so anyone
with the link can download the installer; it holds no keys or settings (those stay in each PC's
config and the setup wizard). A folder still works when one is set (`--to`, `privateUpdatesFolder`).

## Pieces and status

| Piece | What | Status |
|---|---|---|
| Sync relay | `sync-relay/`: Cloudflare Worker for GSM's built-in end-to-end encrypted sync (relay-v2). Lines, edits, deletions and opt-in settings groups. | Built and tested; owner deploys once (README) |
| Private builds | `npm run release:private`: installer with the fork's backend wheel and `distribution: private`, uploaded with `gh` to the fork's `private-latest` release (or `--to <folder>`); never takes upstream installers or backends (PyPI). | Built; full build verified (2026.1221.1, 360 MB) |
| Private updates | The installed app reads `latest.json` from the fork's `private-latest` release (or the folder set in `privateUpdatesFolder`), downloads the installer, checks its sha512, installs silently and restarts. | Built, tested |
| More settings sync | Three more opt-in groups in the sync dialog: Hotkeys (GSM, OCR, overlay), Overlay (look, live stats, gamepad, overlay OCR) and Capture (per-game hook/OCR mode, auto-launch, OCR engines). Paths, ports, monitors and API keys stay per PC. | Built, tested; owner ticks the boxes on both PCs |
| Drossel | Each GSM reading session becomes a Drossel "JP Study" session named after the title, published to the Drossel relay as its own device (Settings → Advanced → Drossel…). A daily heartbeat tells Drossel the bridge is running. | Built, tested; owner turns it on |
| Laptop setup wizard | GSM → **Set up PC** (opens by itself once on private builds): Anki (winget), AnkiConnect, Lapis + General Mining (read-only check), Firefox (winget) + bundled GSM Connect `.xpi` + Yomitan, the two Yomitan imports, LunaTranslator download + standard config (`GameSentenceMiner/assets/luna_standard_config.json`), device sync, AI key. Every screen shows live rows from `/api/setup-check`. | Built; owner tests |

## Why these choices

- **GSM already has the sync.** Upstream ships relay-v2: AES-256-GCM with a pairing key that
  never leaves the PCs, versioned records, tombstones, an outbox, device transfers
  (`docs/ENCRYPTED_SYNC.md`). Only the relay server was private upstream, so `sync-relay/` is a
  compatible one; GSM's own interoperability tests pass against it, locally and in workerd.
- **An installed GSM silently prefers upstream.** Production builds install the backend from
  PyPI (`GameSentenceMiner>=version`) and offer upstream's GitHub installers. Either would replace
  this fork's code. Private builds bundle the fork's wheel (the existing prerelease path) and
  update only from the fork's own private release.
- **Versions** are `YEAR.MMDD.N` (e.g. `2026.1008.1`): valid semver and PEP 440, newer than the
  upstream base, ordered by build date.

## Owner steps (once)

1. Deploy the relay: `sync-relay/README.md` (same Cloudflare account as Drossel).
2. GSM on the desktop → Settings → Advanced → Encrypted device sync: relay URL, token,
   **Generate pairing key** (password manager), enable, choose settings groups, **Sync now**.
3. `npm run release:private` on the desktop (needs `gh auth login` once; uploads to
   https://github.com/Dvelasquera171/GameSentenceMiner/releases/tag/private-latest).
4. On the laptop: download the Setup .exe from that release page and run it. When GSM opens, the **Set up this PC** wizard
   walks through everything else (relay URL, token and pairing key included) and checks each
   piece. Later releases appear as an update in GSM's settings.
5. Drossel: GSM → Settings → Advanced → **Drossel…** → tick "Count GSM reading in Drossel",
   category "JP Study" (the default), **Save and publish now**. Uses Drossel's own relay settings on that PC.
