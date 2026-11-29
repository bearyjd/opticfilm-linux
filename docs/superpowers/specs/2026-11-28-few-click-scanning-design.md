# Few-click scanning (design)

Status: approved by the owner on 2026-11-28. Date: 2026-11-28. Nothing here is built.

Confirmed by the owner: Enter starts a scan; the next holder may load while the previous one
exports; load on insertion becomes the default only after at least 20 loads with no miss.

## Intent and why

The owner scanned a session in the vendor's Windows app and asked for our app to work the same
way, "workflow perspective NOT appearance", because "it has only a few clicks". In the owner's
words: "all of our extra options are great... but the defaults should be as few clicks as
possible to scan". For a loaded holder the owner chose: "load it and wait for one scan click,
like windows". The collection is large, so clicks per holder add up.

## The flow today and the target

| Moment | Vendor app | Our app today | Target |
|---|---|---|---|
| Start of session | open it | open a recent batch, or fill the new-batch form | open it |
| First holder after power-on | insert, Scan | Load, reinsert, Done, Scan | unchanged (non-goal) |
| Each later holder | eject button, swap, Scan | eject button, swap, Load next holder, Scan | eject button, swap, Scan |
| Next box | not a concept | Finish box inside the batch; a new batch needs the folder, the form, Create batch | unchanged for Finish box; new batch: Create batch |

Target, each later holder:

```
press Eject on the scanner -> swap the holder -> it loads by itself -> [ Scan ] -> JPEGs appear
```

## How each app talks to the scanner during the workflow

The owner also asked for this comparison. The vendor column comes from one recorded session on one
unit; our column comes from reading the code.

| Step | Vendor app | Our app today |
|---|---|---|
| Connection | stays connected for the session | a new driver process for every status check and every action |
| Waiting | checks status often, though not without gaps | one status check about every three seconds (cached) |
| Eject button | notices it and sends the eject move at once | notices it at the next status check, so the response can take a few seconds |
| Swapping holders | watches for the holder leaving and returning | reads presence, but only reports "not ready" |
| Insertion | sends the load by itself | waits for Load next holder |
| Waiting for Scan | keeps checking status | status checks |
| Scanning | one continuous pass, no status checks apart from the image data | one connection for the tray; each opening is positioned, calibrated, scanned and parked |

Calibration also differs: in the recorded session the vendor app reused its latest calibration for
most holders and ran it again a few times, not only for the first one. That affects speed, not
clicks, and is not part of this design.

## Goals

1. One click (or Enter) per holder after the first one.
2. No setup clicks when carrying on with the last batch.
3. Finish box stays as it is. A separate new batch needs only Create batch when the prefilled
   fields are right.
4. Every existing option stays available. Only defaults and the main path change.
5. All post-processing starts by itself when the scan ends and never makes the owner wait before
   the next holder. The owner saw the vendor app do this: "it applies all of the post processing
   automatically, after scanning and while the photo / slide tray is withdrawing". Our app already
   enhances, accepts and exports with no click. The goal here is that the next load may overlap that
   work; what blocks it is that Load & scan waits for the export (see below). Processing starts only
   after the driver's scan process has exited, which includes parking, so starting it during the
   holder's movement back is not part of this design.

## Non-goals

- Appearance.
- The first load after power-on. It is separate driver work.
- Scan speed, including reusing calibration between trays.
- Automatic eject. The vendor app does not do it, so matching it does not need it.
- Changing when raw data is freed. The existing holds and confirmations stay.

## Anti-goals

- A scan that starts without a click.
- A holder move triggered by stale, unreadable or ambiguous sensor data.
- Scanning into a batch or box the owner did not expect.

## What exists already

- The main toolbar button already follows the state (Scan, Load & scan, Load next holder, First
  load, Restart scanner).
- The scanner's Eject button already ejects through the app, on by default.
- Automatic export, skip-empty and automatic JPEG metadata update default to on.
- Load & scan exists, is off by default and has not been run on the scanner.
- The new-batch form prefills the filing fields from the last batch, proposes the next box number
  and guesses a name from the notes or the chosen folder. It does not remember the parent folder,
  which Create batch requires.
- Finish box already advances to the next box inside the open batch.
- The app does not reopen a batch at start. It lists recent batches.
- A scanning tray is selected only when nothing is selected. Opening a batch selects its oldest
  tray, so in a reopened batch new trays are never selected by themselves.

## Behaviour

### Stage 1: start ready (no holder movement changes; on by default)

1. At start, reopen the batch last opened for writing (batches only opened read-only do not
   count; designer's call) and show the main page. If it is missing,
   in use, unreadable or only openable read-only, show the start page and say why. Never create a
   batch by itself, and never move the scanner as part of reopening. A batch with interrupted or
   failed trays shows the same recovery state it shows today.
2. The main page shows the batch name and box where the owner sees them before pressing Scan.
3. Closing the batch from the main page goes to the start page, which prefills the parent folder
   along with the fields it prefills today. If the guessed name already exists, say so and let the
   owner change it. The next-box proposal must reflect any Finish box done in the batch.
4. The view follows the latest holder whose pictures are ready to label. It does not jump to a
   holder that is still scanning, and it never moves while the owner is typing, has slides
   selected or has an editor open. (This replaces selecting each new tray as soon as it appears.)
5. Enter presses Scan when Scan is the main button. Today Enter only runs Load & scan, on
   purpose. Keep the rest of that rule: no auto-repeat, and text fields and dialogs take Enter
   first. Enter still never runs a plain load or first load. (Owner: yes, 2026-11-28.)

6. **Switch collection.** Reopening the last batch must not trap the owner in it. In the owner's
   words: "when i have to switch the collection. put a setting in for that, so that i can restart
   the process". A visible **Switch collection** action on the main page closes the batch under the
   same rules as Close batch and opens the new-batch form for a fresh collection:
   - collection and album start empty, with the cursor in collection;
   - the name depends on the box, so nothing is guessed. Typing that one name is enough: the
     batch name follows the collection until the owner types something else, and the folders
     are made from it;
   - box and section start from the beginning;
   - every other setting stays exactly as it was, including folders, resolution, orientation,
     per-slot orientations and export choices (owner: "all other settings remained the same");
   - nothing moves the scanner, and the old batch stays on disk, openable from recent batches.
   The form's main button is **Scan** when a holder is loaded and the scanner is ready: one click
   creates the batch and starts scanning (owner: yes, 2026-11-28). Otherwise the button only
   creates the batch and says so.
   The new batch is the one reopened at the next start. Cancelling goes back to
   the batch that was open. (Designer's calls: what is cleared and what is kept.)

7. **Label while scanning.** In the owner's words: "what would be helpful is something that let
   me put labels on the previously scanned slides as we are scanning vs the windows workflow where
   i have to wait until all scanning is complete to starting editing, and tagging". A label usually
   applies to one holder, "but not always".
   - The shown holder has one label box that applies to all its slides by default.
   - Clicking one slide labels just that slide. Selecting several holders applies the same label to
     all of them, using the existing multi-select and bulk edit.
   - Typing a label never gets interrupted by the next scan, and Enter in the box saves the label;
     it never starts a scan.
   - Saved labels reach already exported JPEGs through the existing automatic metadata update.
   - The existing code allows editing a holder once its pictures are ready, also while another is
     scanning; this has not been tried on a real run. The work is making it quick and visible.
   - Designer's call: the box reuses the existing suggestion helper, so a label such as a month,
     year and place can fill date and description, shown before it is saved.
   It can ship as its own pull request after the rest of stage 1.

### Stage 2: one click per holder with Load & scan (default on after hardware rungs pass)

- The saved Load & scan setting's default changes to on. An explicit environment variable still
  wins, and unclear values still mean off.
- One guard changes, see "Loading while the last tray exports".
- It keeps its current gate: only after an eject this app saw finish, only from a click.
- Before the default changes, add rungs to the hardware ladder in `docs/hardware-checklist.md`:
  a good load-and-scan after an eject; the refusal when no eject was seen; and a Stop during the
  load. Each passes twice in separate sessions, matching the rule for automatic eject. The ladder
  also asks for its automatic-eject rung H5 first; that stays.
- The click is the owner's statement that the holder is seated, so the app cannot refuse an
  unseated holder on this path. On the scanner, click only after seating the holder by hand. Never
  test an unseated holder with a motor move; refusals are tested with the fake driver.
- This stage is a stepping stone. Once stage 3 is on, the main button after an insertion is Scan.

### Loading while the last tray exports (stages 2 and 3)

Automatic export starts when a scan ends and is still running at the owner's normal swap pace.
Today Eject and Load next holder are allowed during it, but Load & scan is refused, which would
turn one click back into two. Approved by the owner on 2026-11-28: Load & scan and load on
insertion are allowed during an export, as Load next holder already is. Export does not talk to
the scanner. Free-space jobs, which delete files, keep blocking them.

### Stage 3: load on insertion (default on after hardware rungs pass)

The app loads an inserted holder once, then waits. It never scans by itself.

A load starts only when all of these hold:

- the setting is on and a batch is open for scanning;
- the app saw an eject finish, so the holder is known to be released;
- the app then saw the holder go absent and come back (a change, never a state found at start);
- the new "present" reading has stayed steady for a short settle time;
- a signal validated by the read-only check positively shows the holder is fully seated. Presence
  alone is never enough (see Half-seated holders);
- the scanner reports it is waiting for a holder, and no scan, holder move, close request or
  interrupted state is pending.

Rules:

- The app's knowledge of the eject resets when the open batch changes, as today. The first holder
  after a change uses the manual button (designer's call).
- With the setting on, the faster Eject button response comes with it. With it off, the button
  behaves as today (designer's call).
- One load per insertion. Any anomaly (unreadable sensor, load error, no ready state in time,
  another program using the scanner) ends it: no retry, say what happened, leave the manual
  buttons. The one exception is an unconfirmed load with the scanner
  answering normally: the single eject described under half-seated holders. No other anomaly moves
  anything.
- After a good load the holder is marked latched and the main button is Scan.
- With the setting off, behaviour and traffic to the scanner are exactly as today.
- The manual buttons and the "confirm holder is latched" action stay.

What the sensor can and cannot say:

- It reports that a holder is **present**, not that it is **seated**. A loose holder in the slot
  reads as present.
- A holder going out and coming back is the only evidence of a fresh insertion. It still does not
  prove the holder reached the stop. A settle time lowers the risk of loading too early but cannot
  remove it.
- Insertion sends no notification from the scanner. It is found only by checking.
- After our own scan the scanner can read "not ready" with the holder still inside, so "not
  ready" alone never means "empty". An eject the app did not see finish never counts either.
- It cannot replace the first load after power-on, which the driver refuses to do this way.

Pieces needed:

- A watcher that reads status only, stays connected while the app is idle, and reports presence
  changes quickly enough not to miss a swap. The current status check is too slow for that: it
  starts a driver process per answer and caches it. The driver fork already has a read-only
  register watching tool to start from. The watcher must respect the same hardware lock as scans
  and holder moves and let go before any of them.
- The same watcher should report the Eject button, so the response is as quick as the vendor
  app's.

## Rules this changes

The project holds that new motor behaviour ships off by default, and the app starts a load only
from an explicit click, which stands for the owner saying the holder is seated and latched.

- Stages 2 and 3 ship off. Each becomes the default only after its rungs pass.
- Stage 3 rungs (approved by the owner): the read-only presence check including a half-seated holder;
  then at least 20 loads by insertion with no miss, across two or more sessions; the refusals; and
  a Stop during a load. Any miss keeps the default off. Load misses recorded for the SANE backend
  are from a different driver and neither prove nor excuse a miss here.
- **Half-seated holders.** The owner reports that the scanner shows the same blue light whether a
  holder is half in or fully in. The owner's rules (2026-11-29): "if you can't tell, then eject" and
  "we will start all over", and auto-load only with positive proof of seating before the motor moves.
  - The app sends a load on insertion only when a signal validated by the read-only check positively
    shows the holder is seated. It checks this on every insertion.
  - If no such signal exists, loading stays manual: the owner seats the holder by hand and clicks,
    and load on insertion stays off, including as an opt-in.
  - A load counts as good only when the app can positively confirm that it completed. When a load
    that began with confirmed seating cannot be confirmed, and the scanner is answering normally, the
    app ejects once, says so, and waits for the holder to be taken out and put in again. It never
    loads a second time without that fresh out-and-in.
  - Grinding, a stall, lost contact, an interrupted state or anything unrecognised: no eject and no
    other movement. Stop and tell the owner to switch the scanner off and check.
  - What the driver can read to prove seating, or to confirm a completed load, is unverified. Without
    both, load on insertion stays off.
  - The eject path is tested with the fake driver. No one deliberately loads a badly seated holder
    to test it; any real occurrence is reviewed before the default changes. Twenty good loads with
    seated holders do not prove this path.
- Stage 3 is a deliberate exception to the explicit-click rule, for two movements only: the load
  on insertion (owner, 2026-11-28) and the single eject after an unconfirmed load (owner,
  2026-11-29). A validated seating signal and the settle time replace the owner's statement before the load.
- Scanning still needs a click. No timeout is lengthened. The only other guard change is allowing
  a load during an export.

## Evidence and what is unverified

- In the recorded vendor session, on one unit, every later-holder load examined came right after
  the sensor change that goes with a holder being inserted.
- The driver project's own read-only test (Test 97, in its test log) saw the same insertion and
  removal change on this unit, warm, after an eject.
- Unverified: the reading after one of our scans or an automatic eject; what a half-seated holder
  does; what settle time is safe. The first stage 3 task is a read-only check with the owner
  inserting, removing and half-seating a holder while only status is read.
- Known risk: the driver project records that loading just because a holder reads present carries
  the risk of a failed feed, which it has seen in a session (Test 91). The same note left that
  choice to the owner. A failed load can leave the scanner needing a power cycle.

## Approaches considered

| Approach | Trade-off | Outcome |
|---|---|---|
| A. Better defaults and Load & scan on | one click per holder with no new motor behaviour, but the owner clicks before the load, unlike the vendor app | kept as stage 2 |
| B. Load on insertion, wait for Scan | matches the vendor app; needs driver work and moves the motor without a click | chosen |
| C. Load on insertion and scan by itself | no clicks; can start on a holder that is not ready and removes the chance to pick openings | rejected |

## Testing

- Fake driver: insertion changes, a holder already present at start, bouncing readings,
  unreadable readings, one load per insertion, every refusal, and that nothing scans without a
  click. Setting off must produce the same driver commands as today.
- Interface tests: reopening at start (good, missing, in use, read-only), tray selection, Enter.
- Hardware: owner present, scanner not held by a virtual machine, stop at the first anomaly.

## Success

- One click per holder after the first.
- No setup clicks when carrying on with the last batch.
- Time from one scan ending to the next starting is on a par with the vendor app.

## Delivery order

Stage 1 is offline and can ship first. Stage 2 waits for its supervised sessions. Stage 3 starts
with the offline and read-only checks, then driver work, then the app behind a setting that is off,
then hardware rungs, then the default.

## Left to the builder

Names of settings and commands, how presence is polled, the settle value within what the hardware
checks support, wording of banners and tooltips, and how the work is split into pull requests.
