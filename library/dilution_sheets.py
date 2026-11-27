"""Versioned dilution sheet layouts and their server-side calculations."""

from copy import deepcopy
import math


SHEET_DEFINITIONS = {
    "iseq-v1": {
        "name": "iSeq Dilution",
        "settings": {
            "library_dilution_nm": {
                "label": "Library Dilution (nM)",
                "default": 2.5,
            },
            "pool_dilution_pm": {
                "label": "Pool Dilution (pM)",
                "default": 112.5,
            },
            "phix_stock_nm": {"label": "PhiX Stock Conc. (nM)", "default": 10},
            "phix_dilution_nm": {"label": "PhiX Dilution (nM)", "default": 1},
            "phix_loading_pct": {"label": "PhiX Loading (%)", "default": 1},
        },
        "sections": [
            {
                "label": "",
                "columns": [
                    # {"key": "lims_id", "label": "LIMS ID", "source": "lims_id"},
                    {"key": "sample_name", "label": "Sample ID", "source": "sample_name"},
                    {"key": "batch_name", "label": "Batch", "source": "batch_name"},
                    {
                        "label": "Index Set",
                        "columns": [
                            {
                                "label": "{index_kit_name}",
                                "columns": [
                                    {"key": "plate_set", "label": "Plate Set", "source": "index_plate_set"},
                                    {"key": "index_well", "label": "Well", "source": "index_well"},
                                ],
                            },
                        ],
                    },
                    {"key": "index_udi", "label": "UDI", "source": "index_udi"},
                ],
            },
            {
                "label": "Library Dilution",
                "columns": [
                    {"key": "qubit_nm", "label": "Qubit nM", "source": "qubit_nm"},
                    {
                        "label": "Dilution to {library_dilution_nm} nM",
                        "columns": [
                            {"key": "library_ul", "label": "Library", "default": 15, "editable": True},
                            {"key": "tris_ul", "label": "10mM Tris-HCl pH 8.5", "calculation": "iseq_library_tris"},
                        ],
                    },
                ],
            },
            {
                "label": "Pooling",
                "columns": [
                    {"key": "pool_each_sample", "label": "Pool each sample", "default": 2, "editable": True},
                    {
                        "label": "Dilution {pool_dilution_pm} pM",
                        "columns": [
                            {"key": "pool_library_ul", "label": "Library", "default": 10, "editable": True},
                            {"key": "pool_tris_ul", "label": "10mM Tris-HCl pH 8.5", "calculation": "iseq_pool_tris"},
                        ],
                    },
                ],
            },
            {
                "label": "PhiX Dilution",
                "columns": [
                    {
                        "label": "Dilution to {phix_dilution_nm} nM",
                        "columns": [
                            {"key": "phix_stock_ul", "label": "PhiX stock", "default": 1, "editable": True},
                            {"key": "phix_dilution_tris_ul", "label": "10mM Tris-HCl pH 8.5", "calculation": "iseq_phix_dilution_tris"},
                        ],
                    },
                    {
                        "label": "Dilution to {pool_dilution_pm} pM",
                        "columns": [
                            {"key": "phix_pool_ul", "label": "PhiX", "default": 1, "editable": True},
                            {"key": "phix_pool_tris_ul", "label": "10mM Tris-HCl pH 8.5", "calculation": "iseq_phix_pool_tris"},
                        ],
                    },
                ],
            },
            {
                "label": "Combine Library + PhiX",
                "columns": [
                    {
                        "label": "Pool composition — {phix_loading_pct}% PhiX",
                        "columns": [
                            {"key": "phix_loading_pct", "label": "PhiX at target", "calculation": "iseq_phix_loading"},
                            {"key": "library_loading_pct", "label": "Library at target", "calculation": "iseq_library_loading"},
                        ],
                    },
                    {"key": "flow_cell_ul", "label": "Volume to load on Flow cell", "default": 20, "editable": True},
                ],
            },
        ],
    },
    "novaseq-v1": {
        "name": "NovaSeq Dilution",
        "settings": {
            "library_dilution_nm": {"label": "Library Dilution (nM)", "default": 2.5},
            "pool_dilution_nm": {"label": "Pool Dilution (nM)", "default": 0.425},
            "phix_stock_nm": {"label": "PhiX Stock Conc. (nM)", "default": 10},
            "phix_dilution_nm": {"label": "PhiX Dilution (nM)", "default": 0.5},
            "phix_loading_pct": {"label": "PhiX Loading (%)", "default": 2.5},
        },
        "sections": [
            {
                "label": "",
                "columns": [
                    {"key": "lane", "label": "Lane", "default": "", "editable": True, "editor": "text"},
                    {"key": "sample_name", "label": "Sample ID", "source": "sample_name"},
                    {"key": "batch_name", "label": "Library Batch", "source": "batch_name"},
                    {
                        "label": "Index Set",
                        "columns": [
                            {
                                "label": "{index_kit_name}",
                                "columns": [
                                    {"key": "plate_set", "label": "Plate Set", "source": "index_plate_set"},
                                    {"key": "index_well", "label": "Well", "source": "index_well"},
                                ],
                            },
                        ],
                    },
                    {"key": "index_udi", "label": "UDI", "source": "index_udi"},
                ],
            },
            {
                "label": "Pooling",
                "columns": [
                    {"key": "pool_each_sample", "label": "Pool each sample", "editable": True},
                    {
                        "label": "Dilution {pool_dilution_nm} nM",
                        "columns": [
                            {"key": "library_ul", "label": "Library", "default": 12.5, "editable": True},
                            {"key": "library_tris_ul", "label": "10mM Tris-HCl pH 8.5", "calculation": "novaseq_library_tris"},
                        ],
                    },
                ],
            },
            {
                "label": "PhiX Dilution",
                "columns": [
                    {
                        "label": "Dilution to {phix_dilution_nm} nM",
                        "columns": [
                            {"key": "phix_stock_ul", "label": "PhiX stock", "default": 1, "editable": True},
                            {"key": "phix_dilution_tris_ul", "label": "10mM Tris-HCl pH 8.5", "calculation": "novaseq_phix_tris"},
                        ],
                    },
                ],
            },
            {
                "label": "Combine Library + PhiX",
                "columns": [
                    {
                        "label": "Loading Volume — {phix_loading_pct}% PhiX library",
                        "columns": [
                            {"key": "phix_loading_ul", "label": "PhiX at target", "calculation": "novaseq_phix_loading"},
                            {"key": "library_loading_ul", "label": "Library at target", "calculation": "novaseq_library_loading"},
                        ],
                    },
                    {"key": "flow_cell_ul", "label": "Volume to load on Flow cell", "default": 120, "editable": True},
                ],
            },
        ],
    },
}


def setting_defaults(definition):
    return {
        key: item["default"]
        for key, item in definition["settings"].items()
    }


def get_sheet_definition(key):
    try:
        return SHEET_DEFINITIONS[key]
    except KeyError as error:
        raise ValueError(f"Unknown dilution sheet definition: {key}") from error


def leaf_columns(definition):
    columns = []

    def visit(items):
        for item in items:
            if "columns" in item:
                visit(item["columns"])
            else:
                columns.append(item)

    visit(definition["sections"])
    return columns


def editable_columns(definition):
    return [column for column in leaf_columns(definition) if column.get("editable")]


def column_defaults(definition):
    return {
        column["key"]: column["default"]
        for column in editable_columns(definition)
        if "default" in column
    }


def header_groups(definition, settings):
    """Return a copy with dynamic labels evaluated for current settings."""
    settings = {
        **settings,
        "index_kit_name": settings.get("index_kit_name", "Index Kit unavailable"),
    }
    rendered = deepcopy(definition["sections"])

    def visit(items):
        for item in items:
            if "label" in item:
                item["label"] = item["label"].format(**settings)
            if "columns" in item:
                visit(item["columns"])

    visit(rendered)
    return rendered


def _number(value):
    if value in (None, ""):
        return None
    try:
        number = float(value)
        return number if math.isfinite(number) else None
    except (TypeError, ValueError):
        return None


def _dilution_volume(volume, concentration, target):
    volume = _number(volume)
    concentration = _number(concentration)
    target = _number(target)
    if volume is None or concentration is None or target in (None, 0):
        return None
    return round(((volume * concentration) / target) - volume, 2)


def _iseq_library_tris(row, settings):
    return _dilution_volume(row.get("library_ul"), row.get("qubit_nm"), settings.get("library_dilution_nm"))


def _iseq_pool_tris(row, settings):
    return _dilution_volume(row.get("pool_library_ul"), settings.get("library_dilution_nm"), settings.get("pool_dilution_pm", 0) / 1000)


def _iseq_phix_dilution_tris(row, settings):
    return _dilution_volume(row.get("phix_stock_ul"), settings.get("phix_stock_nm"), settings.get("phix_dilution_nm"))


def _iseq_phix_pool_tris(row, settings):
    return _dilution_volume(row.get("phix_pool_ul"), settings.get("phix_dilution_nm"), settings.get("pool_dilution_pm", 0) / 1000)


def _iseq_phix_loading(row, settings):
    percent = _number(settings.get("phix_loading_pct"))
    return round(percent, 2) if percent is not None else None


def _iseq_library_loading(row, settings):
    phix = _number(row.get("phix_loading_pct"))
    return round(100 - phix, 2) if phix is not None else None


def _novaseq_library_tris(row, settings):
    return _dilution_volume(row.get("library_ul"), settings.get("library_dilution_nm"), settings.get("pool_dilution_nm"))


def _novaseq_phix_tris(row, settings):
    return _dilution_volume(row.get("phix_stock_ul"), settings.get("phix_stock_nm"), settings.get("phix_dilution_nm"))


def _novaseq_phix_loading(row, settings):
    volume = _number(row.get("flow_cell_ul"))
    percent = _number(settings.get("phix_loading_pct"))
    return round(volume * percent / 100, 2) if volume is not None and percent is not None else None


def _novaseq_library_loading(row, settings):
    volume = _number(row.get("flow_cell_ul"))
    phix = _number(row.get("phix_loading_ul"))
    return round(volume - phix, 2) if volume is not None and phix is not None else None


CALCULATIONS = {
    "iseq_library_tris": _iseq_library_tris,
    "iseq_pool_tris": _iseq_pool_tris,
    "iseq_phix_dilution_tris": _iseq_phix_dilution_tris,
    "iseq_phix_pool_tris": _iseq_phix_pool_tris,
    "iseq_phix_loading": _iseq_phix_loading,
    "iseq_library_loading": _iseq_library_loading,
    "novaseq_library_tris": _novaseq_library_tris,
    "novaseq_phix_tris": _novaseq_phix_tris,
    "novaseq_phix_loading": _novaseq_phix_loading,
    "novaseq_library_loading": _novaseq_library_loading,
}


def calculate_row(definition, settings, source_values, row_overrides):
    row_overrides = dict(row_overrides)
    if "pool_each_sample" not in row_overrides and "pool_each_ul" in row_overrides:
        row_overrides["pool_each_sample"] = row_overrides["pool_each_ul"]
    row_overrides.pop("pool_each_ul", None)
    values = column_defaults(definition)
    values.update(row_overrides)
    values.update(source_values)

    for column in leaf_columns(definition):
        calculation = column.get("calculation")
        if calculation:
            values[column["key"]] = CALCULATIONS[calculation](values, settings)
    return values
