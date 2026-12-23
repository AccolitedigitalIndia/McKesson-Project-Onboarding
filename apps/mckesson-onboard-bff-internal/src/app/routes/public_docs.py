"""The public documents (``docs/public`` of the repository), browsable without a sign-in.

``GET /public-docs/`` lists the folder, ``GET /public-docs/<path>`` opens a sub-folder or a file:
Markdown is shown as a page, the other allowed types (HTML, images, PDF, text, ...) as they are.
Nothing outside the folder is reachable and nothing but the types in ``_FILE_TYPES`` is served.

Off unless ``PUBLIC_DOCS=true`` (the route does not exist otherwise: 404), and the boot refuses the
switch outside local, dev and qa (``env_guard``). The folder is ``PUBLIC_DOCS_DIR``, else
``docs/public`` of the image (``/app/docs/public``) or of a repository checkout. Everything in the
folder is public to anyone who can reach the staff host: put nothing in it that is not.

Downloads (wherever the docs are on: local, dev and qa): ``?download=1`` on a file sends
it as an attachment, on a folder sends a zip of the allowed files in it (same filter as the listing:
no hidden names, no symlinks, only the served types). The listing shows the links.
"""

from __future__ import annotations

import html
import os
import tempfile
import time
import zipfile
from pathlib import Path, PurePath
from urllib.parse import quote

import markdown
from app.env_guard import switch_is_on
from authz_core import public
from fastapi import APIRouter, HTTPException, Query, Response
from fastapi.responses import FileResponse, HTMLResponse
from mckesson_logging import get_logger
from starlette.background import BackgroundTask

log = get_logger(__name__)

router = APIRouter(tags=["public-docs"], include_in_schema=False)

PREFIX = "/public-docs"

# The only types served, with what the browser is told. Anything else in the folder is a 404.
_FILE_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".htm": "text/html; charset=utf-8",
    ".txt": "text/plain; charset=utf-8",
    ".csv": "text/csv; charset=utf-8",
    ".json": "application/json",
    ".pdf": "application/pdf",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif": "image/gif",
    ".svg": "image/svg+xml",
    ".webp": "image/webp",
}
_MARKDOWN = ".md"
_MAX_ZIP_BYTES = 200 * 1024 * 1024
_HTML_TYPES = (".html", ".htm")
# A document may style itself and use inline scripts, but it cannot call out or load from elsewhere.
_SECURITY_HEADERS = {
    "content-security-policy": (
        "default-src 'self' data:; script-src 'unsafe-inline'; style-src 'self' 'unsafe-inline'; "
        "connect-src 'none'; frame-ancestors 'self'"
    ),
    "x-content-type-options": "nosniff",
    # documents change often: the browser asks again each time (a file answers 304 if unchanged)
    "cache-control": "no-cache",
    "referrer-policy": "no-referrer",
}
_PAGE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title}</title>
<style>
body{{font:16px/1.6 system-ui,sans-serif;max-width:60rem;margin:2rem auto;padding:0 1rem;color:#1b1f24}}
nav{{font-size:.9rem;margin-bottom:1.5rem;color:#57606a}} a{{color:#0b5cad;text-decoration:none}} a:hover{{text-decoration:underline}}
ul.dir{{list-style:none;padding:0}} ul.dir li{{display:flex;align-items:center;gap:1.5rem;padding:.5rem 0;border-bottom:1px solid #eaeef2}}
ul.dir .nm{{flex:1;min-width:0;overflow-wrap:anywhere}}
a.get{{flex:none;margin-left:auto;font-size:.85rem;white-space:nowrap;padding:.15rem .7rem;border:1px solid #d0d7de;border-radius:6px;color:#57606a}} a.get:hover{{background:#f6f8fa;text-decoration:none}}
div.head{{display:flex;align-items:center;flex-wrap:wrap;gap:.6rem 1.5rem;margin:1.2rem 0 1rem}} div.head h1{{margin:0}}
pre,code{{background:#f6f8fa;border-radius:4px}} code{{padding:.1em .3em}} pre{{padding:1rem;overflow:auto}} pre code{{padding:0}}
table{{border-collapse:collapse}} th,td{{border:1px solid #d0d7de;padding:.4rem .7rem}} th{{background:#f6f8fa}}
img{{max-width:100%}} blockquote{{margin:0;padding-left:1rem;border-left:4px solid #d0d7de;color:#57606a}}
</style></head><body>{nav}{body}</body></html>"""  # noqa: E501


def enabled() -> bool:
    return switch_is_on("PUBLIC_DOCS")  # refuses to boot outside local, dev and qa


def _default_candidates(here: PurePath) -> list[Path]:
    """/app/docs/public in the image (``here`` has 5 parents), the repo's in a checkout (7+)."""
    return [
        Path(here.parents[depth] / "docs" / "public")
        for depth in (3, 5)
        if depth < len(here.parents)
    ]


def docs_root() -> Path:
    """The folder that is published. Raises ``RuntimeError`` when there is none (the boot stops)."""
    configured = (os.getenv("PUBLIC_DOCS_DIR") or "").strip()
    here = Path(__file__).resolve()
    # /app/src/app/routes/public_docs.py in the image, apps/<bff>/src/app/routes/... in a checkout
    candidates = [Path(configured)] if configured else _default_candidates(here)
    for candidate in candidates:
        if candidate.is_dir():
            return candidate.resolve()
    raise RuntimeError("PUBLIC_DOCS=true but the documents folder (PUBLIC_DOCS_DIR) does not exist")


def _hidden(relative: Path) -> bool:
    return any(part.startswith(".") for part in relative.parts)


def _link(relative: Path, *, folder: bool = False) -> str:
    url = PREFIX + "/" + "/".join(quote(p) for p in relative.parts)
    return url + "/" if folder and relative.parts else url


def _servable(root: Path, child: Path) -> bool:
    """A file the listing and the zip may show: not hidden, not a symlink, a served type."""
    rel = child.relative_to(root)
    if _hidden(rel) or child.is_symlink():
        return False
    return child.suffix.lower() == _MARKDOWN or child.suffix.lower() in _FILE_TYPES


def _zip_folder(root: Path, folder: Path) -> Path:
    """A zip of the servable files under ``folder`` (a temporary file the response deletes)."""
    handle = tempfile.NamedTemporaryFile(suffix=".zip", delete=False)  # noqa: SIM115
    handle.close()
    out = Path(handle.name)
    total = 0
    try:
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as archive:
            for dirpath, dirnames, filenames in os.walk(folder, followlinks=False):
                here = Path(dirpath)
                dirnames[:] = sorted(
                    d for d in dirnames if not _hidden(Path(d)) and not (here / d).is_symlink()
                )
                for name in sorted(filenames):
                    child = here / name
                    if not _servable(root, child):
                        continue
                    total += child.stat().st_size
                    if total > _MAX_ZIP_BYTES:
                        raise HTTPException(status_code=413, detail="Folder too large to download")
                    archive.write(child, child.relative_to(folder).as_posix())
    except BaseException:
        out.unlink(missing_ok=True)
        raise
    return out


def _page(title: str, nav: str, body: str) -> HTMLResponse:
    return HTMLResponse(
        _PAGE.format(title=html.escape(title), nav=nav, body=body), headers=_SECURITY_HEADERS
    )


def _breadcrumbs(relative: Path) -> str:
    crumbs = [f'<a href="{PREFIX}/">docs</a>']
    for i, part in enumerate(relative.parts, start=1):
        sub = Path(*relative.parts[:i])
        last = i == len(relative.parts)
        crumbs.append(
            html.escape(part)
            if last
            else f'<a href="{_link(sub, folder=True)}">{html.escape(part)}</a>'
        )
    return "<nav>" + " / ".join(crumbs) + "</nav>"


def _row(icon: str, name_link: str, get_href: str, get_label: str) -> str:
    """One listing row: the name on the left, the download button apart on the right."""
    get = f'<a class="get" href="{get_href}">{get_label}</a>'
    return f'<li><span class="nm">{icon} {name_link}</span>{get}</li>'


def _listing(root: Path, folder: Path) -> HTMLResponse:
    relative = folder.relative_to(root)
    entries = []
    for child in sorted(folder.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower())):
        rel = child.relative_to(root)
        if _hidden(rel) or child.is_symlink():
            continue
        name = html.escape(child.name)
        if child.is_dir():
            link = f'<a href="{_link(rel, folder=True)}">{name}/</a>'
            entries.append(_row("📁", link, f"{_link(rel)}?download=1", "⬇ zip"))
        elif _servable(root, child):
            # an HTML document opens in its own tab, so the listing stays where it was
            tab = ' target="_blank" rel="noopener"' if child.suffix.lower() in _HTML_TYPES else ""
            link = f'<a href="{_link(rel)}"{tab}>{name}</a>'
            entries.append(_row("📄", link, f"{_link(rel)}?download=1", "⬇ download"))
    title = "/".join(relative.parts) or "Documents"
    whole_href = f"{_link(relative)}?download=1"
    label = "⬇ Download this folder (zip)"
    whole = f'<a class="get" href="{whole_href}">{label}</a>'
    rows = "".join(entries) or "<li>Empty.</li>"
    head = f'<div class="head"><h1>{html.escape(title)}</h1>{whole}</div>'
    body = f'{head}<ul class="dir">{rows}</ul>'
    return _page(title, _breadcrumbs(relative), body)


def _markdown_page(root: Path, file: Path) -> HTMLResponse:
    relative = file.relative_to(root)
    text = file.read_text(encoding="utf-8", errors="replace")
    body = markdown.markdown(text, extensions=["tables", "fenced_code", "toc", "sane_lists"])
    return _page(file.name, _breadcrumbs(relative), body)


def _resolve(root: Path, path: str) -> Path:
    """The file or folder under ``root`` that ``path`` names, else a 404 (never a hint why)."""
    relative = Path(path)
    if relative.is_absolute() or ".." in relative.parts or _hidden(relative):
        raise HTTPException(status_code=404, detail="Not found")
    target = (root / relative).resolve()  # follows symlinks: one that leaves the folder fails below
    if root != target and root not in target.parents:
        raise HTTPException(status_code=404, detail="Not found")
    if not target.exists():
        raise HTTPException(status_code=404, detail="Not found")
    return target


@router.get(PREFIX)
@router.get(PREFIX + "/")
@router.get(PREFIX + "/{path:path}")
@public  # by design: published documents, no sign-in (dev and qa only, see the module docstring)
async def public_docs(path: str = "", download: bool = Query(False)) -> Response:
    started = time.perf_counter()
    root = docs_root()
    target = _resolve(root, path)
    if download and target.is_dir():
        archive = _zip_folder(root, target)
        name = (target.name if target != root else "docs") + ".zip"
        response = FileResponse(
            archive,
            media_type="application/zip",
            filename=name,
            headers=_SECURITY_HEADERS,
            background=BackgroundTask(archive.unlink, missing_ok=True),
        )
        kind = "folder_zip"
    elif download and (target.suffix.lower() == _MARKDOWN or target.suffix.lower() in _FILE_TYPES):
        response = FileResponse(
            target,
            media_type=_FILE_TYPES.get(target.suffix.lower(), "text/markdown; charset=utf-8"),
            filename=target.name,
            headers=_SECURITY_HEADERS,
        )
        kind = "file_download"
    elif target.is_dir():
        response: Response = _listing(root, target)
        kind = "folder"
    elif target.suffix.lower() == _MARKDOWN:
        response = _markdown_page(root, target)
        kind = "markdown"
    elif target.suffix.lower() in _FILE_TYPES:
        response = FileResponse(
            target, media_type=_FILE_TYPES[target.suffix.lower()], headers=_SECURITY_HEADERS
        )
        kind = "file"
    else:
        raise HTTPException(status_code=404, detail="Not found")
    log.info(
        "public_doc_served",
        category="request",
        outcome="success",
        kind=kind,
        path=path,
        duration_ms=round((time.perf_counter() - started) * 1000),
    )
    return response
