"""
Job custom fields on the GHL contact: Job Location, Job Title, Job Status and
Job Scheduled Date.

A GHL contact has one value per field, a customer can have many jobs. So the contact
always shows one job, the "contact job":

1. a job being worked now (service due / on the way / in progress), or finished in the
   last day, else
2. the customer's nearest upcoming pending or confirmed job.

GHL workflows count "X days before Job Scheduled Date" and check Job Status, so date and
status must describe the same job.

All of this is on only for accounts that have an active GHLCustomField row named
"Job Scheduled Date". Without that row the contact fields behave as before.
"""
import time
from datetime import timedelta, timezone as dt_timezone
from typing import Dict, List, Optional
from zoneinfo import ZoneInfo

import requests
from django.db.models import Q
from django.utils import timezone

from accounts.models import GHLAuthCredentials, GHLCustomField
from .models import Job

SCHEDULED_DATE_FIELD_NAME = 'Job Scheduled Date'
FIELD_NAMES = {
    'job_location': 'Job Location',
    'job_title': 'Job Title',
    'job_status': 'Job Status',
    'job_scheduled_date': SCHEDULED_DATE_FIELD_NAME,
}

UPCOMING_STATUSES = ('pending', 'confirmed')
IN_WORK_STATUSES = ('service_due', 'on_the_way', 'in_progress')
# A job left in "service due" for longer than this no longer holds the contact.
IN_WORK_MAX_AGE = timedelta(days=3)
# The contact keeps showing a finished job this long before it moves to the next one.
KEEP_COMPLETED_FOR = timedelta(days=1)

_GHL_CONTACT_URL = 'https://services.leadconnectorhq.com/contacts/{contact_id}'


def get_field_ids(credentials) -> Dict[str, str]:
    """{'job_status': '<ghl field id>', ...} for the fields this account has."""
    rows = GHLCustomField.objects.filter(
        account=credentials, field_name__in=FIELD_NAMES.values(), is_active=True
    ).values_list('field_name', 'ghl_field_id')
    by_name = dict(rows)
    return {key: by_name[name] for key, name in FIELD_NAMES.items() if name in by_name}


def contact_job_enabled(field_ids: Dict[str, str]) -> bool:
    return 'job_scheduled_date' in field_ids


def _wall_clock_now(credentials):
    """
    Job.scheduled_at holds the business's wall clock time stored as UTC (a 10:00 AM job
    is 10:00+00:00). "Now" in the same convention, so the two can be compared.
    """
    try:
        tz = ZoneInfo(getattr(credentials, 'timezone', None) or 'America/Chicago')
    except Exception:
        tz = ZoneInfo('America/Chicago')
    return timezone.now().astimezone(tz).replace(tzinfo=dt_timezone.utc)


def get_contact_job(ghl_contact_id: str, credentials) -> Optional[Job]:
    """The one job the GHL contact should show now, or None."""
    if not ghl_contact_id:
        return None
    jobs = Job.objects.filter(account=credentials, ghl_contact_id=ghl_contact_id)
    wall_now = _wall_clock_now(credentials)

    holding = jobs.filter(
        Q(status__in=IN_WORK_STATUSES, scheduled_at__gte=wall_now - IN_WORK_MAX_AGE)
        | Q(status='completed', updated_at__gte=timezone.now() - KEEP_COMPLETED_FOR)
    ).order_by('-updated_at').first()
    if holding:
        return holding

    start_of_today = wall_now.replace(hour=0, minute=0, second=0, microsecond=0)
    return jobs.filter(
        status__in=UPCOMING_STATUSES, scheduled_at__gte=start_of_today
    ).order_by('scheduled_at', 'created_at').first()


def get_upcoming_contact_job(ghl_contact_id: str, credentials) -> Optional[Job]:
    """
    For the daily sync: the contact job, only when it is an upcoming one. A job in work or
    just finished was written when it changed and stays on the contact; with nothing
    upcoming the contact keeps its last status, title and date.
    """
    job = get_contact_job(ghl_contact_id, credentials)
    return job if job is not None and job.status in UPCOMING_STATUSES else None


def job_to_show_on_contact(job: Job, credentials, created: bool, status_changed: bool,
                           schedule_changed: bool) -> Optional[Job]:
    """
    After `job` was saved: which job's fields go to the contact. None = write nothing.
    """
    if status_changed and job.status in IN_WORK_STATUSES + ('completed',):
        # Work on this job started or finished: always shown (on the way, completed, ...).
        return job
    contact_job = get_contact_job(job.ghl_contact_id, credentials)
    if contact_job is None:
        # No job in work and none upcoming: a new job changes nothing, an edit shows itself.
        return None if created else job
    if contact_job.pk == job.pk:
        return job
    if (
        status_changed and not created
        and job.scheduled_at and contact_job.scheduled_at
        and job.scheduled_at <= contact_job.scheduled_at
    ):
        # The job in front just left the schedule (cancelled, on hold, ...). The contact
        # shows that; the daily sync moves it to the next job.
        return job
    if schedule_changed:
        # This job was moved behind another one: the contact may still show it.
        return contact_job
    # A later job was edited. The contact keeps showing the job in front of it.
    return None


def build_job_custom_fields(job: Job, field_ids: Dict[str, str]) -> List[dict]:
    fields = []
    if 'job_location' in field_ids and job.customer_address:
        fields.append({'id': field_ids['job_location'], 'field_value': job.customer_address})
    if 'job_title' in field_ids and job.title:
        fields.append({'id': field_ids['job_title'], 'field_value': job.title})
    if 'job_status' in field_ids and job.status:
        fields.append({
            'id': field_ids['job_status'],
            'field_value': dict(Job.STATUS_CHOICES).get(job.status, job.status),
        })
    if 'job_scheduled_date' in field_ids and job.scheduled_at:
        # Wall clock date, see _wall_clock_now.
        fields.append({
            'id': field_ids['job_scheduled_date'],
            'field_value': job.scheduled_at.strftime('%Y-%m-%d'),
        })
    return fields


def put_contact_custom_fields(ghl_contact_id: str, credentials, custom_fields: List[dict]) -> bool:
    if not custom_fields:
        return True
    try:
        response = requests.put(
            _GHL_CONTACT_URL.format(contact_id=ghl_contact_id),
            headers={
                'Authorization': f'Bearer {credentials.access_token}',
                'Content-Type': 'application/json',
                'Version': '2021-07-28',
                'Accept': 'application/json',
            },
            json={'customFields': custom_fields},
            timeout=30,
        )
    except Exception as exc:
        print(f"❌ [CONTACT JOB FIELDS] {ghl_contact_id}: {exc}")
        return False
    if response.status_code in (200, 201):
        return True
    print(f"❌ [CONTACT JOB FIELDS] {ghl_contact_id}: {response.status_code} - {response.text[:300]}")
    return False


def sync_contact_job_fields(ghl_contact_id: str, credentials, field_ids: Optional[Dict[str, str]] = None,
                            dry_run: bool = False) -> Optional[Job]:
    """Write the contact job's fields to the GHL contact. Returns the job written, if any."""
    if field_ids is None:
        field_ids = get_field_ids(credentials)
    if not contact_job_enabled(field_ids):
        return None
    job = get_upcoming_contact_job(ghl_contact_id, credentials)
    if job is None:
        return None
    custom_fields = build_job_custom_fields(job, field_ids)
    if dry_run:
        return job
    return job if put_contact_custom_fields(ghl_contact_id, credentials, custom_fields) else None


def contacts_needing_sync(credentials) -> List[str]:
    """Contacts with a job upcoming, in work, or changed in the last two days."""
    wall_now = _wall_clock_now(credentials)
    start_of_today = wall_now.replace(hour=0, minute=0, second=0, microsecond=0)
    jobs = Job.objects.filter(account=credentials).exclude(ghl_contact_id__isnull=True).exclude(ghl_contact_id='')
    upcoming = jobs.filter(status__in=UPCOMING_STATUSES, scheduled_at__gte=start_of_today)
    in_work = jobs.filter(status__in=IN_WORK_STATUSES, scheduled_at__gte=wall_now - IN_WORK_MAX_AGE)
    recent = jobs.filter(updated_at__gte=timezone.now() - timedelta(days=2))
    ids = set()
    for queryset in (upcoming, in_work, recent):
        ids.update(queryset.values_list('ghl_contact_id', flat=True).distinct())
    return sorted(ids)


def sync_all_contact_job_fields(location_id: Optional[str] = None, contact_id: Optional[str] = None,
                                dry_run: bool = False, pause: float = 0.15) -> Dict[str, int]:
    """Daily sync / backfill. Only accounts with the "Job Scheduled Date" field."""
    totals = {'accounts': 0, 'contacts': 0, 'written': 0, 'no_upcoming_job': 0, 'failed': 0}
    accounts = GHLAuthCredentials.objects.all()
    if location_id:
        accounts = accounts.filter(location_id=location_id)
    for credentials in accounts:
        field_ids = get_field_ids(credentials)
        if not contact_job_enabled(field_ids):
            continue
        totals['accounts'] += 1
        contact_ids = [contact_id] if contact_id else contacts_needing_sync(credentials)
        for ghl_contact_id in contact_ids:
            totals['contacts'] += 1
            job = get_upcoming_contact_job(ghl_contact_id, credentials)
            if job is None:
                totals['no_upcoming_job'] += 1
                continue
            if dry_run:
                print(
                    f"[DRY RUN] {ghl_contact_id} | {job.customer_name} | "
                    f"{job.scheduled_at:%Y-%m-%d} | {job.get_status_display()} | {job.title}"
                )
                totals['written'] += 1
                continue
            ok = put_contact_custom_fields(ghl_contact_id, credentials, build_job_custom_fields(job, field_ids))
            totals['written' if ok else 'failed'] += 1
            if pause:
                time.sleep(pause)  # GHL allows 100 requests per 10 seconds per location
    print(f"✅ [CONTACT JOB FIELDS] sync done: {totals}")
    return totals
