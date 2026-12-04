from django.core.management.base import BaseCommand

from jobtracker_app.ghl_contact_job_fields import sync_all_contact_job_fields


class Command(BaseCommand):
    help = (
        'Write each customer\'s next upcoming job (Job Scheduled Date, Status, Title, Location) '
        'to their GHL contact. Only accounts with the "Job Scheduled Date" custom field. '
        'Same work as the daily task; use it for the first fill.'
    )

    def add_arguments(self, parser):
        parser.add_argument('--location', help='GHL location id (default: every enabled account)')
        parser.add_argument('--contact', help='Only this GHL contact id')
        parser.add_argument('--dry-run', action='store_true', help='Print what would be written, change nothing')

    def handle(self, *args, **options):
        totals = sync_all_contact_job_fields(
            location_id=options.get('location'),
            contact_id=options.get('contact'),
            dry_run=options['dry_run'],
        )
        self.stdout.write(self.style.SUCCESS(str(totals)))
