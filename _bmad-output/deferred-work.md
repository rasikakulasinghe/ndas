# Deferred work

## Deferred from: code review (2026-12-25)

- **F-211** PostgreSQL connections may be refused [ndas/settings.py:103] — The quoted isolation option contains a space, which the server splits. Settle with one connection to PostgreSQL. The option can be removed, because it is the default. Evidence: `CODE_REVIEW_REPORT.md`, source 09.30.
- **F-212** The development SECRET_KEY was also used in committed real config files [env files/.env.development.example:5] — Git history shows the same key in earlier `.env` commits. Settle by checking whether any server still uses it. If so, rotate it at once. I did not open `.env`. Evidence: `CODE_REVIEW_REPORT.md`, source 09.3.
- **F-213** The app may trust a client's X-Forwarded-Proto header [env files/.env.production.live.example:111] — This is safe only if a proxy always overwrites the header. Settle by asking the host, or by sending the header over HTTP. Evidence: `CODE_REVIEW_REPORT.md`, source 09.10.
- **F-214** Downloading a very large backup may time out before the first byte [backup/views.py:679-692] — The whole archive is hashed inside the request. At 50 GiB this needs about 180 MB/s to finish in the 300 s limit. Settle by timing the hash of the largest real archive on the host. Evidence: `CODE_REVIEW_REPORT.md`, source 04.12.
- **F-215** last_login_device may fail to save on PostgreSQL [users/views.py:192-194] — A dictionary is stored in a short text field. Settle by logging in once on a PostgreSQL copy. Evidence: `CODE_REVIEW_REPORT.md`, source 07.17.
- **F-216** Old per-user subscription rows can overwrite the global one [users/models.py:878-885] — Saving any leftover row writes over row 1. Settle by counting `Subscription` rows in each deployed database. Evidence: `CODE_REVIEW_REPORT.md`, source 07.23.
- **F-217** The rich-text editor route may fail [ndas/urls.py:20] — `djrichtextfield` is routed but not installed as an app. Settle by opening `/djrichtextfield/init.js` once. Evidence: `CODE_REVIEW_REPORT.md`, source 09.25.
- **F-218** Real .doc files may be refused [ndas/custom_codes/validators.py:419,452-476] — A test header was detected as `application/CDFV2`, which is not allowed. Settle by uploading two or three real `.doc` files. Evidence: `CODE_REVIEW_REPORT.md`, source 09.26.
