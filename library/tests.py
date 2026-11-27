
import json
from unittest.mock import MagicMock, patch
from types import SimpleNamespace

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.test import TestCase
from django.urls import reverse
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile

from samples.models import Client, Case, Project, Sample, Specimen, SpecimenType
from qc.models import SampleQC, SampleQCBatch
from locations.models import Location, Plate, PlateWell, Rack
from .models import (
    QCMethod,
    QCStatus,
    WorkflowType,
    StepRow,
    WorkflowTypeStep,
    WorkflowStepRowOrder,
    IndexKit,
    LibraryIndex,
    LibraryPrepBatch,
    LibraryPrepBatchAuditLog,
    LibraryPrepSample,
    LibraryControlType,
    LibraryQCBatch,
    LibraryQC,
)
from .views import _get_libraryqc_rows, _validate_batch_composition


class WorkflowTypeModelTests(TestCase):
    def test_str_and_defaults(self):
        wf = WorkflowType.objects.create(workflowType="RNA PolyA")
        self.assertEqual(str(wf), "RNA PolyA")
        self.assertEqual(wf.sample_type, "RNA")
        self.assertTrue(wf.requires_pcr)
        self.assertTrue(wf.uses_controls)
        self.assertEqual(wf.min_nm_threshold, 2.0)

    def test_workflow_type_name_unique(self):
        WorkflowType.objects.create(workflowType="RNA PolyA")
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                WorkflowType.objects.create(workflowType="RNA PolyA")


class StepRowModelTests(TestCase):
    def test_str_and_ordering(self):
        StepRow.objects.create(stepRowName="AMPure XP Beads", sort_order=2)
        StepRow.objects.create(stepRowName="NF H2O", sort_order=1)
        rows = list(StepRow.objects.all())
        self.assertEqual([r.stepRowName for r in rows], ["NF H2O", "AMPure XP Beads"])


class WorkflowTypeStepModelTests(TestCase):
    def setUp(self):
        self.wf = WorkflowType.objects.create(workflowType="RNA PolyA")

    def test_str(self):
        step = WorkflowTypeStep.objects.create(workflowType=self.wf, stepName="Fragmentation", sort_order=1)
        self.assertEqual(str(step), "RNA PolyA – Fragmentation")

    def test_steps_ordered_by_sort_order(self):
        WorkflowTypeStep.objects.create(workflowType=self.wf, stepName="Cleanup", sort_order=2)
        WorkflowTypeStep.objects.create(workflowType=self.wf, stepName="Fragmentation", sort_order=1)
        steps = list(self.wf.steps.all())
        self.assertEqual([s.stepName for s in steps], ["Fragmentation", "Cleanup"])


class WorkflowStepRowOrderModelTests(TestCase):
    def setUp(self):
        self.wf = WorkflowType.objects.create(workflowType="RNA PolyA")
        self.step = WorkflowTypeStep.objects.create(workflowType=self.wf, stepName="Fragmentation", sort_order=1)
        self.beads = StepRow.objects.create(stepRowName="AMPure XP Beads")

    def test_str_and_volume(self):
        row = WorkflowStepRowOrder.objects.create(
            step=self.step, step_row=self.beads, sort_order=1, volumePerRxn=90.0
        )
        self.assertEqual(str(row), f"{self.step} – {self.beads}")
        self.assertEqual(row.volumePerRxn, 90.0)

    def test_same_row_cannot_be_added_twice_to_same_step(self):
        WorkflowStepRowOrder.objects.create(step=self.step, step_row=self.beads, volumePerRxn=90.0)
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                WorkflowStepRowOrder.objects.create(step=self.step, step_row=self.beads, volumePerRxn=34.0)

    def test_same_row_can_be_reused_at_different_volume_in_another_step(self):
        other_step = WorkflowTypeStep.objects.create(workflowType=self.wf, stepName="Final Cleanup", sort_order=2)
        WorkflowStepRowOrder.objects.create(step=self.step, step_row=self.beads, volumePerRxn=90.0)
        # Should not raise same reagent, different step, different volume.
        WorkflowStepRowOrder.objects.create(step=other_step, step_row=self.beads, volumePerRxn=34.0)


class IndexKitModelTests(TestCase):
    def test_str_and_workflow_link(self):
        wf = WorkflowType.objects.create(workflowType="RNA PolyA")
        kit = IndexKit.objects.create(name="ILLMN-DNA-RNA-V2")
        kit.workflowTypes.add(wf)
        self.assertEqual(str(kit), "ILLMN-DNA-RNA-V2")

    def test_kit_can_be_shared_by_multiple_workflows(self):
        wf1 = WorkflowType.objects.create(workflowType="TotalRNA")
        wf2 = WorkflowType.objects.create(workflowType="DNA PCR Free WGS")
        kit = IndexKit.objects.create(name="ILLMN-DNA-RNA-V2")
        kit.workflowTypes.add(wf1, wf2)
        self.assertEqual(kit.workflowTypes.count(), 2)
        self.assertIn(kit, wf1.indexKits.all())
        self.assertIn(kit, wf2.indexKits.all())

    def test_name_unique(self):
        wf = WorkflowType.objects.create(workflowType="RNA PolyA")
        kit = IndexKit.objects.create(name="ILLMN-DNA-RNA-V2")
        kit.workflowTypes.add(wf)
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                IndexKit.objects.create(name="ILLMN-DNA-RNA-V2")


class LibraryIndexModelTests(TestCase):
    def setUp(self):
        wf = WorkflowType.objects.create(workflowType="RNA PolyA")
        self.kit = IndexKit.objects.create(name="ILLMN-DNA-RNA-V2")
        self.kit.workflowTypes.add(wf)

    def test_str_with_and_without_plate_set(self):
        idx = LibraryIndex.objects.create(
            indexKit=self.kit, well="A01", udi_number="UDP0001", i7Sequence="ACGTACGT"
        )
        self.assertEqual(str(idx), "ILLMN-DNA-RNA-V2 A01 – UDP0001")

        idx2 = LibraryIndex.objects.create(
            indexKit=self.kit, plateSet="Set A V2", well="A02", udi_number="UDP0002", i7Sequence="TTTTAAAA"
        )
        self.assertEqual(str(idx2), "ILLMN-DNA-RNA-V2 [Set A V2] A02 – UDP0002")

    def test_unique_well_per_kit_and_plate_set(self):
        LibraryIndex.objects.create(indexKit=self.kit, plateSet="Set A", well="A01", i7Sequence="ACGT")
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                LibraryIndex.objects.create(indexKit=self.kit, plateSet="Set A", well="A01", i7Sequence="TTTT")

    def test_same_well_allowed_in_different_plate_sets(self):
        LibraryIndex.objects.create(indexKit=self.kit, plateSet="Set A", well="A01", i7Sequence="ACGT")
        LibraryIndex.objects.create(indexKit=self.kit, plateSet="Set B", well="A01", i7Sequence="TTTT")

    def test_udi_number_can_repeat_across_kits(self):
        wf2 = WorkflowType.objects.create(workflowType="DNA PCR-Free")
        other_kit = IndexKit.objects.create(name="KAPA-UDI")
        other_kit.workflowTypes.add(wf2)
        LibraryIndex.objects.create(indexKit=self.kit, well="A01", udi_number="UDP0001", i7Sequence="ACGT")
        LibraryIndex.objects.create(indexKit=other_kit, well="A01", udi_number="UDP0001", i7Sequence="TTTT")


class LibraryPrepBatchModelTests(TestCase):
    def setUp(self):
        self.wf = WorkflowType.objects.create(workflowType="RNA PolyA")

    def test_batch_name_uses_single_project_name(self):
        self.assertEqual(
            LibraryPrepBatch.build_batch_name(["ACME2024"], "000F"),
            "ACME2024-Library-000F",
        )



    def test_multi_project_batch_name_requires_custom_name(self):
        with self.assertRaises(ValidationError):
            LibraryPrepBatch.build_batch_name(
                ["ACME2024", "OtherProject"],
                "000F",
            )

    def test_multi_project_batch_name_uses_custom_name_and_suffix(self):
        self.assertEqual(
            LibraryPrepBatch.build_batch_name(
                ["ACME2024", "OtherProject"],
                "000F",
                user_provided_name="CombinedRun",
            ),
            "CombinedRun-Library-000F",
        )

    def test_str_uses_batch_name_when_set(self):
        batch = LibraryPrepBatch.objects.create(
            workflowType=self.wf, datePrepped="2026-01-01", batch_name="ACME2024-Library-0001"
        )
        self.assertEqual(str(batch), "ACME2024-Library-0001")

    def test_str_falls_back_to_batch_number_when_no_name_or_plate(self):
        batch = LibraryPrepBatch.objects.create(workflowType=self.wf, datePrepped="2026-01-01")
        self.assertEqual(str(batch), f"Batch #{batch.pk}")

    def test_sample_and_control_count_properties(self):
        batch = LibraryPrepBatch.objects.create(workflowType=self.wf, datePrepped="2026-01-01")

        # `samples` is a reverse-FK related manager (locations.PlateWell is
        # opaque to this app's tests), so it's swapped for a mock to verify
        # sample_count/control_count/total_reaction_count filter correctly
        # without depending on that model's real fields. Direct instance
        # assignment (`batch.samples = mock_manager`) is blocked by Django's
        # reverse-FK descriptor, so the class attribute is patched instead —
        # a plain MagicMock isn't a descriptor, so `self.samples` resolves
        # straight to it for the life of the `with` block.
        mock_manager = MagicMock()
        mock_manager.filter.return_value.count.side_effect = [3, 1]  # sample_count, then control_count
        with patch.object(LibraryPrepBatch, "samples", mock_manager):
            self.assertEqual(batch.sample_count, 3)
            self.assertEqual(batch.control_count, 1)
        mock_manager.filter.assert_any_call(is_control=False)
        mock_manager.filter.assert_any_call(is_control=True)

    def test_total_reaction_count_sums_samples_and_controls(self):
        batch = LibraryPrepBatch.objects.create(workflowType=self.wf, datePrepped="2026-01-01")
        mock_manager = MagicMock()
        mock_manager.filter.return_value.count.side_effect = [8, 2]
        with patch.object(LibraryPrepBatch, "samples", mock_manager):
            self.assertEqual(batch.total_reaction_count, 10)


class LibraryPrepBuilderViewTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(
            username='library-tech',
            password='test-password',
        )
        self.client_obj = Client.objects.create(
            client_name='Acme Labs',
            organisation_name='Acme Corp',
        )
        self.case = Case.objects.create(client=self.client_obj, case_name='Case A')
        self.specimen_type = SpecimenType.objects.create(specimen_type='Blood')
        self.specimen = Specimen.objects.create(
            case=self.case,
            specimen_type=self.specimen_type,
        )
        self.project = Project.objects.create(
            client=self.client_obj,
            project_name='Project A',
            sequencing_type='RNA-Seq',
        )
        self.other_project = Project.objects.create(
            client=self.client_obj,
            project_name='Project B',
            sequencing_type='RNA-Seq',
        )
        self.sample = Sample.objects.create(
            specimen=self.specimen,
            project=self.project,
            sample_type=Sample.RNA,
        )
        self.other_sample = Sample.objects.create(
            specimen=self.specimen,
            project=self.other_project,
            sample_type=Sample.RNA,
        )
        self.qc_batch = SampleQCBatch.objects.create(
            date_batched='2026-01-01',
            created_by=self.user,
            batch_name='QC-Batch-0001',
        )
        self.qc_batch.projects.add(self.project, self.other_project)
        self.sample_qcs = []
        for sample in (self.sample, self.other_sample):
            qc = SampleQC(
                sample=sample,
                batch=self.qc_batch,
                edited_by=self.user,
                qc_status=SampleQC.PASS,
            )
            qc.save(skip_validation=True)
            self.sample_qcs.append(qc)
        self.client.force_login(self.user)

    def test_new_batch_opens_builder_with_project_dropdown(self):
        response = self.client.get(reverse('libprep-new-batch'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'id="projectPickerToggle"')
        self.assertContains(response, 'id="projectSearch"')
        self.assertContains(response, 'id="batchNameGroup"')
        self.assertEqual(response.context['project_sample_groups'], [])

    def test_library_prep_list_links_new_batch_directly_to_builder(self):
        response = self.client.get(reverse('libprep-list'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, f'href="{reverse("libprep-new-batch")}"')

    def test_project_sample_lookup_returns_grouped_samples(self):
        response = self.client.get(
            reverse('libprep-project-samples'),
            {'project_ids': [self.project.pk, self.other_project.pk]},
        )
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()['ok'])
        self.assertIn(self.project.project_name, response.json()['html'])

    def test_builder_preselects_projects_from_query(self):
        response = self.client.get(
            reverse('libprep-new-batch'),
            {'project_ids': [self.project.pk]},
        )
        self.assertEqual(response.status_code, 200)
        self.assertRegex(
            response.content.decode(),
            rf'value="{self.project.pk}"[^>]*checked',
        )

    def test_builder_lists_samples_grouped_by_selected_project(self):
        response = self.client.get(
            reverse('libprep-new-batch'),
            {'project_ids': [self.project.pk, self.other_project.pk]},
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, self.project.project_name)
        self.assertContains(response, self.other_project.project_name)
        self.assertContains(response, self.sample.sample_name)
        self.assertContains(response, self.other_sample.sample_name)
        groups = response.context['project_sample_groups']
        self.assertEqual(
            [group['project'].pk for group in groups],
            [self.project.pk, self.other_project.pk],
        )
        self.assertEqual(
            [
                qc.sample_id
                for status in ('qc_pass', 'qc_caution', 'qc_fail', 'qc_pending', 'qc_already_used')
                for qc in groups[0][status]
            ],
            [self.sample.pk],
        )
        self.assertEqual(
            [
                qc.sample_id
                for status in ('qc_pass', 'qc_caution', 'qc_fail', 'qc_pending', 'qc_already_used')
                for qc in groups[1][status]
            ],
            [self.other_sample.pk],
        )

    def test_batch_preflight_rejects_samples_outside_selected_projects(self):
        workflow = WorkflowType.objects.create(
            workflowType='RNA without controls',
            sample_type=Sample.RNA,
            uses_controls=False,
        )
        response = self.client.post(
            reverse('libprep-check-batch'),
            {
                'workflow_type_id': workflow.pk,
                'placements': json.dumps({
                    'A01': {
                        'qcId': self.sample_qcs[1].pk,
                        'isControl': False,
                    },
                }),
                'project_ids': [self.project.pk],
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.json()['ok'])
        self.assertIn('could not be found', response.json()['errors'][0])

    def test_batch_creation_persists_control_types(self):
        workflow = WorkflowType.objects.create(
            workflowType="RNA controls persisted",
            sample_type=Sample.RNA,
            uses_controls=True,
        )
        location = Location.objects.create(
            locationName=Location.YETI,
            storageType=Location.FREEZER80C,
        )
        rack = Rack.objects.create(
            location=location,
            rack_name="Control Creation Rack",
        )
        placements = {
            "A01": {"qcId": str(self.sample_qcs[0].pk), "isControl": False},
            "A02": {
                "qcId": "pos",
                "sampleName": "Positive Control",
                "isControl": True,
            },
            "A03": {
                "qcId": "neg",
                "sampleName": "Negative Control",
                "isControl": True,
            },
        }

        response = self.client.post(
            reverse("libprep-new-batch"),
            {
                "workflow_type_id": workflow.pk,
                "date_prepped": "2026-01-02",
                "placements": json.dumps(placements),
                "rack_id": rack.pk,
                "rack_slot": "A1",
                "project_ids": [self.project.pk],
            },
        )

        batch = LibraryPrepBatch.objects.get(workflowType=workflow)
        self.assertRedirects(
            response,
            reverse("libprep-detail", args=[batch.pk]),
            fetch_redirect_response=False,
        )
        controls = {
            sample.control_type: sample
            for sample in batch.samples.filter(is_control=True)
        }
        self.assertEqual(
            set(controls),
            {LibraryControlType.POSITIVE, LibraryControlType.NEGATIVE},
        )
        self.assertTrue(all(sample.sampleQC_id is None for sample in controls.values()))


class LibraryPrepAssignPlateSetTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(
            username='plate-set-tech',
            password='test-password',
        )
        self.client.force_login(self.user)
        client_obj = Client.objects.create(
            client_name='Plate Set Lab',
            organisation_name='Research',
        )
        case = Case.objects.create(client=client_obj, case_name='Case A')
        specimen_type = SpecimenType.objects.create(specimen_type='Blood')
        specimen = Specimen.objects.create(case=case, specimen_type=specimen_type)
        project = Project.objects.create(
            client=client_obj,
            project_name='Plate Set Project',
            sequencing_type='RNA-Seq',
        )
        sample = Sample.objects.create(
            specimen=specimen,
            project=project,
            sample_type=Sample.RNA,
        )
        qc_batch = SampleQCBatch.objects.create(
            date_batched='2026-01-01',
            created_by=self.user,
            batch_name='QC-PlateSet-0001',
        )
        sample_qc = SampleQC(
            sample=sample,
            batch=qc_batch,
            edited_by=self.user,
            qc_status=SampleQC.PASS,
        )
        sample_qc.save(skip_validation=True)

        self.workflow = WorkflowType.objects.create(
            workflowType='RNA Plate Set Test',
            sample_type='RNA',
            logs_plate_and_well=True,
        )
        self.kit = IndexKit.objects.create(name='RNA Plate Set Kit')
        self.kit.workflowTypes.add(self.workflow)
        self.index = LibraryIndex.objects.create(
            indexKit=self.kit,
            plateSet='Set A',
            well='A01',
            udi_number='UDI-001',
            i7Sequence='ACGT',
            i5Sequence='TGCA',
        )
        location = Location.objects.create(
            locationName=Location.YETI,
            storageType=Location.FREEZER80C,
        )
        plate = Plate.objects.create(location=location, plate_name='Plate-Set-Test')
        self.plate_well = PlateWell.objects.create(
            plate=plate,
            well_position='A01',
            well_type='library',
            sample=sample,
        )
        self.batch = LibraryPrepBatch.objects.create(
            workflowType=self.workflow,
            plate=plate,
            datePrepped='2026-01-01',
            batch_name='Prep-Plate-Set',
        )
        self.prep_sample = LibraryPrepSample.objects.create(
            libPrepBatch=self.batch,
            sampleQC=sample_qc,
            planned_well_position='A01',
        )
        self.control_index = LibraryIndex.objects.create(
            indexKit=self.kit,
            plateSet='Set A',
            well='A02',
            udi_number='UDI-002',
            i7Sequence='GCTA',
            i5Sequence='ATCG',
        )

    def test_assign_plate_set_populates_sample_well_and_index(self):
        response = self.client.post(
            reverse('libprep-assign-plate-set', args=[self.batch.pk]),
            {'index_kit_id': self.kit.pk, 'plate_set': 'Set A'},
        )
        self.assertRedirects(
            response,
            reverse('libprep-detail', args=[self.batch.pk]),
            fetch_redirect_response=False,
        )
        self.prep_sample.refresh_from_db()
        self.assertEqual(self.prep_sample.plateWell_id, self.plate_well.pk)
        self.assertEqual(self.prep_sample.libraryIndex_id, self.index.pk)
        self.assertTrue(
            self.batch.audit_logs.filter(
                action=LibraryPrepBatchAuditLog.ACTION_SAMPLES,
                detail__contains='Set A',
            ).exists()
        )

    def test_assign_plate_set_assigns_index_to_controls(self):
        control_well = PlateWell.objects.create(
            plate=self.batch.plate,
            well_position='A02',
            well_type='library',
            sample=None,
        )
        control = LibraryPrepSample.objects.create(
            libPrepBatch=self.batch,
            is_control=True,
            control_type=LibraryControlType.NEGATIVE,
            plateWell=control_well,
        )

        response = self.client.post(
            reverse('libprep-assign-plate-set', args=[self.batch.pk]),
            {'index_kit_id': self.kit.pk, 'plate_set': 'Set A'},
        )

        self.assertRedirects(
            response,
            reverse('libprep-detail', args=[self.batch.pk]),
            fetch_redirect_response=False,
        )
        control.refresh_from_db()
        self.assertEqual(control.libraryIndex_id, self.control_index.pk)
        control_well.refresh_from_db()
        self.assertEqual(control_well.well_type, 'library')
        self.assertIsNone(control_well.sample_id)

    def test_assign_plate_set_rejects_kit_from_another_workflow(self):
        other_workflow = WorkflowType.objects.create(
            workflowType='Other RNA Workflow',
            sample_type='RNA',
        )
        other_kit = IndexKit.objects.create(name='Other RNA Kit')
        other_kit.workflowTypes.add(other_workflow)
        response = self.client.post(
            reverse('libprep-assign-plate-set', args=[self.batch.pk]),
            {'index_kit_id': other_kit.pk, 'plate_set': 'Set A'},
            follow=True,
        )
        self.assertContains(response, 'Select an Index Kit configured for this workflow.')
        self.prep_sample.refresh_from_db()
        self.assertIsNone(self.prep_sample.libraryIndex_id)
        self.assertIsNone(self.prep_sample.plateWell_id)

    def test_assign_plate_set_is_atomic_when_a_well_has_no_index(self):
        self.index.delete()
        response = self.client.post(
            reverse('libprep-assign-plate-set', args=[self.batch.pk]),
            {'index_kit_id': self.kit.pk, 'plate_set': 'Set A'},
            follow=True,
        )
        self.assertContains(response, 'no index exists in plate set')
        self.prep_sample.refresh_from_db()
        self.assertIsNone(self.prep_sample.libraryIndex_id)
        self.assertIsNone(self.prep_sample.plateWell_id)

    def test_detail_shows_assign_button_when_index_is_missing(self):
        response = self.client.get(reverse('libprep-detail', args=[self.batch.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Assign Plate Set')
        self.assertTrue(response.context['can_assign_plate_set'])
        self.assertEqual(
            response.context['index_kit_options'],
            [{
                'id': self.kit.pk,
                'name': self.kit.name,
                'plate_sets': ['Set A'],
            }],
        )


class LibraryPrepBatchAuditLogModelTests(TestCase):
    def test_str_with_unknown_user(self):
        wf = WorkflowType.objects.create(workflowType="RNA PolyA")
        batch = LibraryPrepBatch.objects.create(workflowType=wf, datePrepped="2026-01-01")
        log = LibraryPrepBatchAuditLog.objects.create(
            batch=batch, action=LibraryPrepBatchAuditLog.ACTION_CREATED, detail="Batch created"
        )
        self.assertIn("Batch Created", str(log))
        self.assertIn("unknown", str(log))


class LibraryPrepSampleModelTests(TestCase):
    def setUp(self):
        self.wf = WorkflowType.objects.create(workflowType="RNA PolyA")
        self.batch = LibraryPrepBatch.objects.create(workflowType=self.wf, datePrepped="2026-01-01")

    def test_str_for_control_well(self):
        sample = LibraryPrepSample.objects.create(
            libPrepBatch=self.batch,
            is_control=True,
            control_type=LibraryControlType.POSITIVE,
            sampleQC=None,
            planned_well_position="H12",
        )
        self.assertEqual(str(sample), f"Positive Control @ H12 (Batch {self.batch.pk})")

    def test_str_falls_back_to_question_mark_when_no_well(self):
        sample = LibraryPrepSample.objects.create(
            libPrepBatch=self.batch,
            is_control=True,
            sampleQC=None,
        )
        self.assertEqual(str(sample), f"Control @ ? (Batch {self.batch.pk})")

    def test_missing_sample_qc_does_not_imply_control(self):
        sample = LibraryPrepSample.objects.create(
            libPrepBatch=self.batch,
            sampleQC=None,
        )
        self.assertFalse(sample.is_control)
        self.assertEqual(sample.display_name, "Unlinked sample")
        self.assertEqual(sample.workflow_status, "pending_prep")

    def test_default_prep_action_is_prep(self):
        sample = LibraryPrepSample.objects.create(libPrepBatch=self.batch)
        self.assertEqual(sample.prepAction, "prep")


class LibraryQCBatchModelTests(TestCase):
    def setUp(self):
        wf = WorkflowType.objects.create(workflowType="RNA PolyA")
        self.batch = LibraryPrepBatch.objects.create(workflowType=wf, datePrepped="2026-01-01")

    def test_str_uses_batch_name_when_set(self):
        qc_batch = LibraryQCBatch.objects.create(libPrepBatch=self.batch, batchName="QC-0001")
        self.assertEqual(str(qc_batch), "QC-0001")

    def test_str_falls_back_to_pk(self):
        qc_batch = LibraryQCBatch.objects.create(libPrepBatch=self.batch)
        self.assertEqual(str(qc_batch), f"LibQCBatch #{qc_batch.pk}")

    def test_one_qc_batch_per_prep_batch(self):
        LibraryQCBatch.objects.create(libPrepBatch=self.batch)
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                LibraryQCBatch.objects.create(libPrepBatch=self.batch)


class LibraryQCCalculationTests(TestCase):
    def setUp(self):
        self.wf = WorkflowType.objects.create(
            workflowType="RNA PolyA",
            min_nm_threshold=2.0,
            fragment_min_bp=200,
            fragment_max_bp=400,
            dimer_threshold_pct=5.0,
        )
        self.prep_batch = LibraryPrepBatch.objects.create(workflowType=self.wf, datePrepped="2026-01-01")
        self.prep_sample = LibraryPrepSample.objects.create(libPrepBatch=self.prep_batch)
        self.qc_batch = LibraryQCBatch.objects.create(libPrepBatch=self.prep_batch, gate_frag_min_bp= 200, gate_frag_max_bp = 400, gate_dimer_max_pct = 5.0)

    def test_calculate_nm_formula(self):
        qc = LibraryQC(
            libQCBatch=self.qc_batch, libPrepSample=self.prep_sample,
            qubit_ng_ul=10.0, fragmentSizesAvgBP=300.0,
        )
        expected = round((10.0 * 1_000_000) / (300.0 * 660), 2)
        self.assertEqual(qc.calculate_nm(), expected)

    def test_calculate_nm_qubit_only_uses_fixed_multiplier(self):
        self.wf.qc_method = QCMethod.QUBIT_ONLY
        self.wf.save()

        qc = LibraryQC(
            libQCBatch=self.qc_batch, libPrepSample=self.prep_sample,
            qubit_ng_ul=10.0, fragmentSizesAvgBP=None,
        )
        expected = round(10.0 * 3.36, 2)
        self.assertEqual(qc.calculate_nm(self.wf), expected)

    def test_calculate_nm_returns_none_without_inputs(self):
        qc = LibraryQC(libQCBatch=self.qc_batch, libPrepSample=self.prep_sample)
        self.assertIsNone(qc.calculate_nm())

    def test_status_pending_without_nm_inputs(self):
        qc = LibraryQC(libQCBatch=self.qc_batch, libPrepSample=self.prep_sample)
        self.assertEqual(qc.calculate_qc_status(self.wf), QCStatus.PENDING)

    def test_status_fail_below_min_nm_threshold(self):
        # Deliberately low qubit -> nM well under the 2.0 threshold.
        qc = LibraryQC(
            libQCBatch=self.qc_batch, libPrepSample=self.prep_sample,
            qubit_ng_ul=0.05, fragmentSizesAvgBP=300.0,
        )
        self.assertEqual(qc.calculate_qc_status(self.wf), QCStatus.FAIL)

    def test_status_fail_fragment_size_out_of_range(self):
        qc = LibraryQC(
            libQCBatch=self.qc_batch, libPrepSample=self.prep_sample,
            qubit_ng_ul=10.0, fragmentSizesAvgBP=800.0,  # outside 200-400 bp window
        )
        self.assertEqual(qc.calculate_qc_status(self.wf), QCStatus.FAIL)

    def test_status_fail_dimer_peak_over_threshold(self):
        qc = LibraryQC(
            libQCBatch=self.qc_batch, libPrepSample=self.prep_sample,
            qubit_ng_ul=10.0, fragmentSizesAvgBP=300.0, dimerPeak_pct=8.0,  # over 5.0 threshold
        )
        self.assertEqual(qc.calculate_qc_status(self.wf), QCStatus.FAIL)

    def test_status_pass(self):
        qc = LibraryQC(
            libQCBatch=self.qc_batch, libPrepSample=self.prep_sample,
            qubit_ng_ul=10.0, fragmentSizesAvgBP=300.0, dimerPeak_pct=1.0,
        )
        self.assertEqual(qc.calculate_qc_status(self.wf), QCStatus.PASS)

    def test_status_uses_default_min_nm_without_workflow_type(self):
        qc = LibraryQC(
            libQCBatch=self.qc_batch, libPrepSample=self.prep_sample,
            qubit_ng_ul=10.0, fragmentSizesAvgBP=300.0,
        )
        # No workflow_type passed -> falls back to the hardcoded 2.0 gate only.
        self.assertEqual(qc.calculate_qc_status(), QCStatus.PASS)

    def test_save_auto_computes_nm_when_not_set(self):
        qc = LibraryQC.objects.create(
            libQCBatch=self.qc_batch, libPrepSample=self.prep_sample,
            qubit_ng_ul=10.0, fragmentSizesAvgBP=300.0,
        )
        expected = round((10.0 * 1_000_000) / (300.0 * 660), 2)
        self.assertEqual(qc.nmCalculated, expected)

    def test_save_does_not_overwrite_explicit_nm(self):
        qc = LibraryQC.objects.create(
            libQCBatch=self.qc_batch, libPrepSample=self.prep_sample,
            qubit_ng_ul=10.0, fragmentSizesAvgBP=300.0, nmCalculated=99.9,
        )
        self.assertEqual(qc.nmCalculated, 99.9)

    def test_one_qc_result_per_prep_sample(self):
        LibraryQC.objects.create(libQCBatch=self.qc_batch, libPrepSample=self.prep_sample)
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                LibraryQC.objects.create(libQCBatch=self.qc_batch, libPrepSample=self.prep_sample)

    def test_str(self):
        qc = LibraryQC.objects.create(
            libQCBatch=self.qc_batch, libPrepSample=self.prep_sample, QCstatus=QCStatus.PASS
        )
        self.assertEqual(str(qc), f"LibQC #{qc.pk} – pass")


class LibraryPrepControlQCTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(
            username="control-qc-tech",
            password="test-password",
        )
        self.client.force_login(self.user)
        self.workflow = WorkflowType.objects.create(
            workflowType="RNA Control QC",
            qc_method=QCMethod.QUBIT_TAPESTATION,
        )
        location = Location.objects.create(
            locationName=Location.YETI,
            storageType=Location.FREEZER80C,
        )
        plate = Plate.objects.create(
            location=location,
            plate_name="Control-QC-Plate",
        )
        self.control_well = PlateWell.objects.create(
            plate=plate,
            well_position="A01",
            well_type="library",
        )
        self.batch = LibraryPrepBatch.objects.create(
            workflowType=self.workflow,
            plate=plate,
            datePrepped="2026-01-01",
            batch_name="Control-QC-0001",
        )
        self.control = LibraryPrepSample.objects.create(
            libPrepBatch=self.batch,
            is_control=True,
            control_type=LibraryControlType.NEGATIVE,
            plateWell=self.control_well,
        )

    def test_control_edit_records_library_qc_values(self):
        response = self.client.get(
            reverse("library-sample-edit", args=[self.control.pk])
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Negative Control")
        self.assertContains(response, 'name="qubit_ng_ul"')
        self.assertContains(response, 'name="fragmentSizesAvgBP"')

        response = self.client.post(
            reverse("library-sample-edit", args=[self.control.pk]),
            {
                "qubit_ng_ul": "10",
                "fragmentSizesAvgBP": "300",
                "dimerPeak_pct": "1",
                "region_pct": "90",
                "region_nm": "12",
            },
        )

        self.assertRedirects(
            response,
            reverse("libprep-detail", args=[self.batch.pk]),
            fetch_redirect_response=False,
        )
        qc = LibraryQC.objects.get(libPrepSample=self.control)
        self.assertEqual(qc.qubit_ng_ul, 10)
        self.assertEqual(qc.fragmentSizesAvgBP, 300)
        self.assertEqual(qc.dimerPeak_pct, 1)
        self.assertEqual(qc.region_pct, 90)
        self.assertEqual(qc.region_nm, 12)

        rows = _get_libraryqc_rows(self.batch)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["sample_name"], "Negative Control")
        self.assertEqual(rows[0]["qc"], qc)

    def test_import_records_library_qc_values_for_control(self):
        csv_file = SimpleUploadedFile(
            "control-qc.csv",
            b"Well,Qubit,Avg Lib Size,Dimer Peak %,Region %,Region nM\nA01,10,300,1,90,12\n",
            content_type="text/csv",
        )
        response = self.client.post(
            reverse("libprep-import-results", args=[self.batch.pk]),
            {"csv_file": csv_file},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["updated"], ["Negative Control (A01)"])
        qc = LibraryQC.objects.get(libPrepSample=self.control)
        self.assertEqual(qc.qubit_ng_ul, 10)
        self.assertEqual(qc.fragmentSizesAvgBP, 300)


class BatchCompositionValidationTests(TestCase):
    def setUp(self):
        self.workflow = SimpleNamespace(
            workflowType="RNA PolyA", sample_type="RNA", uses_controls=True
        )
        self.placement = {"A01": {"qcId": "1", "isControl": False}}
        self.sample_qc = SimpleNamespace(
            pk=1,
            sample=SimpleNamespace(sample_name="Sample 1", sample_type="RNA"),
        )

    @patch("library.views.SampleQC.objects.filter")
    def test_missing_controls_are_acknowledgable_warnings(self, mock_filter):
        mock_filter.return_value.select_related.return_value = [self.sample_qc]

        errors, warnings = _validate_batch_composition(self.placement, self.workflow)

        self.assertEqual(errors, [])
        self.assertEqual(len(warnings), 2)
        self.assertIn("requires a positive control", warnings[0])
        self.assertIn("requires a negative control", warnings[1])

    @patch("library.views.SampleQC.objects.filter")
    def test_sample_type_mismatch_remains_blocking_with_control_warnings(self, mock_filter):
        self.sample_qc.sample.sample_type = "DNA"
        mock_filter.return_value.select_related.return_value = [self.sample_qc]

        errors, warnings = _validate_batch_composition(self.placement, self.workflow)

        self.assertEqual(len(errors), 1)
        self.assertIn("expects RNA samples", errors[0])
        self.assertEqual(len(warnings), 2)