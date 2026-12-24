# Deferred work

- source_plan: `_bmad-output/plan-filter-referral-media-scan.md`
  summary: The attachment edit page still links to a file marked `infected`.
  evidence: `AttachmentkForm` uses `ClearableFileInput`, which renders the current file's URL without checking `is_safe_to_view`, and `protected_media_view` does not check scan status. No code sets `infected` today, so this matters once a scanner or a manual status exists.
- source_plan: `_bmad-output/plan-filter-referral-media-scan.md`
  summary: The inline PDF preview on the attachment page is blocked by the site's own security headers.
  evidence: `templates/attachment/view.html` embeds the PDF in an iframe, but `CSP_FRAME_SRC` is `'none'` and `X_FRAME_OPTIONS` is `DENY` in `ndas/settings.py`. Either allow same-origin framing for media, or remove the iframe and keep the Open and Download buttons.
- source_plan: `_bmad-output/plan-filter-referral-media-scan.md`
  summary: Media sent in `django` mode cannot be revalidated, so browsers download images again.
  evidence: `serve_media_file` sends no `ETag` or `Last-Modified`. A weak `ETag` with 304 support may avoid this without browsers sending `If-Range`; confirm in real browsers, including Safari, that video seeking still works.
- source_plan: `_bmad-output/plan-attachment-pdf-preview.md`
  summary: In `x-accel` mode, media files probably reach the browser without `X-Frame-Options`.
  evidence: Nginx keeps only a few of Django's headers when it follows `X-Accel-Redirect`, and the documented `/x-accel-media/` location (`DEPLOYMENT.md` 2.6 and `env files/.env.production.postgresql.example`) has no `add_header`. This predates the PDF preview, which still works there. A likely fix is `add_header X-Frame-Options $upstream_http_x_frame_options always;`; confirm with `curl -I` on a real Nginx server.
