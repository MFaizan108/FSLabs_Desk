import os
import shutil
import tempfile
from datetime import timedelta
from decimal import Decimal
from django.conf import settings
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from accounts.models import SystemSettings, User
from audit.models import AuditLog
from commissions.models import CommissionPayout, DealPayment
from communications.models import ChatMessage, ChatThread, SMSLog
from communications.services.sms import SMSService
from leads.models import Lead


class FSLabDeskSecurityAndWorkflowTests(TestCase):
    def setUp(self):
        self.tmp_private_media = tempfile.mkdtemp(prefix="fslab_private_test_")
        self.addCleanup(lambda: shutil.rmtree(self.tmp_private_media, ignore_errors=True))

        self.admin = User.objects.create_user(
            username="admin_faizan",
            email="faizan@faizansoft.site",
            password="AdminStrongPassword#1",
            first_name="Faizan",
            last_name="Admin",
            role=User.Role.ADMIN,
            is_staff=True,
            is_superuser=True,
        )
        self.hunter_a = User.objects.create_user(
            username="hunter_a",
            email="hunter_a@faizansoft.site",
            password="HunterAPassword#1",
            first_name="Ali",
            last_name="Khan",
            role=User.Role.HUNTER,
            commission_rate=Decimal("18.00"),
            is_active_hunter=True,
        )
        self.hunter_b = User.objects.create_user(
            username="hunter_b",
            email="hunter_b@faizansoft.site",
            password="HunterBPassword#1",
            first_name="Sara",
            last_name="Noor",
            role=User.Role.HUNTER,
            commission_rate=Decimal("15.00"),
            is_active_hunter=True,
        )

        self.lead_a = Lead.objects.create(
            company_name="Orion GameTech",
            contact_name="Victor Hale",
            email="victor@oriongametech.com",
            website_url="https://www.oriongametech.com/studio",
            service_needed=Lead.ServiceNeeded.UNITY_GAME,
            source=Lead.Source.LINKEDIN,
            status=Lead.Status.NEGOTIATION,
            assigned_hunter=self.hunter_a,
            estimated_value_usd=Decimal("10000.00"),
        )
        self.lead_b = Lead.objects.create(
            company_name="Private Client Beta",
            contact_name="Nadia Vance",
            email="nadia@clientbeta.io",
            website_url="https://clientbeta.io",
            service_needed=Lead.ServiceNeeded.WEBSITE,
            source=Lead.Source.COLD_EMAIL,
            status=Lead.Status.PROPOSAL_SENT,
            assigned_hunter=self.hunter_b,
            estimated_value_usd=Decimal("7500.00"),
        )

        self.thread_b_direct = ChatThread.objects.create(
            thread_type=ChatThread.ThreadType.DIRECT,
            hunter=self.hunter_b,
            admin_user=self.admin,
            subject="Direct · Sara Noor",
        )
        self.thread_b_lead = ChatThread.objects.create(
            thread_type=ChatThread.ThreadType.LEAD,
            lead=self.lead_b,
            hunter=self.hunter_b,
            subject="Private Client Beta",
        )

    # ------------------------------------------------------------------
    # 1. IDOR Isolation Tests (Leads, Notes, Chat Threads, Attachments)
    # ------------------------------------------------------------------
    def test_idor_hunter_cannot_access_other_hunters_lead_or_notes(self):
        client = Client()
        client.force_login(self.hunter_a)

        # Detail view
        resp = client.get(reverse("leads:detail", kwargs={"lead_id": self.lead_b.pk}))
        self.assertEqual(resp.status_code, 403)
        self.assertTrue(
            AuditLog.objects.filter(
                user=self.hunter_a,
                action=AuditLog.Action.ACCESS_DENIED,
                target_object=f"Lead:{self.lead_b.pk}",
            ).exists()
        )

        # Edit view
        resp_edit = client.get(reverse("leads:edit", kwargs={"lead_id": self.lead_b.pk}))
        self.assertEqual(resp_edit.status_code, 403)

        # Status update POST
        resp_status = client.post(
            reverse("leads:status_update", kwargs={"lead_id": self.lead_b.pk}),
            {"status": Lead.Status.WON},
        )
        self.assertEqual(resp_status.status_code, 403)
        self.lead_b.refresh_from_db()
        self.assertEqual(self.lead_b.status, Lead.Status.PROPOSAL_SENT)

        # Note creation POST
        resp_note = client.post(
            reverse("leads:note_create", kwargs={"lead_id": self.lead_b.pk}),
            {"content": "Injected note"},
        )
        self.assertEqual(resp_note.status_code, 403)

        # Pipeline & global search do NOT leak Hunter B's lead
        resp_pipe = client.get(reverse("leads:pipeline"))
        self.assertContains(resp_pipe, "Orion GameTech")
        self.assertNotContains(resp_pipe, "Private Client Beta")

        resp_search = client.get(reverse("leads:global_search_api") + "?q=Beta")
        self.assertEqual(resp_search.json()["results"], [])

    def test_idor_hunter_cannot_read_other_hunters_chat_or_download_attachment(self):
        with override_settings(PRIVATE_MEDIA_ROOT=self.tmp_private_media):
            secret_file = SimpleUploadedFile("proposal_secret.pdf", b"%PDF-1.4 confidential", content_type="application/pdf")
            msg = ChatMessage.objects.create(
                thread=self.thread_b_direct,
                sender=self.hunter_b,
                body="Confidential pricing for Beta",
                attachment=secret_file,
                attachment_original_name="proposal_secret.pdf",
            )

            client = Client()
            client.force_login(self.hunter_a)

            # Inbox with ?thread= pointing to Hunter B's direct thread -> 403
            resp_inbox = client.get(f"{reverse('communications:inbox')}?thread={self.thread_b_direct.pk}")
            self.assertEqual(resp_inbox.status_code, 403)

            # Thread messages API -> 403
            resp_api = client.get(
                reverse("communications:thread_messages_api", kwargs={"thread_id": self.thread_b_lead.pk})
            )
            self.assertEqual(resp_api.status_code, 403)

            # Send message API -> 403
            resp_send = client.post(
                reverse("communications:send_message_api", kwargs={"thread_id": self.thread_b_direct.pk}),
                {"body": "Snooping"},
            )
            self.assertEqual(resp_send.status_code, 403)

            # Private attachment download -> 403 for Hunter A, 200 for Hunter B & Admin
            resp_dl_a = client.get(
                reverse("communications:attachment_download", kwargs={"message_id": msg.pk})
            )
            self.assertEqual(resp_dl_a.status_code, 403)

            client.force_login(self.hunter_b)
            resp_dl_b = client.get(
                reverse("communications:attachment_download", kwargs={"message_id": msg.pk})
            )
            self.assertEqual(resp_dl_b.status_code, 200)
            resp_dl_b.close()

    # ------------------------------------------------------------------
    # 2. Duplicate Lead Detection Across Hunters (Zero Data Leak)
    # ------------------------------------------------------------------
    def test_duplicate_lead_guard_blocks_email_and_domain_without_leaking_owner(self):
        client = Client()
        client.force_login(self.hunter_b)

        # Normalized domain match (www stripped, uppercase)
        resp_domain = client.post(
            reverse("leads:create"),
            {
                "company_name": "Duplicate Orion Attempt",
                "contact_name": "Someone Else",
                "email": "different@example.com",
                "website_url": "http://ORIONGAMETECH.COM/about",
                "service_needed": Lead.ServiceNeeded.WEBSITE,
                "source": Lead.Source.UPWORK,
                "status": Lead.Status.NEW,
                "priority": Lead.Priority.MEDIUM,
                "estimated_value_usd": "3000.00",
            },
        )
        self.assertEqual(resp_domain.status_code, 200)
        self.assertContains(resp_domain, "Duplicate lead blocked")
        # Must NEVER leak Hunter A's name or company
        self.assertNotContains(resp_domain, "Ali Khan")
        self.assertNotContains(resp_domain, "hunter_a")
        self.assertNotContains(resp_domain, "Orion GameTech")
        self.assertEqual(Lead.objects.filter(company_name="Duplicate Orion Attempt").count(), 0)

        # Live duplicate-check API zero-leak verification
        resp_check = client.get(
            reverse("leads:duplicate_check_api") + "?email=VICTOR@oriongametech.com"
        )
        data = resp_check.json()
        self.assertTrue(data["duplicate"])
        self.assertNotIn("Ali", data["message"])
        self.assertNotIn("Orion", data["message"])
        self.assertNotIn("lead_url", data)

    # ------------------------------------------------------------------
    # 3. Admin-Only Endpoints Return 403 for Hunters
    # ------------------------------------------------------------------
    def test_admin_only_hunter_management_delete_and_export_return_403_for_hunters(self):
        client = Client()
        client.force_login(self.hunter_a)

        admin_get_urls = [
            reverse("accounts:hunters_list"),
            reverse("accounts:system_settings"),
            reverse("audit:logs"),
            reverse("leads:export") + "?format=csv",
            reverse("leads:export") + "?format=xlsx",
        ]
        for url in admin_get_urls:
            resp = client.get(url)
            self.assertEqual(resp.status_code, 403, f"Expected 403 for hunter GET {url}")

        admin_post_urls = [
            (reverse("accounts:hunter_create"), {"username": "rogue", "email": "r@r.com", "first_name": "R"}),
            (reverse("accounts:hunter_deactivate", kwargs={"hunter_id": self.hunter_b.pk}), {}),
            (reverse("accounts:hunter_unlock", kwargs={"hunter_id": self.hunter_b.pk}), {}),
            (reverse("accounts:hunter_reset_password", kwargs={"hunter_id": self.hunter_b.pk}), {}),
            (reverse("accounts:hunter_delete", kwargs={"hunter_id": self.hunter_b.pk}), {"confirm_username": "hunter_b"}),
            (reverse("leads:delete", kwargs={"lead_id": self.lead_a.pk}), {}),
            (reverse("commissions:record_payment", kwargs={"lead_id": self.lead_a.pk}), {"amount_received_usd": "500.00"}),
        ]
        for url, payload in admin_post_urls:
            resp = client.post(url, payload)
            self.assertEqual(resp.status_code, 403, f"Expected 403 for hunter POST {url}")

        # Verify Hunter B & Lead A still exist untouched
        self.assertTrue(User.objects.filter(pk=self.hunter_b.pk, is_active_hunter=True).exists())
        self.assertTrue(Lead.objects.filter(pk=self.lead_a.pk).exists())

    # ------------------------------------------------------------------
    # 4. Admin Hunter Provisioning, Forced Password Change & Deactivation
    # ------------------------------------------------------------------
    def test_admin_create_deactivate_and_hard_delete_hunter_lifecycle(self):
        admin_client = Client()
        admin_client.force_login(self.admin)

        # Create hunter
        resp = admin_client.post(
            reverse("accounts:hunter_create"),
            {
                "first_name": "Usman",
                "last_name": "Shah",
                "username": "usman_h",
                "email": "usman@faizansoft.site",
                "phone": "+923009998877",
                "commission_rate": "17.50",
            },
        )
        self.assertEqual(resp.status_code, 302)
        new_hunter = User.objects.get(username="usman_h")
        self.assertTrue(new_hunter.must_change_password)
        self.assertEqual(new_hunter.role, User.Role.HUNTER)

        # Newly created hunter is forced to change password before accessing dashboard
        hunter_client = Client()
        hunter_client.force_login(new_hunter)
        dash_resp = hunter_client.get(reverse("leads:dashboard"))
        self.assertRedirects(dash_resp, reverse("accounts:force_password_change"))

        # Deactivate hunter with lead reassignment -> immediately revokes session
        reassigned_lead = Lead.objects.create(
            company_name="Reassign Co",
            contact_name="Mark",
            email="mark@reassign.co",
            assigned_hunter=new_hunter,
            status=Lead.Status.CONTACTED,
            estimated_value_usd=Decimal("4000.00"),
        )
        admin_client.post(
            reverse("accounts:hunter_deactivate", kwargs={"hunter_id": new_hunter.pk}),
            {"reassign_to": self.admin.pk},
        )
        new_hunter.refresh_from_db()
        reassigned_lead.refresh_from_db()
        self.assertFalse(new_hunter.is_active_hunter)
        self.assertEqual(reassigned_lead.assigned_hunter, self.admin)

        # Existing hunter session gets booted to login immediately
        boot_resp = hunter_client.get(reverse("leads:dashboard"))
        self.assertEqual(boot_resp.status_code, 302)
        self.assertTrue(boot_resp.url.startswith(reverse("accounts:login")))

        # Hard delete requires exact typed username confirmation
        admin_client.post(
            reverse("accounts:hunter_delete", kwargs={"hunter_id": new_hunter.pk}),
            {"confirm_username": "wrong_name"},
        )
        self.assertTrue(User.objects.filter(pk=new_hunter.pk).exists())

        admin_client.post(
            reverse("accounts:hunter_delete", kwargs={"hunter_id": new_hunter.pk}),
            {"confirm_username": "usman_h", "reassign_to": self.admin.pk},
        )
        self.assertFalse(User.objects.filter(pk=new_hunter.pk).exists())

    # ------------------------------------------------------------------
    # 5. Commission Auto-Calculation from DealPayment
    # ------------------------------------------------------------------
    def test_commission_auto_calculates_from_cleared_deal_payment(self):
        # Uncleared payment -> no CommissionPayout
        pending_pay = DealPayment.objects.create(
            lead=self.lead_a,
            amount_received_usd=Decimal("2000.00"),
            payment_method=DealPayment.PaymentMethod.BANK_WIRE,
            is_cleared=False,
            recorded_by=self.admin,
        )
        self.assertFalse(CommissionPayout.objects.filter(deal_payment=pending_pay).exists())

        # Cleared payment -> auto-calculates 18% of $2,500 = $450.00
        cleared_pay = DealPayment.objects.create(
            lead=self.lead_a,
            amount_received_usd=Decimal("2500.00"),
            payment_method=DealPayment.PaymentMethod.WISE,
            is_cleared=True,
            recorded_by=self.admin,
        )
        payout = CommissionPayout.objects.get(deal_payment=cleared_pay)
        self.assertEqual(payout.hunter, self.hunter_a)
        self.assertEqual(payout.commission_rate_applied, Decimal("18.00"))
        self.assertEqual(payout.commission_amount_usd, Decimal("450.00"))
        self.assertEqual(payout.payout_status, CommissionPayout.PayoutStatus.UNPAID)

        # Admin marks payout PAID
        admin_client = Client()
        admin_client.force_login(self.admin)
        resp = admin_client.post(
            reverse("commissions:update_payout", kwargs={"payout_id": payout.pk}),
            {"payout_status": CommissionPayout.PayoutStatus.PAID, "payout_reference": "WISE-TX-991"},
        )
        self.assertEqual(resp.status_code, 302)
        payout.refresh_from_db()
        self.assertEqual(payout.payout_status, CommissionPayout.PayoutStatus.PAID)
        self.assertEqual(payout.payout_reference, "WISE-TX-991")
        self.assertIsNotNone(payout.paid_at)

    # ------------------------------------------------------------------
    # 6. SMS Service Safe Toggle & Login Lockout & Page Smoke Tests
    # ------------------------------------------------------------------
    def test_sms_service_logs_skipped_when_disabled_and_login_lockout_triggers(self):
        sms_log = SMSService.send_sms(
            to_phone="+923001234567",
            body="Test alert",
            recipient_user=self.hunter_a,
        )
        self.assertEqual(sms_log.status, SMSLog.Status.SKIPPED)
        self.assertEqual(SMSLog.objects.count(), 1)

        # Trigger 5 failed logins -> 6th returns 429 lockout
        anon = Client()
        login_url = reverse("accounts:login")
        for _ in range(5):
            r = anon.post(login_url, {"username": "hunter_a", "password": "WrongPassword!"})
            self.assertEqual(r.status_code, 200)
        locked = anon.post(login_url, {"username": "hunter_a", "password": "HunterAPassword#1"})
        self.assertEqual(locked.status_code, 429)

    def test_all_core_ui_pages_render_cleanly(self):
        admin_client = Client()
        admin_client.force_login(self.admin)
        for url in [
            reverse("leads:dashboard"),
            reverse("leads:pipeline"),
            reverse("leads:pipeline") + "?view=kanban",
            reverse("leads:create"),
            reverse("leads:detail", kwargs={"lead_id": self.lead_a.pk}),
            reverse("communications:inbox"),
            reverse("communications:notifications"),
            reverse("commissions:ledger"),
            reverse("accounts:hunters_list"),
            reverse("accounts:system_settings"),
            reverse("audit:logs"),
        ]:
            resp = admin_client.get(url)
            self.assertEqual(resp.status_code, 200, f"Expected 200 for Admin GET {url}")

    # ------------------------------------------------------------------
    # 7. WhatsApp-Style Message Ticks (delivered_at, read_at, is_read sync)
    # ------------------------------------------------------------------
    def test_chat_message_delivered_and_read_ticks_lifecycle_and_isolation(self):
        admin_client = Client()
        admin_client.force_login(self.admin)

        hunter_a_client = Client()
        hunter_a_client.force_login(self.hunter_a)

        hunter_b_client = Client()
        hunter_b_client.force_login(self.hunter_b)

        # Admin sends a message to Hunter B in Direct thread
        send_resp = admin_client.post(
            reverse("communications:send_message_api", kwargs={"thread_id": self.thread_b_direct.pk}),
            {"body": "Please confirm Beta pricing today."},
            HTTP_X_REQUESTED_WITH="XMLHttpRequest",
        )
        self.assertEqual(send_resp.status_code, 201)
        payload = send_resp.json()["message"]
        msg = ChatMessage.objects.get(pk=payload["id"])
        self.assertIsNone(msg.delivered_at)
        self.assertIsNone(msg.read_at)
        self.assertFalse(msg.is_read)
        self.assertEqual(msg.delivery_status, "sent")
        self.assertEqual(payload["delivery_status"], "sent")

        # Sender polling unread-counts must NOT mark their own message delivered
        admin_client.get(reverse("communications:unread_counts_api"))
        msg.refresh_from_db()
        self.assertIsNone(msg.delivered_at)
        self.assertIsNone(msg.read_at)

        # Unrelated Hunter A polling unread-counts must NOT mark Hunter B's message delivered
        hunter_a_client.get(reverse("communications:unread_counts_api"))
        msg.refresh_from_db()
        self.assertIsNone(msg.delivered_at)
        self.assertIsNone(msg.read_at)

        # Recipient Hunter B polls unread-counts -> delivered_at stamped, read_at still None
        poll_b = hunter_b_client.get(reverse("communications:unread_counts_api"))
        self.assertEqual(poll_b.status_code, 200)
        self.assertEqual(poll_b.json()["unread_chat"], 1)
        msg.refresh_from_db()
        self.assertIsNotNone(msg.delivered_at)
        self.assertIsNone(msg.read_at)
        self.assertFalse(msg.is_read)
        self.assertEqual(msg.delivery_status, "delivered")

        # Sender sees double gray delivered tick in Team Chat HTML
        admin_inbox_delivered = admin_client.get(
            f"{reverse('communications:inbox')}?thread={self.thread_b_direct.pk}"
        )
        self.assertContains(admin_inbox_delivered, 'data-status="delivered"')
        self.assertContains(admin_inbox_delivered, "data-chat-sound-toggle")

        # Recipient Hunter B fetches active thread messages API -> read_at + is_read=True synced
        first_delivered_at = msg.delivered_at
        read_resp = hunter_b_client.get(
            reverse("communications:thread_messages_api", kwargs={"thread_id": self.thread_b_direct.pk})
        )
        self.assertEqual(read_resp.status_code, 200)
        msg.refresh_from_db()
        self.assertEqual(msg.delivered_at, first_delivered_at)
        self.assertIsNotNone(msg.read_at)
        self.assertTrue(msg.is_read)
        self.assertEqual(msg.delivery_status, "read")

        # Sender polling thread API gets live read receipt + Team Chat renders blue double tick
        receipts_resp = admin_client.get(
            reverse("communications:thread_messages_api", kwargs={"thread_id": self.thread_b_direct.pk})
            + f"?after_id={msg.pk}"
        )
        receipts = receipts_resp.json()["receipts"]
        self.assertEqual(receipts[str(msg.pk)]["status"], "read")
        self.assertIsNotNone(receipts[str(msg.pk)]["read_at"])

        admin_inbox_read = admin_client.get(
            f"{reverse('communications:inbox')}?thread={self.thread_b_direct.pk}"
        )
        self.assertContains(admin_inbox_read, 'data-status="read"')
        self.assertContains(admin_inbox_read, "msg-tick-read")

        # Lead Detail chat tab also syncs delivered_at + read_at and renders outgoing ticks
        lead_msg = ChatMessage.objects.create(
            thread=self.thread_b_lead,
            sender=self.admin,
            body="Lead chat check-in",
        )
        self.assertEqual(lead_msg.delivery_status, "sent")

        # Hunter B opens inbox (on direct thread) -> marks lead_msg delivered too
        hunter_b_client.get(f"{reverse('communications:inbox')}?thread={self.thread_b_direct.pk}")
        lead_msg.refresh_from_db()
        self.assertIsNotNone(lead_msg.delivered_at)
        self.assertIsNone(lead_msg.read_at)
        self.assertFalse(lead_msg.is_read)

        # Hunter B opens Lead Detail -> marks lead_msg read with read_at + is_read=True
        hunter_b_client.get(reverse("leads:detail", kwargs={"lead_id": self.lead_b.pk}))
        lead_msg.refresh_from_db()
        self.assertIsNotNone(lead_msg.read_at)
        self.assertTrue(lead_msg.is_read)

        admin_lead_detail = admin_client.get(reverse("leads:detail", kwargs={"lead_id": self.lead_b.pk}))
        self.assertContains(admin_lead_detail, 'data-status="read"')

    # ------------------------------------------------------------------
    # 8. Live Online & Last Seen Status + Strict Privacy Isolation
    # ------------------------------------------------------------------
    def test_is_online_throttling_and_strict_hunter_privacy_isolation(self):
        now = timezone.now()

        # Verify is_online boundary (60s threshold)
        User.objects.filter(pk=self.hunter_b.pk).update(last_seen_at=None)
        self.hunter_b.refresh_from_db()
        self.assertFalse(self.hunter_b.is_online)

        User.objects.filter(pk=self.hunter_b.pk).update(last_seen_at=now - timedelta(seconds=90))
        self.hunter_b.refresh_from_db()
        self.assertFalse(self.hunter_b.is_online)
        self.assertIn("Last seen", self.hunter_b.last_seen_display)

        User.objects.filter(pk=self.hunter_b.pk).update(last_seen_at=now - timedelta(seconds=20))
        self.hunter_b.refresh_from_db()
        self.assertTrue(self.hunter_b.is_online)
        self.assertEqual(self.hunter_b.last_seen_display, "Online")

        # Verify API poll updates last_seen_at and throttles rapid repeat writes (25s)
        hunter_a_client = Client()
        hunter_a_client.force_login(self.hunter_a)
        User.objects.filter(pk=self.hunter_a.pk).update(last_seen_at=now - timedelta(minutes=5))
        hunter_a_client.get(reverse("communications:unread_counts_api"))
        self.hunter_a.refresh_from_db()
        self.assertTrue(self.hunter_a.is_online)
        first_seen = self.hunter_a.last_seen_at

        # Immediate second poll should NOT overwrite last_seen_at due to 25s throttle
        hunter_a_client.get(reverse("communications:unread_counts_api"))
        self.hunter_a.refresh_from_db()
        self.assertEqual(self.hunter_a.last_seen_at, first_seen)

        # Privacy test: Admin is OFFLINE (10 min ago), Hunter B is ONLINE (5 sec ago).
        # Hunter A must ONLY see Admin's offline/last-seen status, NEVER Hunter B's online status.
        User.objects.filter(pk=self.admin.pk).update(last_seen_at=now - timedelta(minutes=10))
        User.objects.filter(pk=self.hunter_b.pk).update(last_seen_at=now - timedelta(seconds=5))

        # Hunter A opens Team Chat inbox -> sees Admin as "Last seen 10m ago", NOT Online, NOT Hunter B
        inbox_a = hunter_a_client.get(reverse("communications:inbox"))
        self.assertEqual(inbox_a.status_code, 200)
        self.assertContains(inbox_a, "Last seen 10m ago")
        self.assertNotContains(inbox_a, "Sara Noor")
        self.assertNotContains(inbox_a, "hunter_b")

        # Hunter A polls unread-counts -> thread_presence only contains Hunter A's own thread with Admin status
        unread_a = hunter_a_client.get(reverse("communications:unread_counts_api")).json()
        tp = unread_a["thread_presence"]
        self.assertNotIn(str(self.thread_b_direct.pk), tp)
        for presence in tp.values():
            self.assertFalse(presence["is_online"])
            self.assertIn("Last seen", presence["label"])

        # Now bring Admin ONLINE -> Hunter A immediately sees Admin Online
        User.objects.filter(pk=self.admin.pk).update(last_seen_at=timezone.now() - timedelta(seconds=5))
        unread_a_online = hunter_a_client.get(reverse("communications:unread_counts_api")).json()
        for presence in unread_a_online["thread_presence"].values():
            self.assertTrue(presence["is_online"])
            self.assertEqual(presence["label"], "Online")

        # Admin sees Hunter B's Online status in Hunters Management and Team Chat
        admin_client = Client()
        admin_client.force_login(self.admin)
        hunters_resp = admin_client.get(reverse("accounts:hunters_list"))
        self.assertEqual(hunters_resp.status_code, 200)
        self.assertContains(hunters_resp, "Online")

        admin_thread_api = admin_client.get(
            reverse("communications:thread_messages_api", kwargs={"thread_id": self.thread_b_direct.pk})
        ).json()
        self.assertTrue(admin_thread_api["counterparty_presence"]["is_online"])
        self.assertEqual(admin_thread_api["counterparty_presence"]["label"], "Online")

    # ------------------------------------------------------------------
    # 9. Favicon Route & Logo Optimization Verification
    # ------------------------------------------------------------------
    def test_favicon_redirect_and_optimized_logo_size(self):
        anon = Client()
        resp = anon.get("/favicon.ico")
        self.assertIn(resp.status_code, (301, 302))
        self.assertEqual(resp["Location"], "/static/img/fslab-mark-hdr.png")

        logo_path = os.path.join(settings.BASE_DIR, "static", "img", "fslab-logo-hdr.png")
        self.assertTrue(os.path.exists(logo_path))
        self.assertLess(os.path.getsize(logo_path), 250 * 1024)

    # ------------------------------------------------------------------
    # 10. End-to-End Admin Add Hunter HTTP POST -> Hunter Login HTTP POST
    # ------------------------------------------------------------------
    def test_admin_http_add_hunter_then_hunter_http_login_case_insensitive_and_email(self):
        admin_client = Client()
        admin_client.force_login(self.admin)

        # Create hunter via Admin HTTP POST with mixed-case username & email
        create_resp = admin_client.post(
            reverse("accounts:hunter_create"),
            {
                "first_name": "Husnain",
                "last_name": "Yasin",
                "username": "Husnain.Yasin",
                "email": "Husnain.Yasin@FaizanSoft.Site",
                "phone": "+923001112233",
                "commission_rate": "15.00",
            },
            follow=True,
        )
        self.assertRedirects(create_resp, reverse("accounts:hunters_list"))

        # Verify one-time credentials rendered in the redirected page & popped from session
        creds = create_resp.context.get("created_hunter_creds")
        self.assertIsNotNone(creds)
        self.assertEqual(creds["username"], "husnain.yasin")
        self.assertEqual(creds["email"], "husnain.yasin@faizansoft.site")
        temp_password = creds["temp_password"]
        self.assertGreaterEqual(len(temp_password), 14)

        self.assertContains(create_resp, "createdHunterUsername")
        self.assertContains(create_resp, "createdHunterTempPassword")
        self.assertContains(create_resp, "Copy All Credentials")
        self.assertContains(create_resp, temp_password)

        # Confirm credentials are one-time (not shown on refresh)
        refresh_resp = admin_client.get(reverse("accounts:hunters_list"))
        self.assertNotContains(refresh_resp, temp_password)

        # Verify DB flags & hashed password
        hunter = User.objects.get(username="husnain.yasin")
        self.assertTrue(hunter.is_active)
        self.assertTrue(hunter.is_active_hunter)
        self.assertTrue(hunter.must_change_password)
        self.assertTrue(hunter.has_usable_password())
        self.assertNotEqual(hunter.password, temp_password)

        # Test HTTP POST login with multiple identifier variants (all redirect to forced password setup)
        login_url = reverse("accounts:login")
        force_pwd_url = reverse("accounts:force_password_change")

        for identifier, pwd_input in [
            ("husnain.yasin", temp_password),
            ("Husnain.Yasin", temp_password),
            ("  HUSNAIN.YASIN  ", f"  {temp_password}  "),
            ("@Husnain.Yasin", temp_password),
            ("HUSNAIN.YASIN@faizansoft.site", temp_password),
        ]:
            hunter_client = Client()
            login_resp = hunter_client.post(
                login_url,
                {"username": identifier, "password": pwd_input},
            )
            self.assertRedirects(
                login_resp,
                force_pwd_url,
                msg_prefix=f"Expected clean login redirect for identifier={identifier!r}",
            )

        # Complete forced password setup and verify dashboard access + subsequent login
        hunter_client = Client()
        hunter_client.post(login_url, {"username": "Husnain.Yasin", "password": temp_password})
        new_password = "MyNewSecurePassword#2026"
        change_resp = hunter_client.post(
            force_pwd_url,
            {"new_password1": new_password, "new_password2": new_password},
        )
        self.assertRedirects(change_resp, reverse("leads:dashboard"))

        hunter.refresh_from_db()
        self.assertFalse(hunter.must_change_password)
        dash_resp = hunter_client.get(reverse("leads:dashboard"))
        self.assertEqual(dash_resp.status_code, 200)

        # Logout and log back in via email (mixed-case) with the new password
        hunter_client.post(reverse("accounts:logout"))
        relogin_resp = hunter_client.post(
            login_url,
            {"username": "Husnain.Yasin@FAIZANSOFT.SITE", "password": new_password},
        )
        self.assertRedirects(relogin_resp, reverse("leads:dashboard"))

    def test_lockout_non_extending_admin_unlock_reset_password_and_deactivated_message(self):
        login_url = reverse("accounts:login")
        anon = Client()

        # Trigger 5 failed logins for hunter_a -> 6th returns 429
        for _ in range(5):
            r = anon.post(login_url, {"username": "Hunter_A", "password": "WrongPassword!"})
            self.assertEqual(r.status_code, 200)

        locked_resp = anon.post(login_url, {"username": "hunter_a", "password": "HunterAPassword#1"})
        self.assertEqual(locked_resp.status_code, 429)

        # Backdate the 5 real failures past the lockout window while keeping the recent lockout_active entry:
        # lockout_active must NOT keep the account locked or extend the lockout clock.
        old_ts = timezone.now() - timedelta(minutes=20)
        for entry in AuditLog.objects.filter(action=AuditLog.Action.FAILED_LOGIN):
            if (entry.metadata_json or {}).get("reason") != "lockout_active":
                AuditLog.objects.filter(pk=entry.pk).update(timestamp=old_ts)

        unlocked_after_expiry = anon.post(
            login_url,
            {"username": "HUNTER_A", "password": "HunterAPassword#1"},
        )
        self.assertRedirects(unlocked_after_expiry, reverse("leads:dashboard"))

        # Trigger lockout again and verify Admin Unlock button clears it immediately
        anon2 = Client()
        for _ in range(5):
            anon2.post(login_url, {"username": "hunter_a@faizansoft.site", "password": "WrongPassword!"})
        self.assertEqual(
            anon2.post(login_url, {"username": "hunter_a", "password": "HunterAPassword#1"}).status_code,
            429,
        )

        admin_client = Client()
        admin_client.force_login(self.admin)
        hunters_page = admin_client.get(reverse("accounts:hunters_list"))
        self.assertContains(hunters_page, "Locked Out")
        self.assertContains(hunters_page, "Unlock Login")

        unlock_resp = admin_client.post(
            reverse("accounts:hunter_unlock", kwargs={"hunter_id": self.hunter_a.pk})
        )
        self.assertRedirects(unlock_resp, reverse("accounts:hunters_list"))

        # Hunter A can immediately log in after Admin unlock
        post_unlock = anon2.post(login_url, {"username": "hunter_a", "password": "HunterAPassword#1"})
        self.assertRedirects(post_unlock, reverse("leads:dashboard"))

        # Admin Reset Password generates new temp password & forces password change
        reset_resp = admin_client.post(
            reverse("accounts:hunter_reset_password", kwargs={"hunter_id": self.hunter_a.pk}),
            follow=True,
        )
        self.assertRedirects(reset_resp, reverse("accounts:hunters_list"))
        reset_creds = reset_resp.context.get("created_hunter_creds")
        self.assertIsNotNone(reset_creds)
        new_temp = reset_creds["temp_password"]
        self.assertContains(reset_resp, new_temp)

        hunter_reset_client = Client()
        resp_temp = hunter_reset_client.post(
            login_url,
            {"username": "hunter_a", "password": new_temp},
        )
        self.assertRedirects(resp_temp, reverse("accounts:force_password_change"))

        # CLI management command clear_login_lockout works cleanly
        anon3 = Client()
        for _ in range(5):
            anon3.post(login_url, {"username": "hunter_b", "password": "WrongPassword!"})
        self.assertEqual(
            anon3.post(login_url, {"username": "hunter_b", "password": "HunterBPassword#1"}).status_code,
            429,
        )
        call_command("clear_login_lockout", "HUNTER_B")
        resp_after_cmd = anon3.post(login_url, {"username": "hunter_b", "password": "HunterBPassword#1"})
        self.assertRedirects(resp_after_cmd, reverse("leads:dashboard"))

        # Deactivated hunter with valid password gets explicit deactivation error (not invalid credentials)
        self.hunter_b.is_active = False
        self.hunter_b.is_active_hunter = False
        self.hunter_b.save(update_fields=["is_active", "is_active_hunter"])
        deact_client = Client()
        deact_resp = deact_client.post(
            login_url,
            {"username": "hunter_b", "password": "HunterBPassword#1"},
        )
        self.assertEqual(deact_resp.status_code, 200)
        self.assertContains(deact_resp, "deactivated")
