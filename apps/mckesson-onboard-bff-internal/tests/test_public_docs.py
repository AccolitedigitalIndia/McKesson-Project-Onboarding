"""/public-docs: docs/public is browsable without a sign-in; only listed types, only that folder."""

from __future__ import annotations

from pathlib import Path, PurePosixPath

import pytest
from app.routes import public_docs
from fastapi import FastAPI
from fastapi.testclient import TestClient


@pytest.fixture
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    root = tmp_path / "public"
    (root / "guides").mkdir(parents=True)
    (root / "README.md").write_text("# Welcome\n\n| a | b |\n|---|---|\n| 1 | 2 |\n")
    (root / "guides" / "setup.md").write_text("# Setup\n")
    (root / "page.html").write_text("<h1>raw</h1>")
    (root / "secret.py").write_text("x = 1")
    (root / ".hidden.md").write_text("# hidden")
    (tmp_path / "outside.md").write_text("# outside the folder")
    monkeypatch.setenv("PUBLIC_DOCS_DIR", str(root))
    app = FastAPI()
    app.include_router(public_docs.router)
    return TestClient(app)


def test_the_root_lists_folders_and_allowed_files_only(client: TestClient) -> None:
    body = client.get("/public-docs/").text
    assert "guides/" in body and "README.md" in body and "page.html" in body
    assert "secret.py" not in body and ".hidden" not in body
    assert client.get("/public-docs").status_code == 200


def test_html_links_open_in_a_new_tab_and_the_others_do_not(client: TestClient) -> None:
    body = client.get("/public-docs/").text
    assert 'href="/public-docs/page.html" target="_blank" rel="noopener"' in body
    assert 'href="/public-docs/README.md">' in body


def test_markdown_is_rendered(client: TestClient) -> None:
    response = client.get("/public-docs/README.md")
    assert response.status_code == 200
    assert "<h1" in response.text and "<table>" in response.text
    assert "content-security-policy" in response.headers
    assert response.headers["cache-control"] == "no-cache"


def test_a_subfolder_and_a_file_in_it(client: TestClient) -> None:
    assert "setup.md" in client.get("/public-docs/guides/").text
    assert "<h1" in client.get("/public-docs/guides/setup.md").text


def test_html_is_served_as_html_with_a_policy(client: TestClient) -> None:
    response = client.get("/public-docs/page.html")
    assert response.headers["content-type"].startswith("text/html")
    assert response.headers["x-content-type-options"] == "nosniff"
    assert "connect-src 'none'" in response.headers["content-security-policy"]


@pytest.mark.parametrize(
    "path",
    [
        "secret.py",
        ".hidden.md",
        "missing.md",
        "../outside.md",
        "%2e%2e/outside.md",
        "guides/../../outside.md",
        "..%2foutside.md",
    ],
)
def test_everything_else_is_a_404(client: TestClient, path: str) -> None:
    assert client.get(f"/public-docs/{path}").status_code == 404


def test_the_switch_is_refused_in_production(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ENVIRONMENT", "production")
    monkeypatch.setenv("PUBLIC_DOCS", "true")
    with pytest.raises(RuntimeError, match="PUBLIC_DOCS"):
        public_docs.enabled()


def test_a_missing_folder_stops_the_boot(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PUBLIC_DOCS_DIR", str(tmp_path / "nope"))
    with pytest.raises(RuntimeError, match="PUBLIC_DOCS_DIR"):
        public_docs.docs_root()


def test_the_image_layout_does_not_read_a_parent_that_is_not_there() -> None:
    # /app/src/app/routes/public_docs.py has only five parents; parents[5] raised IndexError
    image = PurePosixPath("/app/src/app/routes/public_docs.py")
    assert public_docs._default_candidates(image) == [Path(image.parents[3] / "docs" / "public")]
    checkout = PurePosixPath("/r/apps/bff/src/app/routes/public_docs.py")
    assert public_docs._default_candidates(checkout) == [
        Path(checkout.parents[3] / "docs" / "public"),
        Path(checkout.parents[5] / "docs" / "public"),
    ]


def test_listing_offers_downloads_in_every_environment_and_a_file_is_an_attachment(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    for env in ("local", "dev", "qa"):
        monkeypatch.setenv("ENVIRONMENT", env)
        body = client.get("/public-docs/").text
        assert "/public-docs/page.html?download=1" in body
        assert "/public-docs/guides?download=1" in body
    response = client.get("/public-docs/page.html?download=1")
    assert response.status_code == 200
    assert "attachment" in response.headers["content-disposition"]


def test_folder_downloads_as_a_zip_of_allowed_files_only(client: TestClient) -> None:
    import io
    import zipfile

    response = client.get("/public-docs/?download=1")
    assert response.status_code == 200
    assert response.headers["content-type"] == "application/zip"
    names = set(zipfile.ZipFile(io.BytesIO(response.content)).namelist())
    assert names == {"README.md", "page.html", "guides/setup.md"}


def test_a_symlink_out_of_the_folder_is_a_404_and_not_listed_or_zipped(
    client: TestClient, tmp_path: Path
) -> None:
    import io
    import zipfile

    link = tmp_path / "public" / "leak.md"
    try:
        link.symlink_to(tmp_path / "outside.md")
    except (OSError, NotImplementedError):
        pytest.skip("symlinks cannot be created here")
    assert client.get("/public-docs/leak.md").status_code == 404
    assert client.get("/public-docs/leak.md?download=1").status_code == 404
    assert "leak.md" not in client.get("/public-docs/").text
    names = zipfile.ZipFile(io.BytesIO(client.get("/public-docs/?download=1").content)).namelist()
    assert "leak.md" not in names


def test_the_real_app_has_the_route_only_when_the_switch_is_on(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.main import create_app
    from auth_core.session_login import InMemorySessionStore
    from testing.support import settings

    root = tmp_path / "public"
    root.mkdir()
    (root / "page.html").write_text("<h1>raw</h1>")
    monkeypatch.setenv("PUBLIC_DOCS_DIR", str(root))
    monkeypatch.setenv("ENVIRONMENT", "local")  # the suite uses in-process sessions: local only

    monkeypatch.delenv("PUBLIC_DOCS", raising=False)
    off = TestClient(create_app(settings=settings(), store=InMemorySessionStore()))
    assert off.get("/public-docs/page.html").status_code == 404

    monkeypatch.setenv("PUBLIC_DOCS", "true")
    on = TestClient(create_app(settings=settings(), store=InMemorySessionStore()))
    assert on.get("/public-docs/page.html").status_code == 200


def test_zip_over_the_size_limit_is_a_413_and_leaves_no_temp_file(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    import tempfile

    monkeypatch.setattr(public_docs, "_MAX_ZIP_BYTES", 5)
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path / "tmp"))
    (tmp_path / "tmp").mkdir()
    assert client.get("/public-docs/?download=1").status_code == 413
    assert list((tmp_path / "tmp").glob("*.zip")) == []


def test_zip_leaves_out_hidden_and_symlinked_folders(client: TestClient, tmp_path: Path) -> None:
    import io
    import zipfile

    root = tmp_path / "public"
    (root / ".private").mkdir()
    (root / ".private" / "secret.md").write_text("# secret")
    outside = tmp_path / "outside_dir"
    outside.mkdir()
    (outside / "leak.md").write_text("# leak")
    try:
        (root / "linked").symlink_to(outside, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("symlinks cannot be created here")
    names = zipfile.ZipFile(io.BytesIO(client.get("/public-docs/?download=1").content)).namelist()
    assert not any(n.startswith((".private", "linked")) for n in names)
    assert "/public-docs/linked/" not in client.get("/public-docs/").text
