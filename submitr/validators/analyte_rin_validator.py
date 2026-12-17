from typing import Any, Dict, Iterable, List, Optional, Set
from urllib.parse import urlencode
from dcicutils import ff_utils
from dcicutils.structured_data import StructuredDataSet
from submitr.validators.decorators import structured_data_validator_finish_hook

# Validator that reports if any Analyte items that have molecule RNA
# do not have the `rna_integrity_number` property filled out
# and if non-RNA Analyte items have the `rna_integrity_number` filled out.
#
# An RNA Analyte is exempt from requiring `rna_integrity_number` when at least one Library
# links to it and every such Library uses an exempt Assay (e.g. single-cell ResolveOME RNA):
# one with `rna_integrity_number_exempt` set on the portal or, for an Assay without that flag,
# one listed in RIN_EXEMPT_ASSAYS.
#
# Libraries are taken from the Library sheet. Only for an RNA Analyte that no Library row
# links to are libraries already on the portal looked up (by the Analyte's portal uuid); if
# none are found the Analyte is not exempt. Library rows that link to an RNA Analyte already on the
# portal (not in the Analyte sheet) are also checked against that Analyte's portal RIN.
#
# Links are matched however they are given (submitted_id, uuid or accession). Portal items are
# read with structured_data.portal.ref_lookup at the path the link check tries first, so they
# normally come from its cache rather than costing new requests.
_ANALYTE_SCHEMA_NAME = "Analyte"
_LIBRARY_SCHEMA_NAME = "Library"
_ASSAY_SCHEMA_NAME = "Assay"
_RIN_PROPERTY_NAME = "rna_integrity_number"
_RIN_EXEMPT_PROPERTY_NAME = "rna_integrity_number_exempt"
_MOLECULE_PROPERTY_NAME = "molecule"
_RNA_VALUE = "RNA"
_ANALYTES_PROPERTY_NAME = "analytes"
_ASSAY_PROPERTY_NAME = "assay"
_IDENTIFYING_PROPERTY_NAMES = ["submitted_id", "uuid", "accession"]

# Exempt assays (by identifier) for an Assay with no rna_integrity_number_exempt flag, e.g. on a
# portal without the flag yet. When an Assay has the flag (true or false), the flag decides.
# NOTE: keep in step with the assays flagged on the portal.
RIN_EXEMPT_ASSAYS = ["resolveome_rna", "sc_storm_seq"]

# Libraries on the portal are searched for by analyte uuid, which is embedded on linked items
# by default; submitted_id is not embedded on Library, and display_title may be external_id.
# The analytes' uuids come from an Analyte search by submitted_id.
_PORTAL_SEARCH_BATCH_SIZE = 50
_ANALYTE_SEARCH_FIELDS = ["uuid", "submitted_id"]
_LIBRARY_SEARCH_ANALYTE_FILTER = "analytes.uuid"
_LIBRARY_SEARCH_FIELDS = ["submitted_id", "analytes.uuid", "assay.uuid"]


@structured_data_validator_finish_hook
def _analyte_rin_validator(structured_data: StructuredDataSet, **kwargs) -> None:
    analytes = _get_sheet_items(structured_data, _ANALYTE_SCHEMA_NAME)
    libraries = _get_sheet_items(structured_data, _LIBRARY_SCHEMA_NAME)
    if not analytes and not libraries:
        return
    sheet_analyte_ids = _index_sheet_analytes(analytes)

    # Assays of the Library rows linking to each Analyte row (by submitted_id); and
    # check Library rows that link to RNA analytes which are only on the portal.
    library_assays_by_analyte = {}
    for library in libraries:
        assay = library.get(_ASSAY_PROPERTY_NAME)
        analyte_links = library.get(_ANALYTES_PROPERTY_NAME) or []
        if isinstance(analyte_links, str):
            analyte_links = [analyte_links]
        for analyte_link in analyte_links:
            portal_analyte = None
            if not (analyte_id := sheet_analyte_ids.get(analyte_link)):
                portal_analyte = _get_portal_item(structured_data, _ANALYTE_SCHEMA_NAME, analyte_link)
                analyte_id = _get_sheet_analyte_id(portal_analyte, sheet_analyte_ids)
            if analyte_id:
                library_assays_by_analyte.setdefault(analyte_id, []).append(assay)
            elif _is_missing_rin(portal_analyte) and not _is_assay_exempt(structured_data, assay):
                structured_data.note_validation_error(
                    f"{_LIBRARY_SCHEMA_NAME}: item {library.get('submitted_id', '')} links"
                    f" to {_ANALYTE_SCHEMA_NAME} {portal_analyte.get('submitted_id') or analyte_link},"
                    f" on the portal, which does not have the property {_RIN_PROPERTY_NAME};"
                    f" {_RIN_PROPERTY_NAME} is required for {_RNA_VALUE} analytes."
                )

    # RNA Analyte rows without RIN that no Library row links to: use libraries on the portal.
    portal_library_assays_by_analyte = _get_portal_library_assays_by_analyte(
        structured_data,
        [
            analyte["submitted_id"] for analyte in analytes
            if analyte.get("submitted_id") and _is_missing_rin(analyte)
            and analyte["submitted_id"] not in library_assays_by_analyte
        ],
        skip_library_ids={library.get("submitted_id") for library in libraries},
    )

    for item in analytes:
        if _MOLECULE_PROPERTY_NAME in item and (
            submitted_id := item.get("submitted_id", "")
        ):
            if _is_missing_rin(item):
                # rna and rna_integrity_number not present
                library_assays = (library_assays_by_analyte.get(submitted_id) or
                                  portal_library_assays_by_analyte.get(submitted_id, []))
                if _is_rin_exempt(structured_data, library_assays):
                    continue
                structured_data.note_validation_error(
                    f"{_ANALYTE_SCHEMA_NAME}: item {submitted_id}"
                    f" property {_RIN_PROPERTY_NAME} is required"
                    f" for {_RNA_VALUE} analytes."
                )
            elif not _is_rna(item) and _RIN_PROPERTY_NAME in item:
                # not rna and rna_integrity_number present
                structured_data.note_validation_error(
                    f"{_ANALYTE_SCHEMA_NAME}: item {submitted_id}"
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
    True if the assay (identifier, uuid or accession) is exempt from requiring RIN: by its
    rna_integrity_number_exempt flag if it has one, otherwise if it's in RIN_EXEMPT_ASSAYS.
    """
    assay_item = _get_portal_item(structured_data, _ASSAY_SCHEMA_NAME, assay) or {}
    if _RIN_EXEMPT_PROPERTY_NAME in assay_item:
        return assay_item[_RIN_EXEMPT_PROPERTY_NAME] is True
    return (assay_item.get("identifier") or assay) in RIN_EXEMPT_ASSAYS


def _get_portal_library_assays_by_analyte(structured_data: StructuredDataSet, analyte_ids: List[str],
                                          skip_library_ids: Set[str]) -> Dict[str, List[str]]:
    """
    Map each given Analyte submitted_id to the assay uuids of the libraries on the portal that
    link to it, one entry per library. For each batch, an Analyte search finds the analytes'
    portal uuids (an analyte not yet on the portal has no libraries there), then a Library
    search finds the libraries linking those uuids. Libraries in skip_library_ids (Library rows
    in this submission, which replace their portal versions) are ignored. If a search fails,
    its analytes are left out, so they are not exempt.
    """
    library_assays_by_analyte = {}
    if not structured_data.portal or not analyte_ids:
        return library_assays_by_analyte
    for start in range(0, len(analyte_ids), _PORTAL_SEARCH_BATCH_SIZE):
        batch = set(analyte_ids[start:start + _PORTAL_SEARCH_BATCH_SIZE])
        try:
            portal_analytes = _search_portal(structured_data, _ANALYTE_SCHEMA_NAME, "submitted_id", batch,
                                             _ANALYTE_SEARCH_FIELDS)
            analyte_ids_by_uuid = {
                analyte["uuid"]: analyte["submitted_id"] for analyte in portal_analytes
                if analyte.get("uuid") and analyte.get("submitted_id") in batch
            }
            if not analyte_ids_by_uuid:
                continue
            libraries = _search_portal(structured_data, _LIBRARY_SCHEMA_NAME, _LIBRARY_SEARCH_ANALYTE_FILTER,
                                       analyte_ids_by_uuid, _LIBRARY_SEARCH_FIELDS)
        except Exception:
            continue
        for library in libraries:
            if library.get("submitted_id") in skip_library_ids:
                continue
            assay = (library.get(_ASSAY_PROPERTY_NAME) or {}).get("uuid")
            for analyte in library.get(_ANALYTES_PROPERTY_NAME) or []:
                if analyte_id := analyte_ids_by_uuid.get(analyte.get("uuid")):
                    library_assays_by_analyte.setdefault(analyte_id, []).append(assay)
    return library_assays_by_analyte


def _search_portal(structured_data: StructuredDataSet, type_name: str, filter_name: str,
                   values: Iterable[str], fields: List[str]) -> List[dict]:
    """Search the portal for items of type_name whose filter_name is any of values."""
    query = "search/?" + urlencode(
        [("type", type_name)]
        + [(filter_name, value) for value in sorted(values)]
        + [("field", field) for field in fields]
    )
    return ff_utils.search_metadata(query, key=structured_data.portal.key)


def _get_sheet_items(structured_data: StructuredDataSet, schema_name: str) -> List[dict]:
    return items if isinstance(items := structured_data.data.get(schema_name), list) else []


def _index_sheet_analytes(analytes: List[dict]) -> Dict[str, str]:
    """Map every identifying value of each Analyte row to that row's submitted_id."""
    sheet_analyte_ids = {}
    for analyte in analytes:
        if submitted_id := analyte.get("submitted_id"):
            for property_name in _IDENTIFYING_PROPERTY_NAMES:
                if value := analyte.get(property_name):
                    sheet_analyte_ids[value] = submitted_id
    return sheet_analyte_ids


def _get_sheet_analyte_id(portal_analyte: Optional[dict], sheet_analyte_ids: Dict[str, str]) -> Optional[str]:
    """The submitted_id of the Analyte row that is this portal analyte, if there is one."""
    for property_name in _IDENTIFYING_PROPERTY_NAMES:
        if (value := (portal_analyte or {}).get(property_name)) in sheet_analyte_ids:
            return sheet_analyte_ids[value]
    return None


def _is_rna(analyte: dict) -> bool:
    return _RNA_VALUE in (analyte.get(_MOLECULE_PROPERTY_NAME) or [])


def _is_missing_rin(analyte: Optional[dict]) -> bool:
    return bool(analyte) and _is_rna(analyte) and _RIN_PROPERTY_NAME not in analyte


def _is_rin_exempt(structured_data: StructuredDataSet, library_assays: List[Any]) -> bool:
    """
    An analyte is exempt from requiring RIN only when at least one Library links to it
    and every such Library has an exempt assay.
    """
    return bool(library_assays) and all(_is_assay_exempt(structured_data, assay) for assay in library_assays)
