"""The small pieces of the read API that need no database: id lists, batch caps, cache headers."""

from __future__ import annotations

import uuid
from types import SimpleNamespace
from typing import Any

import pytest

from app.errors import ApiError
from app.repository.catalog import BATCH_LIMIT
from app.routes.catalog import FOREVER_SECONDS, MAX_KEY_LENGTH, _keys, _matches, _uids, reply


def _request(**headers: str) -> Any:
    return SimpleNamespace(headers=headers)


def test_uids_reads_a_comma_separated_list_and_none_stays_none() -> None:
    a, b = uuid.uuid4(), uuid.uuid4()
    assert _uids(f"{a}, {b},") == [a, b]
    assert _uids("") == []
    assert _uids(None) is None


def test_uids_refuses_a_bad_id_without_echoing_it() -> None:
    with pytest.raises(ApiError) as caught:
        _uids("secret-value")
    assert caught.value.status_code == 422 and "secret-value" not in caught.value.message


def test_a_batch_is_capped() -> None:
    too_many = ",".join(str(uuid.uuid4()) for _ in range(BATCH_LIMIT + 1))
    with pytest.raises(ApiError) as caught:
        _uids(too_many)
    assert caught.value.status_code == 422
    with pytest.raises(ApiError):
        _keys(",".join("k" * 3 for _ in range(BATCH_LIMIT + 1)))
    assert len(_keys(",".join(f"k{i}" for i in range(BATCH_LIMIT))) or []) == BATCH_LIMIT


def test_a_reply_carries_an_etag_and_a_max_age() -> None:
    response = reply(_request(), {"a": 1})
    assert response.status_code == 200
    assert response.headers["cache-control"] == "private, max-age=60"
    assert response.headers["etag"].startswith('"')


def test_the_same_content_has_the_same_etag_and_a_matching_one_is_a_304() -> None:
    first = reply(_request(), {"b": 2, "a": 1})
    again = reply(_request(), {"a": 1, "b": 2})
    assert first.headers["etag"] == again.headers["etag"]
    assert (
        reply(_request(**{"if-none-match": first.headers["etag"]}), {"a": 1, "b": 2}).status_code
        == 304
    )
    assert reply(_request(**{"if-none-match": '"other"'}), {"a": 1, "b": 2}).status_code == 200


def test_an_immutable_reply_is_kept_for_good_under_the_given_hash() -> None:
    response = reply(_request(), {"x": 1}, seconds=FOREVER_SECONDS, immutable=True, etag="abc")
    assert response.headers["etag"] == '"abc"'
    assert response.headers["cache-control"] == f"private, max-age={FOREVER_SECONDS}, immutable"


def test_an_if_none_match_list_a_weak_tag_and_a_star_all_match() -> None:
    tag = reply(_request(), {"a": 1}).headers["etag"]
    for header in (f'"x", {tag}', f"W/{tag}", f'"x" ,W/{tag} , "y"', "*"):
        response = reply(_request(**{"if-none-match": header}), {"a": 1})
        assert response.status_code == 304, header
    for header in ('"x", "y"', "", "W/", tag[1:]):
        assert reply(_request(**{"if-none-match": header}), {"a": 1}).status_code == 200, header
    assert _matches(None, tag) is False


def test_a_reply_that_is_not_kept_asks_again_each_time() -> None:
    response = reply(_request(), {"a": 1}, seconds=0)
    assert response.headers["cache-control"] == "private, max-age=0, no-cache"


def test_only_a_trusted_frozen_reply_is_immutable() -> None:
    kept = reply(_request(), {"a": 1}, seconds=FOREVER_SECONDS, immutable=True, etag="abc")
    assert kept.headers["cache-control"] == f"private, max-age={FOREVER_SECONDS}, immutable"
    assert kept.headers["etag"] == '"abc"'


def test_one_key_is_bounded() -> None:
    assert _keys("k" * MAX_KEY_LENGTH) == ["k" * MAX_KEY_LENGTH]
    with pytest.raises(ApiError) as caught:
        _keys("k" * (MAX_KEY_LENGTH + 1))
    assert caught.value.status_code == 422 and "kkk" not in caught.value.message
