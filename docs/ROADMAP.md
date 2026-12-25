# Roadmap

What to build next, and why. Rewritten 2026-12-23 after a
[comparison with other products](research/2026-12-23-competitive-research.md). The owner
approved the order on 2026-12-24. Update it as items finish.

Effort: **S** is about one pull request, **M** a few, **L** a design plus several.
**Scanner** means it needs supervised runs with the owner present.

## Direction

Be the best way to take a large family slide collection from boxes to a dated, captioned, safely
stored archive on Linux. Do that before adding photo-editing features.

- **Linux is open ground.** VueScan lists this scanner for Windows and macOS only, and SilverFast
  and Plustek's software do not run on Linux. The community driver and its SANE backend do.
- **Film processing is crowded.** NegPy (GPL, runs on Linux) and darktable already cover it well.
- **What users complain about** is handling time, failures between holders, finding and fixing bad
  frames, and losing the notes and order that came with the slides.

## Where things stand

- **Works, with evidence from one unit:** full trays at 3600 and 7200 dpi, a five-swap holder
  series, infrared dust repair, and app production runs at 3600 dpi. This is not a reliability
  figure.
- **Built, never run on the scanner:** Load & scan, automatic eject, skipping empty openings. The
  results table of the
  [hardware ladder](hardware-checklist.md#hardware-ladder-for-off-by-default-switches) is empty.
- **In review:** the rest of few-click stage 1 (#171).
- **Done since the last roadmap:** first load from the app, restyle with dark mode, multi-select
  and bulk edits, automatic export, box and section numbering, the tone fix, and a clear message
  when an export has nothing to write.

## Now: dependable trays with few clicks

| # | Item | Why | Effort | Scanner |
|---|---|---|---|---|
| 1 | **Finish few-click stage 1** (#171): follow the newest ready tray, Enter to scan, Switch collection | Already built; every holder benefits | S | A short check |
| 2 | **Run the hardware ladder**: skip empty openings, then automatic eject. Then the Load & scan rungs (H9 to H11). Order: [session checklist](HARDWARE-SESSIONS.md) | Three finished features are unusable until this is done. An empty opening cost about 85 s in the one tray measured | M | **Yes**, two sessions; a third for Load & scan |
| 3 | **Label while scanning** ([design](superpowers/specs/2026-11-28-few-click-scanning-design.md), item 7) | Owner request; uses the waiting time | M | No |
| 4 | **Re-scan one slide** | Today only a whole tray can be re-scanned, and not once it is exported with its raw scans kept, or its section is closed | M | **Yes**, for single openings (rungs H2 and H3) |

Item 4 can start offline: allow a re-scan of an exported tray, keeping its numbers, labels and the
earlier exported files.

**Done when** a normal later holder takes one click, the switches in item 2 have passed twice in
separate sessions, and one bad slide can be replaced without touching its neighbours.

## Next: an archive other software can read

| # | Item | Why | Effort | Scanner |
|---|---|---|---|---|
| 5 | **Standard caption and date fields**, as an export choice, in JPEG and TIFF | Captions and dates are stored only in our own XMP fields, in JPEGs only, so other photo apps do not show them | M | No |
| 6 | **Honest approximate dates**: season, range, "about" and unknown, beside today's year and month | Old slides rarely have an exact date; Immich users ask for the same | M | No |
| 7 | **Check and copy the archive**: verify exported files against their stored SHA-256, copy to a second disk, report missing or changed files | The checksums already exist but nothing re-checks a whole collection. Raw scans may be deleted, leaving the export as the only copy | M | No |
| 8 | **Master and sharing copy in one export**: 16-bit TIFF plus JPEG | Common archive practice; today it takes two exports | M | No |
| 9 | **Collection report**: per box and section, what is scanned, empty, flagged, failed, exported or unlabelled | Shows gaps before the slides go back into storage | S | No |

Rules for items 5 and 6:

- **Off by default.** The owner's heirloom organizer owns the standard fields and fills only empty
  ones, so writing them by default would break that agreement.
- Never invent a month or day. Use `dc:description` and `photoshop:DateCreated`, which allows a
  year or a year and month. Keep the scan time separate.
- Immich does not list `photoshop:DateCreated` among the date fields it reads. Test real files in
  digiKam and Immich before promising that partial dates show up.

**Done when** a caption survives a round trip into digiKam and Immich, and a copied collection can
be proved complete.

## Then: fix a slide without leaving the app

| # | Item | Why | Effort | Scanner |
|---|---|---|---|---|
| 10 | **Full-resolution zoom** in review | Focus, dust and grain cannot be judged on a 1600 px preview | M | No |
| 11 | **Crop and straighten**, automatic with a manual correction | Standard in SilverFast; NegPy also crops. Not in our editor | M | No |
| 12 | **White balance and contrast** per slide | The editor has only brightness, colour strength, grain and sharpening | M | No |
| 13 | **Load on insertion** (few-click stage 3) | Matches the vendor app. Needs a signal that proves the holder is seated; without one it stays off | L | **Yes** |
| 14 | **Bring the driver fork back in line with upstream** | The fork is 74 commits behind and 123 ahead. Upstream released slide support in v0.2.12, so staying apart costs more over time | L | **Yes**, regression runs |

## Later

- **Import existing scans into a batch**, so old or outsourced scans get the same labels, dates and
  export. `ofscan enhance` already processes such files, but outside a batch.
- **Contact sheet with slide numbers** for relatives to caption, then import their answers.
- **A photo of the box note or divider** attached to a section, taken with a phone.
- **Keywords and people's names** as plain text tags.
- **A Flatpak that really builds and scans.** The manifest is pinned but has never been built.
  Matters once other people want the app.
- **Colour target (IT8) profiles**, for repeatable slide colour.
- **Scan speed**: reuse calibration between openings, shorter idle pauses. Driver work, measured on
  the scanner. Skipping the park between openings was examined and dropped.
- **Cold start and eject**: record the vendor app starting with a holder inside, then decide on
  driver changes. Compare its motor tables and slide pitch with ours. Needs the owner present.
- **Optional deconvolution sharpening**, off by default.
- **SANE backend**: follow merge request !1032; the app keeps using the Python driver.

## Not planned

- **Film looks, creative grading, a large negative-film library.** NegPy and darktable do this.
- **A gallery, family tree or face recognition.** Export to digiKam, Immich or heirloom instead.
- **Uploads to online accounts.** Files with standard fields reach more places with less upkeep.
- **Other scanners, camera scanning, a mechanical feeder.**
- **Reading mount text with this scanner.** Writing on an opaque mount is not captured.
- **Automatic deletion of similar pictures, AI upscaling of masters.**

## Decisions for the owner

1. **Is this for your collection first, or for other users soon?** The approved order puts yours
   first. If other users come soon, the Flatpak and a second tester's scanner move up to "Next".
2. **When can the ladder sessions happen?** Item 2 gates the largest saving in clicks.
3. **Decided 2026-12-24: standard caption and date fields may be written, as an opt-in that is off
   by default.** Heirloom fills only empty fields, so it will leave these alone in such exports. The
   option's text must say so.

## Rules that stay in force

- No timeout is lengthened, and no presence or start-state guard is loosened, to make a scan pass.
- New motor-affecting behaviour ships opt-in and off by default, with the default wire traffic
  unchanged.
- Hardware work needs the owner at the scanner and a confirmed physical state.
- No vendor binaries, disassembly, configuration, captures or images are published.
- Nothing goes upstream without the owner's say-so.
