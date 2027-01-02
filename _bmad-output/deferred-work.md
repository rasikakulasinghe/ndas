# Deferred work

## Deferred from: code review (2026-12-25)

- **F-211** PostgreSQL connections may be refused [ndas/settings.py:103] — The quoted isolation option contains a space, which the server splits. Settle with one connection to PostgreSQL. The option can be removed, because it is the default. Evidence: `CODE_REVIEW_REPORT.md`, source 09.30. **Done 2026-12-30 (CR-13):** confirmed on PostgreSQL 18, option removed.
- **F-212** The development SECRET_KEY was also used in committed real config files [env files/.env.development.example:5] — Git history shows the same key in earlier `.env` commits. Settle by checking whether any server still uses it. If so, rotate it at once. I did not open `.env`. Evidence: `CODE_REVIEW_REPORT.md`, source 09.3.
- **F-213** The app may trust a client's X-Forwarded-Proto header [env files/.env.production.live.example:111] — This is safe only if a proxy always overwrites the header. Settle by asking the host, or by sending the header over HTTP. Evidence: `CODE_REVIEW_REPORT.md`, source 09.10.
- **F-214** Downloading a very large backup may time out before the first byte [backup/views.py:679-692] — The whole archive is hashed inside the request. At 50 GiB this needs about 180 MB/s to finish in the 300 s limit. Settle by timing the hash of the largest real archive on the host. Evidence: `CODE_REVIEW_REPORT.md`, source 04.12.
- **F-215** last_login_device may fail to save on PostgreSQL [users/views.py:192-194] — A dictionary is stored in a short text field. Settle by logging in once on a PostgreSQL copy. Evidence: `CODE_REVIEW_REPORT.md`, source 07.17. **Settled 2026-12-30 (CR-13):** no fault. A login on PostgreSQL 18 saved "Chrome on Windows (Desktop)".
- **F-216** Old per-user subscription rows can overwrite the global one [users/models.py:878-885] — Saving any leftover row writes over row 1. Settle by counting `Subscription` rows in each deployed database. Evidence: `CODE_REVIEW_REPORT.md`, source 07.23. **Done 2027-01-02:** confirmed by running the migrations with three users, which left three rows. Django admin now shows only the global row, and `save()` refuses the others. The old rows are not deleted.
- **F-217** The rich-text editor route may fail [ndas/urls.py:20] — `djrichtextfield` is routed but not installed as an app. Settle by opening `/djrichtextfield/init.js` once. Evidence: `CODE_REVIEW_REPORT.md`, source 09.25. **Done 2027-01-02:** confirmed (500). The route is removed and the three fields are plain text fields; the editor was never configured.
- **F-218** Real .doc files may be refused [ndas/custom_codes/validators.py:419,452-476] — A test header was detected as `application/CDFV2`, which is not allowed. Settle by uploading two or three real `.doc` files. Evidence: `CODE_REVIEW_REPORT.md`, source 09.26. **Done 2027-01-02:** confirmed with three files saved by Word. libmagic reports `application/CDFV2` (Windows) or `application/x-ole-storage` (Linux) for the first 2 KB; both are now accepted for `.doc`.

## Deferred from: split of the code review fixes (2026-12-25)

- source_plan: none
  summary: Fix story CR-02 (Backup and restore) from `CODE_REVIEW_REPORT.md`.
  evidence: Split from the request to fix the whole code review; it ships independently of CR-01. Decide first: F-001, F-002, F-003, F-011, F-024. Fix: F-030, F-031, F-032, F-033, F-034, F-035, F-077, F-078, F-079, F-080, F-081, F-082, F-083, F-084, F-190.
  status: done 2026-12-26, see `_bmad-output/cr-02-backup-restore-result.md`
- source_plan: none
  summary: Fix story CR-03 (Patient pages, search and lists) from `CODE_REVIEW_REPORT.md`.
  evidence: Split from the request to fix the whole code review; it ships independently of CR-01. Decide first: F-012. Fix: F-036, F-037, F-038, F-039, F-040, F-041, F-042, F-085, F-086, F-087, F-088, F-089, F-090, F-091, F-092, F-093, F-094, F-095, F-096, F-097, F-098, F-099, F-100, F-101, F-191, F-192, F-193, F-194.
  status: done 2026-12-26, see `_bmad-output/cr-03-patient-pages-result.md`
- source_plan: none
  summary: Fix story CR-04 (Assessment pages and records) from `CODE_REVIEW_REPORT.md`.
  evidence: Split from the request to fix the whole code review; it ships independently of CR-01. Decide first: none. Fix: F-043, F-044, F-045, F-046, F-102, F-103, F-104, F-105, F-106, F-107, F-108, F-109, F-110, F-195, F-196.
  status: done 2026-12-26, see `_bmad-output/cr-04-assessment-pages-result.md`
- source_plan: none
  summary: Fix story CR-05 (Accounts, login and audit) from `CODE_REVIEW_REPORT.md`.
  evidence: Split from the request to fix the whole code review; it ships independently of CR-01. Decide first: F-004. Fix: F-047, F-048, F-049, F-050, F-051, F-052, F-111, F-112, F-113, F-114, F-115, F-116, F-117, F-118, F-119, F-120, F-121, F-122, F-123, F-124, F-125, F-197, F-198.
  status: done 2026-12-26, see `_bmad-output/cr-05-accounts-login-audit-result.md`
- source_plan: none
  summary: Fix story CR-06 (Institutions and subscriptions) from `CODE_REVIEW_REPORT.md`.
  evidence: Split from the request to fix the whole code review; it ships independently of CR-01. Decide first: F-013. Fix: F-053, F-126, F-127, F-128, F-129, F-130, F-131, F-132, F-133, F-199, F-200.
  status: done 2026-12-26, see `_bmad-output/cr-06-institutions-subscriptions-result.md`
- source_plan: none
  summary: Fix story CR-07 (Referrals and notifications) from `CODE_REVIEW_REPORT.md`.
  evidence: Split from the request to fix the whole code review; it ships independently of CR-01. Decide first: F-014. Fix: F-054, F-055, F-056, F-057, F-058, F-059, F-134, F-135, F-136, F-137, F-138, F-139, F-140, F-141, F-201.
  status: done 2026-12-26, see `_bmad-output/cr-07-referrals-notifications-result.md`
- source_plan: none
  summary: Fix story CR-08 (Video, attachments and record admin) from `CODE_REVIEW_REPORT.md`.
  evidence: Split from the request to fix the whole code review; it ships independently of CR-01. Decide first: F-005, F-015. Fix: F-060, F-061, F-142, F-143, F-144, F-145, F-146, F-147, F-148, F-149, F-150, F-151, F-152, F-202.
  status: done 2026-12-26, see `_bmad-output/cr-08-video-attachments-admin-result.md`
- source_plan: none
  summary: Fix story CR-09 (Reports and exports) from `CODE_REVIEW_REPORT.md`.
  evidence: Split from the request to fix the whole code review; it ships independently of CR-01. Decide first: F-006, F-016, F-017, F-018, F-019, F-020. Fix: F-062, F-063, F-064, F-065, F-066, F-067, F-068, F-153, F-154, F-155, F-156, F-157, F-158, F-203.
  status: done 2026-12-28, see `_bmad-output/cr-09-reports-exports-result.md`
- source_plan: none
  summary: Fix story CR-10 (Shared code: text cleaning, errors, logging) from `CODE_REVIEW_REPORT.md`.
  evidence: Split from the request to fix the whole code review; it ships independently of CR-01. Decide first: none. Fix: F-069, F-159, F-160, F-161, F-162, F-163, F-164, F-165, F-166, F-204, F-205.
  status: done 2026-12-29, see `_bmad-output/cr-10-shared-code-result.md`
- source_plan: none
  summary: Fix story CR-11 (Problem list) from `CODE_REVIEW_REPORT.md`.
  evidence: Split from the request to fix the whole code review; it ships independently of CR-01. Decide first: none. Fix: F-070, F-167, F-168, F-169, F-170, F-171, F-206.
  status: done 2026-12-29, see `_bmad-output/cr-11-problem-list-result.md`
- source_plan: none
  summary: Fix story CR-12 (Page shell and shared interface) from `CODE_REVIEW_REPORT.md`.
  evidence: Split from the request to fix the whole code review; it ships independently of CR-01. Decide first: none. Fix: F-071, F-172, F-173, F-174, F-175, F-176, F-177, F-178, F-179, F-207, F-208.
  status: done 2026-12-29, see `_bmad-output/cr-12-page-shell-result.md`
- source_plan: none
  summary: Fix story CR-13 (Deployment, settings and documents) from `CODE_REVIEW_REPORT.md`.
  evidence: Split from the request to fix the whole code review; it ships independently of CR-01. Decide first: none. Fix: F-072, F-073, F-180, F-181, F-182, F-183, F-184, F-209.
  status: done 2026-12-30, see `_bmad-output/cr-13-deployment-settings-documents-result.md`
- source_plan: none
  summary: Fix story CR-14 (Tests) from `CODE_REVIEW_REPORT.md`.
  evidence: Split from the request to fix the whole code review; it ships independently of CR-01. Decide first: none. Fix: F-185, F-186, F-187, F-188, F-189.
  status: done 2026-12-30, see `_bmad-output/cr-14-tests-result.md`
- source_plan: none
  summary: Fix story CR-15 (Clinical rules) from `CODE_REVIEW_REPORT.md`.
  evidence: Split from the request to fix the whole code review; it ships independently of CR-01. Decide first: F-007, F-008, F-009, F-010, F-021, F-022, F-023, F-025. Fix: none.
  status: done 2026-12-31, see `_bmad-output/cr-15-clinical-rules-result.md`
- source_plan: none
  summary: Fix story CR-16 (Code cleanup) from `CODE_REVIEW_REPORT.md`.
  evidence: Split from the request to fix the whole code review; it ships independently of CR-01. Decide first: none. Fix: F-210.
  status: done 2026-12-31, see `_bmad-output/cr-16-code-cleanup-result.md`
