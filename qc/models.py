
from django.db import models
from django.utils.translation import gettext_lazy as _
from samples.models import Sample, Project 

from django.core.exceptions import ValidationError

from django.contrib.auth import get_user_model

User = get_user_model()
# Model for: SampleQCBatch, BatchSample, SampleQC
 
class SampleQCBatch(models.Model):
    """
    Represents a QC run 
 
    Batch name format: NamePrefix-SampleQC-4HexID.
    Single-project batches use the project name as the prefix; batches
    spanning multiple projects use a user-provided prefix.
 
    The hex ID is the batch's auto-incremented primary key
    zero-padded to 4 uppercase hex digits.
    Batch 1   → 0001
    Batch 16  → 0010
    Batch 255 → 00FF
    """

    batch_name = models.CharField(max_length=255, unique=True, blank=True)
    date_batched = models.DateField()
    
    projects = models.ManyToManyField(
        Project,
        blank=True,
        related_name="qc_batch_groups",
    )

    batch_type = models.CharField(
        max_length=10,
        choices=[
            ("DNA", "DNA"),
            ("RNA", "RNA"),
        ],
        default="RNA"
    )

    created_by = models.ForeignKey(
        User,
        on_delete=models.PROTECT,
        related_name='qc_batches_created'
    )

   
    samples = models.ManyToManyField(
        Sample,
        through='BatchSample',
        related_name='qc_batches'
    )

    # QC GATES configurable per batch so the lab can loosen/tighten
    # thresholds per project without a code change. 

    # RNA pass logic
    #   quantity_ok = (qubit_nm * gate_rna_elution_ul) > gate_rna_min_ng
    #   quality_ok  = RIN > gate_rna_rin_pass
    #                 OR (RIN > gate_rna_rin_or_min AND dv200 > gate_rna_dv200_or_min)
    #                 OR dv200 > gate_rna_dv200_pass
    #   PASS    if quantity_ok and quality_ok
    #   CAUTION if RIN is between gate_rna_caution_rin_min and gate_rna_rin_pass,
    #           AND dv200 is between gate_rna_caution_dv200_min and gate_rna_caution_dv200_max
    #   FAIL    otherwise

    # RNA gates
    gate_rna_min_ng = models.FloatField(
        default=100.0,
        verbose_name=_("RNA: Minimum Quantity (ng)"),
        help_text=_("Total ng required to pass the quantity gate (qubit_nm × elution volume)."),
    )
    gate_rna_elution_ul = models.FloatField(
        default=40.0,
        verbose_name=_("RNA: Elution Volume (µL)"),
        help_text=_("Used to convert Qubit ng/µL into total ng: qubit_nm × this value."),
    )
    gate_rna_rin_pass = models.FloatField(
        default=5.0,
        verbose_name=_("RNA: RIN Pass Threshold (row 1)"),
        help_text=_("RIN alone passes quality above this value."),
    )
    gate_rna_rin_or_min = models.FloatField(
        default=2.0,
        verbose_name=_("RNA: RIN Threshold, combined with dv200 (row 2)"),
    )
    gate_rna_dv200_or_min = models.FloatField(
        default=55.0,
        verbose_name=_("RNA: dv200 Threshold, combined with RIN (row 2)"),
    )
    gate_rna_dv200_pass = models.FloatField(
        default=62.0,
        verbose_name=_("RNA: dv200 Pass Threshold, alone (row 3)"),
    )
    gate_rna_caution_rin_min = models.FloatField(
        default=1.99,
        verbose_name=_("RNA: Caution Zone: RIN Minimum"),
    )
    gate_rna_caution_dv200_min = models.FloatField(
        default=40.0,
        verbose_name=_("RNA: Caution Zone: dv200 Minimum"),
    )
    gate_rna_caution_dv200_max = models.FloatField(
        default=54.0,
        verbose_name=_("RNA: Caution Zone: dv200 Maximum"),
    )

    # DNA gates
    gate_dna_min_ng = models.FloatField(
        default=100.0,
        verbose_name=_("DNA: Minimum Quantity (ng)"),
        help_text=_("Total ng required to pass the quantity gate (qubit_nm × elution volume)."),
    )
    gate_dna_elution_ul = models.FloatField(
        default=100.0,
        verbose_name=_("DNA: Elution Volume (µL)"),
    )
    gate_dna_260_280_min = models.FloatField(
        default=1.79,
        verbose_name=_("DNA: Nanodrop 260/280 Minimum"),
    )
    gate_dna_260_280_max = models.FloatField(
        null=True, blank=True,
        verbose_name=_("DNA: Nanodrop 260/280 Maximum (optional)"),
        help_text=_("Leave blank for no upper bound. Some workflows (e.g. DNA PCR-Free) "
                     "require 260/280 to stay under a ceiling, not just above a floor."),
    )
    gate_dna_260_230_pass_min = models.FloatField(
        default=1.7,
        verbose_name=_("DNA: Nanodrop 260/230 Pass Minimum"),
    )
    gate_dna_260_230_caution_min = models.FloatField(
        default=1.4,
        verbose_name=_("DNA: Nanodrop 260/230 Caution Minimum"),
    )

    def _generate_batch_name(self) -> str:
        hex_id = format(self.id, '04X')   # ← self.id not self.batch_id
        return f"SampleQC-{hex_id}"

    def generate_batch_name(self, project_names, user_provided_name='') -> str:
        if len(project_names) == 1:
            name_prefix = project_names[0]
        elif len(project_names) > 1:
            name_prefix = user_provided_name.strip()
            if not name_prefix:
                raise ValidationError("Enter a batch name for batches containing multiple projects.")
        else:
            raise ValidationError("A batch must include at least one project.")

        if not self.pk:
            raise ValueError("Save the batch before generating its name.")

        return f"{name_prefix}-SampleQC-{format(self.pk, '04X')}"

    def save(self, *args, **kwargs):
        if not self.batch_name:
            super().save(*args, **kwargs)
            self.batch_name = self._generate_batch_name()
            super().save(update_fields=['batch_name'])
        else:
            super().save(*args, **kwargs)

    class Meta:
        verbose_name = "Sample QC Batch"
        verbose_name_plural = "Sample QC Batches"
        ordering = ['-date_batched']

    @property
    def sample_count(self):
        return self.samples.count()
      
    def __str__(self):
        return f"{self.batch_name}"
 
 
 
class BatchSample(models.Model):
    """
    Junction table between SampleQCBatch and Sample.
    Prevents the same sample appearing twice in the same batch.
    """
    batch = models.ForeignKey(
        SampleQCBatch,
        on_delete=models.CASCADE,       # if a batch is deleted, remove its membership rows
        related_name='batch_samples'
    )
    sample = models.ForeignKey(
        Sample,
        on_delete=models.PROTECT,       # cannot delete a sample that is in a batch
        related_name='batch_memberships'
    )
 
    class Meta:
        verbose_name = "Batch Sample"
        verbose_name_plural = "Batch Samples"
        unique_together = ('batch', 'sample')   # one sample can only appear once per batch
 
    def __str__(self):
        return f"{self.sample} in {self.batch}"
 
 

class BatchAuditLog(models.Model):
    """
    Immutable record of every save action performed on the batch board.
    Written once per save; never updated.
    """
    ACTION_SAVE    = 'save'
    ACTION_CREATE  = 'create'
    ACTION_DELETE  = 'delete'
    ACTION_CHOICES = [
        (ACTION_SAVE,   'Board saved'),
        (ACTION_CREATE, 'Batch created'),
        (ACTION_DELETE, 'Batch deleted'),
    ]

    projects   = models.ManyToManyField(Project,    blank=True, related_name='qc_audit_entries')
    batch      = models.ForeignKey(SampleQCBatch,  on_delete=models.SET_NULL, null=True, blank=True, related_name='audit_logs')
    action     = models.CharField(max_length=20,   choices=ACTION_CHOICES)
    performed_by = models.ForeignKey(User,         on_delete=models.PROTECT, related_name='batch_audit_logs')
    timestamp  = models.DateTimeField(auto_now_add=True)

    # JSON snapshot of the diff: { "added": [...], "removed": [...], "moved": [...] }
    diff_json  = models.JSONField(default=dict, blank=True)
    notes      = models.TextField(blank=True, default='')

    class Meta:
        verbose_name = "Batch Audit Log"
        verbose_name_plural = "Batch Audit Logs"
        ordering = ['-timestamp']

    def __str__(self):
        project_names = ', '.join(
            self.projects.order_by('project_name').values_list('project_name', flat=True)
        )
        project_scope = project_names or 'No project'
        return f"{self.get_action_display()} — {project_scope} — {self.performed_by} @ {self.timestamp:%Y-%m-%d %H:%M}"


 
class SampleQC(models.Model):
    """
    QC measurement results for a sample
    Metrics depend on sample type:
      DNA : QubitNM, Nanodrop260280, Nanodrop260230
      RNA : RIN, dv200, QubitNM

    (Unused metrics are left null)
    """
 
    PASS = 'Pass'
    FAIL = 'Fail'
    CAUTION = 'Caution'
    PENDING = 'Pending'
    QC_STATUS_CHOICES = [
        (PASS,    _('Pass')),
        (FAIL,    _('Fail')),
        (CAUTION, _('Caution')),
        (PENDING, _('Pending')),
    ]
 
    
    sample = models.ForeignKey(
        Sample,
        on_delete=models.PROTECT,           # never silently lose QC data
        related_name='qc_results'
    )
    batch = models.ForeignKey(
        SampleQCBatch,
        on_delete=models.PROTECT,           # batch must be cleared before deletion
        related_name='qc_results'
    )
 
    # Shared
    qubit_nm = models.FloatField(
        null=True, blank=True,
    )
    
    # RNA only
    rin = models.FloatField(
        null=True, blank=True,
    )

    dv200 = models.FloatField(
        null=True, blank=True,
    )
    
    # DNA Only
    nanodrop_260_280 = models.FloatField(
        null=True, 
        blank=True
    )

    nanodrop_260_230 = models.FloatField(
        null=True,
        blank=True
    )
    

    qc_status = models.CharField(
        max_length=20,
        choices=QC_STATUS_CHOICES,
        default=PENDING
    )

    notes = models.TextField(blank=True, default='')
 
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    edited_by = models.ForeignKey(
        User,
        on_delete=models.PROTECT,
        related_name='sample_qc_edited'
    )

    def calculate_qc_status(self) -> str:
        """
        Automatically determine QC status based on sample type and measured values.
        Returns 'Pass', 'Fail', 'Caution', or 'Pending' if data is missing.
        """
        sample_type = self.sample.sample_type  # 'DNA' or 'RNA'
        gates = self.batch

        if sample_type == 'DNA':
            # Need all three values to evaluate
            if any(v is None for v in [self.qubit_nm, self.nanodrop_260_280, self.nanodrop_260_230]):
                return self.PENDING

            qubit_total = self.qubit_nm * gates.gate_dna_elution_ul

            passes_280 = self.nanodrop_260_280 > gates.gate_dna_260_280_min
            if gates.gate_dna_260_280_max is not None:
                passes_280 = passes_280 and self.nanodrop_260_280 < gates.gate_dna_260_280_max

            if (qubit_total > gates.gate_dna_min_ng
                    and passes_280
                    and self.nanodrop_260_230 > gates.gate_dna_260_230_pass_min):
                return self.PASS
            elif self.nanodrop_260_230 > gates.gate_dna_260_230_caution_min:
                return self.CAUTION
            else:
                return self.FAIL

        elif sample_type == 'RNA':
            # Need qubit at minimum
            if self.qubit_nm is None:
                return self.PENDING
            if self.qubit_nm is not None and (self.rin is None and self.dv200 is None):
                return self.FAIL

            qubit_total = self.qubit_nm * gates.gate_rna_elution_ul

            rin   = self.rin   if self.rin   is not None else 0
            dv200 = self.dv200 if self.dv200 is not None else 0

            passes_quantity = qubit_total > gates.gate_rna_min_ng
            passes_quality  = (
                rin > gates.gate_rna_rin_pass
                or (rin > gates.gate_rna_rin_or_min and dv200 > gates.gate_rna_dv200_or_min)
                or dv200 > gates.gate_rna_dv200_pass
            )

            if passes_quantity and passes_quality:
                return self.PASS
            elif (gates.gate_rna_caution_rin_min < rin < gates.gate_rna_rin_pass) and \
                 (gates.gate_rna_caution_dv200_min < dv200 < gates.gate_rna_caution_dv200_max):
                return self.CAUTION
            else:
                return self.FAIL

        return self.PENDING
    
    
    
    # DNA and RNA Validation 
    def clean(self):

        super().clean()

        if not self.sample:
            return

        sample_type = self.sample.sample_type

        if self.qubit_nm is None: 
            raise ValidationError({
                    'qubit_nm': 'Qubit nm should be set'
                })

        #Positives validation
        if self.qubit_nm is not None and self.qubit_nm < 0:
            raise ValidationError({'qubit_nm': 'Qubit nm cannot be a negative number.'})

        if self.rin is not None and self.rin < 0:
            raise ValidationError({'rin': 'RIN cannot be a negative number.'})

        if self.dv200 is not None and self.dv200 < 0:
            raise ValidationError({'dv200': 'DV200 cannot be a negative number.'})

        if self.nanodrop_260_230 is not None and self.nanodrop_260_230 < 0:
            raise ValidationError({'nanodrop_260_230': 'Nanodrop 260/230 cannot be a negative number.'})

        if self.nanodrop_260_280 is not None and self.nanodrop_260_280 < 0:
            raise ValidationError({'nanodrop_260_280': 'Nanodrop 260/280 cannot be a negative number.'})


        if sample_type == "RNA":

            #TODO PENDING is possible? 
            # Required RNA fields
            #if self.rin is None:
            #    raise ValidationError({
            #        'rin': 'RIN is required for RNA samples.'
            #    })

            #if self.dv200 is None:
            #    raise ValidationError({
            #        'dv200': 'DV200 is required for RNA samples.'
            #    })

            # DNA fields should not be used
            if self.nanodrop_260_230 is not None:
                raise ValidationError({
                    'nanodrop_260_230': 'Nanodrop 260/230 should not be set for RNA samples.'
                })
            if self.nanodrop_260_280 is not None:
                raise ValidationError({
                    'nanodrop_260_280': 'Nanodrop_260_280 should not be set for RNA samples.'
                })


        elif sample_type == "DNA":

            # Required DNA field
            #if self.nanodrop_260_230 is None:
            #    raise ValidationError({
            #        'nanodrop_260_230': 'Nanodrop 260/230 is required for DNA samples.'
            #    })
            #if self.nanodrop_260_280 is not None:
            #    raise ValidationError({
            #        'nanodrop_260_280': 'Nanodrop_260_280 is required for DNA samples.'
            #    })

            # RNA fields should not be used
            if self.rin is not None:
                raise ValidationError({
                    'rin': 'RIN should not be set for DNA samples.'
                })

            if self.dv200 is not None:
                raise ValidationError({
                    'dv200': 'DV200 should not be set for DNA samples.'
                })

    def save(self, *args, skip_validation=False, **kwargs):
        # skip_validation=True is used when creating a blank PENDING stub
        # (all metrics null) from the batch board — there is nothing to validate yet.
        # Also used when recalculating existing results after a QC gate
        # change, since we're not touching the measured values themselves.
        if not skip_validation:
            self.full_clean()
        self.qc_status = self.calculate_qc_status()
        super().save(*args, **kwargs)


    def __str__(self):
        return f"QC {self.sample}({self.qc_status})"

class QCGatePreset(models.Model):
    """
    A named, reusable set of QC gate values (e.g. "TotalRNA", "KAPA HyperPlus DNA")
    that a lab member can apply to a batch with one click instead of retyping.
    """
    name = models.CharField(max_length=100, unique=True)
    sample_type = models.CharField(
        max_length=10,
        choices=[('DNA', 'DNA'), ('RNA', 'RNA')],
    )
    description = models.CharField(max_length=255, blank=True, default='')
    order = models.PositiveIntegerField(default=0)

    # RNA gate values (mirror SampleQCBatch.gate_rna_* fields)
    gate_rna_min_ng            = models.FloatField(null=True, blank=True)
    gate_rna_elution_ul        = models.FloatField(null=True, blank=True)
    gate_rna_rin_pass          = models.FloatField(null=True, blank=True)
    gate_rna_rin_or_min        = models.FloatField(null=True, blank=True)
    gate_rna_dv200_or_min      = models.FloatField(null=True, blank=True)
    gate_rna_dv200_pass        = models.FloatField(null=True, blank=True)
    gate_rna_caution_rin_min   = models.FloatField(null=True, blank=True)
    gate_rna_caution_dv200_min = models.FloatField(null=True, blank=True)
    gate_rna_caution_dv200_max = models.FloatField(null=True, blank=True)

    # DNA gate values (mirror SampleQCBatch.gate_dna_* fields)
    gate_dna_min_ng               = models.FloatField(null=True, blank=True)
    gate_dna_elution_ul           = models.FloatField(null=True, blank=True)
    gate_dna_260_280_min          = models.FloatField(null=True, blank=True)
    gate_dna_260_280_max          = models.FloatField(null=True, blank=True)
    gate_dna_260_230_pass_min     = models.FloatField(null=True, blank=True)
    gate_dna_260_230_caution_min  = models.FloatField(null=True, blank=True)

    class Meta:
        verbose_name = "QC Gate Preset"
        verbose_name_plural = "QC Gate Presets"
        ordering = ['sample_type', 'order', 'name']

    def __str__(self):
        return f"{self.name} ({self.sample_type})"

    def gate_fields_for_type(self):
        if self.sample_type == 'RNA':
            return [
                'gate_rna_min_ng', 'gate_rna_elution_ul',
                'gate_rna_rin_pass', 'gate_rna_rin_or_min',
                'gate_rna_dv200_or_min', 'gate_rna_dv200_pass',
                'gate_rna_caution_rin_min', 'gate_rna_caution_dv200_min',
                'gate_rna_caution_dv200_max',
            ]
        return [
            'gate_dna_min_ng', 'gate_dna_elution_ul',
            'gate_dna_260_280_min', 'gate_dna_260_280_max',
            'gate_dna_260_230_pass_min', 'gate_dna_260_230_caution_min',
        ]