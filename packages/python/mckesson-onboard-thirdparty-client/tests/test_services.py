from __future__ import annotations

import pytest
from thirdparty_client.errors import ContextError
from thirdparty_client.services import (
    SERVICES,
    AuthType,
    ServiceConfig,
    ThirdPartyService,
    validate_context,
)


def test_both_npi_services_are_registered() -> None:
    assert set(SERVICES) == {ThirdPartyService.NPI_LOOKUP, ThirdPartyService.NPI_SEARCH}


@pytest.mark.parametrize("service", list(ThirdPartyService))
def test_every_service_is_https_get_without_auth(service: ThirdPartyService) -> None:
    config = SERVICES[service]
    assert config.base_url == "https://npiregistry.cms.hhs.gov"
    assert config.path == "/api/"
    assert config.method == "GET"
    assert config.auth is AuthType.NONE
    assert config.static_query == {"version": "2.1"}
    assert config.archive is True


def test_the_lookup_maps_npi_to_number() -> None:
    assert SERVICES[ThirdPartyService.NPI_LOOKUP].query_map == {"number": "npi"}


def test_the_search_maps_names_unchanged() -> None:
    query_map = SERVICES[ThirdPartyService.NPI_SEARCH].query_map
    assert query_map["last_name"] == "last_name"
    assert query_map["enumeration_type"] == "enumeration_type"
    assert query_map["limit"] == "limit"


def test_a_bad_context_names_the_field_but_never_the_value() -> None:
    with pytest.raises(ContextError) as caught:
        validate_context(SERVICES[ThirdPartyService.NPI_LOOKUP], {"npi": "bad-value-123"})
    assert caught.value.errors[0]["field"] == "npi"
    assert "bad-value-123" not in str(caught.value)
    assert "bad-value-123" not in repr(caught.value.errors)


def test_a_valid_context_is_returned_as_the_model() -> None:
    ctx = validate_context(SERVICES[ThirdPartyService.NPI_LOOKUP], {"npi": "1467949560"})
    assert ctx.model_dump() == {"npi": "1467949560"}


def test_a_non_https_base_url_is_refused_when_a_config_is_built() -> None:
    base = SERVICES[ThirdPartyService.NPI_LOOKUP]
    with pytest.raises(ValueError, match="https"):
        ServiceConfig(
            name=base.name,
            base_url="http://npiregistry.cms.hhs.gov",
            path=base.path,
            method="GET",
            auth=AuthType.NONE,
            context_model=base.context_model,
            query_map=base.query_map,
        )


def test_basic_and_api_key_need_a_credentials_reference() -> None:
    base = SERVICES[ThirdPartyService.NPI_LOOKUP]
    for auth in (AuthType.BASIC, AuthType.API_KEY):
        with pytest.raises(ValueError, match="credentials_ref"):
            ServiceConfig(
                name=base.name,
                base_url=base.base_url,
                path=base.path,
                method="GET",
                auth=auth,
                context_model=base.context_model,
                query_map=base.query_map,
            )
