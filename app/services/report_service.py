from datetime import date, datetime

from app.reporting.pdf import render_report
from app.services import dashboard_service


def financial_pdf(company, user, filters, today: date | None = None) -> tuple[bytes, str]:
    """Génère le PDF à la volée (rien n'est stocké sur le disque)."""
    data = dashboard_service.build(company, filters, today)
    pdf = render_report(data, company.name, f"{user.first_name} {user.last_name}", datetime.now())
    return pdf, f"rapport-financier-{data['as_of']}.pdf"