---
title: 'T11: sanitize_text_input must not delete clinical text'
type: bugfix
ticket: ''
created: '2026-12-12'
status: built
baseline_revision: '5565862083cfca1de8bb62f87ba8abfdbc7f6958'
route: oneshot
route_source: auto
risk: medium
review: quick
review_source: pinned
lenses_ran: [quick]
review_loop_iteration: 0
context: []
---

<frozen-after-approval reason="human-owned intent — do not modify unless human renegotiates">

## Intent

**Problem:** The event-handler regex in `sanitize_text_input()` (`ndas/custom_codes/validators.py:64`) has no word boundary, no tag scope and a greedy tail, so any word containing `on…=` deletes the text up to the next quote: `Condition=stable, monitor SpO2. Started caffeine 20mg/kg.` is stored as `C`. Problem notes, referral bodies and institution names lose data silently (CODE_REVIEW_FINDINGS ADV-26, EDGE-41).

**Approach:** Neutralise event-handler attributes only inside an HTML tag, and leave ordinary prose untouched. Markup that the function neutralises today must stay neutralised.

**Success signal:** the sentence above comes back unchanged, and an unclosed `<img src=x onerror=alert(1)` still comes back without its handler.

</frozen-after-approval>

## Implementation Notes

Oneshot: a few lines in one function plus tests; no model, migration or template change.

- The handler step moves after the tag strip. Closed tags are already gone by then, so it only handles tags left behind: unclosed ones, and ones the strip itself reassembles (`<<b>img onerror=…>`).
- It removes only the `onxxx=` name, not the value. That is enough to disarm the handler and loses the least text if the "tag" is really `Hb <LLN`. Ordinary words that are never HTML events (`onset`, `once`, `one`, `only`, `ongoing`, `onward`) are kept.
- Each removed name becomes a space and takes repeated `=` with it, so the text around it cannot join into a new handler (`onerror onx==…`) or `javascript:` URI.
- Handler text outside a tag (`onerror=alert(1)` alone) is now kept: it is inert, and templates autoescape these fields (the only `|safe` uses in the project are chart data in `patients/index.html`).
- Text already truncated in the database cannot be recovered or identified by this change.

- Results: `ndas.tests.test_validators_sanitization` 23 OK. `problemlist referral institution`: 296 run before the review patches, 7 failures, all pre-existing (4 known baseline; the 3 in `problemlist` also fail on the original code).

## Review Triage Log

- Quoted `>` in a reassembled tag hides a live handler -- medium, patch: confirmed regression; the scan now runs to the end of the text. Not exploitable today because templates autoescape.
- Words like `once=` / `ongoing =` after `<LLN` lost -- medium, patch: ordinary English "on" words are now exempt, and tested.

## Verification

**Commands:**
- `venv/Scripts/python.exe manage.py test ndas.tests.test_validators_sanitization --noinput` -- expected: all pass; the new prose tests fail without the fix.
- `venv/Scripts/python.exe manage.py test problemlist referral institution --noinput` -- expected: no new failures versus baseline.
