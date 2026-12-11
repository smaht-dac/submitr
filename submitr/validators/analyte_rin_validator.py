from typing import Any, Dict, List, Optional
from dcicutils.structured_data import StructuredDataSet
from submitr.validators.decorators import structured_data_validator_finish_hook

# Validator that reports if any Analyte items that have molecule RNA
# do not have the `rna_integrity_number` property filled out
# and if non-RNA Analyte items have the `rna_integrity_number` filled out.
#
# An RNA Analyte is exempt from requiring `rna_integrity_number` when at least one Library
# links to it and every such Library uses an Assay with `rna_integrity_number_exempt` set on
# the portal (e.g. single-cell ResolveOME RNA).
#
# NOTE: This only looks at Library rows in the spreadsheet; Library items already on
# the portal are not checked. An RNA Analyte not referenced by any Library row
# in the spreadsheet is therefore not exempt, since its assay cannot be determined.
#
# Assays are read with structured_data.portal.ref_lookup at the path the link check tries
# first, so they normally come from its cache rather than costing new requests.
_ANALYTE_SCHEMA_NAME = "Analyte"
_LIBRARY_SCHEMA_NAME = "Library"
_ASSAY_SCHEMA_NAME = "Assay"
_RIN_PROPERTY_NAME = "rna_integrity_number"
_RIN_EXEMPT_PROPERTY_NAME = "rna_integrity_number_exempt"
_MOLECULE_PROPERTY_NAME = "molecule"
_RNA_VALUE = "RNA"
_ANALYTES_PROPERTY_NAME = "analytes"
_ASSAY_PROPERTY_NAME = "assay"


@structured_data_validator_finish_hook
def _analyte_rin_validator(structured_data: StructuredDataSet, **kwargs) -> None:
    if not isinstance(data := structured_data.data.get(_ANALYTE_SCHEMA_NAME), list):
        return
    library_assays_by_analyte = _get_library_assays_by_analyte(structured_data)
    for item in data:
        if _MOLECULE_PROPERTY_NAME in item and (
            submitted_id := item.get("submitted_id", "")
        ):
            if _RNA_VALUE in item.get(_MOLECULE_PROPERTY_NAME, "") and _RIN_PROPERTY_NAME not in item:
                # rna and rna_integrity_number not present
                if _is_rin_exempt(structured_data, library_assays_by_analyte.get(submitted_id, [])):
                    continue
                structured_data.note_validation_error(
                    f"{_ANALYTE_SCHEMA_NAME}:"
                    f" item {submitted_id}"
                    f" property {_RIN_PROPERTY_NAME} is required"
                    f" for {_RNA_VALUE} analytes."
                )
            elif _RNA_VALUE not in item.get(_MOLECULE_PROPERTY_NAME, "") and _RIN_PROPERTY_NAME in item:
                # not rna and rna_integrity_number present
                structured_data.note_validation_error(
                    f"{_ANALYTE_SCHEMA_NAME}:"
                    f" item {submitted_id}"
                    f" property {_RIN_PROPERTY_NAME} only allowed"
                    f" for {_RNA_VALUE} analytes."
                )


def _get_portal_item(structured_data: StructuredDataSet, type_name: str, value: Any) -> Optional[dict]:
    """
    The raw portal item for a link value, looked up at /<type>/<value>: the path the link check
    tries first, so the result normally comes from ref_lookup's cache.
    """
    if not structured_data.portal or not isinstance(value, str) or not value:
        return None
    item = structured_data.portal.ref_lookup(f"/{type_name}/{value}")
    return item if isinstance(item, dict) else None


def _is_assay_exempt(structured_data: StructuredDataSet, assay: Any) -> bool:
    """
    True if the assay (identifier, uuid or accession) has rna_integrity_number_exempt set.
    An assay that can't be found, or has no flag, is not exempt.
    """
    assay_item = _get_portal_item(structured_data, _ASSAY_SCHEMA_NAME, assay) or {}
    return assay_item.get(_RIN_EXEMPT_PROPERTY_NAME) is True


def _get_library_assays_by_analyte(structured_data: StructuredDataSet) -> Dict[str, List[str]]:
    """
    Map each Analyte submitted_id to its corresponding assays, based on the Library items.
    """
    library_assays_by_analyte = {}
    if not isinstance(libraries := structured_data.data.get(_LIBRARY_SCHEMA_NAME), list):
        return library_assays_by_analyte

    for library in libraries:
        assay = library.get(_ASSAY_PROPERTY_NAME, "")
        analyte_ids = library.get(_ANALYTES_PROPERTY_NAME) or []
        if isinstance(analyte_ids, str):
            analyte_ids = [analyte_ids]
        for analyte_id in analyte_ids:
            library_assays_by_analyte.setdefault(analyte_id, []).append(assay)
    return library_assays_by_analyte


def _is_rin_exempt(structured_data: StructuredDataSet, library_assays: List[Any]) -> bool:
    """
    An analyte is exempt from requiring RIN only when at least one Library links to it
    and every such Library has an exempt assay.
    """
    return bool(library_assays) and all(_is_assay_exempt(structured_data, assay) for assay in library_assays)
