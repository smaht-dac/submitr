from unittest.mock import patch

import pytest

from submitr.validators.analyte_rin_validator import _analyte_rin_validator

from .datafixtures import make_structured_data_mock

ANALYTE = "Analyte"
LIBRARY = "Library"
ANALYTE_ID = "TEST_ANALYTE_LIVER-RNA_001"
OTHER_ANALYTE_ID = "TEST_ANALYTE_LIVER-RNA_002"
PORTAL_ANALYTE_ID = "TEST_ANALYTE_LIVER-RNA_999"
ANALYTE_UUID = "b1d2e3f4-0000-4000-8000-000000000001"
EXEMPT_ASSAY = "resolveome_rna"
NON_EXEMPT_RNA_ASSAY = "bulk_rna_seq"
UNFLAGGED_ASSAY = "unflagged_rna_seq"
DNA_ASSAY = "bulk_wgs"
EXEMPT_ASSAY_UUID = "a7c3f2a0-0000-4000-8000-000000000001"
NON_EXEMPT_ASSAY_UUID = "a7c3f2a0-0000-4000-8000-000000000002"

EXEMPT_ASSAY_ITEM = {
    "uuid": EXEMPT_ASSAY_UUID, "identifier": EXEMPT_ASSAY, "rna_integrity_number_exempt": True
}
NON_EXEMPT_ASSAY_ITEM = {
    "uuid": NON_EXEMPT_ASSAY_UUID, "identifier": NON_EXEMPT_RNA_ASSAY, "rna_integrity_number_exempt": False
}

# Raw portal items by ref_lookup path, as the link check would have cached them.
PORTAL_ITEMS = {
    f"/Assay/{EXEMPT_ASSAY}": EXEMPT_ASSAY_ITEM,
    f"/Assay/{EXEMPT_ASSAY_UUID}": EXEMPT_ASSAY_ITEM,
    f"/Assay/{NON_EXEMPT_RNA_ASSAY}": NON_EXEMPT_ASSAY_ITEM,
    f"/Assay/{NON_EXEMPT_ASSAY_UUID}": NON_EXEMPT_ASSAY_ITEM,
    f"/Assay/{UNFLAGGED_ASSAY}": {"identifier": UNFLAGGED_ASSAY},  # portal before the flag existed
    f"/Assay/{DNA_ASSAY}": {"identifier": DNA_ASSAY},
}


@pytest.fixture(autouse=True)
def search_metadata():
    """Patch the portal Library search; it finds no libraries unless a test sets return_value."""
    with patch("submitr.validators.analyte_rin_validator.ff_utils.search_metadata", return_value=[]) as search:
        yield search


def make_analyte(molecule, rin=None, submitted_id=ANALYTE_ID):
    analyte = {"submitted_id": submitted_id, "molecule": molecule}
    if rin is not None:
        analyte["rna_integrity_number"] = rin
    return analyte


def make_library(submitted_id, assay, analytes=(ANALYTE_ID,)):
    return {"submitted_id": submitted_id, "assay": assay, "analytes": list(analytes)}


def make_portal_library(submitted_id, assay_uuid, analyte_uuids=(ANALYTE_UUID,)):
    """A Library search result with the fields the validator asks for."""
    return {
        "submitted_id": submitted_id,
        "assay": {"uuid": assay_uuid},
        "analytes": [{"uuid": analyte_uuid} for analyte_uuid in analyte_uuids],
    }


def portal_search(libraries=(), analytes=({"uuid": ANALYTE_UUID, "submitted_id": ANALYTE_ID},)):
    """A search_metadata side effect: the Analyte search finds analytes, the Library search libraries."""
    def search(query, key=None):
        return list(analytes if query.startswith(f"search/?type={ANALYTE}&") else libraries)
    return search


def make_structured_data(data, portal_items=None):
    """A StructuredDataSet mock whose portal.ref_lookup serves PORTAL_ITEMS plus portal_items."""
    items = {**PORTAL_ITEMS, **(portal_items or {})}
    mock_structured_data = make_structured_data_mock(data)
    mock_structured_data.portal.ref_lookup.side_effect = items.get
    return mock_structured_data


def run_validator(data, portal_items=None):
    mock_structured_data = make_structured_data(data, portal_items)
    _analyte_rin_validator(mock_structured_data)
    return mock_structured_data.note_validation_error


def assert_rin_required_error(note_error, analyte_id=ANALYTE_ID):
    note_error.assert_called_once()
    error_msg = note_error.call_args[0][0]
    assert analyte_id in error_msg
    assert "rna_integrity_number is required" in error_msg


# ============================================================================
# RNA Analyte rows: exempt only if every Library row linking them has an exempt assay
# ============================================================================


def test_rna_analyte_with_rin_non_exempt_library():
    """No error: RNA analyte with RIN used by a non-exempt library."""
    note_error = run_validator({
        ANALYTE: [make_analyte(["RNA"], rin=8.5)],
        LIBRARY: [make_library("TEST_LIBRARY_001", NON_EXEMPT_RNA_ASSAY)],
    })
    note_error.assert_not_called()


def test_rna_analyte_with_rin_exempt_library():
    """No error: RNA analyte with RIN used by a ResolveOME RNA library; the exemption makes RIN optional."""
    note_error = run_validator({
        ANALYTE: [make_analyte(["RNA"], rin=8.5)],
        LIBRARY: [make_library("TEST_LIBRARY_001", EXEMPT_ASSAY)],
    })
    note_error.assert_not_called()


def test_rna_analyte_without_rin_non_exempt_library():
    """Error: RNA analyte without RIN used by a non-exempt library."""
    note_error = run_validator({
        ANALYTE: [make_analyte(["RNA"])],
        LIBRARY: [make_library("TEST_LIBRARY_001", NON_EXEMPT_RNA_ASSAY)],
    })
    assert_rin_required_error(note_error)


def test_rna_analyte_without_rin_only_exempt_libraries():
    """No error: RNA analyte without RIN used only by ResolveOME RNA libraries."""
    note_error = run_validator({
        ANALYTE: [make_analyte(["RNA"])],
        LIBRARY: [
            make_library("TEST_LIBRARY_001", EXEMPT_ASSAY),
            make_library("TEST_LIBRARY_002", EXEMPT_ASSAY),
        ],
    })
    note_error.assert_not_called()


def test_assay_without_exempt_flag_falls_back_to_list():
    """No error: an assay with no rna_integrity_number_exempt flag that is in RIN_EXEMPT_ASSAYS."""
    note_error = run_validator(
        {
            ANALYTE: [make_analyte(["RNA"])],
            LIBRARY: [make_library("TEST_LIBRARY_001", EXEMPT_ASSAY)],
        },
        portal_items={f"/Assay/{EXEMPT_ASSAY}": {"identifier": EXEMPT_ASSAY}},
    )
    note_error.assert_not_called()


def test_assay_exempt_flag_false_overrides_list():
    """Error: an assay in RIN_EXEMPT_ASSAYS whose flag is false is not exempt."""
    note_error = run_validator(
        {
            ANALYTE: [make_analyte(["RNA"])],
            LIBRARY: [make_library("TEST_LIBRARY_001", EXEMPT_ASSAY)],
        },
        portal_items={f"/Assay/{EXEMPT_ASSAY}": {"identifier": EXEMPT_ASSAY, "rna_integrity_number_exempt": False}},
    )
    assert_rin_required_error(note_error)


def test_assay_without_exempt_flag_is_not_exempt():
    """Error: an assay with no rna_integrity_number_exempt flag that isn't in RIN_EXEMPT_ASSAYS."""
    note_error = run_validator({
        ANALYTE: [make_analyte(["RNA"])],
        LIBRARY: [make_library("TEST_LIBRARY_001", UNFLAGGED_ASSAY)],
    })
    assert_rin_required_error(note_error)


def test_assay_not_found_on_portal_is_not_exempt():
    """Error: an assay the portal doesn't return is not exempt."""
    note_error = run_validator({
        ANALYTE: [make_analyte(["RNA"])],
        LIBRARY: [make_library("TEST_LIBRARY_001", "unknown_assay")],
    })
    assert_rin_required_error(note_error)


def test_rna_analyte_without_rin_exempt_and_non_exempt_libraries():
    """Error: RNA analyte without RIN used by a ResolveOME library and a non-exempt library."""
    note_error = run_validator({
        ANALYTE: [make_analyte(["RNA"])],
        LIBRARY: [
            make_library("TEST_LIBRARY_001", EXEMPT_ASSAY),
            make_library("TEST_LIBRARY_002", NON_EXEMPT_RNA_ASSAY),
        ],
    })
    assert_rin_required_error(note_error)


def test_rna_analyte_without_rin_not_referenced_by_library():
    """Error: RNA analyte without RIN that no Library row references stays strict."""
    note_error = run_validator({
        ANALYTE: [make_analyte(["RNA"])],
        LIBRARY: [make_library("TEST_LIBRARY_001", EXEMPT_ASSAY, analytes=[OTHER_ANALYTE_ID])],
    })
    assert_rin_required_error(note_error)


# ============================================================================
# Library rows linking RNA analytes already on the portal (not in the Analyte sheet)
# ============================================================================


def portal_analyte(molecule, rin=None):
    item = {"submitted_id": PORTAL_ANALYTE_ID, "uuid": "c0ffee00-0000-4000-8000-000000000001",
            "molecule": molecule}
    if rin is not None:
        item["rna_integrity_number"] = rin
    return {f"/Analyte/{PORTAL_ANALYTE_ID}": item}


def test_library_links_portal_rna_analyte_without_rin():
    """Error: a non-exempt Library row linking a portal RNA analyte with no RIN."""
    note_error = run_validator(
        {LIBRARY: [make_library("TEST_LIBRARY_001", NON_EXEMPT_RNA_ASSAY, analytes=[PORTAL_ANALYTE_ID])]},
        portal_items=portal_analyte(["RNA"]),
    )
    note_error.assert_called_once()
    error_msg = note_error.call_args[0][0]
    assert "TEST_LIBRARY_001" in error_msg
    assert PORTAL_ANALYTE_ID in error_msg
    assert "rna_integrity_number is required" in error_msg


def test_exempt_library_links_portal_rna_analyte_without_rin():
    """No error: a ResolveOME Library row linking a portal RNA analyte with no RIN."""
    note_error = run_validator(
        {LIBRARY: [make_library("TEST_LIBRARY_001", EXEMPT_ASSAY, analytes=[PORTAL_ANALYTE_ID])]},
        portal_items=portal_analyte(["RNA"]),
    )
    note_error.assert_not_called()


def test_library_links_portal_rna_analyte_with_rin():
    """No error when the portal RNA analyte has RIN."""
    note_error = run_validator(
        {LIBRARY: [make_library("TEST_LIBRARY_001", NON_EXEMPT_RNA_ASSAY, analytes=[PORTAL_ANALYTE_ID])]},
        portal_items=portal_analyte(["RNA"], rin=7.0),
    )
    note_error.assert_not_called()


def test_library_links_unknown_analyte():
    """No RIN error for a link that resolves nowhere; the link check reports that."""
    note_error = run_validator(
        {LIBRARY: [make_library("TEST_LIBRARY_001", NON_EXEMPT_RNA_ASSAY, analytes=["NOT_AN_ANALYTE"])]},
    )
    note_error.assert_not_called()


# ============================================================================
# RNA Analyte rows no Library row links to: exempt only via libraries already on the portal
# ============================================================================


def test_library_search_for_unlinked_analyte(search_metadata):
    """The analyte's libraries are searched for on the portal by its portal uuid before reporting it."""
    search_metadata.side_effect = portal_search()
    note_error = run_validator({ANALYTE: [make_analyte(["RNA"])]})
    assert_rin_required_error(note_error)
    analyte_query, library_query = [call.args[0] for call in search_metadata.call_args_list]
    assert analyte_query.startswith("search/?type=Analyte&")
    assert f"submitted_id={ANALYTE_ID}" in analyte_query
    assert library_query.startswith("search/?type=Library&")
    assert f"analytes.uuid={ANALYTE_UUID}" in library_query


def test_rna_analyte_without_rin_exempt_portal_library(search_metadata):
    """No error: resubmitting a ResolveOME analyte whose library is already on the portal."""
    search_metadata.side_effect = portal_search([make_portal_library("TEST_LIBRARY_001", EXEMPT_ASSAY_UUID)])
    note_error = run_validator({ANALYTE: [make_analyte(["RNA"])]})
    note_error.assert_not_called()


def test_rna_analyte_without_rin_non_exempt_portal_library(search_metadata):
    """Error: a library on the portal with a non-exempt assay links the analyte."""
    search_metadata.side_effect = portal_search([
        make_portal_library("TEST_LIBRARY_001", EXEMPT_ASSAY_UUID),
        make_portal_library("TEST_LIBRARY_002", NON_EXEMPT_ASSAY_UUID),
    ])
    note_error = run_validator({ANALYTE: [make_analyte(["RNA"])]})
    assert_rin_required_error(note_error)


def test_portal_library_replaced_by_library_row_is_ignored(search_metadata):
    """Error: the portal library is being resubmitted without this analyte, so it doesn't count."""
    search_metadata.side_effect = portal_search([make_portal_library("TEST_LIBRARY_001", EXEMPT_ASSAY_UUID)])
    note_error = run_validator({
        ANALYTE: [make_analyte(["RNA"])],
        LIBRARY: [make_library("TEST_LIBRARY_001", EXEMPT_ASSAY, analytes=[OTHER_ANALYTE_ID])],
    })
    assert_rin_required_error(note_error)


def test_library_search_failure_is_strict(search_metadata):
    """Error: if the portal search fails the analyte is not exempt."""
    search_metadata.side_effect = Exception("portal unavailable")
    note_error = run_validator({ANALYTE: [make_analyte(["RNA"])]})
    assert_rin_required_error(note_error)


# ============================================================================
# Non-RNA Analyte rows, and submissions with no Analyte or Library sheet
# ============================================================================


def test_non_rna_analyte_with_rin():
    """Error: RIN on a non-RNA analyte, even when used by an exempt library."""
    note_error = run_validator({
        ANALYTE: [make_analyte(["DNA"], rin=8.5)],
        LIBRARY: [make_library("TEST_LIBRARY_001", EXEMPT_ASSAY)],
    })
    note_error.assert_called_once()
    error_msg = note_error.call_args[0][0]
    assert ANALYTE_ID in error_msg
    assert "only allowed for RNA analytes" in error_msg


def test_non_rna_analyte_without_rin():
    """No error: non-RNA analyte without RIN."""
    note_error = run_validator({
        ANALYTE: [make_analyte(["DNA"])],
        LIBRARY: [make_library("TEST_LIBRARY_001", DNA_ASSAY)],
    })
    note_error.assert_not_called()


def test_no_analyte_or_library_sheet():
    """No error and no portal reads without Analyte or Library sheets."""
    structured_data = make_structured_data({})
    _analyte_rin_validator(structured_data)
    structured_data.note_validation_error.assert_not_called()
    structured_data.portal.ref_lookup.assert_not_called()
