import json
from io import BytesIO
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from openpyxl import load_workbook

from locations.models import Plate, PlateFormat, WellType
from qc.models import SampleQC, SampleQCBatch
from samples.models import Case, Client, Project, Sample, Specimen, SpecimenType

from .dilution_sheets import (
    SHEET_DEFINITIONS,
    calculate_row,
    header_groups,
    setting_defaults,
)
from .models import (
    DilutionSheet,
    DilutionSheetBatch,
    DilutionSheetSample,
    IndexKit,
    LibraryIndex,
    LibraryPrepBatch,
    LibraryPrepSample,
    WorkflowType,
)


class DilutionSheetCalculationTests(TestCase):
    def test_iseq_row_calculations_and_defaults(self):
        definition = SHEET_DEFINITIONS["iseq-v1"]
        settings = setting_defaults(definition)
        values = calculate_row(
            definition,
            settings,
            {"qubit_nm": 10},
            {},
        )
        self.assertEqual(values["library_ul"], 15)
        self.assertEqual(values["pool_each_sample"], 2)
        self.assertNotIn("pool_each_ul", values)
        self.assertEqual(values["tris_ul"], 45)
        self.assertEqual(values["pool_tris_ul"], 212.22)
        self.assertEqual(values["phix_loading_pct"], 1)
        self.assertEqual(values["library_loading_pct"], 99)

    def test_novaseq_calculations_recalculate_with_settings(self):
        definition = SHEET_DEFINITIONS["novaseq-v1"]
        settings = setting_defaults(definition)
        settings["pool_dilution_nm"] = 0.5
        values = calculate_row(definition, settings, {}, {})
        self.assertEqual(values["library_tris_ul"], 50)
        self.assertEqual(values["phix_loading_ul"], 3)
        self.assertEqual(values["library_loading_ul"], 117)

    def test_novaseq_definition_includes_blank_pool_each_sample_input(self):
        definition = SHEET_DEFINITIONS["novaseq-v1"]
        column = next(
            column
            for column in definition["sections"][1]["columns"]
            if column["key"] == "pool_each_sample"
        )
        self.assertEqual(column["label"], "Pool each sample")
        self.assertTrue(column["editable"])
        self.assertNotIn("default", column)

    def test_legacy_pool_each_sample_value_uses_renamed_key(self):
        values = calculate_row(
            SHEET_DEFINITIONS["iseq-v1"],
            setting_defaults(SHEET_DEFINITIONS["iseq-v1"]),
            {},
            {"pool_each_ul": 3},
        )
        self.assertEqual(values["pool_each_sample"], 3)
        self.assertNotIn("pool_each_ul", values)

    def test_dynamic_nested_header_uses_current_settings(self):
        definition = SHEET_DEFINITIONS["iseq-v1"]
        settings = setting_defaults(definition)
        settings["library_dilution_nm"] = 3.25
        headers = header_groups(definition, settings)
        library_group = headers[1]
        self.assertEqual(
            library_group["columns"][1]["label"],
            "Dilution to 3.25 nM",
        )

    def test_missing_qubit_or_invalid_target_returns_blank_calculation(self):
        definition = SHEET_DEFINITIONS["iseq-v1"]
        settings = setting_defaults(definition)
        settings["library_dilution_nm"] = 0
        values = calculate_row(definition, settings, {"qubit_nm": None}, {})
        self.assertIsNone(values["tris_ul"])


class DilutionSheetViewsTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(
            username="dilution-tech",
            password="test-password",
        )
        self.client.force_login(self.user)
        self.client_record = Client.objects.create(
            client_name="Dilution Lab",
            organisation_name="Research",
        )
        self.project = Project.objects.create(
            client=self.client_record,
            project_name="Dilution Project",
            sequencing_type="RNA-Seq",
        )
        self.case = Case.objects.create(client=self.client_record, case_name="Case A")
        self.specimen_type = SpecimenType.objects.create(specimen_type="Blood")
        self.specimen = Specimen.objects.create(
            case=self.case,
            specimen_type=self.specimen_type,
        )
        self.workflow = WorkflowType.objects.create(
            workflowType="RNA Dilution Test",
            sample_type="RNA",
        )
        self.qc_batch = SampleQCBatch.objects.create(
            batch_name="QC-DIL-0001",
            date_batched="2026-01-01",
            created_by=self.user,
        )
        self.index_kit = IndexKit.objects.create(name="ILLMN-DNA-RNA-V2")
        self.sheet, _ = DilutionSheet.objects.update_or_create(
            key="iseq-v1",
            defaults={
                "name": "iSeq Dilution",
            },
        )
        self.index_a01 = LibraryIndex.objects.create(
            indexKit=self.index_kit,
            plateSet="Set A",
            well="A01",
            udi_number="UDI-001",
            i7Sequence="ACGT",
            i5Sequence="TGCA",
        )
        self.index_a02 = LibraryIndex.objects.create(
            indexKit=self.index_kit,
            plateSet="Set A",
            well="A02",
            udi_number="UDI-002",
            i7Sequence="GCTA",
            i5Sequence="ATCG",
        )
        self.samples = []
        for index, library_index in enumerate((self.index_a01, self.index_a02), start=1):
            source_sample = Sample.objects.create(
                specimen=self.specimen,
                project=self.project,
                sample_type=Sample.RNA,
            )
            sample_qc = SampleQC(
                sample=source_sample,
                batch=self.qc_batch,
                edited_by=self.user,
                qc_status=SampleQC.PASS,
            )
            sample_qc.save(skip_validation=True)
            prep_batch = LibraryPrepBatch.objects.create(
                workflowType=self.workflow,
                datePrepped="2026-01-01",
                batch_name=f"Prep-{index}",
            )
            prep_batch.projects.add(self.project)
            prep_sample = LibraryPrepSample.objects.create(
                libPrepBatch=prep_batch,
                sampleQC=sample_qc,
                planned_well_position=f"A0{index}",
                libraryIndex=library_index,
            )
            self.samples.append((prep_batch, prep_sample, source_sample))

    def _create_post_data(self, batches=None):
        batches = batches or [item[0] for item in self.samples]
        return {
            "name": "Test iSeq Dilution",
            "sheet_id": str(self.sheet.pk),
            "date": "2026-10-30",
            "source_batch_ids": [str(batch.pk) for batch in batches],
        }

    def test_create_page_renders_batch_form(self):
        self.assertEqual(reverse("dilution-sheet-list"), "/library/dilution-sheets/")
        self.assertEqual(reverse("dilution-sheet-create"), "/library/dilution-sheet/create")
        response = self.client.get(reverse("dilution-sheet-create"))
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, "Default Plate Set")
        self.assertContains(response, "Index Set")
        self.assertContains(response, self.index_kit.name)
        self.assertNotContains(response, "Batch Type")
        self.assertContains(response, "Source Library Prep batches")

    def test_create_allows_overlapping_source_locations(self):
        second_prep_batch, second_prep_sample, _ = self.samples[1]
        second_prep_sample.libraryIndex = self.index_a01
        second_prep_sample.save(update_fields=["libraryIndex"])
        response = self.client.post(
            reverse("dilution-sheet-create"),
            self._create_post_data(),
        )
        batch = DilutionSheetBatch.objects.get()
        self.assertRedirects(
            response,
            reverse("dilution-sheet-details", args=[batch.pk]),
            fetch_redirect_response=False,
        )
        self.assertEqual(batch.sheet_samples.count(), 2)

    def test_create_builds_an_unlocated_96_well_inventory_plate(self):
        response = self.client.post(
            reverse("dilution-sheet-create"),
            self._create_post_data(),
        )
        batch = DilutionSheetBatch.objects.get()
        self.assertEqual(response.status_code, 302)
        self.assertIsNotNone(batch.plate_id)
        self.assertEqual(batch.plate.plate_format, PlateFormat.F_96)
        self.assertIsNone(batch.plate.location_id)
        self.assertIsNone(batch.plate.rack_id)
        self.assertEqual(batch.plate.wells.count(), 96)
        inventory = self.client.get(reverse("rack-home"))
        self.assertContains(inventory, batch.plate.plate_name)
        self.assertContains(inventory, "Assign to rack")
        plate_detail = self.client.get(
            reverse("plate-detail", args=[batch.plate.pk])
        )
        self.assertContains(plate_detail, batch.name)

    def test_plate_layout_print_uses_dedicated_template_for_source_and_dilution_plates(self):
        source_batch, prep_sample, _ = self.samples[0]
        self.client.post(
            reverse("dilution-sheet-create"),
            self._create_post_data([source_batch]),
        )
        batch = DilutionSheetBatch.objects.get()
        self.client.post(
            reverse("dilution-sheet-assign-plate", args=[batch.pk]),
            data=json.dumps({
                "source_batch_id": source_batch.pk,
                "sample_ids": [prep_sample.pk],
                "dilution_plate_well": "A01",
            }),
            content_type="application/json",
        )

        source_print = self.client.get(reverse(
            "dilution-sheet-plate-print",
            args=[batch.pk, "source", source_batch.pk],
        ))
        self.assertEqual(source_print.status_code, 200)
        self.assertTemplateUsed(source_print, "library/dilution_plate_layout_print.html")
        self.assertEqual(
            source_print.context["plate_grid"][0]["cells"][0]["well"].display_name,
            prep_sample.display_name,
        )
        self.assertContains(source_print, "dilution_plate_print.css")

        dilution_print = self.client.get(reverse(
            "dilution-sheet-plate-print",
            args=[batch.pk, "dilution", batch.plate_id],
        ))
        self.assertEqual(dilution_print.status_code, 200)
        self.assertEqual(
            dilution_print.context["plate_grid"][0]["cells"][0]["well"]["row"]
            .library_prep_sample.display_name,
            prep_sample.display_name,
        )

        mismatched_plate = self.client.get(reverse(
            "dilution-sheet-plate-print",
            args=[batch.pk, "dilution", source_batch.plate_id or 999999],
        ))
        self.assertEqual(mismatched_plate.status_code, 404)

    def test_assign_plate_preserves_source_well_offsets(self):
        source_batch, first_prep_sample, _ = self.samples[0]
        second_prep_sample = LibraryPrepSample.objects.create(
            libPrepBatch=source_batch,
            sampleQC=self.samples[1][1].sampleQC,
            planned_well_position="A03",
            libraryIndex=self.index_a02,
        )
        self.client.post(
            reverse("dilution-sheet-create"),
            self._create_post_data([source_batch]),
        )
        batch = DilutionSheetBatch.objects.get()
        response = self.client.post(
            reverse("dilution-sheet-assign-plate", args=[batch.pk]),
            data=json.dumps({
                "source_batch_id": source_batch.pk,
                "sample_ids": [first_prep_sample.pk, second_prep_sample.pk],
                "dilution_plate_well": "D04",
            }),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.json()["assignments"],
            {
                str(first_prep_sample.pk): "D04",
                str(second_prep_sample.pk): "D06",
            },
        )
        first_row = batch.sheet_samples.get(library_prep_sample=first_prep_sample)
        second_row = batch.sheet_samples.get(library_prep_sample=second_prep_sample)
        self.assertEqual(first_row.dilution_plate_well.well_position, "D04")
        self.assertEqual(second_row.dilution_plate_well.well_position, "D06")
        self.assertEqual(
            first_row.dilution_plate_well.well_type,
            WellType.DILUTION,
        )
        self.assertEqual(
            first_row.dilution_plate_well.sample_id,
            first_prep_sample.sampleQC.sample_id,
        )
        well_detail = self.client.get(
            reverse("well-detail", args=[first_row.dilution_plate_well_id])
        )
        self.assertEqual(well_detail.status_code, 200)
        self.assertContains(well_detail, "Dilution Sample")
        self.assertContains(well_detail, "RNA")
        self.assertContains(well_detail, batch.name)

    def test_assign_plate_rejects_an_occupied_dilution_plate_well(self):
        first_batch, first_sample, _ = self.samples[0]
        second_batch, second_sample, _ = self.samples[1]
        self.client.post(
            reverse("dilution-sheet-create"),
            self._create_post_data(),
        )
        batch = DilutionSheetBatch.objects.get()
        assign_url = reverse("dilution-sheet-assign-plate", args=[batch.pk])
        first_response = self.client.post(
            assign_url,
            data=json.dumps({
                "source_batch_id": first_batch.pk,
                "sample_ids": [first_sample.pk],
                "dilution_plate_well": "A01",
            }),
            content_type="application/json",
        )
        self.assertEqual(first_response.status_code, 200)
        conflict_response = self.client.post(
            assign_url,
            data=json.dumps({
                "source_batch_id": second_batch.pk,
                "sample_ids": [second_sample.pk],
                "dilution_plate_well": "A01",
            }),
            content_type="application/json",
        )
        self.assertEqual(conflict_response.status_code, 400)
        self.assertIn("already occupied", conflict_response.json()["error"])

    def test_move_assigned_sample_to_empty_dilution_plate_well(self):
        source_batch, prep_sample, _ = self.samples[0]
        self.client.post(
            reverse("dilution-sheet-create"),
            self._create_post_data([source_batch]),
        )
        batch = DilutionSheetBatch.objects.get()
        self.client.post(
            reverse("dilution-sheet-assign-plate", args=[batch.pk]),
            data=json.dumps({
                "source_batch_id": source_batch.pk,
                "sample_ids": [prep_sample.pk],
                "dilution_plate_well": "A01",
            }),
            content_type="application/json",
        )
        row = batch.sheet_samples.get(library_prep_sample=prep_sample)
        old_well = row.dilution_plate_well
        detail = self.client.get(
            reverse("dilution-sheet-details", args=[batch.pk])
        )
        self.assertContains(detail, "dilution-plate-well-remove")
        self.assertContains(detail, "from A01")
        self.assertContains(detail, "Dilution plate")
        self.assertContains(detail, "dilution-location-link")
        self.assertContains(detail, "Assign dilution plate location")
        response = self.client.post(
            reverse("dilution-sheet-update-plate-sample", args=[batch.pk]),
            data=json.dumps({
                "action": "move",
                "row_id": row.pk,
                "dilution_plate_well": "C03",
            }),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["source_position"], "A01")
        self.assertEqual(response.json()["destination_position"], "C03")
        row.refresh_from_db()
        old_well.refresh_from_db()
        self.assertEqual(row.dilution_plate_well.well_position, "C03")
        self.assertEqual(old_well.well_type, WellType.EMPTY)

    def test_move_selected_samples_preserves_their_plate_offsets(self):
        source_batch, first_sample, _ = self.samples[0]
        second_sample = LibraryPrepSample.objects.create(
            libPrepBatch=source_batch,
            sampleQC=self.samples[1][1].sampleQC,
            planned_well_position="A02",
            libraryIndex=self.index_a02,
        )
        self.client.post(
            reverse("dilution-sheet-create"),
            self._create_post_data([source_batch]),
        )
        batch = DilutionSheetBatch.objects.get()
        self.client.post(
            reverse("dilution-sheet-assign-plate", args=[batch.pk]),
            data=json.dumps({
                "source_batch_id": source_batch.pk,
                "sample_ids": [first_sample.pk, second_sample.pk],
                "dilution_plate_well": "A01",
            }),
            content_type="application/json",
        )
        rows = list(batch.sheet_samples.order_by("library_prep_sample_id"))
        response = self.client.post(
            reverse("dilution-sheet-update-plate-sample", args=[batch.pk]),
            data=json.dumps({
                "action": "move",
                "row_ids": [row.pk for row in rows],
                "dilution_plate_well": "B01",
            }),
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            set(response.json()["assignments"].values()),
            {"B01", "B02"},
        )
        for row in rows:
            row.refresh_from_db()
        self.assertEqual(
            {row.dilution_plate_well.well_position for row in rows},
            {"B01", "B02"},
        )

    def test_move_assigned_sample_rejects_an_occupied_well(self):
        first_batch, first_sample, _ = self.samples[0]
        second_batch, second_sample, _ = self.samples[1]
        self.client.post(
            reverse("dilution-sheet-create"),
            self._create_post_data(),
        )
        batch = DilutionSheetBatch.objects.get()
        assign_url = reverse("dilution-sheet-assign-plate", args=[batch.pk])
        for source_batch, sample, well in (
            (first_batch, first_sample, "A01"),
            (second_batch, second_sample, "B01"),
        ):
            self.client.post(
                assign_url,
                data=json.dumps({
                    "source_batch_id": source_batch.pk,
                    "sample_ids": [sample.pk],
                    "dilution_plate_well": well,
                }),
                content_type="application/json",
            )
        row = batch.sheet_samples.get(library_prep_sample=first_sample)
        response = self.client.post(
            reverse("dilution-sheet-update-plate-sample", args=[batch.pk]),
            data=json.dumps({
                "action": "move",
                "row_id": row.pk,
                "dilution_plate_well": "B01",
            }),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("already occupied", response.json()["error"])
        row.refresh_from_db()
        self.assertEqual(row.dilution_plate_well.well_position, "A01")

    def test_remove_assigned_sample_clears_its_well(self):
        source_batch, prep_sample, _ = self.samples[0]
        self.client.post(
            reverse("dilution-sheet-create"),
            self._create_post_data([source_batch]),
        )
        batch = DilutionSheetBatch.objects.get()
        self.client.post(
            reverse("dilution-sheet-assign-plate", args=[batch.pk]),
            data=json.dumps({
                "source_batch_id": source_batch.pk,
                "sample_ids": [prep_sample.pk],
                "dilution_plate_well": "A01",
            }),
            content_type="application/json",
        )
        row = batch.sheet_samples.get(library_prep_sample=prep_sample)
        dilution_plate_well = row.dilution_plate_well
        response = self.client.post(
            reverse("dilution-sheet-update-plate-sample", args=[batch.pk]),
            data=json.dumps({
                "action": "remove",
                "row_id": row.pk,
            }),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["cleared_position"], "A01")
        row.refresh_from_db()
        dilution_plate_well.refresh_from_db()
        self.assertIsNone(row.dilution_plate_well)
        self.assertEqual(dilution_plate_well.well_type, WellType.EMPTY)

    def test_assign_plate_rejects_samples_from_another_source_grid(self):
        source_batch, _, _ = self.samples[0]
        other_sample = self.samples[1][1]
        self.client.post(
            reverse("dilution-sheet-create"),
            self._create_post_data(),
        )
        batch = DilutionSheetBatch.objects.get()
        response = self.client.post(
            reverse("dilution-sheet-assign-plate", args=[batch.pk]),
            data=json.dumps({
                "source_batch_id": source_batch.pk,
                "sample_ids": [other_sample.pk],
                "dilution_plate_well": "A01",
            }),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("outside this dilution sheet", response.json()["error"])

    def test_create_allows_same_plate_set_when_wells_differ(self):
        response = self.client.post(
            reverse("dilution-sheet-create"),
            self._create_post_data(),
        )
        batch = DilutionSheetBatch.objects.get()
        self.assertRedirects(
            response,
            reverse("dilution-sheet-details", args=[batch.pk]),
            fetch_redirect_response=False,
        )
        self.assertEqual(batch.date.isoformat(), "2026-10-30")
        self.assertEqual(batch.batch_type, "RNA")
        self.assertEqual(batch.sheet_samples.count(), 2)

    def test_create_includes_controls_without_qc_with_blank_qubit(self):
        source_batch = self.samples[0][0]
        control = LibraryPrepSample.objects.create(
            libPrepBatch=source_batch,
            is_control=True,
            planned_well_position="A03",
        )
        response = self.client.post(
            reverse("dilution-sheet-create"),
            self._create_post_data([source_batch]),
        )
        batch = DilutionSheetBatch.objects.get()
        self.client.post(
            reverse("dilution-sheet-assign-plate", args=[batch.pk]),
            data=json.dumps({
                "source_batch_id": source_batch.pk,
                "sample_ids": [control.pk],
                "dilution_plate_well": "A01",
            }),
            content_type="application/json",
        )

        self.assertRedirects(
            response,
            reverse("dilution-sheet-details", args=[batch.pk]),
            fetch_redirect_response=False,
        )
        self.assertEqual(batch.sheet_samples.count(), 2)

        detail = self.client.get(reverse("dilution-sheet-details", args=[batch.pk]))
        self.assertEqual(detail.status_code, 200)
        self.assertEqual(detail.content.decode().count("Print layout"), 2)
        self.assertContains(detail, "dilution-plate-panel")
        self.assertContains(
            detail,
            reverse(
                "dilution-sheet-plate-print",
                args=[batch.pk, "source", self.samples[0][0].pk],
            ),
        )
        self.assertContains(detail, 'class="dilution-print-position">A01</span>')
        control_row = next(
            row for row in detail.context["display_rows"]
            if row["record"].library_prep_sample_id == control.pk
        )
        self.assertEqual(control_row["sample_name"], "Control")
        self.assertIsNone(control_row["source"]["qubit_nm"])
        self.assertEqual(
            next(cell["value"] for cell in control_row["cells"] if cell["key"] == "plate_set"),
            "",
        )
        self.assertFalse(control_row["index"])
        self.assertContains(detail, "Select Control")
        self.assertContains(detail, "Index unavailable")

        assign_response = self.client.post(
            reverse("dilution-sheet-assign-plate", args=[batch.pk]),
            data=json.dumps({
                "source_batch_id": source_batch.pk,
                "sample_ids": [control.pk],
                "dilution_plate_well": "B03",
            }),
            content_type="application/json",
        )
        self.assertEqual(assign_response.status_code, 200)
        control_sheet_row = control_row["record"]
        control_sheet_row.refresh_from_db()
        control_well = control_sheet_row.dilution_plate_well
        self.assertEqual(control_well.well_type, WellType.DILUTION)
        self.assertIsNone(control_well.sample_id)
        plate_detail = self.client.get(
            reverse("plate-detail", args=[batch.plate_id])
        )
        control_cell = next(
            cell
            for row_data in plate_detail.context["grid"]
            for cell in row_data["cells"]
            if cell["position"] == "B03"
        )
        self.assertEqual(control_cell["well"].pk, control_well.pk)
        self.assertTrue(control_cell["is_control"])
        self.assertContains(plate_detail, "well-dilution well-control")
        self.assertContains(plate_detail, "well-dot dot-ctrl")
        control_detail = self.client.get(
            reverse("well-detail", args=[control_well.pk])
        )
        self.assertEqual(control_detail.status_code, 200)
        self.assertIsNone(control_detail.context["sample"])
        self.assertTrue(
            control_detail.context["latest_dilution_row"].library_prep_sample.is_control
        )
        self.assertContains(control_detail, "Control")
        self.assertNotContains(control_detail, 'class="lims-badge badge-rna"')

        csv_response = self.client.get(
            reverse("dilution-sheet-basespace-csv", args=[batch.pk])
        )
        self.assertIn(b"Control,,A03", csv_response.content)

    def test_create_rejects_mixed_source_workflow_types(self):
        dna_workflow = WorkflowType.objects.create(
            workflowType="DNA Dilution Test",
            sample_type="DNA",
        )
        dna_batch = LibraryPrepBatch.objects.create(
            workflowType=dna_workflow,
            datePrepped="2026-01-02",
            batch_name="Prep-DNA",
        )
        response = self.client.post(
            reverse("dilution-sheet-create"),
            self._create_post_data([self.samples[0][0], dna_batch]),
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "same workflow sample type")
        self.assertFalse(DilutionSheetBatch.objects.exists())

    def test_create_rejects_mixed_index_kits(self):
        other_index_kit = IndexKit.objects.create(name="ILLMN-DNA-RNA-V3")
        other_index = LibraryIndex.objects.create(
            indexKit=other_index_kit,
            plateSet="Set A",
            well="A03",
            udi_number="UDI-003",
            i7Sequence="TTTT",
            i5Sequence="CCCC",
        )
        other_batch = LibraryPrepBatch.objects.create(
            workflowType=self.workflow,
            datePrepped="2026-01-03",
            batch_name="Prep-Other-Kit",
        )
        LibraryPrepSample.objects.create(
            libPrepBatch=other_batch,
            sampleQC=self.samples[0][1].sampleQC,
            planned_well_position="A03",
            libraryIndex=other_index,
        )
        response = self.client.post(
            reverse("dilution-sheet-create"),
            self._create_post_data([self.samples[0][0], other_batch]),
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "same Index Kit (Index Set)")
        self.assertFalse(DilutionSheetBatch.objects.exists())

    def test_create_page_marks_source_batch_sample_types(self):
        dna_workflow = WorkflowType.objects.create(
            workflowType="DNA Dilution Test",
            sample_type="DNA",
        )
        dna_batch = LibraryPrepBatch.objects.create(
            workflowType=dna_workflow,
            datePrepped="2026-01-02",
            batch_name="Prep-DNA",
        )
        response = self.client.get(reverse("dilution-sheet-create"))
        self.assertContains(
            response,
            f'value="{self.samples[0][0].pk}"',
        )
        self.assertContains(response, 'data-type="RNA"')
        self.assertContains(response, '<label class="source-batch-option"')
        self.assertContains(response, f'value="{dna_batch.pk}"')
        self.assertContains(response, 'data-type="DNA"')
        self.assertContains(
            response,
            f'data-index-kit-id="{self.index_kit.pk}"',
        )

    def test_detail_and_exports_use_source_sample_index_values(self):
        # Need to assign plate to dilution sheet batch and plate wells to the plate and dilution_plate_well to the dilution sheet samples, so that the grid can be generated properly.
        plate = Plate.objects.create(
            plate_name="Dilution Plate",
            plate_format=PlateFormat.F_96,
        )
        plateWell1 = plate.wells.create(
            well_position="A01",
            well_type=WellType.DILUTION,
        )
        plateWell2 = plate.wells.create(
            well_position="A02",
            well_type=WellType.DILUTION,
        )

        batch = DilutionSheetBatch.objects.create(
            name="Test iSeq Dilution",
            sheet=self.sheet,
            batch_type="RNA",
            date="2026-10-30",
            settings=setting_defaults(SHEET_DEFINITIONS["iseq-v1"]),
            created_by=self.user,
            plate=plate
        )
        for source_batch, prep_sample, _ in self.samples:
            batch.source_batches.add(source_batch)
            DilutionSheetSample.objects.create(
                batch=batch,
                library_prep_sample=prep_sample,
                values={},
                dilution_plate_well=plateWell1 if prep_sample == self.samples[0][1] else plateWell2
            )
        

        detail = self.client.get(reverse("dilution-sheet-details", args=[batch.pk]))
        self.assertEqual(detail.status_code, 200)
        self.assertContains(detail, "UDI-001")
        self.assertContains(detail, "A02")
        self.assertContains(detail, "Set A")
        self.assertContains(detail, "Index Set")
        self.assertContains(detail, self.index_kit.name)

        printed = self.client.get(reverse("dilution-sheet-print", args=[batch.pk]))
        self.assertEqual(printed.status_code, 200)
        self.assertContains(printed, "Dilution to 2.5 nM")
        self.assertContains(printed, self.index_kit.name)
        self.assertContains(printed, "table-wrap { overflow: visible; }")
        self.assertNotContains(printed, "table-responsive")

        xlsx = self.client.get(reverse("dilution-sheet-xlsx", args=[batch.pk]))
        self.assertEqual(xlsx.status_code, 200)
        workbook = load_workbook(filename=BytesIO(xlsx.content), data_only=True)
        self.assertEqual(workbook.active["A1"].value, "Test iSeq Dilution")
        self.assertIn(
            self.index_kit.name,
            [cell.value for row in workbook.active.iter_rows() for cell in row],
        )
        batch_header = next(
            cell
            for row in workbook.active.iter_rows()
            for cell in row
            if cell.value == "Batch"
        )
        self.assertTrue(batch_header.fill.fgColor.rgb.endswith("DCE1F4"))
        self.assertTrue(batch_header.font.bold)
        self.assertEqual(batch_header.border.left.style, "thin")
        setting_label = next(
            cell
            for row in workbook.active.iter_rows()
            for cell in row
            if cell.value == "Library Dilution (nM)"
        )
        setting_value = workbook.active.cell(setting_label.row, setting_label.column + 1)
        self.assertTrue(setting_value.fill.fgColor.rgb.endswith("FFFF00"))
        self.assertTrue(setting_value.border.left.style == "thin")
        self.assertContains(printed, '.toolbar button.primary')

        csv_response = self.client.get(reverse("dilution-sheet-basespace-csv", args=[batch.pk]))
        self.assertEqual(csv_response.status_code, 200)
        self.assertIn(b"Sample Name,Plate Set,Well,UDI", csv_response.content)

    def test_details_save_persists_run_settings_and_row_overrides(self):
        # Need to assign plate to dilution sheet batch and plate wells to the plate and dilution_plate_well to the dilution sheet samples, so that the grid can be generated properly.
        plate = Plate.objects.create(
            plate_name="Dilution Plate",
            plate_format=PlateFormat.F_96,
        )
        plateWell1 = plate.wells.create(
            well_position="A01",
            well_type=WellType.DILUTION,
        )
        plateWell2 = plate.wells.create(
            well_position="A02",
            well_type=WellType.DILUTION,
        )
        batch = DilutionSheetBatch.objects.create(
            name="Test iSeq Dilution",
            sheet=self.sheet,
            batch_type="RNA",
            date="2026-10-30",
            settings=setting_defaults(SHEET_DEFINITIONS["iseq-v1"]),
            created_by=self.user,
            plate=plate
        )
        source_batch, prep_sample, _ = self.samples[0]
        batch.source_batches.add(source_batch)
        row = DilutionSheetSample.objects.create(
            batch=batch,
            library_prep_sample=prep_sample,
            values={"library_ul": 15, "pool_each_ul": 1.5},
            dilution_plate_well=plateWell1 if prep_sample == self.samples[0][1] else plateWell2
        )
        post_data = {
            "date": "2026-10-31",
            "setting_library_dilution_nm": "5",
            "setting_pool_dilution_pm": "112.5",
            "setting_phix_stock_nm": "10",
            "setting_phix_dilution_nm": "1",
            "setting_phix_loading_pct": "0",
            f"row_{row.pk}__library_ul": "20",
            f"row_{row.pk}__pool_each_sample": "2",
            f"row_{row.pk}__pool_library_ul": "10",
            f"row_{row.pk}__phix_stock_ul": "1",
            f"row_{row.pk}__phix_pool_ul": "1",
            f"row_{row.pk}__flow_cell_ul": "20",
        }
        response = self.client.post(
            reverse("dilution-sheet-details", args=[batch.pk]),
            post_data,
        )
        self.assertEqual(response.status_code, 200)
        batch.refresh_from_db()
        row.refresh_from_db()
        self.assertEqual(batch.date.isoformat(), "2026-10-31")
        self.assertEqual(batch.settings["library_dilution_nm"], 5)
        self.assertEqual(batch.settings["phix_loading_pct"], 0)
        self.assertEqual(row.values["library_ul"], 20)
        self.assertEqual(row.values["pool_each_sample"], 2)
        self.assertNotIn("pool_each_ul", row.values)

    def test_recalculate_returns_updated_headers_and_values(self):
        batch = DilutionSheetBatch.objects.create(
            name="Test iSeq Dilution",
            sheet=self.sheet,
            batch_type="RNA",
            date="2026-10-30",
            settings=setting_defaults(SHEET_DEFINITIONS["iseq-v1"]),
            created_by=self.user,
        )
        batch.source_batches.add(self.samples[0][0])
        row = DilutionSheetSample.objects.create(
            batch=batch,
            library_prep_sample=self.samples[0][1],
            values={},
        )
        payload = {
            "settings": {
                **setting_defaults(SHEET_DEFINITIONS["iseq-v1"]),
                "library_dilution_nm": 5,
            },
            "rows": {str(row.pk): {"library_ul": 15}},
        }
        response = self.client.post(
            reverse("dilution-sheet-recalculate", args=[batch.pk]),
            data=json.dumps(payload),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 200)
        result = response.json()
        self.assertTrue(result["ok"])
        self.assertIn("Dilution to 5.0 nM", json.dumps(result["header_rows"]))
