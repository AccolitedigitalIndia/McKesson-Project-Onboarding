"""Where a rule's inputs live in the onboarding's state, and where its answers point back to.

The rule engine speaks the data catalog (``services/onboard-rules/.../catalog``): facts by catalog
name (``archetype``, ``license_state``) with catalog values ("Independent pharmacy", "Ohio"), and
outcomes whose values are labels ("W-9", "DEA number"). The worker's state speaks keys: the customer
type key in ``attributes``, data fields by field key in ``values``, documents by type key.

* **Inputs.** ``archetype`` is the customer type, from its key. Every other catalog fact is the
  data field of the same key (the data dictionary uses the catalog names), with a two-letter state
  code written out for ``license_state``. ``evaluation_date`` is the evaluation's day, so a rule
  never reads the clock.
* **Answers.** A label is read as a key: lower case, every run of other characters an underscore
  ("W-9" is ``w_9``, "State license copy" is ``state_license_copy``, "DEA number" is
  ``dea_number``).
  The live rules check the key against the snapshot's data fields and document types, so a label
  with no field or document is never taken as met.

Pure, and nothing here logs: the values are customer data (ADR-0005).
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from datetime import datetime
from typing import Any

from wf_engine.state.models import OnboardingState

# The customer type keys (config.customer_type) and the catalog's labels for them (fact archetype).
CUSTOMER_TYPE_LABELS: dict[str, str] = {
    "healthcare_network": "Healthcare network",
    "gpo": "GPO",
    "independent_pharmacy": "Independent pharmacy",
    "ltc_facility": "LTC facility",
    "other": "Other",
}

US_STATE_NAMES: dict[str, str] = {
    "AL": "Alabama", "AK": "Alaska", "AZ": "Arizona", "AR": "Arkansas", "CA": "California",
    "CO": "Colorado", "CT": "Connecticut", "DE": "Delaware", "DC": "District of Columbia",
    "FL": "Florida", "GA": "Georgia", "HI": "Hawaii", "ID": "Idaho", "IL": "Illinois",
    "IN": "Indiana", "IA": "Iowa", "KS": "Kansas", "KY": "Kentucky", "LA": "Louisiana",
    "ME": "Maine", "MD": "Maryland", "MA": "Massachusetts", "MI": "Michigan", "MN": "Minnesota",
    "MS": "Mississippi", "MO": "Missouri", "MT": "Montana", "NE": "Nebraska", "NV": "Nevada",
    "NH": "New Hampshire", "NJ": "New Jersey", "NM": "New Mexico", "NY": "New York",
    "NC": "North Carolina", "ND": "North Dakota", "OH": "Ohio", "OK": "Oklahoma", "OR": "Oregon",
    "PA": "Pennsylvania", "PR": "Puerto Rico", "RI": "Rhode Island", "SC": "South Carolina",
    "SD": "South Dakota", "TN": "Tennessee", "TX": "Texas", "UT": "Utah", "VT": "Vermont",
    "VA": "Virginia", "WA": "Washington", "WV": "West Virginia", "WI": "Wisconsin", "WY": "Wyoming",
}  # fmt: skip


def label_key(label: str) -> str:
    """The field or document key a catalog label stands for: ``W-9`` is ``w_9``."""
    return re.sub(r"[^a-z0-9]+", "_", label.lower()).strip("_")


def rule_inputs(uses: Iterable[str], state: OnboardingState, now: datetime) -> dict[str, Any]:
    """The catalog facts a rule uses, read from the state. A fact the state does not have is left
    out: the engine then reports it as not given, and a statement that needs it does not apply."""
    out: dict[str, Any] = {}
    for name in uses:
        value = _input(name, state, now)
        if value is not None:
            out[name] = value
    return out


def _input(name: str, state: OnboardingState, now: datetime) -> Any:
    if name == "archetype":
        return CUSTOMER_TYPE_LABELS.get(str(state.attributes.get("customer_type")))
    if name == "evaluation_date":
        return now.date()
    value = state.values.get(name)
    if name == "license_state" and isinstance(value, str):
        return US_STATE_NAMES.get(value.strip().upper(), value)
    return value
