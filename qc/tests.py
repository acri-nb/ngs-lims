
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.urls import reverse
from django.test import TestCase
import json
from django.contrib.auth import get_user_model

from samples.models import Client, Case, SpecimenType, Specimen, Project, Sample
from .models import SampleQCBatch, BatchSample, BatchAuditLog, SampleQC

User = get_user_model()


class QCTestBase(TestCase):
    """Shared cross-app fixtures: a client, case, specimen, project, and one DNA + one RNA sample."""

    def setUp(self):
        self.user = User.objects.create_user(username="tech", password="x")
        self.client_obj = Client.objects.create(client_name="Acme Labs", organisation_name="Acme Corp")
        self.case = Case.objects.create(client=self.client_obj, case_name="MCF10A")
        self.specimen_type = SpecimenType.objects.create(specimen_type="Blood")
        self.specimen = Specimen.objects.create(case=self.case, specimen_type=self.specimen_type)
        self.project = Project.objects.create(
            client=self.client_obj, project_name="ACME2024", sequencing_type="WGS"
        )
        self.dna_sample = Sample.objects.create(
            specimen=self.specimen, project=self.project, sample_type=Sample.DNA
        )
        self.rna_sample = Sample.objects.create(
            specimen=self.specimen, project=self.project, sample_type=Sample.RNA
        )

    def make_batch(self, **kwargs):
        fields = {"date_batched": "2026-01-01", "created_by": self.user}
        fields.update(kwargs)
        batch = SampleQCBatch.objects.create(**fields)
        batch.projects.add(self.project)
        return batch


class SampleQCBatchModelTests(QCTestBase):
    def test_batch_name_auto_generated_on_save(self):
        batch = self.make_batch()
        expected_hex = format(batch.id, "04X")
        self.assertEqual(batch.batch_name, f"SampleQC-{expected_hex}")

    def test_batch_name_uses_single_project_name(self):
        batch = self.make_batch()
        self.assertEqual(
            batch.generate_batch_name([self.project.project_name]),
            f"ACME2024-SampleQC-{format(batch.id, '04X')}",
        )

    def test_multi_project_batch_name_requires_custom_name(self):
        batch = self.make_batch()
        with self.assertRaises(ValidationError):
            batch.generate_batch_name(["ACME2024", "OtherProject"])

    def test_multi_project_batch_name_uses_custom_name(self):
        batch = self.make_batch()
        self.assertEqual(
            batch.generate_batch_name(
                ["ACME2024", "OtherProject"],
                user_provided_name="CombinedRun",
            ),
            f"CombinedRun-SampleQC-{format(batch.id, '04X')}",
        )

    def test_batch_name_not_regenerated_if_already_set(self):
        batch = self.make_batch(batch_name="CUSTOM-NAME")
        self.assertEqual(batch.batch_name, "CUSTOM-NAME")

    def test_str_returns_batch_name(self):
        batch = self.make_batch()
        self.assertEqual(str(batch), batch.batch_name)

    def test_sample_count_property(self):
        batch = self.make_batch()
        self.assertEqual(batch.sample_count, 0)
        BatchSample.objects.create(batch=batch, sample=self.dna_sample)
        BatchSample.objects.create(batch=batch, sample=self.rna_sample)
        self.assertEqual(batch.sample_count, 2)


class BatchSampleModelTests(QCTestBase):
    def setUp(self):
        super().setUp()
        self.batch = self.make_batch()

    def test_str(self):
        bs = BatchSample.objects.create(batch=self.batch, sample=self.dna_sample)
        self.assertEqual(str(bs), f"{self.dna_sample} in {self.batch}")

    def test_sample_cannot_appear_twice_in_same_batch(self):
        BatchSample.objects.create(batch=self.batch, sample=self.dna_sample)
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                BatchSample.objects.create(batch=self.batch, sample=self.dna_sample)

    def test_same_sample_allowed_in_different_batches(self):
        other_batch = self.make_batch(date_batched="2026-01-02")
        BatchSample.objects.create(batch=self.batch, sample=self.dna_sample)
        # Should not raise — uniqueness is scoped per batch.
        BatchSample.objects.create(batch=other_batch, sample=self.dna_sample)


class BatchAuditLogModelTests(QCTestBase):
    def test_str_and_defaults(self):
        log = BatchAuditLog.objects.create(
            action=BatchAuditLog.ACTION_CREATE,
            performed_by=self.user,
        )
        log.projects.add(self.project)
        self.assertEqual(log.diff_json, {})
        self.assertIn("Batch created", str(log))
        self.assertIn(str(self.project), str(log))

    def test_batch_nullable_on_delete_set_null(self):
        batch = self.make_batch()
        log = BatchAuditLog.objects.create(
            batch=batch, action=BatchAuditLog.ACTION_SAVE, performed_by=self.user
        )
        log.projects.add(self.project)
        batch.delete()
        log.refresh_from_db()
        self.assertIsNone(log.batch)


class QCMultiProjectAssignmentViewTests(QCTestBase):
    def setUp(self):
        super().setUp()
        self.client.force_login(self.user)
        self.other_project = Project.objects.create(
            client=self.client_obj,
            project_name="ACME2025",
            sequencing_type="RNA-Seq",
        )
        self.other_sample = Sample.objects.create(
            specimen=self.specimen,
            project=self.other_project,
            sample_type=Sample.RNA,
        )

    def post_json(self, url_name, payload, *args):
        return self.client.post(
            reverse(url_name, args=args),
            data=json.dumps(payload),
            content_type="application/json",
        )

    def test_assign_entry_opens_empty_board(self):
        response = self.client.get(reverse('qc-project-list'))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['project_ids'], [])
        self.assertEqual(response.context['batch_list'], [])

    def test_board_lists_samples_from_each_selected_project(self):
        response = self.client.get(
            reverse('qc-batch-board'),
            {'project_ids': [self.project.pk, self.other_project.pk]},
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, self.dna_sample.sample_name)
        self.assertContains(response, self.other_sample.sample_name)
        self.assertContains(response, self.project.project_name)
        self.assertContains(response, self.other_project.project_name)

    def test_board_offers_project_filter_search_all_and_batch_search(self):
        response = self.client.get(reverse('qc-batch-board'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'id="poolProjectToggle"')
        self.assertContains(response, 'id="poolProjectSearch"')
        self.assertContains(response, 'type="checkbox"')
        self.assertContains(response, 'id="searchAllProjects"')
        self.assertContains(response, 'id="batchSearch"')

    def test_board_preselects_batch_and_its_sample_projects(self):
        batch = self.make_batch()
        BatchSample.objects.create(batch=batch, sample=self.dna_sample)
        BatchSample.objects.create(batch=batch, sample=self.other_sample)

        response = self.client.get(
            reverse('qc-batch-board'),
            {'batch_ids': batch.pk},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            {project.pk for project in response.context['projects']},
            {self.project.pk, self.other_project.pk},
        )
        self.assertEqual(
            [row['batch'].pk for row in response.context['batch_list']],
            [batch.pk],
        )
        self.assertRegex(
            response.content.decode(),
            rf'value="{self.other_project.pk}"\s+checked',
        )
        self.assertEqual(
            set(response.context['batch_list'][0]['sample_ids']),
            {self.dna_sample.pk, self.other_sample.pk},
        )

    def test_batch_sample_order_follows_membership_addition_order(self):
        batch = self.make_batch()
        BatchSample.objects.create(batch=batch, sample=self.other_sample)
        BatchSample.objects.create(batch=batch, sample=self.dna_sample)
        BatchSample.objects.create(batch=batch, sample=self.rna_sample)

        response = self.client.get(
            reverse('qc-batch-board'),
            {'batch_ids': batch.pk},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.context['batch_list'][0]['sample_ids'],
            [self.other_sample.pk, self.dna_sample.pk, self.rna_sample.pk],
        )

    def test_project_sample_lookup_returns_only_unassigned_selected_project_samples(self):
        response = self.client.get(
            reverse('qc-board-samples'),
            {'project_ids': [self.project.pk]},
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            {sample['id'] for sample in response.json()['samples']},
            {self.dna_sample.pk, self.rna_sample.pk},
        )

    def test_search_all_projects_finds_unassigned_samples_outside_project_filter(self):
        Sample.objects.create(
            specimen=self.specimen,
            project=self.other_project,
            sample_type=Sample.RNA,
        )
        batch = self.make_batch()
        BatchSample.objects.create(batch=batch, sample=self.other_sample)

        response = self.client.get(
            reverse('qc-board-samples'),
            {
                'project_ids': [self.project.pk],
                'search_all': 'true',
                'q': self.other_project.project_name,
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()['samples']), 1)
        self.assertEqual(
            response.json()['samples'][0]['projectId'],
            self.other_project.pk,
        )

    def test_batch_search_finds_batches_independent_of_selected_projects(self):
        batch = self.make_batch(batch_name='Searchable-Run')
        batch.projects.set([self.other_project])

        response = self.client.get(
            reverse('qc-batch-search'),
            {'q': 'Searchable'},
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            [row['id'] for row in response.json()['batches']],
            [batch.pk],
        )

    def test_batch_search_without_query_returns_twenty_most_recent_batches(self):
        batches = [
            self.make_batch(
                batch_name=f'Recent-{day}',
                date_batched=f'2026-01-{day:02d}',
            )
            for day in range(1, 22)
        ]

        response = self.client.get(reverse('qc-batch-search'))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            [batch['id'] for batch in response.json()['batches']],
            [batch.pk for batch in reversed(batches[1:])],
        )

    def test_batch_detail_edit_assignments_link_includes_batch_id(self):
        batch = self.make_batch()
        BatchSample.objects.create(batch=batch, sample=self.dna_sample)

        response = self.client.get(reverse('qc-batch-detail', args=[batch.pk]))

        self.assertEqual(response.status_code, 200)
        self.assertContains(
            response,
            f'{reverse("qc-batch-board")}?batch_ids={batch.pk}',
        )

    def test_diff_requires_a_custom_name_for_new_multi_project_batch(self):
        response = self.post_json('qc-diff-preview', {
            'projectIds': [self.project.pk, self.other_project.pk],
            'batches': [{
                'id': None,
                'date': '2026-01-01',
                'sampleIds': [self.dna_sample.pk, self.other_sample.pk],
                'name': '',
            }],
        })
        self.assertEqual(response.status_code, 400)
        self.assertIn('multiple projects', response.json()['error'])

    def test_save_creates_multi_project_batch_with_custom_name_and_suffix(self):
        response = self.post_json('qc-save-board', {
            'projectIds': [self.project.pk, self.other_project.pk],
            'batches': [{
                'id': None,
                'date': '2026-01-01',
                'sampleIds': [self.dna_sample.pk, self.other_sample.pk],
                'name': 'Combined Run',
            }],
            'notes': '',
        })
        self.assertEqual(response.status_code, 200, response.content)
        batch = SampleQCBatch.objects.get()
        self.assertTrue(batch.batch_name.startswith('Combined Run-SampleQC-'))
        self.assertEqual(
            set(batch.projects.values_list('pk', flat=True)),
            {self.project.pk, self.other_project.pk},
        )
        self.assertEqual(batch.sample_count, 2)

    def test_search_all_save_derives_batch_and_audit_projects_from_placed_samples(self):
        response = self.post_json('qc-save-board', {
            'projectIds': [self.project.pk],
            'searchAll': True,
            'batches': [{
                'id': None,
                'date': '2026-01-01',
                'sampleIds': [self.dna_sample.pk, self.other_sample.pk],
                'name': 'Cross Project',
            }],
            'notes': '',
        })

        self.assertEqual(response.status_code, 200, response.content)
        batch = SampleQCBatch.objects.get()
        self.assertEqual(
            set(batch.projects.values_list('pk', flat=True)),
            {self.project.pk, self.other_project.pk},
        )
        audit_log = BatchAuditLog.objects.get(action=BatchAuditLog.ACTION_SAVE)
        self.assertEqual(
            set(audit_log.projects.values_list('pk', flat=True)),
            {self.project.pk, self.other_project.pk},
        )

    def test_save_uses_project_ids_from_query_when_payload_has_none(self):
        response = self.client.post(
            f"{reverse('qc-save-board')}?project_ids={self.project.pk}",
            data=json.dumps({
                'batches': [{
                    'id': None,
                    'date': '2026-01-01',
                    'sampleIds': [self.dna_sample.pk],
                    'name': '',
                }],
                'notes': '',
            }),
            content_type='application/json',
        )
        self.assertEqual(response.status_code, 200, response.content)
        batch = SampleQCBatch.objects.get()
        self.assertTrue(batch.batch_name.startswith('ACME2024-SampleQC-'))

    def test_batch_with_samples_from_one_of_multiple_selected_projects_uses_project_name(self):
        response = self.post_json('qc-save-board', {
            'projectIds': [self.project.pk, self.other_project.pk],
            'batches': [{
                'id': None,
                'date': '2026-01-01',
                'sampleIds': [self.dna_sample.pk],
                'name': '',
            }],
            'notes': '',
        })
        self.assertEqual(response.status_code, 200, response.content)
        batch = SampleQCBatch.objects.get()
        self.assertTrue(batch.batch_name.startswith('ACME2024-SampleQC-'))
        self.assertEqual(
            list(batch.projects.values_list('pk', flat=True)),
            [self.project.pk],
        )

    def test_editing_selected_batch_can_reconcile_all_project_members(self):
        batch = self.make_batch(batch_name='Combined-SampleQC-0001')
        batch.projects.add(self.other_project)
        BatchSample.objects.create(batch=batch, sample=self.dna_sample)
        BatchSample.objects.create(batch=batch, sample=self.other_sample)

        response = self.post_json('qc-save-board', {
            'projectIds': [self.project.pk],
            'batches': [{
                'id': batch.pk,
                'date': '2026-01-01',
                'sampleIds': [self.other_sample.pk],
            }],
            'notes': '',
        })

        self.assertEqual(response.status_code, 200, response.content)
        batch.refresh_from_db()
        self.assertFalse(BatchSample.objects.filter(batch=batch, sample=self.dna_sample).exists())
        self.assertTrue(BatchSample.objects.filter(batch=batch, sample=self.other_sample).exists())
        self.assertEqual(
            list(batch.projects.values_list('pk', flat=True)),
            [self.other_project.pk],
        )

    def test_deselecting_batch_from_board_does_not_change_it(self):
        batch = self.make_batch(batch_name='Combined-SampleQC-0001')
        batch.projects.add(self.other_project)
        BatchSample.objects.create(batch=batch, sample=self.dna_sample)
        BatchSample.objects.create(batch=batch, sample=self.other_sample)

        response = self.post_json('qc-save-board', {
            'projectIds': [self.project.pk],
            'selectedBatchIds': [],
            'batches': [],
            'notes': '',
        })

        self.assertEqual(response.status_code, 200, response.content)
        batch.refresh_from_db()
        self.assertEqual(batch.sample_count, 2)
        self.assertEqual(
            set(batch.projects.values_list('pk', flat=True)),
            {self.project.pk, self.other_project.pk},
        )

    def test_saving_existing_batch_with_multiple_selected_projects(self):
        batch = self.make_batch(batch_name='Combined-SampleQC-0001')
        batch.projects.add(self.other_project)
        BatchSample.objects.create(batch=batch, sample=self.dna_sample)
        BatchSample.objects.create(batch=batch, sample=self.other_sample)

        response = self.post_json('qc-save-board', {
            'projectIds': [self.project.pk, self.other_project.pk],
            'batches': [{
                'id': batch.pk,
                'date': '2026-01-01',
                'sampleIds': [self.dna_sample.pk, self.other_sample.pk],
            }],
            'notes': '',
        })

        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(batch.batch_samples.count(), 2)

    def test_save_allows_selected_batch_with_members_from_other_projects(self):
        batch = SampleQCBatch.objects.create(
            date_batched='2026-01-01',
            created_by=self.user,
            batch_name='Other-SampleQC-0001',
        )
        batch.projects.add(self.other_project)
        response = self.post_json('qc-save-board', {
            'projectIds': [self.project.pk],
            'selectedBatchIds': [batch.pk],
            'batches': [{
                'id': batch.pk,
                'date': '2026-01-01',
                'sampleIds': [self.dna_sample.pk],
            }],
        })
        self.assertEqual(response.status_code, 200, response.content)
        self.assertTrue(
            BatchSample.objects.filter(batch=batch, sample=self.dna_sample).exists()
        )
        batch.refresh_from_db()
        self.assertEqual(
            list(batch.projects.values_list('pk', flat=True)),
            [self.project.pk],
        )

    def test_explicit_delete_removes_selected_batch_and_memberships(self):
        batch = self.make_batch()
        BatchSample.objects.create(batch=batch, sample=self.dna_sample)

        response = self.post_json('qc-save-board', {
            'projectIds': [self.project.pk],
            'selectedBatchIds': [batch.pk],
            'deleteBatchIds': [batch.pk],
            'batches': [],
        })

        self.assertEqual(response.status_code, 200, response.content)
        self.assertFalse(SampleQCBatch.objects.filter(pk=batch.pk).exists())
        self.assertFalse(BatchSample.objects.filter(batch=batch).exists())

    def test_explicit_delete_rejects_batch_with_completed_qc(self):
        batch = self.make_batch()
        BatchSample.objects.create(batch=batch, sample=self.dna_sample)
        qc = SampleQC(
            sample=self.dna_sample,
            batch=batch,
            edited_by=self.user,
        )
        qc.save(skip_validation=True)
        SampleQC.objects.filter(pk=qc.pk).update(qc_status=SampleQC.PASS)

        response = self.post_json('qc-save-board', {
            'projectIds': [self.project.pk],
            'selectedBatchIds': [batch.pk],
            'deleteBatchIds': [batch.pk],
            'batches': [],
        })

        self.assertEqual(response.status_code, 400)
        self.assertTrue(SampleQCBatch.objects.filter(pk=batch.pk).exists())


class SampleQCValidationTests(QCTestBase):
    """clean() enforcement of which fields are allowed per sample_type."""

    def test_qubit_nm_required(self):
        qc = SampleQC(sample=self.dna_sample, batch=self._make_batch(), edited_by=self.user)
        with self.assertRaises(ValidationError):
            qc.clean()

    def test_qubit_nm_must_be_positive(self):
        qc = SampleQC(
            sample=self.dna_sample, batch=self._make_batch(), edited_by=self.user, qubit_nm=-1
        )
        with self.assertRaises(ValidationError):
            qc.clean()

    def test_dna_sample_rejects_rna_fields(self):
        qc = SampleQC(
            sample=self.dna_sample,
            batch=self._make_batch(),
            edited_by=self.user,
            qubit_nm=5.0,
            rin=7.0,
        )
        with self.assertRaises(ValidationError):
            qc.clean()

    def test_rna_sample_rejects_dna_fields(self):
        qc = SampleQC(
            sample=self.rna_sample,
            batch=self._make_batch(),
            edited_by=self.user,
            qubit_nm=5.0,
            nanodrop_260_280=1.8,
        )
        with self.assertRaises(ValidationError):
            qc.clean()

    def test_dna_sample_with_only_dna_fields_is_valid(self):
        qc = SampleQC(
            sample=self.dna_sample,
            batch=self._make_batch(),
            edited_by=self.user,
            qubit_nm=5.0,
            nanodrop_260_280=1.8,
            nanodrop_260_230=1.75,
        )
        qc.clean()  # should not raise

    def _make_batch(self):
        return self.make_batch()


class SampleQCStatusCalculationTests(QCTestBase):
    def setUp(self):
        super().setUp()
        self.batch = self.make_batch()

    # ---- DNA branch ----

    def test_dna_pending_when_values_missing(self):
        qc = SampleQC(sample=self.dna_sample, batch=self.batch, edited_by=self.user, qubit_nm=None)
        self.assertEqual(qc.calculate_qc_status(), SampleQC.PENDING)

    def test_dna_pass(self):
        # qubit_total = qubit_nm * 100 must exceed 100 -> qubit_nm > 1
        qc = SampleQC(
            sample=self.dna_sample,
            batch=self.batch,
            edited_by=self.user,
            qubit_nm=2.0,
            nanodrop_260_280=1.85,
            nanodrop_260_230=1.75,
        )
        self.assertEqual(qc.calculate_qc_status(), SampleQC.PASS)

    def test_dna_caution(self):
        qc = SampleQC(
            sample=self.dna_sample,
            batch=self.batch,
            edited_by=self.user,
            qubit_nm=2.0,
            nanodrop_260_280=1.5,   # fails the >1.79 pass gate
            nanodrop_260_230=1.5,   # but clears the >1.4 caution gate
        )
        self.assertEqual(qc.calculate_qc_status(), SampleQC.CAUTION)

    def test_dna_fail(self):
        qc = SampleQC(
            sample=self.dna_sample,
            batch=self.batch,
            edited_by=self.user,
            qubit_nm=0.1,
            nanodrop_260_280=1.0,
            nanodrop_260_230=1.0,
        )
        self.assertEqual(qc.calculate_qc_status(), SampleQC.FAIL)

    # ---- RNA branch ----

    def test_rna_pending_when_qubit_missing(self):
        qc = SampleQC(sample=self.rna_sample, batch=self.batch, edited_by=self.user, qubit_nm=None)
        self.assertEqual(qc.calculate_qc_status(), SampleQC.PENDING)

    def test_rna_fail_when_rin_and_dv200_missing(self):
        qc = SampleQC(sample=self.rna_sample, batch=self.batch, edited_by=self.user, qubit_nm=5.0)
        self.assertEqual(qc.calculate_qc_status(), SampleQC.FAIL)

    def test_rna_pass_via_rin(self):
        # qubit_total = qubit_nm * 40 must exceed 100 -> qubit_nm > 2.5
        qc = SampleQC(
            sample=self.rna_sample, batch=self.batch, edited_by=self.user, qubit_nm=5.0, rin=6.0
        )
        self.assertEqual(qc.calculate_qc_status(), SampleQC.PASS)

    def test_rna_pass_via_dv200(self):
        qc = SampleQC(
            sample=self.rna_sample, batch=self.batch, edited_by=self.user, qubit_nm=5.0, dv200=65.0
        )
        self.assertEqual(qc.calculate_qc_status(), SampleQC.PASS)

    def test_rna_caution(self):
        qc = SampleQC(
            sample=self.rna_sample,
            batch=self.batch,
            edited_by=self.user,
            qubit_nm=5.0,
            rin=3.0,
            dv200=45.0,
        )
        self.assertEqual(qc.calculate_qc_status(), SampleQC.CAUTION)

    def test_rna_fail(self):
        qc = SampleQC(
            sample=self.rna_sample,
            batch=self.batch,
            edited_by=self.user,
            qubit_nm=5.0,
            rin=1.0,
            dv200=10.0,
        )
        self.assertEqual(qc.calculate_qc_status(), SampleQC.FAIL)


class SampleQCSaveBehaviorTests(QCTestBase):
    def setUp(self):
        super().setUp()
        self.batch = self.make_batch()
        self.client.force_login(self.user)

    def test_sample_qc_detail_loads_with_multi_project_batch_relation(self):
        qc = SampleQC(
            sample=self.rna_sample,
            batch=self.batch,
            edited_by=self.user,
            qc_status=SampleQC.PENDING,
        )
        qc.save(skip_validation=True)

        response = self.client.get(reverse('qc-detail', args=[qc.pk]))

        self.assertEqual(response.status_code, 200)

    def test_save_runs_full_clean_and_sets_status(self):
        qc = SampleQC(
            sample=self.dna_sample,
            batch=self.batch,
            edited_by=self.user,
            qubit_nm=2.0,
            nanodrop_260_280=1.85,
            nanodrop_260_230=1.75,
        )
        qc.save()
        self.assertEqual(qc.qc_status, SampleQC.PASS)

    def test_save_without_skip_validation_raises_on_missing_qubit(self):
        qc = SampleQC(sample=self.dna_sample, batch=self.batch, edited_by=self.user)
        with self.assertRaises(ValidationError):
            qc.save()

    def test_skip_validation_bypasses_full_clean(self):
        # Used by the batch board to create a blank PENDING stub.
        qc = SampleQC(sample=self.rna_sample, batch=self.batch, edited_by=self.user)
        qc.save(skip_validation=True)  # should not raise
        self.assertEqual(qc.qc_status, SampleQC.PENDING)

    def test_str(self):
        qc = SampleQC.objects.create(
            sample=self.rna_sample,
            batch=self.batch,
            edited_by=self.user,
            qubit_nm=5.0,
            rin=6.0,
        )
        self.assertEqual(str(qc), f"QC {self.rna_sample}(Pass)")