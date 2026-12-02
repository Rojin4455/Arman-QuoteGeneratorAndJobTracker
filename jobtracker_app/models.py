from django.db import models
import uuid
from decimal import Decimal
from quote_app.models import CustomerSubmission
from service_app.models import User, Service
from accounts.models import Contact, Address


class Job(models.Model):
    """Job record. Can be created from accepted quote or directly from portal. Scoped to one GHL account."""
    PRIORITY_CHOICES = [
        ('low', 'Low'),
        ('medium', 'Medium'),
        ('high', 'High'),
    ]
    JOB_TYPE_CHOICES = [
        ('one_time', 'One Time'),
        ('recurring', 'Recurring'),
    ]
    REPEAT_UNIT_CHOICES = [
        ('day', 'Day'),
        ('week', 'Week'),
        ('month', 'Month'),
        ('quarter', 'Quarter'),
        ('semi_annual', 'Semi-Annual'),
        ('year', 'Year'),
    ]
    DAY_OF_WEEK_CHOICES = [
        (0, 'Monday'),
        (1, 'Tuesday'),
        (2, 'Wednesday'),
        (3, 'Thursday'),
        (4, 'Friday'),
        (5, 'Saturday'),
        (6, 'Sunday'),
    ]
    STATUS_CHOICES = [
        ('to_convert', 'Needs Conversion'),
        ('reschedule_pending', 'Reschedule Pending'),
        ('pending', 'Pending'),
        ('confirmed', 'Confirmed'),
        ('service_due', 'Service Due'),
        ('on_the_way', 'On The Way'),
        ('in_progress', 'In Progress'),
        ('onhold', 'On Hold'),
        ('completed', 'Completed'),
        ('cancelled', 'Cancelled'),
    ]
    PAYMENT_METHOD_CHOICES = [
        ('cash', 'Cash'),
        ('credit_card', 'Credit Card'),
        ('debit_card', 'Debit Card'),
        ('check', 'Check'),
        ('bank_transfer', 'Bank Transfer'),
        ('online_payment', 'Online Payment'),
        ('other', 'Other'),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    # Account (multi-account support)
    account = models.ForeignKey(
        'accounts.GHLAuthCredentials',
        on_delete=models.CASCADE,
        related_name='jobs',
        null=True,
        blank=True,
        help_text='GHL account this job belongs to (for multi-account onboarding)',
    )

    # Optional link when coming from quote flow
    # Changed from OneToOneField to ForeignKey to allow multiple jobs per submission
    # (e.g., recurring jobs created from a single accepted quote)
    submission = models.ForeignKey(
        CustomerSubmission,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='jobs'  # Changed to plural since one submission can have multiple jobs
    )

    title = models.CharField(max_length=255, blank=True, null=True)
    description = models.TextField(blank=True, null=True)
    priority = models.CharField(max_length=10, choices=PRIORITY_CHOICES, default='low')
    duration_hours = models.DecimalField(max_digits=5, decimal_places=2, default=Decimal('0.00'))
    scheduled_at = models.DateTimeField(null=True, blank=True)
    total_price = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal('0.00'))
    total_surcharge = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        default=Decimal('0.00'),
        help_text='Surcharge amount (e.g. trip surcharge from location) applied to this job.',
    )

    # Customer info - can be linked to Contact/Address models or provided manually
    contact = models.ForeignKey(
        Contact,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='jobs',
        help_text="Link to Contact model (optional - if provided, customer info will be populated from this)"
    )
    address = models.ForeignKey(
        Address,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='jobs',
        help_text="Link to Address model (optional - if provided, customer_address will be populated from this)"
    )
    # Customer info (freeform - can be manually provided or auto-populated from contact/address)
    customer_name = models.CharField(max_length=255, blank=True, null=True)
    customer_phone = models.CharField(max_length=30, blank=True, null=True)
    customer_email = models.EmailField(blank=True, null=True)
    customer_address = models.TextField(blank=True, null=True)
    ghl_contact_id = models.CharField(max_length=255, blank=True, null=True)

    quoted_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name='quoted_jobs')
    created_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name='created_jobs')
    created_by_email = models.EmailField(max_length=255, null=True, blank=True)

    job_type = models.CharField(max_length=20, choices=JOB_TYPE_CHOICES, default='one_time')
    repeat_every = models.PositiveIntegerField(null=True, blank=True)
    repeat_unit = models.CharField(max_length=20, choices=REPEAT_UNIT_CHOICES, null=True, blank=True)
    occurrences = models.PositiveIntegerField(null=True, blank=True)
    day_of_week = models.IntegerField(
        choices=DAY_OF_WEEK_CHOICES,
        null=True,
        blank=True,
        help_text="Day of week for weekly recurring jobs (0=Monday, 6=Sunday)"
    )

    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='pending')
    notes = models.TextField(blank=True, null=True)

    # Discount: admin can add amount or percentage; revised total = total_price - discount
    DISCOUNT_TYPE_AMOUNT = 'amount'
    DISCOUNT_TYPE_PERCENTAGE = 'percentage'
    DISCOUNT_TYPE_CHOICES = [
        (DISCOUNT_TYPE_AMOUNT, 'Amount (fixed)'),
        (DISCOUNT_TYPE_PERCENTAGE, 'Percentage'),
    ]
    discount_type = models.CharField(
        max_length=20,
        choices=DISCOUNT_TYPE_CHOICES,
        blank=True,
        null=True,
        help_text='Type of discount: fixed amount or percentage of total',
    )
    discount_value = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        default=Decimal('0.00'),
        null=True,
        blank=True,
        help_text='Discount amount in dollars, or percentage (e.g. 10 for 10%%)',
    )

    # Deposit collected before the job is completed (outside the app / GHL).
    # Deducted from the invoice at completion; never reduces total_price, so payroll is unaffected.
    deposit_amount = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        default=Decimal('0.00'),
        help_text='Deposit already received for this job (dollars). Deducted from the invoice at completion.',
    )
    deposit_note = models.CharField(
        max_length=255,
        blank=True,
        null=True,
        help_text='Deposit date, method or reference (e.g. "Zelle 10/19 ref 123").',
    )

    # Customer referral integration (separate from the generic admin discount above)
    referral_attribution = models.ForeignKey(
        'referral_app.ReferralAttribution',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='jobs',
        help_text='Referral attribution when this job belongs to a referred customer.',
    )
    apply_referral_discount = models.BooleanField(
        default=True,
        help_text='Admin can disable the referral discount for this job.',
    )
    referral_discount_amount = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        default=Decimal('0.00'),
        help_text='Friend referral discount (dollars) applied to this job.',
    )
    referral_credit_amount = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        default=Decimal('0.00'),
        help_text='Referral wallet credit (dollars) applied to this job at invoice time.',
    )

    # Payment method for completed jobs
    payment_method = models.CharField(max_length=20, choices=PAYMENT_METHOD_CHOICES, blank=True, null=True, help_text="Payment method used for this job (only for completed jobs)")
    
    # Track if completion webhook/invoice was already sent
    completion_processed = models.BooleanField(default=False, help_text="True if webhook/invoice was already sent when job was completed")
    
    # GHL invoice created when job is completed
    invoice_id = models.CharField(
        max_length=100,
        blank=True,
        null=True,
        db_index=True,
        help_text="GHL invoice _id created for this job",
    )
    invoice_status = models.CharField(
        max_length=30,
        blank=True,
        null=True,
        db_index=True,
        help_text="GHL invoice status (paid, sent, void, etc.)",
    )
    invoice_url = models.URLField(
        max_length=500,
        blank=True,
        null=True,
        help_text="Public invoice URL for this job",
    )

    # Series grouping for recurring jobs when creating independent jobs per date
    series_id = models.UUIDField(null=True, blank=True, db_index=True)
    series_sequence = models.PositiveIntegerField(null=True, blank=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at']

    # def clean(self):
    #     """Prevent status changes after completion"""
    #     if self.pk:  # Only for existing instances
    #         try:
    #             old_instance = Job.objects.get(pk=self.pk)
    #             if old_instance.status == 'completed' and self.status != 'completed':
    #                 from django.core.exceptions import ValidationError
    #                 raise ValidationError({
    #                     'status': "Cannot change status of a completed job. "
    #                             "Once a job is completed, its status cannot be modified."
    #                 })
    #         except Job.DoesNotExist:
    #             pass

    @property
    def manual_discount_amount(self):
        """Generic admin discount in dollars (amount or percentage of total_price)."""
        total = self.total_price or Decimal('0.00')
        value = self.discount_value or Decimal('0.00')
        if not self.discount_type or not value:
            return Decimal('0.00')
        if self.discount_type == self.DISCOUNT_TYPE_AMOUNT:
            return min(total, value)
        if self.discount_type == self.DISCOUNT_TYPE_PERCENTAGE:
            return min(total, total * (value / Decimal('100')))
        return Decimal('0.00')

    @property
    def effective_referral_discount(self):
        """Friend referral discount, honoring the admin override toggle."""
        if not self.apply_referral_discount:
            return Decimal('0.00')
        return self.referral_discount_amount or Decimal('0.00')

    @property
    def revised_total(self):
        """
        Total after all reductions: manual discount, referral discount (friend's
        first-job discount, if enabled) and referral wallet credit.
        """
        total = self.total_price or Decimal('0.00')
        reduced = (
            total
            - self.manual_discount_amount
            - self.effective_referral_discount
            - (self.referral_credit_amount or Decimal('0.00'))
        )
        return max(Decimal('0.00'), reduced)

    @property
    def deposit_applied(self):
        """Deposit deducted from the invoice; capped so the balance never goes negative."""
        deposit = self.deposit_amount or Decimal('0.00')
        return max(Decimal('0.00'), min(deposit, self.revised_total))

    @property
    def balance_due(self):
        """Amount the customer still owes after reductions and deposit."""
        return self.revised_total - self.deposit_applied

    def __str__(self):
        return self.title or f"Job {self.id}"


class JobServiceItem(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    job = models.ForeignKey(Job, on_delete=models.CASCADE, related_name='items')
    service = models.ForeignKey(Service, on_delete=models.SET_NULL, null=True, blank=True)
    custom_name = models.CharField(max_length=255, blank=True, null=True)
    price = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal('0.00'))
    duration_hours = models.DecimalField(max_digits=5, decimal_places=2, default=Decimal('0.00'))

    created_at = models.DateTimeField(auto_now_add=True)


class JobAssignment(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    job = models.ForeignKey(Job, on_delete=models.CASCADE, related_name='assignments')
    user = models.ForeignKey(User, on_delete=models.CASCADE)
    role = models.CharField(max_length=50, blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)


class JobTechnicianBlock(models.Model):
    """
    GHL block slot holding the time of a technician who is on a job but does not hold the
    job's customer appointment (GHL allows one technician per appointment). A block slot
    has no contact, so it never triggers the customer's appointment workflows. GHL sends no
    webhooks for block slots: this table is the only record of them.
    """
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    # SET_NULL: if a GHL delete failed when the job was deleted, the row still holds the
    # GHL event id so the block can be found and removed.
    job = models.ForeignKey(
        Job, on_delete=models.SET_NULL, null=True, blank=True, related_name='technician_blocks'
    )
    user = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name='job_blocks')
    ghl_user_id = models.CharField(max_length=255)
    ghl_event_id = models.CharField(max_length=255, unique=True)
    account = models.ForeignKey(
        'accounts.GHLAuthCredentials', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='job_technician_blocks',
    )
    location_id = models.CharField(max_length=255, blank=True, default='')
    title = models.CharField(max_length=255, blank=True, default='')
    start_time = models.DateTimeField()
    end_time = models.DateTimeField()
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"Block {self.ghl_event_id} ({self.ghl_user_id}) for job {self.job_id}"


class JobOccurrence(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    job = models.ForeignKey(Job, on_delete=models.CASCADE, related_name='schedule_occurrences')
    scheduled_at = models.DateTimeField()
    sequence = models.PositiveIntegerField()
    created_at = models.DateTimeField(auto_now_add=True)


class JobImage(models.Model):
    """Model to store images uploaded for completed jobs"""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    job = models.ForeignKey(Job, on_delete=models.CASCADE, related_name='images')
    image = models.ImageField(upload_to='job_images/%Y/%m/%d/', blank=True, null=True, help_text="Not used when storing in GHL only")
    caption = models.CharField(max_length=255, blank=True, null=True, help_text="Optional caption for the image")
    uploaded_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name='uploaded_job_images')
    ghl_file_id = models.CharField(max_length=255, blank=True, null=True, help_text="GHL media document ID after upload")
    ghl_file_url = models.URLField(max_length=500, blank=True, null=True, help_text="GHL media file URL after upload")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at']
        verbose_name = 'Job Image'
        verbose_name_plural = 'Job Images'

    def __str__(self):
        return f"Image for {self.job.title or self.job.id} - {self.created_at}"