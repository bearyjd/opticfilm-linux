---
title: "Folder name and saved date: few rules, no word lists"
author: Bearyjd
date: 2026-12-25
branch: fix/181-names-simplify
id: l-17abfcb8
scope: repo
status: active
src: agent
touches:
  - src/opticfilm_linux/batch/guess.py
  - src/opticfilm_linux/batch/folder_name.py
---

## Decided
- The date reader in batch/guess.py keeps a deliberately small rule set, because the saved date is shown beside the folder name to be checked (review of #181): a name already in the convention (date part first, joined by - and +, lower case, with a letter) is kept byte for byte and dated from its first part only; one plausible year is the year whatever word is beside it; a month or season counts only directly before the year (comma allowed); another month word anywhere, or April/May/June/August/Jan followed by a comma, saves the year only; two years are a range only when joined by - or / (a month span across years counts as a year range), otherwise the first date said wins and the other years are offered.
- The folder name takes out of the words only what the saved date stands for (each found date keeps its text spans; blanking keeps lengths so positions hold). Without a date nothing is removed.
- The prefix uses two digits only when they read back as that one year (oct-72, but oct-2005, summer-1920).

## Tried and ruled out
- House-number, street, hotel and first-name word lists (_STREET, _RE_NUMBER_AFTER, doubtful years): each fixed one probe and broke others ('Beach house 1972, developed 1973' saved 1973; 'Lake house 1972' gave 1972-lake-house-1972; 'Harbor in July, 1972' lost July). Do not add word lists back; fix wrong guesses through the visible date.
- A month span across years saving its middle month: the prefix said a year range, so name and date disagreed.

## Watch out
- 'YYYY-YY' / 'YYYY-YYYY' are not convention date parts on purpose: '1972, 1980 harbor' names 1972-1980-harbor, which would read back as a range.
- tests/test_folder_name_property.py checks agreement over every review probe plus generated cases; keep new probes there.
