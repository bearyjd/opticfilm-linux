# Scanner sessions: one-page checklist

The order to run the [hardware ladder](hardware-checklist.md#hardware-ladder-for-off-by-default-switches)
in. What each rung does and what counts as a pass is in that table; its standing rules apply.
The owner is at the scanner and gives the go for every rung.

**Stop at the first anomaly.** Grinding or a stall: scanner off, then follow the abort rule. Do not
retry a failed rung in the same session.

## Before you start

- [ ] Follow "Before you start" in [HARDWARE-DAY.md](HARDWARE-DAY.md): look for a holder still
      inside, stop the watcher, preflight says GO. For this session leave every switch **off**,
      skipping empty openings and automatic export included, until a rung turns it on.
- [ ] Write down the app and driver commits (`git rev-parse --short HEAD` in each).
- [ ] Two holders: one with slides in openings 1 to 3 and **opening 4 empty**, one full.
- [ ] Close the app for the CLI rungs (H0 to H3) and run them in the dev container. Set the
      switches for the app rungs as environment variables when starting the app.

## Session 1

| Done | Step | Holder | Switches on |
|---|---|---|---|
| [ ] | H0, read-only status | 3 slides | none |
| [ ] | Few-click check, below (only while #171 is unmerged; close the app after it) | 3 slides | none |
| [ ] | H1, H1b, H2, H3 in that order, same holder, not touched in between | 3 slides | none (CLI) |
| [ ] | H4 | 3 slides | `OPTICFILM_SKIP_EMPTY=1` |
| [ ] | H5 | full | `OPTICFILM_AUTO_EJECT=1` |
| [ ] | H8, 7200 dpi | 3 slides | both of the above, automatic export on |
| [ ] | H7, **last**: ends with the power-cycle procedure | full | `OPTICFILM_AUTO_EJECT=1` |

Short of time: stop after H4. Automatic eject then needs one more session. H6 is optional; skip it
unless the driver's own eject is wanted.

**Few-click check (#171).** Start the app from that branch's checkout, 600 dpi batch:

- [ ] **Enter** with Scan as the main button starts exactly one scan.
- [ ] When it ends, use **Switch collection** with the holder still loaded. One click on the form's
      **Scan** creates the batch and starts exactly one scan.
- [ ] Write down the seconds from that click to the scan starting. The app gives up after 5 s and
      then only creates the batch.

## Session 2, on another day

- [ ] The same rungs in the same order. A rung counts only when it has passed on two days.
- [ ] If H5 has now passed twice, start Load & scan before H7:
  - [ ] H10: holder out, app freshly started with `OPTICFILM_LOAD_AND_SCAN=1`. Look, press nothing.
  - [ ] H9, then H11, each after an eject the app saw finish.
- [ ] H7 last.

## Session 3, Load & scan only

- [ ] H0, H10, H9, H11. This is their second pass.

## Afterwards

- [ ] Add one row per attempt to the results table in the ladder, failures included.
- [ ] Close the app (it restores the watcher), or run
      `systemctl --user start opticfilm-eject-watch.service`.
- [ ] After two passes the owner decides each default: automatic eject first, then skipping empty
      openings, then Load & scan.
