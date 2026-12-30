import json

import pytest

from estatewatch.config import SHARED
from estatewatch.contracts import ContractError, ListingContract, content_hash, identity_key
from estatewatch.normalization import Terms, area, money, typology

_FIXTURES = SHARED / "fixtures" / "normalization"
_CASES = json.loads((_FIXTURES / "cases.json").read_text(encoding="utf-8"))


def patch_sections(record: dict, patch: dict) -> dict:
    return {
        **record,
        **{key: {**record[key], **value} if isinstance(value, dict) else value for key, value in patch.items()},
    }


@pytest.mark.parametrize(("label", "expected"), _CASES["money"])
def test_money_parity(label, expected):
    value = money(label)
    assert (str(value) if value is not None else None) == expected


@pytest.mark.parametrize(("label", "expected"), _CASES["area"])
def test_area_parity(label, expected):
    assert area(label) == expected


@pytest.mark.parametrize(("label", "expected"), _CASES["typology"])
def test_typology_parity(label, expected):
    assert typology(label) == expected


@pytest.mark.parametrize(("group", "label", "expected"), _CASES["dictionary"])
def test_dictionary_parity(group, label, expected):
    assert Terms().lookup(group, label) == expected


def test_shared_canonical_vector():
    fixture = json.loads((_FIXTURES / "record.json").read_text(encoding="utf-8"))
    contract = ListingContract()
    record = patch_sections(contract.blank(), fixture["patch"])
    contract.validate(record)
    assert content_hash(record) == fixture["hash"]
    assert identity_key(record["source"]) == fixture["identity"]
    record["amenities"].reverse()
    record["media"]["image_urls"].reverse()
    record["metadata"]["worker_language"] = "python"
    assert content_hash(record) == fixture["hash"]
    with pytest.raises(ContractError, match="schema:pricing.amount"):
        contract.validate(patch_sections(record, fixture["invalid_patch"]))

def test_shared_price_change_hashes():
    fixture = json.loads((SHARED / "fixtures/normalization/record.json").read_text(encoding="utf-8"))
    record = ListingContract().blank()
    for section, value in fixture["patch"].items():
        if isinstance(value, dict):
            record[section].update(value)
        else:
            record[section] = value
    for price, expected in fixture["price_hashes"].items():
        record["pricing"]["amount"] = price
        record["lifecycle"]["last_seen_at"] = "2026-12-30T00:00:00Z"
        record["metadata"]["worker_language"] = "python"
        assert content_hash(dict(reversed(list(record.items())))) == expected
