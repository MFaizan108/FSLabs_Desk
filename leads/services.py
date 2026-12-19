import csv
import io
from django.http import HttpResponse
from django.utils import timezone
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill

from leads.models import Lead


def export_leads_csv(queryset) -> HttpResponse:
    timestamp = timezone.now().strftime("%Y%m%d_%H%M")
    response = HttpResponse(content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = f'attachment; filename="fslab_desk_leads_{timestamp}.csv"'

    writer = csv.writer(response)
    writer.writerow(
        [
            "Lead ID",
            "Company",
            "Contact Name",
            "Email",
            "Phone",
            "WhatsApp",
            "Website",
            "LinkedIn",
            "Country",
            "Niche",
            "Service Needed",
            "Source",
            "Status",
            "Priority",
            "Assigned Hunter",
            "Estimated Value (USD)",
            "Final Value (USD)",
            "Last Contacted",
            "Next Follow-up",
            "Created At",
        ]
    )

    for lead in queryset.select_related("assigned_hunter"):
        writer.writerow(
            [
                lead.lead_code,
                lead.company_name,
                lead.contact_name,
                lead.email,
                lead.phone,
                lead.whatsapp,
                lead.website_url,
                lead.linkedin_url,
                lead.country,
                lead.niche,
                lead.get_service_needed_display(),
                lead.get_source_display(),
                lead.get_status_display(),
                lead.get_priority_display(),
                lead.assigned_hunter.display_name if lead.assigned_hunter else "Unassigned",
                str(lead.estimated_value_usd),
                str(lead.final_value_usd) if lead.final_value_usd is not None else "",
                lead.last_contacted_at.strftime("%Y-%m-%d %H:%M") if lead.last_contacted_at else "",
                lead.next_followup_at.strftime("%Y-%m-%d %H:%M") if lead.next_followup_at else "",
                lead.created_at.strftime("%Y-%m-%d %H:%M"),
            ]
        )
    return response


def export_leads_xlsx(queryset) -> HttpResponse:
    timestamp = timezone.now().strftime("%Y%m%d_%H%M")
    wb = Workbook()
    ws = wb.active
    ws.title = "FSLab Desk Leads"

    headers = [
        "Lead ID",
        "Company",
        "Contact Name",
        "Email",
        "Phone",
        "Website",
        "Country",
        "Niche",
        "Service",
        "Source",
        "Status",
        "Priority",
        "Assigned Hunter",
        "Est. Value (USD)",
        "Final Value (USD)",
        "Next Follow-up",
        "Created At",
    ]
    ws.append(headers)

    header_fill = PatternFill(start_color="11161D", end_color="11161D", fill_type="solid")
    header_font = Font(color="FFFFFF", bold=True)
    for cell in ws[1]:
        cell.fill = header_fill
        cell.font = header_font

    for lead in queryset.select_related("assigned_hunter"):
        ws.append(
            [
                lead.lead_code,
                lead.company_name,
                lead.contact_name,
                lead.email,
                lead.phone,
                lead.website_url,
                lead.country,
                lead.niche,
                lead.get_service_needed_display(),
                lead.get_source_display(),
                lead.get_status_display(),
                lead.get_priority_display(),
                lead.assigned_hunter.display_name if lead.assigned_hunter else "Unassigned",
                float(lead.estimated_value_usd),
                float(lead.final_value_usd) if lead.final_value_usd is not None else None,
                lead.next_followup_at.strftime("%Y-%m-%d %H:%M") if lead.next_followup_at else "",
                lead.created_at.strftime("%Y-%m-%d %H:%M"),
            ]
        )

    buffer = io.BytesIO()
    wb.save(buffer)
    buffer.seek(0)

    response = HttpResponse(
        buffer.getvalue(),
        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )
    response["Content-Disposition"] = f'attachment; filename="fslab_desk_leads_{timestamp}.xlsx"'
    return response
