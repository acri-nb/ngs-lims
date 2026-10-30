import json
from django.db.models import Prefetch, Q
from django.shortcuts import render, get_object_or_404
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.views.decorators.http import require_POST
from django.http import JsonResponse
from django.utils import timezone
from django.db import transaction, IntegrityError
from datetime import date
from locations.models import PlateWell

from samples.models import Project, Sample
from .models import SampleQCBatch, BatchSample, BatchAuditLog, SampleQC, QCGatePreset
from django.contrib import messages
from django.shortcuts import redirect

# BATCH CARD LIST (main QC landing page)

@login_required
def qc_batch_list(request):
    """
    Landing page: all batches as cards, grouped by project.
    'Assign Batches' button leads to the project picker.
    """
    batches = (
        SampleQCBatch.objects
        .select_related('created_by')
        .prefetch_related('projects__client')
        .prefetch_related('batch_samples__sample')
        .order_by('-date_batched')
    )

    batch_data = []
    for batch in batches:
        total   = batch.batch_samples.count()
        pending = batch.qc_results.filter(qc_status=SampleQC.PENDING).count()
        passed  = batch.qc_results.filter(qc_status=SampleQC.PASS).count()
        failed  = batch.qc_results.filter(qc_status=SampleQC.FAIL).count()
        caution = batch.qc_results.filter(qc_status=SampleQC.CAUTION).count()
        batch_data.append({
            'batch':   batch,
            'projects': list(batch.projects.all()),
            'total':   total,
            'pending': pending,
            'passed':  passed,
            'failed':  failed,
            'caution': caution,
        })

    return render(request, 'qc/qc_batch_list.html', {'batch_data': batch_data})


# BATCH DETAIL 

@login_required
def qc_batch_detail(request, batch_id):
    """
    Detail page for a single batch.
    Shows a type-specific QC results table (DNA or RNA columns).
    """
    batch = get_object_or_404(
        SampleQCBatch.objects.select_related('created_by').prefetch_related('projects__client'),
        pk=batch_id
    )
    wells_qs = (
        PlateWell.objects
        .select_related("plate", "plate__rack", "plate__location")
        .order_by("-updated_at", "-pk")
    )
    qc_results = (
        batch.qc_results
        .select_related(
            "sample__specimen__case",
            "sample__specimen__specimen_type",
            "edited_by",
        )
        .prefetch_related(
            Prefetch(
                "sample__plate_wells",
                queryset=wells_qs,
                to_attr="_prefetched_current_wells",
            )
        )
        .order_by("sample__sample_id")
    )
    qc_results = list(qc_results)  # Evaluate queryset and run the prefetch.
    qc_results.sort( # Sort by well position, to match Library Prep board list view.
        key=lambda qc: (
            qc.sample.current_well is None,  # Samples without a well go last.
            qc.sample.current_well.well_position if qc.sample.current_well else "",
            qc.sample_id,
        )
    )

    presets = (
        QCGatePreset.objects.filter(sample_type=batch.batch_type)
        if batch.batch_type else QCGatePreset.objects.none()
    )
    presets_data = [
        {
            'id': p.pk,
            'name': p.name,
            'description': p.description,
            'gates': {f: getattr(p, f) for f in p.gate_fields_for_type()},
        }
        for p in presets
    ]

    batch_projects = list(batch.projects.all())
    return render(request, 'qc/qc_batch_detail.html', {
        'batch': batch,
        'batch_projects': batch_projects,
        'qc_results':   qc_results,
        'presets':      presets,
        'presets_data': presets_data,
    })



@login_required
def sample_qc_detail(request, qc_id):
    """
    Detail / edit page for a single SampleQC result.

    Reached by clicking a sample row on the batch detail page. Shows only
    the fields relevant to the sample's type (DNA vs RNA) and recalculates
    qc_status on save via SampleQC.save() -> calculate_qc_status().
    """
    qc = get_object_or_404(
        SampleQC.objects.select_related(
            'sample__specimen__case',
            'sample__specimen__specimen_type',
            'edited_by',
        ),
        pk=qc_id,
    )
    sample_type = qc.sample.sample_type  # 'DNA' or 'RNA'
    errors = {}

    if request.method == 'POST':
        qc.qubit_nm = _parse_float(request.POST.get('qubit_nm'))

        if sample_type == 'DNA':
            qc.nanodrop_260_280 = _parse_float(request.POST.get('nanodrop_260_280'))
            qc.nanodrop_260_230 = _parse_float(request.POST.get('nanodrop_260_230'))
            qc.rin = None
            qc.dv200 = None
        else:  # RNA
            qc.rin = _parse_float(request.POST.get('rin'))
            qc.dv200 = _parse_float(request.POST.get('dv200'))
            qc.nanodrop_260_280 = None
            qc.nanodrop_260_230 = None

        qc.notes = request.POST.get('notes', '').strip()
        qc.edited_by = request.user

        try:
            qc.save()  # runs full_clean() + recalculates qc_status
            messages.success(request, f'QC values saved, status is now {qc.qc_status}.')
            return redirect('qc-batch-detail', batch_id=qc.batch_id)
        except ValidationError as e:
            errors = e.message_dict if hasattr(e, 'message_dict') else {'__all__': e.messages}

    return render(request, 'qc/qc_detail.html', {
        'qc': qc,
        'sample_type': sample_type,
        'errors': errors,
    })


def _parse_float(val):
    """Small helper: '' or None -> None, otherwise float(val) (None on bad input)."""
    if val in (None, ''):
        return None
    try:
        return float(val)
    except ValueError:
        return None

# PROJECT PICKER (assign flow entry)

def _get_projects_by_ids(project_ids):
    if not isinstance(project_ids, (list, tuple)):
        raise ValueError('Select valid projects.')
    try:
        if any(isinstance(project_id, bool) for project_id in project_ids):
            raise ValueError
        normalized_ids = list(dict.fromkeys(int(project_id) for project_id in project_ids))
    except (TypeError, ValueError):
        raise ValueError('Select valid projects.')

    if not normalized_ids:
        raise ValueError('Select at least one project.')

    projects = list(
        Project.objects.filter(pk__in=normalized_ids)
        .select_related('client')
        .order_by('project_name')
    )
    if len(projects) != len(normalized_ids):
        raise ValueError('One or more selected projects could not be found.')
    return projects


def _request_project_ids(request, payload=None, project_id=None):
    if payload is not None and payload.get('projectIds'):
        return payload['projectIds']
    project_ids = request.GET.getlist('project_ids')
    if project_ids:
        return project_ids
    return [project_id] if project_id is not None else []


def _project_ids_from_payload(request, project_id=None):
    try:
        payload = json.loads(request.body)
    except json.JSONDecodeError:
        return None, None, JsonResponse({'ok': False, 'error': 'Invalid JSON'}, status=400)
    if not isinstance(payload, dict):
        return None, None, JsonResponse({'ok': False, 'error': 'Invalid request data'}, status=400)
    project_ids = _request_project_ids(request, payload, project_id)
    try:
        projects = _get_projects_by_ids(project_ids) if project_ids else []
    except ValueError as error:
        return None, payload, JsonResponse({'ok': False, 'error': str(error)}, status=400)
    return projects, payload, None


def _get_batch_ids(batch_ids):
    if not isinstance(batch_ids, (list, tuple)):
        raise ValueError('Select valid batches.')
    try:
        if any(isinstance(batch_id, bool) for batch_id in batch_ids):
            raise ValueError
        normalized_ids = list(dict.fromkeys(int(batch_id) for batch_id in batch_ids))
    except (TypeError, ValueError):
        raise ValueError('Select valid batches.')
    if any(batch_id <= 0 for batch_id in normalized_ids):
        raise ValueError('Select valid batches.')
    return normalized_ids


def _sample_board_data(sample):
    return {
        'id': sample.sample_id,
        'name': sample.sample_name,
        'type': sample.sample_type,
        'case': sample.specimen.case.case_name,
        'specimen': sample.specimen.specimen_type.specimen_type,
        'projectId': sample.project_id,
        'projectName': sample.project.project_name,
    }


def _board_sample_queryset():
    return Sample.objects.select_related(
        'project', 'specimen__case', 'specimen__specimen_type'
    ).order_by('project__project_name', '-sample_id')


def _validate_and_normalize_board_batches(payload, valid_sample_project_ids=None):
    """Validate submitted batch fields and return normalized batch data."""
    batches = payload.get('batches')
    if not isinstance(batches, list):
        raise ValueError('Invalid batch board data.')

    normalized_batches = []
    seen_batch_ids = set()
    for batch_data in batches:
        if not isinstance(batch_data, dict):
            raise ValueError('Invalid batch board data.')

        raw_id = batch_data.get('id')
        if raw_id in (None, ''):
            batch_id = None
        else:
            try:
                batch_id = int(raw_id)
            except (TypeError, ValueError):
                raise ValueError('Invalid batch ID.')
            if batch_id <= 0 or batch_id in seen_batch_ids:
                raise ValueError('Invalid or duplicate batch ID.')
            seen_batch_ids.add(batch_id)

        raw_sample_ids = batch_data.get('sampleIds')
        if not isinstance(raw_sample_ids, list):
            raise ValueError('Invalid sample assignments.')
        try:
            if any(isinstance(sample_id, bool) for sample_id in raw_sample_ids):
                raise ValueError
            sample_ids = [int(sample_id) for sample_id in raw_sample_ids]
        except (TypeError, ValueError):
            raise ValueError('Invalid sample assignments.')
        if len(sample_ids) != len(set(sample_ids)) or (
            valid_sample_project_ids is not None and any(
                sample_id not in valid_sample_project_ids for sample_id in sample_ids
            )
        ):
            raise ValueError('A sample assignment is invalid for the selected projects.')

        batch_name = batch_data.get('name', '')
        if not isinstance(batch_name, str):
            raise ValueError('Batch names must be text.')

        try:
            batch_date = date.fromisoformat(batch_data.get('date', ''))
        except (TypeError, ValueError):
            raise ValueError('Enter a valid batch date.')

        normalized_batches.append({
            'id': batch_id,
            'sample_ids': sample_ids,
            'name': batch_name.strip(),
            'date': batch_date,
        })
    return normalized_batches


def _new_qc_batch_name(sample_ids, sample_project_ids, projects_by_id, provided_name):
    project_ids = sorted({sample_project_ids[sample_id] for sample_id in sample_ids})
    project_names = [projects_by_id[project_id].project_name for project_id in project_ids]
    if len(project_names) > 1 and not provided_name:
        raise ValueError('Enter a batch name for batches containing samples from multiple projects.')
    if len(project_names) == 1:
        prefix = project_names[0]
    elif len(project_names) > 1:
        prefix = provided_name
    else:
        raise ValueError('A batch must contain at least one sample.')
    if len(prefix) + len('-SampleQC-') + 4 > 255:
        raise ValueError('Batch name is too long.')
    return prefix, project_ids


def _board_state_from_payload(projects, payload):
    batches_data = _validate_and_normalize_board_batches(payload)
    submitted_batch_ids = {
        batch_data['id'] for batch_data in batches_data
        if batch_data['id'] is not None
    }

    raw_selected_batch_ids = payload.get('selectedBatchIds')
    if raw_selected_batch_ids is None:
        raw_selected_batch_ids = list(submitted_batch_ids)
    selected_batch_ids = _get_batch_ids(raw_selected_batch_ids)
    if not submitted_batch_ids.issubset(selected_batch_ids):
        raise ValueError('A batch assignment was not selected for this board.')

    delete_batch_ids = _get_batch_ids(payload.get('deleteBatchIds', []))
    if not set(delete_batch_ids).issubset(selected_batch_ids):
        raise ValueError('A batch selected for deletion is not on this board.')
    if set(delete_batch_ids) & submitted_batch_ids:
        raise ValueError('A batch cannot be edited and deleted in the same save.')

    existing_batches = list(
        SampleQCBatch.objects.filter(pk__in=selected_batch_ids)
        .prefetch_related('batch_samples')
    )
    if len(existing_batches) != len(selected_batch_ids):
        raise ValueError('One or more selected batches could not be found.')

    current_sample_ids = {
        sample_id
        for batch in existing_batches
        for sample_id in batch.batch_samples.values_list('sample_id', flat=True)
    }

    source_samples = Sample.objects.filter(batch_memberships__isnull=True)
    if not payload.get('searchAll'):
        source_samples = source_samples.filter(
            project_id__in=[project.pk for project in projects]
        )
    source_sample_ids = set(source_samples.values_list('sample_id', flat=True))
    valid_sample_ids = source_sample_ids | current_sample_ids

    submitted_sample_ids = {
        sample_id
        for batch_data in batches_data
        for sample_id in batch_data['sample_ids']
    }
    if not submitted_sample_ids.issubset(valid_sample_ids):
        raise ValueError('A sample assignment is invalid for the selected projects or batches.')

    sample_data = {
        sample_id: (sample_name, sample_project_id)
        for sample_id, sample_name, sample_project_id in Sample.objects.filter(
            pk__in=valid_sample_ids
        ).values_list('sample_id', 'sample_name', 'project_id')
    }
    valid_sample_project_ids = {
        sample_id: project_id
        for sample_id, (_, project_id) in sample_data.items()
    }
    batches_data = _validate_and_normalize_board_batches(
        payload, valid_sample_project_ids
    )
    projects_by_id = {
        project.pk: project
        for project in Project.objects.filter(
            pk__in=set(valid_sample_project_ids.values())
        )
    }

    for batch_data in batches_data:
        if batch_data['id'] is None and batch_data['sample_ids']:
            _new_qc_batch_name(
                batch_data['sample_ids'],
                valid_sample_project_ids,
                projects_by_id,
                batch_data['name'],
            )

    return {
        'batches_data': batches_data,
        'selected_batch_ids': selected_batch_ids,
        'delete_batch_ids': delete_batch_ids,
        'existing_batches': {batch.pk: batch for batch in existing_batches},
        'sample_data': sample_data,
        'valid_sample_project_ids': valid_sample_project_ids,
        'projects_by_id': projects_by_id,
    }


def _batch_has_completed_qc(batch):
    return batch.qc_results.filter(
        qc_status__in=[SampleQC.PASS, SampleQC.FAIL, SampleQC.CAUTION]
    ).exists()


# BATCH ASSIGNMENT BOARD

@login_required
def qc_batch_board(request, project_id=None):
    raw_project_ids = _request_project_ids(request, project_id=project_id)
    raw_batch_ids = request.GET.getlist('batch_ids')
    try:
        projects = _get_projects_by_ids(raw_project_ids) if raw_project_ids else []
        batch_ids = _get_batch_ids(raw_batch_ids)
    except ValueError as error:
        messages.error(request, str(error))
        return redirect('qc-batch-board')

    batches = list(
        SampleQCBatch.objects.filter(pk__in=batch_ids)
        .select_related('created_by')
        .prefetch_related('projects', 'batch_samples__sample')
        .order_by('date_batched', 'batch_name')
    )
    if len(batches) != len(batch_ids):
        messages.error(request, 'One or more selected batches could not be found.')
        return redirect('qc-batch-board')

    if not projects and batches:
        associated_project_ids = {
            sample_project_id
            for batch in batches
            for sample_project_id in batch.batch_samples.values_list(
                'sample__project_id', flat=True
            )
        }
        if not associated_project_ids:
            associated_project_ids = {
                project_pk
                for batch in batches
                for project_pk in batch.projects.values_list('pk', flat=True)
            }
        projects = list(
            Project.objects.filter(pk__in=associated_project_ids)
            .select_related('client')
            .order_by('project_name')
        )

    project_ids = [project.pk for project in projects]
    project_options = Project.objects.select_related('client').order_by('project_name')
    selected_batch_ids = [batch.pk for batch in batches]

    pool_queryset = _board_sample_queryset().filter(
        project_id__in=project_ids,
        batch_memberships__isnull=True,
    ).distinct()
    existing_batch_sample_ids = {
        sample_id
        for batch in batches
        for sample_id in batch.batch_samples.values_list('sample_id', flat=True)
    }
    all_samples = list(_board_sample_queryset().filter(
        Q(pk__in=pool_queryset.values('pk'))
        | Q(pk__in=existing_batch_sample_ids)
    ).distinct())

    batch_list = []
    samples_by_id = {sample.sample_id: sample for sample in all_samples}
    for batch in batches:
        selected_memberships = batch.batch_samples.all()
        s_ids = list(
            selected_memberships.order_by('pk').values_list('sample__sample_id', flat=True)
        )
        batch_list.append({
            'batch':      batch,
            'sample_ids': s_ids,
            'samples':    [samples_by_id[sample_id] for sample_id in s_ids],
            'dna_count':  selected_memberships.filter(sample__sample_type='DNA').count(),
            'rna_count':  selected_memberships.filter(sample__sample_type='RNA').count(),
            'has_qc':     batch.qc_results.exists(),
        })

    unassigned = list(pool_queryset)

    audit_log = BatchAuditLog.objects.select_related(
        'performed_by', 'batch'
    ).order_by('-timestamp')
    if project_ids or selected_batch_ids:
        audit_log = audit_log.filter(
            Q(projects__in=project_ids) | Q(batch_id__in=selected_batch_ids)
        ).distinct()
    audit_log = audit_log[:20]

    samples_json = json.dumps({
        str(sample.sample_id): _sample_board_data(sample)
        for sample in all_samples
    })
    pool_samples_json = json.dumps([
        _sample_board_data(sample) for sample in unassigned
    ])

    batches_json = json.dumps({
        str(b['batch'].pk): {
            'id':        b['batch'].pk,
            'name':      b['batch'].batch_name,
            'date':      b['batch'].date_batched.isoformat(),
            'sampleIds': b['sample_ids'],
            'hasQC':     b['has_qc'],
        }
        for b in batch_list
    })

    recommended = _recommend_batches(unassigned)

    return render(request, 'qc/qc_batch_board.html', {
        'projects':     projects,
        'project_options': project_options,
        'project_ids':  project_ids,
        'project_ids_json': json.dumps(project_ids),
        'selected_batch_ids_json': json.dumps(selected_batch_ids),
        'all_samples':  all_samples,
        'unassigned':   unassigned,
        'batch_list':   batch_list,
        'samples_json': samples_json,
        'pool_samples_json': pool_samples_json,
        'batches_json': batches_json,
        'recommended':  json.dumps(recommended),
        'audit_log':    audit_log,
    })


@login_required
def qc_board_samples(request):
    """Return unassigned samples for selected projects or an explicit global search."""
    project_ids = request.GET.getlist('project_ids')
    search_all = request.GET.get('search_all') == 'true'
    query = request.GET.get('q', '').strip()
    try:
        projects = _get_projects_by_ids(project_ids) if project_ids else []
    except ValueError as error:
        return JsonResponse({'ok': False, 'error': str(error)}, status=400)

    samples = _board_sample_queryset().filter(batch_memberships__isnull=True)
    if search_all:
        if not query:
            return JsonResponse({'ok': True, 'samples': []})
        samples = samples.filter(
            Q(sample_name__icontains=query)
            | Q(specimen__case__case_name__icontains=query)
            | Q(project__project_name__icontains=query)
        )[:100]
    else:
        if not projects:
            return JsonResponse({'ok': True, 'samples': []})
        samples = samples.filter(project__in=projects)

    return JsonResponse({
        'ok': True,
        'samples': [_sample_board_data(sample) for sample in samples],
    })


@login_required
def qc_batch_search(request):
    """Return recent batches or search by batch, project, or sample name."""
    query = request.GET.get('q', '').strip()
    batches = SampleQCBatch.objects.all()
    if query:
        if len(query) < 2:
            return JsonResponse({'ok': True, 'batches': []})
        batches = batches.filter(
            Q(batch_name__icontains=query)
            | Q(projects__project_name__icontains=query)
            | Q(batch_samples__sample__project__project_name__icontains=query)
            | Q(batch_samples__sample__sample_name__icontains=query)
        )
    batches = (
        batches.distinct()
        .prefetch_related('projects')
        .order_by('-date_batched', 'batch_name')[:20]
    )
    return JsonResponse({
        'ok': True,
        'batches': [{
            'id': batch.pk,
            'name': batch.batch_name,
            'date': batch.date_batched.isoformat(),
            'projects': [project.project_name for project in batch.projects.all()],
        } for batch in batches],
    })


@login_required
def qc_batch_data(request, batch_id):
    """Return a batch and every sample membership, regardless of project."""
    batch = get_object_or_404(
        SampleQCBatch.objects.select_related('created_by').prefetch_related(
            'projects',
            'batch_samples__sample__project',
            'batch_samples__sample__specimen__case',
            'batch_samples__sample__specimen__specimen_type',
        ),
        pk=batch_id,
    )
    samples = [membership.sample for membership in batch.batch_samples.all()]
    project_ids = {
        sample.project_id for sample in samples
    } or set(batch.projects.values_list('pk', flat=True))
    return JsonResponse({
        'ok': True,
        'batch': {
            'id': batch.pk,
            'name': batch.batch_name,
            'date': batch.date_batched.isoformat(),
            'hasQC': batch.qc_results.exists(),
            'projectIds': sorted(project_ids),
            'samples': [_sample_board_data(sample) for sample in samples],
        },
    })


def _recommend_batches(samples):
    PLATE_MAX = 60
    dna = [s for s in samples if s.sample_type == 'DNA']
    rna = [s for s in samples if s.sample_type == 'RNA']
    result = []
    for type_label, group in [('DNA', dna), ('RNA', rna)]:
        for i, chunk_start in enumerate(range(0, len(group), PLATE_MAX)):
            chunk = group[chunk_start:chunk_start + PLATE_MAX]
            result.append({
                'label':      f'{type_label} Batch {i + 1}',
                'type':       type_label,
                'sample_ids': [s.sample_id for s in chunk],
                'count':      len(chunk),
            })
    return result


# AJAX: DIFF PREVIEW 

@require_POST
@login_required
def qc_diff_preview(request, project_id=None):
    """
    Compares the submitted board state against what's currently in the DB.
    Returns a human-readable diff so the confirmation modal can show it.

    Expected body: same as qc_save_board
    {
      "batches": [
        { "id": 3,    "name": "...", "date": "2025-06-01", "sampleIds": [1,4] },
        { "id": null, "name": "NEW-BATCH-1", "date": "2025-06-01", "sampleIds": [2,5] }
      ]
    }
    """
    try:
        projects, payload, error_response = _project_ids_from_payload(request, project_id)
        if error_response:
            return error_response
        board = _board_state_from_payload(projects, payload)
    except ValueError as error:
        return JsonResponse({'ok': False, 'error': str(error)}, status=400)

    changes = []
    for batch_data in board['batches_data']:
        new_ids = set(batch_data['sample_ids'])
        batch_id = batch_data['id']
        if batch_id:
            batch = board['existing_batches'][batch_id]
            old_ids = set(batch.batch_samples.values_list('sample_id', flat=True))
            added    = new_ids - old_ids
            removed  = old_ids - new_ids
            if added or removed:
                changes.append({
                    'type': 'modify',
                    'batch': batch.batch_name,
                    'has_qc': batch.qc_results.exists(),
                    'added': [board['sample_data'][sid][0] for sid in sorted(added)],
                    'removed': [board['sample_data'][sid][0] for sid in sorted(removed)],
                })
        else:
            if new_ids:
                prefix, _ = _new_qc_batch_name(
                    sorted(new_ids),
                    board['valid_sample_project_ids'],
                    board['projects_by_id'],
                    batch_data['name'],
                )
                changes.append({
                    'type':    'create',
                    'batch':   f'{prefix}-SampleQC-(assigned on save)',
                    'has_qc':  False,
                    'added':   [board['sample_data'][sid][0] for sid in sorted(new_ids)],
                    'removed': [],
                })

    for batch_id in board['delete_batch_ids']:
        batch = board['existing_batches'][batch_id]
        old_ids = set(batch.batch_samples.values_list('sample_id', flat=True))
        changes.append({
            'type': 'delete',
            'batch': batch.batch_name,
            'has_qc': batch.qc_results.exists(),
            'error': (
                'Cannot delete a batch that has completed QC results.'
                if _batch_has_completed_qc(batch) else ''
            ),
            'added': [],
            'removed': [board['sample_data'][sid][0] for sid in sorted(old_ids)],
        })

    return JsonResponse({'ok': True, 'changes': changes})


# AJAX: SAVE BOARD STATE

@require_POST
@login_required
def qc_save_board(request, project_id=None):
    """
    Reconciles the full board state with the DB, writes an audit log entry,
    and ensures every (sample, batch) pair has a SampleQC PENDING stub so
    the lab can immediately start entering measurements.

    SampleQC stubs are created with all metric fields null (status=PENDING).
    Existing SampleQC records are NEVER deleted or overwritten, only new
    ones are created for pairs that don't have one yet.
    """
    try:
        projects, payload, error_response = _project_ids_from_payload(request, project_id)
        if error_response:
            return error_response
        board = _board_state_from_payload(projects, payload)
    except ValueError as error:
        return JsonResponse({'ok': False, 'error': str(error)}, status=400)

    for batch_id in board['delete_batch_ids']:
        if _batch_has_completed_qc(board['existing_batches'][batch_id]):
            return JsonResponse({
                'ok': False,
                'error': 'Cannot delete a batch that has completed QC results.',
            }, status=400)

    with transaction.atomic():
        processed_batch_ids = []
        diff_summary = []
        audit_project_ids = set()

        for batch_data in board['batches_data']:
            sample_ids = batch_data['sample_ids']
            batch_date = batch_data['date']
            if batch_data['id'] is not None:
                batch = board['existing_batches'][batch_data['id']]
                old_ids = set(batch.batch_samples.values_list('sample_id', flat=True))
                new_ids = set(sample_ids)

                added   = new_ids - old_ids
                removed = old_ids - new_ids

                for sid in removed:
                    # Preserve a membership whenever QC data exists for that sample.
                    if not SampleQC.objects.filter(batch=batch, sample_id=sid).exists():
                        BatchSample.objects.filter(batch=batch, sample_id=sid).delete()

                # Add memberships without replacing existing QC results.
                for sid in added:
                    BatchSample.objects.get_or_create(batch=batch, sample_id=sid)

                if added or removed:
                    audit_project_ids.update(
                        board['valid_sample_project_ids'][sid]
                        for sid in added | removed
                    )
                    diff_summary.append({
                        'batch':   batch.batch_name,
                        'added':   [board['sample_data'][sid][0] for sid in sorted(added)],
                        'removed': [board['sample_data'][sid][0] for sid in sorted(removed)],
                    })

            else:
                if not sample_ids:
                    continue
                # Create a batch for a new virtual card.
                _, batch_project_ids = _new_qc_batch_name(
                    sample_ids,
                    board['valid_sample_project_ids'],
                    board['projects_by_id'],
                    batch_data['name'],
                )
                batch = SampleQCBatch.objects.create(
                    date_batched=batch_date,
                    created_by=request.user,
                )
                for sid in sample_ids:
                    BatchSample.objects.create(batch=batch, sample_id=sid)
                batch.projects.set(batch_project_ids)
                batch.batch_name = batch.generate_batch_name(
                    [
                        board['projects_by_id'][project_id].project_name
                        for project_id in batch_project_ids
                    ],
                    user_provided_name=batch_data['name'],
                )
                batch.save(update_fields=['batch_name'])
                audit_project_ids.update(batch_project_ids)
                diff_summary.append({
                    'batch':   batch.batch_name,
                    'added':   [board['sample_data'][sid][0] for sid in sorted(sample_ids)],
                    'removed': [],
                })

            member_project_ids = set(
                batch.batch_samples.values_list(
                    'sample__project_id', flat=True
                ).distinct()
            )
            batch.projects.set(member_project_ids)
            # Derive the batch type from its current membership.
            current_types = set(
                batch.batch_samples
                .values_list('sample__sample_type', flat=True)
                .distinct()
            )
            if len(current_types) == 1:
                batch.batch_type = current_types.pop()
            # Mixed sample types are blocked by the board UI; leave the stored
            # type unchanged if the batch is empty or malformed data bypasses
            # that client-side check.
            batch.save(update_fields=['batch_type', 'date_batched']
                       if batch.date_batched != batch_date
                       else ['batch_type'])

            processed_batch_ids.append(batch.pk)

            # Create PENDING stubs only for sample/batch pairs without QC rows.
            existing_qc_sample_ids = set(
                SampleQC.objects.filter(batch=batch)
                .values_list('sample_id', flat=True)
            )
            current_batch_sample_ids = set(
                batch.batch_samples.values_list('sample__sample_id', flat=True)
            )
            stubs_needed = current_batch_sample_ids - existing_qc_sample_ids

            for sid in stubs_needed:
                qc = SampleQC(
                    sample_id=sid,
                    batch=batch,
                    qc_status=SampleQC.PENDING,
                    edited_by=request.user,
                )
                # All measurements are null at creation; the lab fills them in later.
                qc.save(skip_validation=True)

        for batch_id in board['delete_batch_ids']:
            batch = board['existing_batches'][batch_id]
            old_sample_ids = set(
                batch.batch_samples.values_list('sample_id', flat=True)
            )
            audit_project_ids.update(
                batch.batch_samples.values_list('sample__project_id', flat=True)
            )
            SampleQC.objects.filter(
                batch=batch,
                qc_status=SampleQC.PENDING,
            ).delete()
            diff_summary.append({
                'batch': batch.batch_name,
                'added': [],
                'removed': [
                    board['sample_data'][sid][0]
                    for sid in sorted(old_sample_ids)
                ],
                'deleted': True,
            })
            batch.delete()

        if diff_summary:
            audit_log = BatchAuditLog.objects.create(
                action=BatchAuditLog.ACTION_SAVE,
                performed_by=request.user,
                diff_json={'changes': diff_summary},
                notes=payload.get('notes', ''),
            )
            audit_log.projects.set(audit_project_ids)

    return JsonResponse({'ok': True, 'batchIds': processed_batch_ids})


# AJAX: AUDIT LOG 

@login_required
def qc_audit_log(request, project_id=None):
    """Return recent audit entries for selected projects or board batches."""
    raw_batch_ids = request.GET.getlist('batch_ids')
    try:
        project_ids = _request_project_ids(request, project_id=project_id)
        projects = _get_projects_by_ids(project_ids) if project_ids else []
        batch_ids = _get_batch_ids(raw_batch_ids)
    except ValueError as error:
        return JsonResponse({'ok': False, 'error': str(error)}, status=400)
    entries = BatchAuditLog.objects.select_related(
        'performed_by', 'batch'
    ).order_by('-timestamp')
    if projects or batch_ids:
        entries = entries.filter(
            Q(projects__in=[project.pk for project in projects])
            | Q(batch_id__in=batch_ids)
        ).distinct()
    entries = entries[:50]
    data = []
    for e in entries:
        data.append({
            'id':          e.pk,
            'action':      e.get_action_display(),
            'performed_by': e.performed_by.get_full_name() or e.performed_by.username,
            'timestamp':   e.timestamp.strftime('%Y-%m-%d %H:%M'),
            'diff':        e.diff_json,
            'notes':       e.notes,
        })
    return JsonResponse({'ok': True, 'log': data})


@require_POST
@login_required
def qc_import_results(request, batch_id):
    """
    Accepts a CSV file upload and bulk-updates SampleQC records for this batch.

    DNA columns : sample_id, qubit_ng_ul, nanodrop_260_280, nanodrop_260_230
    RNA columns : sample_id, qubit_ng_ul, rin, dv200

    """
    import csv, io

    batch = get_object_or_404(SampleQCBatch, pk=batch_id)

    if 'csv_file' not in request.FILES:
        return JsonResponse({'ok': False, 'error': 'No file uploaded.'}, status=400)

    csv_file = request.FILES['csv_file']
    if not csv_file.name.endswith('.csv'):
        return JsonResponse({'ok': False, 'error': 'File must be a .csv'}, status=400)

    try:
        text = csv_file.read().decode('utf-8-sig')  # strip BOM if present
    except UnicodeDecodeError:
        return JsonResponse({'ok': False, 'error': 'Could not decode file, make sure it is UTF-8.'}, status=400)

    batch_type = batch.batch_type  # 'DNA' or 'RNA'

    # Build a map of sample_name → SampleQC for this batch
    qc_map = {
        qc.sample.sample_name: qc
        for qc in (
            SampleQC.objects
            .filter(batch=batch)
            .select_related('sample')
        )
    }
    valid_names = set(qc_map.keys())

    reader   = csv.DictReader(io.StringIO(text))

    # Normalise header names: lowercase + strip whitespace
    if reader.fieldnames is None:
        return JsonResponse({'ok': False, 'error': 'CSV appears to be empty.'}, status=400)

    def norm(s):
        return s.strip().lower().replace(' ', '_').replace('/', '_')

    raw_headers = reader.fieldnames
    norm_headers = [norm(h) for h in raw_headers]

    def get_col(row, *candidates):
        """Return the first matching normalised column value, or None."""
        for candidate in candidates:
            for raw, normed in zip(raw_headers, norm_headers):
                if normed == candidate:
                    val = row.get(raw, '').strip()
                    return val if val != '' else None
        return None

    def to_float(val):
        if val is None:
            return None
        try:
            return float(val)
        except ValueError:
            return None

    updated  = []
    skipped  = []
    errors   = []

    try:
        with transaction.atomic():
            for line_num, row in enumerate(reader, start=2):  # start=2 because row 1 is header
                sample_id_val = get_col(row, 'sample_id', 'sampleid', 'sample_name', 'sample')
                if not sample_id_val:
                    errors.append(f'Row {line_num}: missing sample_id.')
                    continue

                if sample_id_val not in valid_names:
                    skipped.append(sample_id_val)
                    continue

                qc = qc_map[sample_id_val]
                raw_qubit = to_float(get_col(row, 'qubit_ng_ul', 'qubit(ng_ul)', 'qubit'))

                if batch_type == 'DNA':
                    qc.qubit_nm         = raw_qubit if raw_qubit is not None else qc.qubit_nm
                    qc.nanodrop_260_280 = to_float(get_col(row, 'nanodrop_260_280', 'nanodrop(260_280)', '260_280')) or qc.nanodrop_260_280
                    qc.nanodrop_260_230 = to_float(get_col(row, 'nanodrop_260_230', 'nanodrop(260_230)', '260_230')) or qc.nanodrop_260_230

                elif batch_type == 'RNA':
                    qc.qubit_nm = raw_qubit if raw_qubit is not None else qc.qubit_nm
                    qc.rin      = to_float(get_col(row, 'rin'))  or qc.rin
                    qc.dv200    = to_float(get_col(row, 'dv200')) or qc.dv200


                qc.edited_by = request.user
                try:
                    with transaction.atomic():
                        qc.save(skip_validation=False)  # run full validation now real data
                        updated.append(sample_id_val)
                except ValidationError as e:
                    errors.append(f'Row {line_num} ({sample_id_val}): {e.messages}')
                except (ValueError, IntegrityError) as e:
                    errors.append(f'Row {line_num} ({sample_id_val}): error saving provided data')
            if len(errors) > 0:
                raise Exception('Validation errors occurred, rolling back transaction.')
    except Exception as e:
        # Outter transaction is rolled back, so nothing was saved. Return the errors to the user.
        pass


    return JsonResponse({
        'ok':      len(errors) == 0,
        'updated': updated,
        'skipped': skipped,
        'errors':  errors,
    })


@require_POST
@login_required
def qc_gates_save(request, batch_id):
    """
    AJAX endpoint updates this batch's QC gate thresholds.
    Measured values (qubit/rin/dv200/nanodrop) are untouched only qc_status is recomputed.
    """
    batch = get_object_or_404(SampleQCBatch, pk=batch_id)

    def parse_float(name, current):
        raw = request.POST.get(name, '').strip()
        if raw == '':
            return current
        try:
            return float(raw)
        except ValueError:
            return current

    if batch.batch_type == 'RNA':
        fields = [
            'gate_rna_min_ng', 'gate_rna_elution_ul',
            'gate_rna_rin_pass', 'gate_rna_rin_or_min',
            'gate_rna_dv200_or_min', 'gate_rna_dv200_pass',
            'gate_rna_caution_rin_min', 'gate_rna_caution_dv200_min',
            'gate_rna_caution_dv200_max',
        ]
    elif batch.batch_type == 'DNA':
        fields = [
            'gate_dna_min_ng', 'gate_dna_elution_ul',
            'gate_dna_260_280_min', 'gate_dna_260_280_max',
            'gate_dna_260_230_pass_min', 'gate_dna_260_230_caution_min',
        ]
    else:
        return JsonResponse({'ok': False, 'error': 'Batch has no sample type set.'}, status=400)

    for f in fields:
        setattr(batch, f, parse_float(f, getattr(batch, f)))
    batch.save(update_fields=fields)

    # Recalculate every result against the new gates, skip_validation=True
    # is safe: we're not touching measured values, just re-deriving qc_status.
    recalculated = 0
    for qc in batch.qc_results.all():
        qc.save(skip_validation=True)
        recalculated += 1

    return JsonResponse({'ok': True, 'recalculated': recalculated})