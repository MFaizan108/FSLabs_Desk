import logging
import requests
from django.conf import settings

from accounts.models import SystemSettings
from communications.models import SMSLog

logger = logging.getLogger(__name__)


class SMSService:
    """
    Clean SMS gateway abstraction supporting Twilio and generic REST gateways.
    Safely toggles on/off via .env (`SMS_ENABLED`) and Admin SystemSettings,
    recording every queued, skipped, sent, or failed dispatch into SMSLog.
    """

    @staticmethod
    def is_enabled() -> bool:
        env_enabled = getattr(settings, "SMS_ENABLED", False)
        if not env_enabled:
            return False
        try:
            return SystemSettings.get_solo().sms_alerts_enabled
        except Exception:
            return env_enabled

    @classmethod
    def send_sms(cls, *, to_phone: str, body: str, recipient_user=None) -> SMSLog:
        provider = getattr(settings, "SMS_PROVIDER", "twilio").lower()
        clean_phone = (to_phone or "").strip()
        clean_body = (body or "").strip()[:1600]

        log = SMSLog.objects.create(
            recipient_user=recipient_user,
            recipient_phone=clean_phone or "N/A",
            provider=provider,
            body=clean_body,
            status=SMSLog.Status.QUEUED,
        )

        if not clean_phone:
            log.status = SMSLog.Status.FAILED
            log.error_message = "Missing recipient phone number."
            log.save(update_fields=["status", "error_message"])
            return log

        if not cls.is_enabled():
            log.status = SMSLog.Status.SKIPPED
            log.error_message = "SMS gateway disabled in environment or system settings."
            log.save(update_fields=["status", "error_message"])
            return log

        try:
            if provider == "twilio":
                msg_id = cls._dispatch_twilio(clean_phone, clean_body)
            elif provider == "generic_rest":
                msg_id = cls._dispatch_generic_rest(clean_phone, clean_body)
            else:
                raise ValueError(f"Unsupported SMS_PROVIDER: {provider}")

            log.status = SMSLog.Status.SENT
            log.provider_message_id = str(msg_id or "")[:120]
            log.save(update_fields=["status", "provider_message_id"])
        except Exception as exc:
            logger.warning("SMS dispatch failed (%s): %s", provider, exc)
            log.status = SMSLog.Status.FAILED
            log.error_message = str(exc)[:1000]
            log.save(update_fields=["status", "error_message"])

        return log

    @staticmethod
    def _dispatch_twilio(to_phone: str, body: str) -> str:
        account_sid = getattr(settings, "TWILIO_ACCOUNT_SID", "")
        auth_token = getattr(settings, "TWILIO_AUTH_TOKEN", "")
        from_number = getattr(settings, "TWILIO_FROM_NUMBER", "")
        if not (account_sid and auth_token and from_number):
            raise RuntimeError("Twilio credentials missing in .env.")

        url = f"https://api.twilio.com/2010-04-01/Accounts/{account_sid}/Messages.json"
        resp = requests.post(
            url,
            data={"To": to_phone, "From": from_number, "Body": body},
            auth=(account_sid, auth_token),
            timeout=10,
        )
        resp.raise_for_status()
        payload = resp.json()
        return payload.get("sid", "")

    @staticmethod
    def _dispatch_generic_rest(to_phone: str, body: str) -> str:
        endpoint = getattr(settings, "SMS_REST_ENDPOINT", "")
        api_key = getattr(settings, "SMS_REST_API_KEY", "")
        sender_id = getattr(settings, "SMS_REST_SENDER_ID", "FSLabDesk")
        if not endpoint:
            raise RuntimeError("SMS_REST_ENDPOINT missing in .env.")

        headers = {"Content-Type": "application/json"}
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"

        resp = requests.post(
            endpoint,
            json={"to": to_phone, "from": sender_id, "message": body},
            headers=headers,
            timeout=10,
        )
        resp.raise_for_status()
        try:
            data = resp.json()
            return data.get("id") or data.get("message_id") or "ok"
        except Exception:
            return "ok"
