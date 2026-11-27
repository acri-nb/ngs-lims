import csv
import json
import math
from collections import defaultdict
from datetime import date
from io import BytesIO

from django.contrib import messages
from django.db import IntegrityError, transaction
from django.http import Http404, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.text import slugify
from django.utils import timezone
from django.views.decorators.http import require_POST
from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from samples.views_auth import lab_staff_required

from locations.models import Plate, PlateFormat, PlateWell, WellType

from .dilution_sheets import (
    calculate_row,
    column_defaults,
    editable_columns,
    get_sheet_definition,
    header_groups,
    leaf_columns,
    setting_defaults,
)
from .models import (
    DilutionSheet,
    DilutionSheetBatch,
    DilutionSheetSample,
    LibraryPrepBatch,
    LibraryPrepSample,
)


MAX_SAMPLES = 96
PLATE_ROWS = "ABCDEFGH"
PLATE_COLS = [f"{column:02d}" for column in range(1, 13)]
PLATE_POSITIONS = {
    f"{row}{column}"
    for row in PLATE_ROWS
    for column in PLATE_COLS
}


def _translate_plate_positions(positions, anchor, plate_label):
    coordinates = [
        (PLATE_ROWS.index(position[0]), PLATE_COLS.index(position[1:]))
        for position in positions
    ]
    min_row = min(row for row, _ in coordinates)
    min_column = min(column for _, column in coordinates)
    anchor_row = PLATE_ROWS.index(anchor[0])
    anchor_column = PLATE_COLS.index(anchor[1:])
    translated = []
    for row, column in coordinates:
        target_row = anchor_row + row - min_row
        target_column = anchor_column + column - min_column
        if not (0 <= target_row < len(PLATE_ROWS) and 0 <= target_column < len(PLATE_COLS)):
            raise ValueError(
                f"The selected samples do not fit on the {plate_label} at that position."
            )
        translated.append(f"{PLATE_ROWS[target_row]}{PLATE_COLS[target_column]}")
    if len(set(translated)) != len(translated):
        raise ValueError("The selection maps more than one sample to a dilution plate well.")
    return translated


def _physical_well_position(sample):
    return (
        sample.plateWell.well_position
        if sample.plateWell_id
        else sample.planned_well_position
    )


def _plate_grid(well_map):
    return [
        {
            "row_letter": row_letter,
            "cells": [
                {
                    "position": f"{row_letter}{column}",
                    "well": well_map.get(f"{row_letter}{column}"),
                }
                for column in PLATE_COLS
            ],
        }
        for row_letter in PLATE_ROWS
    ]


def _source_plate_grid(source_batch):
    samples = list(
        source_batch.samples.select_related(
            "plateWell",
            "sampleQC__sample",
        ).order_by("planned_well_position", "pk")
    )
    sample_by_well = {
        _physical_well_position(sample): sample
        for sample in samples
        if _physical_well_position(sample) in PLATE_POSITIONS
    }
    return _plate_grid(sample_by_well), [
        sample for sample in samples
        if _physical_well_position(sample) not in sample_by_well
    ]

def _dilution_plate_grid(batch):
    samples = list(
        batch.sheet_samples.select_related(
            "dilution_plate_well",
            "library_prep_sample__sampleQC__sample",
        ).order_by("dilution_plate_well__well_position", "pk")
    )
    sample_by_well = {
        sample.dilution_plate_well.well_position: sample
        for sample in samples
        if sample.dilution_plate_well and sample.dilution_plate_well.well_position in PLATE_POSITIONS
    }
    return _plate_grid(sample_by_well)

def _sheet_rows(sheet_key, settings=None, index_kit_name="Index Kit unavailable"):
    definition = get_sheet_definition(sheet_key)
    settings = settings or setting_defaults(definition)
    header_settings = {**settings, "index_kit_name": index_kit_name}
    depth = 1

    def max_depth(items, level):
        nonlocal depth
        depth = max(depth, level)
        for item in items:
            if "columns" in item:
                max_depth(item["columns"], level + 1)

    max_depth(definition["sections"], 1)
    rows = [[] for _ in range(depth)]

    def count_leaves(item):
        if "columns" not in item:
            return 1
        return sum(count_leaves(child) for child in item["columns"])

    def walk(items, level):
        for item in items:
            if "columns" in item:
                rows[level].append({
                    "label": item["label"],
                    "colspan": count_leaves(item),
                    "rowspan": 1,
                })
                walk(item["columns"], level + 1)
            else:
                rows[level].append({
                    "label": item["label"],
                    "colspan": 1,
                    "rowspan": depth - level,
                })

    walk(header_groups(definition, header_settings), 0)
    return rows


def _index_set_name(samples):
    names = sorted({
        _sample_index_kit_name(sample)
        for sample in samples
        if sample.libraryIndex_id and _sample_index_kit_name(sample)
    })
    if len(names) == 1:
        return names[0]
    if names:
        return "Multiple Index Kits"
    return "Index Kit unavailable"


def _sample_position(sample):
    return (
        sample.libraryIndex.well
        if sample.libraryIndex_id
        else sample.planned_well_position
        or (sample.plateWell.well_position if sample.plateWell_id else "")
    )


def _sample_plate_set(sample):
    return sample.libraryIndex.plateSet if sample.libraryIndex_id else ""


def _sample_index_kit_name(sample):
    kit = getattr(getattr(sample, "libraryIndex", None), "indexKit", None)
    return kit.name if kit else ""


def _sample_source_values(sample):
    source_sample = sample.sampleQC.sample if not sample.is_control and sample.sampleQC_id else None
    qc_result = getattr(sample, "qcResult", None)
    return {
        "lims_id": source_sample.sample_id if source_sample else "",
        "sample_name": sample.display_name,
        "batch_name": sample.libPrepBatch.batch_name or str(sample.libPrepBatch),
        "index_kit_name": _sample_index_kit_name(sample),
        "index_plate_set": _sample_plate_set(sample),
        "index_well": _sample_position(sample),
        "qubit_nm": qc_result.nmCalculated if qc_result else None
    }


def _source_samples(batches):
    return list(
        LibraryPrepSample.objects
        .filter(libPrepBatch__in=batches)
        .select_related(
            "libPrepBatch",
            "sampleQC__sample",
            "plateWell",
            "libraryIndex__indexKit",
            "qcResult",
        )
        .order_by("libPrepBatch__batch_name", "planned_well_position", "pk")
    )


def _valid_date(value):
    try:
        return date.fromisoformat(value)
    except (TypeError, ValueError):
        raise ValueError("Enter a valid dilution batch date.")


def _get_source_batches():
    batches = list(
        LibraryPrepBatch.objects
        .filter(workflowType__sample_type__in=("DNA", "RNA"))
        .select_related("workflowType", "plate")
        .prefetch_related("projects")
        .order_by("-datePrepped", "batch_name")
    )
    for batch in batches:
        batch.display_name = (
            batch.batch_name
            or (batch.plate.plate_name if batch.plate_id else f"Library Prep Batch #{batch.pk}")
        )
    return batches


def _normalized_settings(definition, incoming, require_all=False):
    settings = setting_defaults(definition)
    if not isinstance(incoming, dict):
        raise ValueError("Settings must be provided as an object.")
    if set(incoming) - set(definition["settings"]):
        raise ValueError("One or more settings are not configurable for this sheet.")
    for key, spec in definition["settings"].items():
        if key not in incoming:
            if require_all:
                raise ValueError(f"Missing setting: {spec['label']}.")
            continue
        try:
            value = float(incoming[key])
        except (TypeError, ValueError):
            raise ValueError(f"{spec['label']} must be a number.")
        if not math.isfinite(value):
            raise ValueError(f"{spec['label']} must be a finite number.")
        if value < 0 or (value == 0 and not key.endswith("_pct")):
            raise ValueError(f"{spec['label']} must be greater than zero.")
        if key.endswith("_pct") and value > 100:
            raise ValueError(f"{spec['label']} cannot exceed 100.")
        settings[key] = value
    return settings


def _normalized_row_inputs(definition, incoming):
    if not isinstance(incoming, dict):
        raise ValueError("Each row's values must be provided as an object.")
    valid_columns = {column["key"]: column for column in editable_columns(definition)}
    unknown_keys = set(incoming) - set(valid_columns)
    if unknown_keys:
        raise ValueError("One or more row fields are not editable.")

    normalized = {}
    for key, raw_value in incoming.items():
        column = valid_columns[key]
        if column.get("editor") == "text":
            value = str(raw_value or "").strip()
            if len(value) > 200:
                raise ValueError(f"{column['label']} must be 200 characters or fewer.")
            normalized[key] = value
            continue
        if raw_value in (None, ""):
            normalized[key] = None
            continue
        try:
            value = float(raw_value)
        except (TypeError, ValueError):
            raise ValueError(f"{column['label']} must be a number.")
        if not math.isfinite(value) or value < 0:
            raise ValueError(f"{column['label']} must be a finite non-negative number.")
        normalized[key] = value
    return normalized


def _calculation_rows(batch, definition, settings, submitted_rows=None):
    rows = []
    #sheet_samples.select_related(
    #    "library_prep_sample__libPrepBatch",
    #    "library_prep_sample__sampleQC__sample",
    #    "library_prep_sample__plateWell",
    #    "library_prep_sample__libraryIndex__indexKit",
    #    "library_prep_sample__qcResult",
    #)
    for row in batch.sheet_samples.select_related(
        "library_prep_sample__libPrepBatch",
        "library_prep_sample__sampleQC__sample",
        "library_prep_sample__plateWell",
        "library_prep_sample__libraryIndex__indexKit",
        "library_prep_sample__qcResult",
    ).exclude(dilution_plate_well__isnull=True):
        source = _sample_source_values(row.library_prep_sample)
        incoming = (submitted_rows or {}).get(str(row.pk), {})
        values = dict(row.values)
        if isinstance(incoming, dict):
            values.update({
                column["key"]: incoming[column["key"]]
                for column in editable_columns(definition)
                if column["key"] in incoming
            })
        calculated = calculate_row(definition, settings, source, values)
        rows.append((row, source, calculated))
    return rows


def _display_rows(batch, definition, settings):
    rows = _calculation_rows(batch, definition, settings)
    columns = leaf_columns(definition)
    display = []
    for row, source, values in rows:
        index = row.library_prep_sample.libraryIndex
        values["index_udi"] = index.udi_number if index else ""
        cells = []
        for column in columns:
            key = column["key"]
            cell_value = source.get(column.get("source"), values.get(key, ""))
            cells.append({
                "key": key,
                "value": cell_value,
                "editable": column.get("editable", False),
                "editor": column.get("editor", "number"),
            })
        display.append({
            "record": row,
            "sample_name": source["sample_name"],
            "source": source,
            "values": values,
            "cells": cells,
            "index": index,
        })
    index_kit_name = _index_set_name([
        row.library_prep_sample for row, _, _ in rows
    ])
    return display, _sheet_rows(batch.sheet.key, settings, index_kit_name)


@lab_staff_required
def dilution_sheet_list(request):
    batches = DilutionSheetBatch.objects.select_related(
        "sheet", "created_by"
    ).prefetch_related("source_batches", "sheet_samples")
    rows = []
    for batch in batches:
        sources = list(batch.source_batches.all())
        rows.append({
            "batch": batch,
            "sources": sources,
            "sample_count": batch.sheet_samples.count(),
            "project_names": sorted({
                project.project_name
                for source in sources
                for project in source.projects.all()
            }),
        })
    return render(request, "library/dilution_sheet_list.html", {"batch_rows": rows})


@lab_staff_required
def dilution_sheet_create(request):
    sheets = list(DilutionSheet.objects.all())
    if request.method == "POST":
        try:
            name = request.POST.get("name", "").strip()
            if not name:
                raise ValueError("Enter a dilution sheet batch name.")
            if len(name) > 200:
                raise ValueError("The batch name must be 200 characters or fewer.")
            sheet = DilutionSheet.objects.get(pk=request.POST.get("sheet_id"))
            definition = get_sheet_definition(sheet.key)
            run_date = _valid_date(request.POST.get("date"))
            batch_ids = list(dict.fromkeys(request.POST.getlist("source_batch_ids")))
            if not batch_ids:
                raise ValueError("Select at least one Library Prep batch.")
            batches = list(
                LibraryPrepBatch.objects.filter(pk__in=batch_ids)
                .select_related("workflowType", "plate")
                .prefetch_related("projects")
                .order_by("batch_name")
            )
            if len(batches) != len(batch_ids):
                raise ValueError("One or more selected Library Prep batches could not be found.")
            batch_types = {batch.workflowType.sample_type for batch in batches}
            if not batch_types.issubset({"DNA", "RNA"}):
                raise ValueError("All selected Library Prep batches must have a DNA or RNA workflow type.")
            if len(batch_types) != 1:
                raise ValueError("Select Library Prep batches with the same workflow sample type.")
            batch_type = batch_types.pop()
            samples = _source_samples(batches)
            if not samples:
                raise ValueError("The selected batches do not contain library samples.")
            batch_index_kits = defaultdict(set)
            for sample in samples:
                if sample.libraryIndex_id:
                    batch_index_kits[sample.libPrepBatch_id].add(
                        sample.libraryIndex.indexKit_id
                    )
            for source_batch in batches:
                if len(batch_index_kits[source_batch.pk]) != 1:
                    raise ValueError(
                        f"{source_batch.batch_name} must have samples assigned to exactly one Index Kit."
                    )
            index_kit_ids = {
                next(iter(batch_index_kits[source_batch.pk]))
                for source_batch in batches
            }
            if len(index_kit_ids) != 1:
                raise ValueError(
                    "Select Library Prep batches that use the same Index Kit (Index Set)."
                )
            if len(samples) > MAX_SAMPLES:
                raise ValueError(f"A dilution sheet can contain at most {MAX_SAMPLES} samples.")
            defaults = setting_defaults(definition)
            with transaction.atomic():
                dilution_plate = Plate.objects.create(
                    plate_name=f"{name[:140]} Dilution Plate",
                    plate_format=PlateFormat.F_96,
                    notes=f"Dilution plate for {name}.",
                    created_by=request.user,
                )
                PlateWell.objects.bulk_create([
                    PlateWell(
                        plate=dilution_plate,
                        well_position=f"{row}{column}",
                        well_type=WellType.EMPTY,
                        created_by=request.user,
                    )
                    for row in PLATE_ROWS
                    for column in PLATE_COLS
                ])
                batch = DilutionSheetBatch.objects.create(
                    name=name,
                    sheet=sheet,
                    batch_type=batch_type,
                    date=run_date,
                    plate=dilution_plate,
                    settings=defaults,
                    created_by=request.user,
                )
                batch.source_batches.set(batches)
                DilutionSheetSample.objects.bulk_create([
                    DilutionSheetSample(
                        batch=batch,
                        library_prep_sample=sample,
                        values=column_defaults(definition),
                    )
                    for sample in samples
                ])
            return redirect("dilution-sheet-details", batch_id=batch.pk)
        except DilutionSheet.DoesNotExist:
            messages.error(request, "Select a valid dilution sheet.")
        except ValueError as error:
            messages.error(request, str(error))
        except IntegrityError:
            messages.error(request, "The dilution sheet could not be created because of a database constraint.")

    # GET / Create form
    sheets_data = [{"sheet": sheet} for sheet in sheets]
    source_batches = _get_source_batches()
    source_samples = _source_samples(source_batches)
    samples_by_batch = defaultdict(list)
    for sample in source_samples:
        samples_by_batch[sample.libPrepBatch_id].append(sample)


    for batch in source_batches:
        batch_samples = samples_by_batch[batch.pk]
        kit_ids = {
            sample.libraryIndex.indexKit_id
            for sample in batch_samples
            if sample.libraryIndex_id
        }
        batch.index_kit_id = next(iter(kit_ids)) if len(kit_ids) == 1 else ""
        batch.index_set_name = (
            next(
                sample.libraryIndex.indexKit.name
                for sample in batch_samples
                if sample.libraryIndex_id
            )
            if batch.index_kit_id
            else "Index Kit unavailable"
        )
        plate_sets = {
            sample.libraryIndex.plateSet
            for sample in batch_samples
            if sample.libraryIndex_id
        }
        batch.plate_set = next(iter(plate_sets)) if len(plate_sets) == 1 else ""
    return render(request, "library/dilution_sheet_create.html", {
        "sheets": sheets_data,
        "source_batches": source_batches,
        "today": timezone.localdate().isoformat(),
    })

def dilution_sheet_batch_preview(request):

    batch_ids = request.GET.getlist("batch_ids")
    if not batch_ids:
        return JsonResponse({"ok": True, "previews": []}, status=200)

    batches = list(
        LibraryPrepBatch.objects.filter(pk__in=batch_ids)
        .select_related("workflowType", "plate")
        .prefetch_related("projects")
        .order_by("batch_name")
    )
    if len(batches) != len(batch_ids):
        return JsonResponse({"ok": False, "error": "One or more selected Library Prep batches could not be found."}, status=400)
    samples = _source_samples(batches)
    if not samples:
        return JsonResponse({"ok": False, "error": "The selected batches do not contain library samples."}, status=400)
    previews = []
    for sample in samples:
        source = _sample_source_values(sample)
        previews.append({
            "name": source["sample_name"],
            "index_kit_id": sample.libraryIndex.indexKit_id if sample.libraryIndex_id else "",
            "index_kit_name": source["index_kit_name"],
            "plate_set": source["index_plate_set"],
            "well": source["index_well"],
            "udi_number": sample.libraryIndex.udi_number if sample.libraryIndex_id else "",
            "batch": source["batch_name"],
        })
    return JsonResponse({"ok": True, "previews": previews})

def _save_details(request, batch, definition):
    try:
        settings = _normalized_settings(definition, {
            key: request.POST.get(f"setting_{key}")
            for key in definition["settings"]
        }, require_all=True)
        run_date = _valid_date(request.POST.get("date"))
        rows = list(batch.sheet_samples.select_related(
            "library_prep_sample__sampleQC__sample",
            "library_prep_sample__libraryIndex__indexKit",
            "library_prep_sample__plateWell",
        ))
        row_values = {}
        for row in rows:
            row_values[row.pk] = dict(row.values)
            if "pool_each_ul" in row_values[row.pk]:
                row_values[row.pk].setdefault(
                    "pool_each_sample",
                    row_values[row.pk]["pool_each_ul"],
                )
                row_values[row.pk].pop("pool_each_ul")
            incoming = {
                column["key"]: request.POST.get(f"row_{row.pk}__{column['key']}")
                for column in editable_columns(definition)
            }
            try:
                row_values[row.pk].update(
                    _normalized_row_inputs(definition, incoming)
                )
            except ValueError as error:
                raise ValueError(f"{error} for {row.library_prep_sample}.")
        with transaction.atomic():
            batch.settings = settings
            batch.date = run_date
            batch.save(update_fields=["settings", "date", "updated_at"])
            for row in rows:
                row.values = row_values[row.pk]
                row.save(update_fields=["values"])
        messages.success(request, "Dilution sheet saved.")
    except ValueError as error:
        messages.error(request, str(error))


@lab_staff_required
def dilution_sheet_details(request, batch_id):
    batch = get_object_or_404(
        DilutionSheetBatch.objects.select_related("sheet", "created_by", "plate")
        .prefetch_related("source_batches__projects"),
        pk=batch_id,
    )
    definition = get_sheet_definition(batch.sheet.key)
    if request.method == "POST":
        _save_details(request, batch, definition)
        batch.refresh_from_db()
    settings = {
        **setting_defaults(definition),
        **batch.settings,
    }
    display_rows, header_rows = _display_rows(batch, definition, settings)
    setting_rows = [
        {"key": key, "spec": spec, "value": settings[key]}
        for key, spec in definition["settings"].items()
    ]
    source_batches = list(batch.source_batches.select_related("plate").all())
    for source_batch in source_batches:
        source_batch.display_name = (
            source_batch.batch_name
            or (source_batch.plate.plate_name if source_batch.plate_id else f"Library Prep Batch #{source_batch.pk}")
        )
        source_batch.plate_grid, source_batch.unplaced_samples = _source_plate_grid(source_batch)

    dilution_plate = batch.plate
    dilution_plate.plate_grid = _dilution_plate_grid(batch);

    return render(request, "library/dilution_sheet_details.html", {
        "batch": batch,
        "definition": definition,
        "settings": settings,
        "setting_rows": setting_rows,
        "display_rows": display_rows,
        "header_rows": header_rows,
        "source_batches": source_batches,
        "dilution_plate": dilution_plate,
        "plate_cols": PLATE_COLS,
        "print_mode": request.GET.get("print") == "1",
    })


@lab_staff_required
def dilution_sheet_plate_print(request, batch_id, plate_kind, plate_id):
    batch = get_object_or_404(
        DilutionSheetBatch.objects.select_related("sheet", "plate"),
        pk=batch_id,
    )
    if plate_kind == "source":
        source_batch = get_object_or_404(
            batch.source_batches.select_related("plate"),
            pk=plate_id,
        )
        plate_grid, _ = _source_plate_grid(source_batch)
        plate_name = (
            source_batch.plate.plate_name
            if source_batch.plate_id
            else source_batch.batch_name or f"Library Prep Batch #{source_batch.pk}"
        )
    elif plate_kind == "dilution":
        if not batch.plate_id or batch.plate_id != plate_id:
            raise Http404
        plate_name = batch.plate.plate_name
        rows_by_well_id = {
            row.dilution_plate_well_id: row
            for row in batch.sheet_samples.filter(
                dilution_plate_well__isnull=False,
            ).select_related(
                "library_prep_sample__sampleQC__sample",
            )
        }
        well_map = {
            well.well_position: {
                "plate_well": well,
                "row": rows_by_well_id.get(well.pk),
            }
            for well in batch.plate.wells.all()
        }
        plate_grid = _plate_grid(well_map)
    else:
        raise Http404

    return render(request, "library/dilution_plate_layout_print.html", {
        "batch": batch,
        "plate_kind": plate_kind,
        "plate_name": plate_name,
        "plate_grid": plate_grid,
        "plate_cols": PLATE_COLS,
    })


@lab_staff_required
@require_POST
def dilution_sheet_assign_plate(request, batch_id):
    batch = get_object_or_404(
        DilutionSheetBatch.objects.select_related("plate"),
        pk=batch_id,
    )
    if not batch.plate_id:
        return JsonResponse(
            {"ok": False, "error": "This dilution sheet has no dilution plate."},
            status=409,
        )
    try:
        payload = json.loads(request.body)
        if not isinstance(payload, dict):
            raise ValueError("The assignment request must be an object.")
        source_batch_id = payload.get("source_batch_id")
        sample_ids = payload.get("sample_ids")
        anchor = payload.get("dilution_plate_well")
        if not isinstance(sample_ids, list) or not sample_ids:
            raise ValueError("Select one or more source samples.")
        if len(sample_ids) > MAX_SAMPLES or len(set(map(str, sample_ids))) != len(sample_ids):
            raise ValueError("The source sample selection is invalid.")
        if not isinstance(anchor, str) or anchor not in PLATE_POSITIONS:
            raise ValueError("Choose a valid and unoccupied dilution plate well.")

        source_batch = get_object_or_404(
            batch.source_batches,
            pk=source_batch_id,
        )
        rows = list(
            batch.sheet_samples.filter(
                library_prep_sample__libPrepBatch=source_batch,
                library_prep_sample_id__in=sample_ids,
            ).select_related(
                "library_prep_sample__plateWell",
                "library_prep_sample__sampleQC__sample",
            )
        )
        if len(rows) != len(sample_ids):
            raise ValueError("The selection includes samples outside this dilution sheet.")

        positions = [_physical_well_position(row.library_prep_sample) for row in rows]
        if any(position not in PLATE_POSITIONS for position in positions):
            raise ValueError("Every selected source sample must have a valid source-plate well.")
        if len(set(positions)) != len(positions):
            raise ValueError("The source selection contains samples in the same well.")

        target_positions = _translate_plate_positions(
            positions,
            anchor,
            "dilution plate",
        )

        selected_ids = {row.pk for row in rows}
        target_positions_by_row_id = dict(zip(
            (row.pk for row in rows),
            target_positions,
        ))
        with transaction.atomic():
            rows = list(
                batch.sheet_samples.select_for_update(of=("self",))
                .filter(pk__in=selected_ids)
            )
            target_wells = list(
                PlateWell.objects.select_for_update(of=("self",)).filter(
                    plate=batch.plate,
                    well_position__in=target_positions,
                )
            )
            if len(target_wells) != len(target_positions):
                raise ValueError("One or more dilution plate wells are unavailable.")
            target_wells_by_position = {
                well.well_position: well for well in target_wells
            }
            target_ids = {well.pk for well in target_wells}
            target_occupants = {
                row.dilution_plate_well_id: row
                for row in batch.sheet_samples.filter(
                    dilution_plate_well_id__in=target_ids
                )
            }
            for well in target_wells:
                occupant = target_occupants.get(well.pk)
                if (
                    (well.well_type != WellType.EMPTY or well.sample_id)
                    and (occupant is None or occupant.pk not in selected_ids)
                ):
                    raise ValueError(
                        f"Dilution plate well {well.well_position} is already occupied."
                    )

            old_well_ids = list(
                batch.sheet_samples.filter(pk__in=selected_ids)
                .exclude(dilution_plate_well__isnull=True)
                .values_list("dilution_plate_well_id", flat=True)
            )
            old_well_positions = list(
                PlateWell.objects.filter(pk__in=old_well_ids)
                .values_list("well_position", flat=True)
            )
            PlateWell.objects.filter(pk__in=old_well_ids).update(
                well_type=WellType.EMPTY,
                sample=None,
                notes="",
            )
            batch.sheet_samples.filter(pk__in=selected_ids).update(
                dilution_plate_well=None
            )

            for row in rows:
                position = target_positions_by_row_id[row.pk]
                well = target_wells_by_position[position]
                source_sample = row.library_prep_sample
                well.well_type = WellType.DILUTION
                prep_sample = (
                    source_sample.sampleQC.sample
                    if not source_sample.is_control and source_sample.sampleQC_id
                    else None
                )
                well.sample = prep_sample
                well.notes = f"{batch.name}: {source_sample.display_name}"
                well.created_by = request.user
                well.save(update_fields=[
                    "well_type",
                    "sample",
                    "notes",
                    "created_by",
                    "updated_at",
                ])
                row.dilution_plate_well = well
                row.save(update_fields=["dilution_plate_well"])

        return JsonResponse({
            "ok": True,
            "assignments": {
                str(row.library_prep_sample_id): target_positions_by_row_id[row.pk]
                for row in rows
            },
            "row_ids": {
                str(row.library_prep_sample_id): row.pk
                for row in rows
            },
            "cleared_positions": [
                position for position in old_well_positions
                if position not in target_positions
            ],
        })
    except (TypeError, ValueError, json.JSONDecodeError) as error:
        return JsonResponse({"ok": False, "error": str(error)}, status=400)
    except IntegrityError:
        return JsonResponse(
            {"ok": False, "error": "One or more dilution plate wells were assigned concurrently."},
            status=409,
        )


@lab_staff_required
@require_POST
def dilution_sheet_update_plate_sample(request, batch_id):
    batch = get_object_or_404(
        DilutionSheetBatch.objects.select_related("plate"),
        pk=batch_id,
    )
    if not batch.plate_id:
        return JsonResponse(
            {"ok": False, "error": "This dilution sheet has no dilution plate."},
            status=409,
        )
    try:
        payload = json.loads(request.body)
        if not isinstance(payload, dict):
            raise ValueError("The plate update request must be an object.")
        action = payload.get("action")
        if action not in {"move", "remove"}:
            raise ValueError("Choose a valid plate update action.")
        row_ids = payload.get("row_ids")
        if row_ids is None:
            row_ids = [payload.get("row_id")]
        if (
            not isinstance(row_ids, list)
            or not row_ids
            or len(row_ids) > MAX_SAMPLES
            or len(set(map(str, row_ids))) != len(row_ids)
        ):
            raise ValueError("Select one or more valid plate samples.")
        if action == "remove" and len(row_ids) != 1:
            raise ValueError("Remove one sample at a time.")

        with transaction.atomic():
            rows = list(
                batch.sheet_samples.select_for_update(of=("self",))
                .filter(pk__in=row_ids)
                .select_related(
                    "dilution_plate_well",
                    "library_prep_sample__sampleQC__sample",
                )
            )
            if len(rows) != len(row_ids):
                raise ValueError("One or more selected samples are not in this dilution sheet.")
            if any(
                not row.dilution_plate_well_id
                or row.dilution_plate_well.plate_id != batch.plate_id
                for row in rows
            ):
                raise ValueError("Every selected sample must be assigned to this dilution plate.")

            selected_row_ids = {row.pk for row in rows}
            current_wells = list(
                PlateWell.objects.select_for_update(of=("self",)).filter(
                    pk__in=[row.dilution_plate_well_id for row in rows],
                    plate=batch.plate,
                )
            )
            if len(current_wells) != len(rows):
                raise ValueError("One or more selected plate wells are unavailable.")
            current_wells_by_id = {well.pk: well for well in current_wells}
            row_positions = {
                row.pk: current_wells_by_id[row.dilution_plate_well_id].well_position
                for row in rows
            }

            if action == "remove":
                row = rows[0]
                current_well = current_wells_by_id[row.dilution_plate_well_id]
                current_position = current_well.well_position
                current_well.well_type = WellType.EMPTY
                current_well.sample = None
                current_well.notes = ""
                current_well.save(update_fields=[
                    "well_type",
                    "sample",
                    "notes",
                    "updated_at",
                ])
                row.dilution_plate_well = None
                row.save(update_fields=["dilution_plate_well"])
                return JsonResponse({
                    "ok": True,
                    "action": "remove",
                    "cleared_position": current_position,
                })

            target_position = payload.get("dilution_plate_well")
            if not isinstance(target_position, str) or target_position not in PLATE_POSITIONS:
                raise ValueError("Choose a valid and unoccupied dilution plate well.")
            target_positions = _translate_plate_positions(
                [row_positions[row.pk] for row in rows],
                target_position,
                "dilution plate",
            )
            target_positions_by_row_id = dict(zip(
                (row.pk for row in rows),
                target_positions,
            ))

            target_wells = list(
                PlateWell.objects.select_for_update(of=("self",)).filter(
                    plate=batch.plate,
                    well_position__in=target_positions,
                )
            )
            if len(target_wells) != len(target_positions):
                raise ValueError("The dilution plate wells are unavailable.")
            target_by_position = {well.well_position: well for well in target_wells}
            occupants = {
                row.dilution_plate_well_id: row
                for row in batch.sheet_samples.filter(
                    dilution_plate_well_id__in=[well.pk for well in target_wells]
                )
            }
            for well in target_wells:
                occupant = occupants.get(well.pk)
                if (
                    (well.well_type != WellType.EMPTY or well.sample_id)
                    and (occupant is None or occupant.pk not in selected_row_ids)
                ):
                    raise ValueError(
                        f"Dilution plate well {well.well_position} is already occupied."
                    )

            current_positions = list(row_positions.values())
            PlateWell.objects.filter(pk__in=current_wells_by_id).update(
                well_type=WellType.EMPTY,
                sample=None,
                notes="",
                updated_at=timezone.now(),
            )
            batch.sheet_samples.filter(pk__in=selected_row_ids).update(
                dilution_plate_well=None
            )
            for row in rows:
                position = target_positions_by_row_id[row.pk]
                target_well = target_by_position[position]
                target_well.well_type = WellType.DILUTION
                prep_sample = row.library_prep_sample
                target_well.sample = (
                    prep_sample.sampleQC.sample
                    if not prep_sample.is_control and prep_sample.sampleQC_id
                    else None
                )
                target_well.notes = f"{batch.name}: {row.library_prep_sample.display_name}"
                target_well.created_by = request.user
                target_well.save(update_fields=[
                    "well_type",
                    "sample",
                    "notes",
                    "created_by",
                    "updated_at",
                ])
                row.dilution_plate_well = target_well
                row.save(update_fields=["dilution_plate_well"])

        response_data = {
            "ok": True,
            "action": "move",
            "assignments": {
                str(row.pk): target_positions_by_row_id[row.pk]
                for row in rows
            },
            "samples": {
                str(row.pk): row.library_prep_sample.display_name
                for row in rows
            },
            "cleared_positions": [
                position for position in current_positions
                if position not in target_positions
            ],
        }
        if len(rows) == 1:
            row = rows[0]
            response_data.update({
                "row_id": row.pk,
                "source_position": row_positions[row.pk],
                "destination_position": target_positions_by_row_id[row.pk],
                "sample_name": row.library_prep_sample.display_name,
            })
        return JsonResponse(response_data)
    except (TypeError, ValueError, json.JSONDecodeError) as error:
        return JsonResponse({"ok": False, "error": str(error)}, status=400)
    except IntegrityError:
        return JsonResponse(
            {"ok": False, "error": "The dilution plate well was assigned concurrently."},
            status=409,
        )


@lab_staff_required
@require_POST
def dilution_sheet_recalculate(request, batch_id):
    batch = get_object_or_404(
        DilutionSheetBatch.objects.select_related("sheet"),
        pk=batch_id,
    )
    try:
        payload = json.loads(request.body)
        if not isinstance(payload, dict):
            raise ValueError("The recalculation request must be an object.")
        definition = get_sheet_definition(batch.sheet.key)
        settings = _normalized_settings(definition, payload.get("settings", {}), require_all=True)
        submitted_rows = payload.get("rows", {})
        if not isinstance(submitted_rows, dict):
            raise ValueError("Rows must be provided as an object.")
        persisted_rows = list(batch.sheet_samples.select_related(
            "library_prep_sample__libPrepBatch",
            "library_prep_sample__sampleQC__sample",
            "library_prep_sample__plateWell",
            "library_prep_sample__libraryIndex__indexKit",
            "library_prep_sample__qcResult",
        ))
        persisted_by_id = {str(row.pk): row for row in persisted_rows}
        if set(submitted_rows) - set(persisted_by_id):
            raise ValueError("The request contains rows outside this dilution batch.")
        normalized_rows = {
            row_id: _normalized_row_inputs(
                definition,
                row_values,
            )
            for row_id, row_values in submitted_rows.items()
        }
        rows = _calculation_rows(batch, definition, settings, normalized_rows)
        result = {}
        for row, source, values in rows:
            index = row.library_prep_sample.libraryIndex
            result[str(row.pk)] = {
                "values": {
                    **values,
                    "index_udi": index.udi_number if index else "",
                },
                "index": {
                    "plate_set": index.plateSet,
                    "well": index.well,
                    "udi_number": index.udi_number,
                    "i7": index.i7Sequence,
                    "i5": index.i5Sequence,
                } if index else None,
            }
        return JsonResponse({
            "ok": True,
            "header_rows": _sheet_rows(
                batch.sheet.key,
                settings,
                _index_set_name([
                    row.library_prep_sample for row, _, _ in rows
                ]),
            ),
            "rows": result,
        })
    except (TypeError, ValueError, json.JSONDecodeError) as error:
        return JsonResponse({"ok": False, "error": str(error)}, status=400)


def _export_data(batch):
    definition = get_sheet_definition(batch.sheet.key)
    settings = {**setting_defaults(definition), **batch.settings}
    rows, _ = _display_rows(batch, definition, settings)
    index_kit_name = _index_set_name([
        row["record"].library_prep_sample for row in rows
    ])
    return definition, settings, rows, index_kit_name


@lab_staff_required
def dilution_sheet_print(request, batch_id):
    batch = get_object_or_404(
        DilutionSheetBatch.objects.select_related("sheet"),
        pk=batch_id,
    )
    definition, settings, rows, index_kit_name = _export_data(batch)
    return render(request, "library/dilution_sheet_print.html", {
        "batch": batch,
        "definition": definition,
        "settings": settings,
        "setting_rows": [
            {"label": spec["label"], "value": settings[key]}
            for key, spec in definition["settings"].items()
        ],
        "header_rows": _sheet_rows(batch.sheet.key, settings, index_kit_name),
        "columns": leaf_columns(definition),
        "rows": rows,
    })


def _all_header_rows(headers):
    max_depth = 1

    def depth(items, level):
        nonlocal max_depth
        max_depth = max(max_depth, level)
        for item in items:
            if "columns" in item:
                depth(item["columns"], level + 1)

    depth(headers, 1)
    result = [[] for _ in range(max_depth)]

    def count(item):
        return sum(count(child) for child in item["columns"]) if "columns" in item else 1

    def walk(items, level, start_column):
        column_number = start_column
        for item in items:
            colspan = count(item)
            if "columns" in item:
                result[level].append((column_number, item["label"], colspan, 1))
                walk(item["columns"], level + 1, column_number)
            else:
                result[level].append((column_number, item["label"], 1, max_depth - level))
            column_number += colspan

    walk(headers, 0, 1)
    return result


@lab_staff_required
def dilution_sheet_xlsx(request, batch_id):
    batch = get_object_or_404(
        DilutionSheetBatch.objects.select_related("sheet"),
        pk=batch_id,
    )
    definition, settings, rows, index_kit_name = _export_data(batch)
    headers = header_groups(
        definition,
        {**settings, "index_kit_name": index_kit_name},
    )
    columns = leaf_columns(definition)
    workbook = Workbook()
    worksheet = workbook.active
    worksheet.title = batch.sheet.name[:31]
    worksheet.append([batch.name])
    worksheet.merge_cells(start_row=1, start_column=1, end_row=1, end_column=len(columns))
    worksheet["A1"].font = Font(bold=True, size=14)
    worksheet.append(["Date", batch.date.isoformat(), "Sample type", batch.batch_type])
    worksheet.append([
        "Source batches",
        ", ".join(batch.source_batches.values_list("batch_name", flat=True)),
    ])
    if len(columns) > 1:
        worksheet.merge_cells(
            start_row=3,
            start_column=2,
            end_row=3,
            end_column=len(columns),
        )
    for setting_index, (key, spec) in enumerate(definition["settings"].items()):
        label_column = setting_index * 2 + 1
        value_column = label_column + 1
        worksheet.cell(4, label_column, spec["label"])
        worksheet.cell(4, value_column, settings[key])
    worksheet.row_dimensions[4].height = 30
    worksheet.row_dimensions[5].height = 8
    worksheet.append([])
    start_row = 6
    matrix = _all_header_rows(headers)
    thin_border = Border(
        left=Side(style="thin", color="A6A6A6"),
        right=Side(style="thin", color="A6A6A6"),
        top=Side(style="thin", color="A6A6A6"),
        bottom=Side(style="thin", color="A6A6A6"),
    )
    header_fill = PatternFill("solid", fgColor="DCE1F4")
    input_fill = PatternFill("solid", fgColor="FFFF00")
    for setting_index, spec in enumerate(definition["settings"].values()):
        label_column = setting_index * 2 + 1
        value_column = label_column + 1
        label_cell = worksheet.cell(4, label_column)
        value_cell = worksheet.cell(4, value_column)
        label_cell.font = Font(bold=True)
        label_cell.alignment = Alignment(vertical="center", wrap_text=True)
        label_cell.border = thin_border
        value_cell.fill = input_fill
        value_cell.font = Font(bold=True)
        value_cell.alignment = Alignment(horizontal="center", vertical="center")
        value_cell.border = thin_border
    for row_number, header_row in enumerate(matrix, start=start_row):
        for column_number, label, colspan, rowspan in header_row:
            cell = worksheet.cell(row_number, column_number, label)
            cell.font = Font(bold=True)
            cell.fill = header_fill
            cell.border = thin_border
            cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
            if colspan > 1 or rowspan > 1:
                worksheet.merge_cells(
                    start_row=row_number,
                    start_column=column_number,
                    end_row=row_number + rowspan - 1,
                    end_column=column_number + colspan - 1,
                )
    header_bottom = start_row + len(matrix) - 1
    for offset, row in enumerate(rows, start=header_bottom + 1):
        for column_number, column in enumerate(columns, start=1):
            value = row["values"].get(column["key"])
            if column.get("source"):
                value = row["source"].get(column["source"], value)
            cell = worksheet.cell(offset, column_number, value)
            cell.border = thin_border
            cell.alignment = Alignment(vertical="center", wrap_text=True)
    for column_number, column in enumerate(columns, start=1):
        worksheet.column_dimensions[get_column_letter(column_number)].width = min(
            max(12, len(column["label"]) + 2), 28
        )
    for setting_index, spec in enumerate(definition["settings"].values()):
        label_column = setting_index * 2 + 1
        value_column = label_column + 1
        worksheet.column_dimensions[get_column_letter(label_column)].width = max(
            worksheet.column_dimensions[get_column_letter(label_column)].width,
            min(len(spec["label"]) + 2, 24),
        )
        worksheet.column_dimensions[get_column_letter(value_column)].width = max(
            worksheet.column_dimensions[get_column_letter(value_column)].width,
            12,
        )
    worksheet.freeze_panes = f"A{header_bottom + 1}"
    worksheet.sheet_view.showGridLines = False
    output = BytesIO()
    workbook.save(output)
    output.seek(0)
    response = HttpResponse(
        output.getvalue(),
        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )
    filename = slugify(batch.name) or f"dilution-sheet-{batch.pk}"
    response["Content-Disposition"] = f'attachment; filename="{filename}.xlsx"'
    return response


@lab_staff_required
def dilution_sheet_basespace_csv(request, batch_id):
    batch = get_object_or_404(
        DilutionSheetBatch.objects.prefetch_related("sheet_samples__library_prep_sample__libraryIndex"),
        pk=batch_id,
    )
    response = HttpResponse(content_type="text/csv")
    filename = slugify(batch.name) or f"dilution-sheet-{batch.pk}"
    response["Content-Disposition"] = f'attachment; filename="{filename}-basespace.csv"'
    writer = csv.writer(response)
    writer.writerow(["Sample Name", "Plate Set", "Well", "UDI", "i7 Sequence", "i5 Sequence"])
    rows = batch.sheet_samples.select_related(
        "library_prep_sample__sampleQC__sample",
        "library_prep_sample__libraryIndex",
    )
    for row in rows:
        sample = row.library_prep_sample
        index = sample.libraryIndex
        writer.writerow([
            sample.display_name,
            _sample_plate_set(sample),
            _sample_position(sample),
            index.udi_number if index else "",
            index.i7Sequence if index else "",
            index.i5Sequence if index else "",
        ])
    return response
