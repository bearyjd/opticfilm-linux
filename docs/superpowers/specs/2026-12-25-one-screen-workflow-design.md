# One screen, two lanes: the scanning workflow (design)

Status: approved by the owner on 2026-12-25. Nothing here is built. It builds on
[few-click scanning](2026-11-28-few-click-scanning-design.md) and does not repeat its safety rules,
which all stay.

## The request

The owner, after a real session: "still too disjointed. it should be as few clicks and movement as
possible", and: step through the workflow and find "where things need to be serial (loading and
scanning) and where they can be parallel (working on the images, post processing etc)".

## What the session showed

Nine full holders at 3600 dpi on 2026-12-24, from the driver logs' start and end times.

| Part of the cycle | Median | Total over the session |
|---|---|---|
| Scan of one holder (4 slides) | 304 s | 46 min |
| Scan end to eject | **110 s** (7 swaps) | 23 min |
| Eject to load start (the hand swap) | 10 s (7 swaps) | 1 min |
| Load | 6 s, or 18 s through First load (8 loads) | 2 min |
| Loaded to Scan pressed | 17 s (8 loads) | 3 min |
| Scan end to next scan start | **210 s** (8 gaps) | 39 min |

- The scanner worked 54% of the time.
- The hand swap is quick. Most of the loss is **between a scan ending and the eject**. The logs do
  not say why: not noticing, waiting for pictures, labelling, or the troubleshooting done that day.
- Five of eight reloads went through **First load**, which asks for the holder to come out and go in
  again and needs an extra Done click. The scanner was warm each time, so the quick load was enough.
  The logs do not say why First load was used; today the app offers both whenever a holder is out.
- If the owner is there when a scan ends, eject, swap, load and one press take about 25 s. At that
  pace the eight gaps would have taken under 4 minutes instead of 39.

## Principles used

| Principle | What it means here |
|---|---|
| Theory of constraints | One scanner is the bottleneck. Nothing the computer or the owner does may keep it waiting, except the swap. |
| Critical path | Only steps that need the scanner or the holder are in series. Everything else leaves the path. |
| Hick's law | At any moment there is one thing to do next, so there is one main button. |
| Fitts's law | That button is large, never moves and has a key. No pointer travel in the scan loop. |
| Attention | The screen never changes under the owner's hands. The scanner calls the owner, not the reverse. |
| Sensible defaults | What is the same for every holder is asked once. |
| Progressive disclosure | Rare actions are one level down, not on the main screen. |

## What must be serial, and what need not be

```
SCANNER   [ scan holder 3 ......... 5 min ........ ][eject][     ][load][ scan holder 4 ........
HANDS                                                      [swap ][Enter]
OWNER     [ label / turn / check holder 2, name the next box ..... ]     [ label holder 3 .......
COMPUTER  [ repair + export holder 2 ][ idle ]             [ repair + export holder 3 ][ idle ]
```

**Serial, because the hardware or the data requires it**

| Step | Must wait for | Why |
|---|---|---|
| Eject | the driver has exited after the scan | one program may use the scanner; the holder must be parked |
| Swap | the eject finished | the holder is held until then |
| Load | the owner says the holder is seated | the sensor shows presence, not seating |
| Scan | the load finished, and one press | owner's rule: a scan never starts by itself |
| Repair, then export, of one slide | that slide's files | each step reads the last one's output |
| Freeing raw scans | verified export, and the approval rules | it deletes files |

**Parallel: may run at any time, and must never block the serial lane**

| Work | Today | Change |
|---|---|---|
| Dust repair, export, checking | runs beside a scan | keep |
| Load & scan during an export | refused | allow (approved 2026-11-28). File deletion still blocks it |
| Labels and dates | possible, but the box edits the whole batch when nothing is selected | the box edits the holder on screen (PR #176) |
| Turning and mirroring | per selection | after turning one whole holder, offer "same for the next holders" |
| Finish box, next section | refused while any holder scans or is repaired | accept at once; it applies from the **next** holder |
| Next collection's description | only after closing the batch | write it during the last scan; it takes over at the next scan press |
| Skipping a known empty opening | set before the scan | also settable for the next holder during this scan |

One limit is in the driver: it saves all four slides after the last one, so no picture can appear
during a scan. Saving each slide as it finishes would show slide 1 after about 75 s and spread the
repair work across the scan. It is a file-writing change with no new motor command, but timing
between slides may change, so it needs a supervised run.

## The screen

One screen for the whole session. No separate start page once a base directory is set.

```
+------------------------------------------------------------------------------+
| Collection · Box 2 · Section b                                          More |
+------------------------------------------------------------------------------+
|  SCANNER   Holder 4 scanning · slide 2 of 4 · about 3 min left               |
|  [                     Scan next holder   (Enter)                          ] |
+------------------------------------------------------------------------------+
|  DESK      Holder 3 · ready                                                  |
|  [ slide 1 ]  [ slide 2 ]  [ slide 3 ]  [ slide 4 ]          turn   mirror   |
|  What is on these slides?  [ ............................................. ] |
|  < holder 2      saved · exported 4 of 4                                     |
+------------------------------------------------------------------------------+
```

- **Scanner strip** (serial lane). One line of status and one button in a fixed place. The label
  names the next physical step: *Scanning, 3 min left* · *Take the holder out, put the next one in*
  · *Scan next holder*. It is the only place that asks for anything about the scanner.
- **Desk** (parallel lane). The newest finished holder, one label box, turn and mirror. It follows
  new holders only when the owner is not typing, selecting or in a dialog.
- **More.** Export, free disk space, settings, re-scan, batch orientation, read-only open, recent
  batches. Nothing is removed.
- **New collection** opens in the Desk while the scanner strip stays visible: one description, one
  press.
- **First load** appears only when the scanner reports it was just switched on. Otherwise only the
  quick load is offered. If the state cannot be read, both stay available, as today.
- Safety messages (approval, unknown latch, cut-off scan) replace the strip's button, so there is
  still one thing to do. No wording or confirmation is weakened.
- **The scanner calls the owner:** a sound and a desktop notification when a holder is done or needs
  help. On by default, one switch. This targets the largest loss.

## What each holder costs

Presses are counted from one scan ending to the next starting. The swap is the same in every row.

| Version | Presses | Which | New scanner behaviour |
|---|---|---|---|
| Today, First load | 4 | Eject, Load, Done, Scan | |
| Today, quick load | 3 | Eject, Load next, Scan | |
| Step 1: this screen | 3 | Eject button on the scanner, Enter, Enter | none |
| Step 2: Load & scan on | 2 | Eject button, Enter | built, never run on the scanner |
| Step 3: automatic eject on | **1** | Enter | built, never run on the scanner |

One is the floor, because a scan never starts by itself. Labels cost no presses beyond typing and
Enter. Load on insertion would not lower the count further, so it can stay parked until a signal
proves the holder is seated.

A new collection: type the description and press Enter once. A new box: one press, at any time.

## Order

1. Merge #171 and #181, then the label box (#176). They hold the pieces this screen arranges.
2. **Step 1**, as separate pull requests: the sound and notification; First load only when cold;
   Load & scan during an export; Finish box and next collection queued for the next holder; then the
   one-screen layout.
3. **Steps 2 and 3** in one supervised session, using the existing
   [hardware ladder](../../hardware-checklist.md#hardware-ladder-for-off-by-default-switches). Defaults change only after it passes.
4. Driver: save each slide as it finishes. Separate pull request and supervised run.

## Queued changes: rules

- A queued box, section or collection is shown in the strip before the press that uses it, for
  example *Scan next holder → Box 3*, and can be cancelled until then.
- A holder belongs to the box and collection shown when its scan was pressed. A later change never
  moves it.
- A queued collection takes over only after the current holder's scan has ended. If its folder
  cannot be created, nothing is scanned and the strip says why.
- Repair and export of the previous collection carry on after the change. If the app cannot yet run
  two open batches, the change waits for them and says so; it never drops them.

## How to tell that it worked

Measured from the same logs over at least eight swaps, with no troubleshooting in between:

- median from scan end to next scan start under 60 s (210 s on 2026-12-24);
- presses per holder as in the table, with no pointer use in the loop;
- no scan ever waits for an export;
- no label lands on a holder other than the one on screen when typing began.

## Owner's decisions (2026-12-25)

1. **The one-screen layout: yes.**
2. **Automatic eject on by default: yes, once it has passed its checks.** Until H5, H7 and H8 of the
   hardware ladder have each passed twice, the default stays off.
3. **A short sound when a holder finishes: yes, on by default**, with one switch to turn it off.
