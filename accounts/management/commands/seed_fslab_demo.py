from datetime import timedelta
from decimal import Decimal
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from accounts.models import SystemSettings, User
from commissions.models import CommissionPayout, DealPayment
from communications.models import ChatMessage, ChatThread, Notification
from leads.models import Lead, LeadActivity, LeadNote


class Command(BaseCommand):
    help = "Seeds realistic FSLab Desk demo data (strictly guarded against running in production)."

    def add_arguments(self, parser):
        parser.add_argument(
            "--reset",
            action="store_true",
            help="Clear existing demo leads/payouts before reseeding (blocked in production).",
        )

    def handle(self, *args, **options):
        if getattr(settings, "FSLAB_ENV", "production") == "production" or not settings.DEBUG:
            raise CommandError(
                "Refusing to run seed_fslab_demo in production (FSLAB_ENV=production or DEBUG=False)."
            )

        now = timezone.now()

        with transaction.atomic():
            if options["reset"]:
                CommissionPayout.objects.all().delete()
                DealPayment.objects.all().delete()
                ChatMessage.objects.all().delete()
                ChatThread.objects.all().delete()
                Notification.objects.all().delete()
                LeadNote.objects.all().delete()
                LeadActivity.objects.all().delete()
                Lead.objects.all().delete()

            SystemSettings.get_solo()

            admin, created = User.objects.get_or_create(
                username="faizan",
                defaults={
                    "first_name": "Faizan",
                    "last_name": "Admin",
                    "email": "faizan@faizansoft.site",
                    "role": User.Role.ADMIN,
                    "is_staff": True,
                    "is_superuser": True,
                    "commission_rate": Decimal("0.00"),
                },
            )
            if created:
                admin.set_password("AdminFSLab#2026")
                admin.save()

            hunters_spec = [
                ("hamza", "Hamza", "Raza", "hamza@faizansoft.site", "+923001112233", Decimal("15.00")),
                ("bilal", "Bilal", "Tariq", "bilal@faizansoft.site", "+923004445566", Decimal("18.00")),
                ("zainab", "Zainab", "Malik", "zainab@faizansoft.site", "+923007778899", Decimal("20.00")),
            ]
            hunters = {}
            for uname, fn, ln, email, phone, rate in hunters_spec:
                u, u_created = User.objects.get_or_create(
                    username=uname,
                    defaults={
                        "first_name": fn,
                        "last_name": ln,
                        "email": email,
                        "phone": phone,
                        "role": User.Role.HUNTER,
                        "commission_rate": rate,
                        "is_active_hunter": True,
                        "must_change_password": False,
                    },
                )
                if u_created:
                    u.set_password("HunterFSLab#2026")
                    u.save()
                hunters[uname] = u

                thread, _ = ChatThread.objects.get_or_create(
                    thread_type=ChatThread.ThreadType.DIRECT,
                    hunter=u,
                    defaults={"admin_user": admin, "subject": f"Direct · {u.display_name}"},
                )
                if not thread.messages.exists():
                    ChatMessage.objects.create(
                        thread=thread,
                        sender=admin,
                        body=f"Welcome to FSLab Desk, {u.first_name}. Drop priority client blockers or proposal reviews here.",
                    )

            demo_leads = [
                {
                    "company_name": "Kestrel Logistics Ltd",
                    "contact_name": "Marcus Vance",
                    "email": "mvance@kestrellogistics.co.uk",
                    "phone": "+44 20 7946 0912",
                    "website_url": "https://kestrellogistics.co.uk",
                    "country": "United Kingdom",
                    "niche": "Freight & Fleet SaaS",
                    "service_needed": Lead.ServiceNeeded.WEBSITE,
                    "source": Lead.Source.LINKEDIN,
                    "status": Lead.Status.WON,
                    "priority": Lead.Priority.HIGH,
                    "assigned_hunter": hunters["hamza"],
                    "estimated_value_usd": Decimal("6800.00"),
                    "final_value_usd": Decimal("7200.00"),
                    "last_contacted_at": now - timedelta(days=2),
                    "next_followup_at": None,
                },
                {
                    "company_name": "Veloce Mobile Studios",
                    "contact_name": "Sofia Conti",
                    "email": "sofia@velocestudios.io",
                    "phone": "+39 02 5550 1834",
                    "website_url": "https://velocestudios.io",
                    "country": "Italy",
                    "niche": "Hyper-Casual Mobile Games",
                    "service_needed": Lead.ServiceNeeded.UNITY_GAME,
                    "source": Lead.Source.COLD_EMAIL,
                    "status": Lead.Status.NEGOTIATION,
                    "priority": Lead.Priority.URGENT,
                    "assigned_hunter": hunters["bilal"],
                    "estimated_value_usd": Decimal("14500.00"),
                    "final_value_usd": None,
                    "last_contacted_at": now - timedelta(hours=14),
                    "next_followup_at": now - timedelta(hours=2),
                },
                {
                    "company_name": "MedPulse Clinics",
                    "contact_name": "Dr. Omar Al-Mansoor",
                    "email": "omar@medpulse.ae",
                    "phone": "+971 50 555 8120",
                    "website_url": "https://medpulse.ae",
                    "country": "UAE",
                    "niche": "Healthcare Booking",
                    "service_needed": Lead.ServiceNeeded.ANDROID_APP,
                    "source": Lead.Source.REFERRAL,
                    "status": Lead.Status.PROPOSAL_SENT,
                    "priority": Lead.Priority.HIGH,
                    "assigned_hunter": hunters["zainab"],
                    "estimated_value_usd": Decimal("9500.00"),
                    "final_value_usd": None,
                    "last_contacted_at": now - timedelta(days=1),
                    "next_followup_at": now + timedelta(hours=3),
                },
                {
                    "company_name": "Northstar FinOps",
                    "contact_name": "Claire Bennett",
                    "email": "claire@northstarfinops.com",
                    "phone": "+1 415 555 0149",
                    "website_url": "https://northstarfinops.com",
                    "country": "United States",
                    "niche": "B2B Accounting",
                    "service_needed": Lead.ServiceNeeded.CUSTOM,
                    "source": Lead.Source.UPWORK,
                    "status": Lead.Status.REPLIED,
                    "priority": Lead.Priority.MEDIUM,
                    "assigned_hunter": hunters["hamza"],
                    "estimated_value_usd": Decimal("5400.00"),
                    "final_value_usd": None,
                    "last_contacted_at": now - timedelta(days=1),
                    "next_followup_at": now + timedelta(days=1),
                },
                {
                    "company_name": "Nordic Craft Commerce",
                    "contact_name": "Henrik Lind",
                    "email": "henrik@nordiccraft.se",
                    "phone": "+46 8 555 0931",
                    "website_url": "https://nordiccraft.se",
                    "country": "Sweden",
                    "niche": "D2C E-Commerce",
                    "service_needed": Lead.ServiceNeeded.WEBSITE,
                    "source": Lead.Source.LINKEDIN,
                    "status": Lead.Status.CONTACTED,
                    "priority": Lead.Priority.MEDIUM,
                    "assigned_hunter": hunters["bilal"],
                    "estimated_value_usd": Decimal("3800.00"),
                    "final_value_usd": None,
                    "last_contacted_at": now - timedelta(days=3),
                    "next_followup_at": now + timedelta(hours=1),
                },
                {
                    "company_name": "Apex Arena Esports",
                    "contact_name": "Devon Brooks",
                    "email": "devon@apexarena.gg",
                    "phone": "+1 310 555 0177",
                    "website_url": "https://apexarena.gg",
                    "country": "United States",
                    "niche": "Gaming Tournaments",
                    "service_needed": Lead.ServiceNeeded.UNITY_GAME,
                    "source": Lead.Source.FACEBOOK,
                    "status": Lead.Status.WON,
                    "priority": Lead.Priority.HIGH,
                    "assigned_hunter": hunters["zainab"],
                    "estimated_value_usd": Decimal("11000.00"),
                    "final_value_usd": Decimal("12000.00"),
                    "last_contacted_at": now - timedelta(days=5),
                    "next_followup_at": None,
                },
                {
                    "company_name": "Stratos Drone Survey",
                    "contact_name": "Liam Gallagher",
                    "email": "liam@stratosdrones.au",
                    "phone": "+61 2 5550 8821",
                    "website_url": "https://stratosdrones.au",
                    "country": "Australia",
                    "niche": "Aerial Mapping",
                    "service_needed": Lead.ServiceNeeded.ANDROID_APP,
                    "source": Lead.Source.COLD_EMAIL,
                    "status": Lead.Status.NEW,
                    "priority": Lead.Priority.LOW,
                    "assigned_hunter": hunters["hamza"],
                    "estimated_value_usd": Decimal("4200.00"),
                    "final_value_usd": None,
                    "last_contacted_at": None,
                    "next_followup_at": now + timedelta(days=2),
                },
            ]

            created_leads = []
            for item in demo_leads:
                lead, was_created = Lead.objects.get_or_create(
                    normalized_email=item["email"].lower(),
                    defaults=item,
                )
                created_leads.append(lead)
                if was_created:
                    LeadActivity.objects.create(
                        lead=lead,
                        actor=lead.assigned_hunter,
                        action_type=LeadActivity.ActionType.CREATED,
                        new_value=f"{lead.get_status_display()} · ${lead.deal_value_usd}",
                    )
                    LeadNote.objects.create(
                        lead=lead,
                        author=lead.assigned_hunter,
                        content=f"Initial qualification completed with {lead.contact_name}. Scope focused on {lead.get_service_needed_display()}.",
                    )
                    lt, _ = ChatThread.objects.get_or_create(
                        thread_type=ChatThread.ThreadType.LEAD,
                        lead=lead,
                        defaults={"hunter": lead.assigned_hunter, "subject": f"{lead.company_name} ({lead.lead_code})"},
                    )
                    ChatMessage.objects.create(
                        thread=lt,
                        sender=lead.assigned_hunter,
                        body=f"Added {lead.company_name} to pipeline. Ready for technical estimate review.",
                    )

            # Record cleared payments on WON leads to populate auto-calculated commissions
            won_kestrel = Lead.objects.filter(normalized_email="mvance@kestrellogistics.co.uk").first()
            if won_kestrel and not won_kestrel.payments.exists():
                p1 = DealPayment.objects.create(
                    lead=won_kestrel,
                    amount_received_usd=Decimal("3600.00"),
                    payment_method=DealPayment.PaymentMethod.WISE,
                    is_cleared=True,
                    received_date=(now - timedelta(days=10)).date(),
                    notes="50% kickoff milestone deposit",
                    recorded_by=admin,
                )
                payout1 = p1.commission_payout
                payout1.payout_status = CommissionPayout.PayoutStatus.PAID
                payout1.payout_reference = "WISE-884102"
                payout1.paid_at = now - timedelta(days=6)
                payout1.save()

                DealPayment.objects.create(
                    lead=won_kestrel,
                    amount_received_usd=Decimal("3600.00"),
                    payment_method=DealPayment.PaymentMethod.WISE,
                    is_cleared=True,
                    received_date=(now - timedelta(days=1)).date(),
                    notes="Final delivery milestone",
                    recorded_by=admin,
                )

            won_apex = Lead.objects.filter(normalized_email="devon@apexarena.gg").first()
            if won_apex and not won_apex.payments.exists():
                DealPayment.objects.create(
                    lead=won_apex,
                    amount_received_usd=Decimal("6000.00"),
                    payment_method=DealPayment.PaymentMethod.BANK_WIRE,
                    is_cleared=True,
                    received_date=(now - timedelta(days=3)).date(),
                    notes="Phase 1 Unity multiplayer prototype milestone",
                    recorded_by=admin,
                )

        self.stdout.write(self.style.SUCCESS("FSLab Desk demo data seeded cleanly."))
        self.stdout.write("  Admin login:  faizan / AdminFSLab#2026")
        self.stdout.write("  Hunter login: hamza, bilal, or zainab / HunterFSLab#2026")
