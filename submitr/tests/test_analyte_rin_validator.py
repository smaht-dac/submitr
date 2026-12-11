from submitr.validators.analyte_rin_validator import _analyte_rin_validator

from .datafixtures import make_structured_data_mock

ANALYTE = "Analyte"
LIBRARY = "Library"
ANALYTE_ID = "TEST_ANALYTE_LIVER-RNA_001"
OTHER_ANALYTE_ID = "TEST_ANALYTE_LIVER-RNA_002"
PORTAL_ANALYTE_ID = "TEST_ANALYTE_LIVER-RNA_999"
EXEMPT_ASSAY = "resolveome_rna"
NON_EXEMPT_RNA_ASSAY = "bulk_rna_seq"
UNFLAGGED_ASSAY = "unflagged_rna_seq"
DNA_ASSAY = "bulk_wgs"

EXEMPT_ASSAY_ITEM = {"identifier": EXEMPT_ASSAY, "rna_integrity_number_exempt": True}
NON_EXEMPT_ASSAY_ITEM = {"identifier": NON_EXEMPT_RNA_ASSAY, "rna_integrity_number_exempt": False}

# Raw portal items by ref_lookup path, as the link check would have cached them.
PORTAL_ITEMS = {
    f"/Assay/{EXEMPT_ASSAY}": EXEMPT_ASSAY_ITEM,
    f"/Assay/{NON_EXEMPT_RNA_ASSAY}": NON_EXEMPT_ASSAY_ITEM,
    f"/Assay/{UNFLAGGED_ASSAY}": {"identifier": UNFLAGGED_ASSAY},  # portal before the flag existed
    f"/Assay/{DNA_ASSAY}": {"identifier": DNA_ASSAY},
}


def make_analyte(molecule, rin=None, submitted_id=ANALYTE_ID):
    analyte = {"submitted_id": submitted_id, "molecule": molecule}
    if rin is not None:
        analyte["rna_integrity_number"] = rin
    return analyte


def make_library(submitted_id, assay, analytes=(ANALYTE_ID,)):
    return {"submitted_id": submitted_id, "assay": assay, "analytes": list(analytes)}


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


def test_assay_without_exempt_flag_is_not_exempt():
    """Error: an assay with no rna_integrity_number_exempt flag is not exempt."""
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
