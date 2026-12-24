"""
Send a media file from Django, with support for a single byte range and an ETag.

Django's own FileResponse ignores the Range header, and some browsers (notably
Safari) will not play video without it. These functions do NOT check access:
institution.views.protected_media_view authorizes the request first.
"""
import mimetypes
import os
import re

from django.conf import settings
from django.core.exceptions import SuspiciousFileOperation
from django.http import Http404, HttpResponse, StreamingHttpResponse
from django.utils._os import safe_join
from django.utils.cache import get_conditional_response

CHUNK_SIZE = 64 * 1024

# One range only. The digit limit keeps int() away from absurdly long input.
_RANGE_RE = re.compile(r'bytes=([0-9]{0,20})-([0-9]{0,20})', re.IGNORECASE)


class _FileSlice:
    """Iterate over `length` bytes of an open file from `start`. The response calls
    close(), so the file is closed even if the client leaves before the first chunk."""

    def __init__(self, file, start, length):
        self._file = file
        self._remaining = length
        file.seek(start)

    def __iter__(self):
        return self

    def __next__(self):
        chunk = self._file.read(min(CHUNK_SIZE, self._remaining)) if self._remaining else b''
        if not chunk:
            self.close()
            raise StopIteration
        self._remaining -= len(chunk)
        return chunk

    def close(self):
        self._file.close()


def _parse_range(header, size):
    """
    Return (start, end), end included, for a satisfiable single range.

    Returns None when the header must be ignored (malformed, several ranges)
    and raises ValueError when the range lies outside the file.
    """
    match = _RANGE_RE.fullmatch(header.strip())
    if not match or not any(match.groups()):
        return None
    first, last = match.groups()

    if not first:  # 'bytes=-N': the last N bytes
        length = min(int(last), size)
        if length == 0:
            raise ValueError('empty suffix range')
        return size - length, size - 1

    start = int(first)
    end = int(last) if last else size - 1
    if last and end < start:
        return None
    if start >= size:
        raise ValueError('range starts past the end')
    return start, min(end, size - 1)


def serve_media_file(request, path):
    """Return the response that sends MEDIA_ROOT/`path`; Http404 if it is no file."""
    try:
        full_path = safe_join(settings.MEDIA_ROOT, path)
    except SuspiciousFileOperation:
        raise Http404("File not found.")
    if not os.path.isfile(full_path):
        raise Http404("File not found.")

    content_type, encoding = mimetypes.guess_type(full_path)
    if encoding or not content_type:
        content_type = 'application/octet-stream'
    headers = {'Accept-Ranges': 'bytes', 'Content-Disposition': 'inline'}

    try:
        file = open(full_path, 'rb')
    except FileNotFoundError:  # deleted since the check above
        raise Http404("File not found.")

    try:
        stat = os.fstat(file.fileno())
        size = stat.st_size
        start, length, status = 0, size, 200

        # A strong ETag, because If-Range never matches a weak one. 'no-cache' lets
        # the browser keep the file but ask first, so access is checked every time.
        etag = f'"{stat.st_mtime_ns:x}-{size:x}"'
        validators = {'ETag': etag, 'Cache-Control': 'private, no-cache'}
        conditional = get_conditional_response(request, etag=etag, last_modified=int(stat.st_mtime))
        if conditional is not None:  # 304, or 412 for a failed precondition
            file.close()
            for name, value in validators.items():
                conditional[name] = value
            return conditional

        # A plain range request, which is how browsers play video, gets no ETag. With
        # one, Chrome revalidates a video chunk by chunk, in three times the requests.
        range_header = request.headers.get('Range')
        if not range_header or 'If-Range' in request.headers:
            headers.update(validators)

        # If-Range asks for the range only if the file is unchanged; otherwise the
        # whole file is sent. A date never matches: no Last-Modified is ever sent.
        if request.method == 'GET' and range_header and request.headers.get('If-Range', etag) == etag:
            try:
                byte_range = _parse_range(range_header, size)
            except ValueError:
                file.close()
                return HttpResponse(
                    status=416, content_type=content_type,
                    headers={**headers, 'Content-Range': f'bytes */{size}'},
                )
            if byte_range:
                start, end = byte_range
                length, status = end - start + 1, 206
                headers['Content-Range'] = f'bytes {start}-{end}/{size}'

        headers['Content-Length'] = str(length)
        if request.method == 'HEAD':
            file.close()
            return HttpResponse(content_type=content_type, headers=headers)
        return StreamingHttpResponse(
            _FileSlice(file, start, length), status=status,
            content_type=content_type, headers=headers,
        )
    except BaseException:
        file.close()
        raise
