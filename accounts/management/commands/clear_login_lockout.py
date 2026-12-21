from django.core.management.base import BaseCommand, CommandError

from accounts.backends import resolve_user_by_identifier
from audit.utils import clear_all_login_lockouts, clear_login_lockout_for_user


class Command(BaseCommand):
    help = "Clear recent FAILED_LOGIN lockout entries for a specific user (username or email) or all users."

    def add_arguments(self, parser):
        parser.add_argument(
            "identifiers",
            nargs="*",
            help="Username(s) or email(s) to unlock.",
        )
        parser.add_argument(
            "--all",
            action="store_true",
            help="Clear all active login lockout entries within the lockout window.",
        )

    def handle(self, *args, **options):
        if options["all"]:
            deleted = clear_all_login_lockouts()
            self.stdout.write(self.style.SUCCESS(f"Cleared {deleted} recent FAILED_LOGIN lockout entry(ies)."))
            return

        identifiers = options["identifiers"]
        if not identifiers:
            raise CommandError("Provide at least one username/email or pass --all.")

        total_deleted = 0
        for raw in identifiers:
            user = resolve_user_by_identifier(raw)
            if user is not None:
                deleted = clear_login_lockout_for_user(user)
                self.stdout.write(
                    self.style.SUCCESS(
                        f"Cleared {deleted} recent FAILED_LOGIN entry(ies) for user '{user.username}' ({user.email})."
                    )
                )
                total_deleted += deleted
            else:
                deleted = clear_login_lockout_for_user(None, extra_identifiers=[raw])
                self.stdout.write(
                    self.style.WARNING(
                        f"No user matched '{raw}', cleared {deleted} matching FAILED_LOGIN entry(ies)."
                    )
                )
                total_deleted += deleted

        self.stdout.write(self.style.SUCCESS(f"Done. Total entries cleared: {total_deleted}."))
