from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion
import django.utils.timezone


def seed_dilution_sheets(apps, schema_editor):
    DilutionSheet = apps.get_model("library", "DilutionSheet")
    database = schema_editor.connection.alias
    for key, name in (
        ("iseq-v1", "iSeq Dilution"),
        ("novaseq-v1", "NovaSeq Dilution"),
    ):
        DilutionSheet.objects.using(database).get_or_create(
            key=key,
            defaults={"name": name},
        )


def mark_existing_controls(apps, schema_editor):
    LibraryPrepSample = apps.get_model("library", "LibraryPrepSample")
    LibraryPrepSample.objects.using(schema_editor.connection.alias).filter(
        sampleQC__isnull=True,
    ).update(is_control=True)


class Migration(migrations.Migration):

    dependencies = [
        ("library", "0023_alter_libraryprepbatch_batch_name"),
        ("locations", "0012_add_dilution_plate_assignment"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="DilutionSheet",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("key", models.SlugField(max_length=60, unique=True)),
                ("name", models.CharField(max_length=100)),
            ],
            options={
                "verbose_name": "Dilution Sheet",
                "verbose_name_plural": "Dilution Sheets",
                "ordering": ["name"],
            },
        ),
        migrations.CreateModel(
            name="DilutionSheetBatch",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("name", models.CharField(max_length=200)),
                ("batch_type", models.CharField(choices=[("DNA", "DNA"), ("RNA", "RNA")], max_length=10)),
                ("date", models.DateField(default=django.utils.timezone.localdate)),
                ("settings", models.JSONField(blank=True, default=dict)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("created_by", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="dilution_sheet_batches_created", to=settings.AUTH_USER_MODEL)),
                ("plate", models.OneToOneField(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="dilution_sheet_batch", to="locations.plate")),
                ("sheet", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="batches", to="library.dilutionsheet")),
                ("source_batches", models.ManyToManyField(related_name="dilution_sheet_batches", to="library.libraryprepbatch")),
            ],
            options={
                "verbose_name": "Dilution Sheet Batch",
                "verbose_name_plural": "Dilution Sheet Batches",
                "ordering": ["-date", "-created_at"],
            },
        ),
        migrations.CreateModel(
            name="DilutionSheetSample",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("values", models.JSONField(blank=True, default=dict)),
                ("batch", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="sheet_samples", to="library.dilutionsheetbatch")),
                ("dilution_plate_well", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="dilution_sheet_samples", to="locations.platewell")),
                ("library_prep_sample", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="dilution_sheet_rows", to="library.libraryprepsample")),
            ],
            options={
                "verbose_name": "Dilution Sheet Sample",
                "verbose_name_plural": "Dilution Sheet Samples",
                "ordering": ["library_prep_sample__libraryIndex__well", "pk"],
            },
        ),
        migrations.AddField(
            model_name="libraryprepsample",
            name="is_control",
            field=models.BooleanField(default=False, verbose_name="Is Control"),
        ),
        migrations.AddField(
            model_name="libraryprepsample",
            name="control_type",
            field=models.CharField(
                blank=True,
                choices=[("positive", "Positive Control"), ("negative", "Negative Control")],
                default="",
                max_length=10,
                verbose_name="Control Type",
            ),
        ),
        migrations.AddConstraint(
            model_name="dilutionsheetsample",
            constraint=models.UniqueConstraint(
                fields=("batch", "library_prep_sample"),
                name="unique_source_sample_per_dilution_batch",
            ),
        ),
        migrations.AddConstraint(
            model_name="dilutionsheetsample",
            constraint=models.UniqueConstraint(
                condition=models.Q(("dilution_plate_well__isnull", False)),
                fields=("batch", "dilution_plate_well"),
                name="unique_dilution_plate_well",
            ),
        ),
        migrations.RunPython(seed_dilution_sheets, migrations.RunPython.noop),
        migrations.RunPython(mark_existing_controls, migrations.RunPython.noop),
    ]
