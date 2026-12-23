import click
from flask.cli import AppGroup

from app.extensions import db
from app.models import Company
from app.services import extraction_service, risk_agent_service, risk_service

extraction_cli = AppGroup("extraction", help="Outils d'extraction de documents.")
risks_cli = AppGroup("risks", help="Analyse des risques de trésorerie.")


@extraction_cli.command("process-pending")
@click.option("--stale-minutes", default=30, show_default=True,
              help="Les documents PROCESSING plus anciens sont remis en attente.")
def process_pending(stale_minutes):
    """Traite les documents UPLOADED (ex. après un crash ou avec EXTRACTION_AUTO=false)."""
    reset = extraction_service.reset_stale(stale_minutes)
    if reset:
        click.echo(f"{reset} document(s) bloqué(s) remis en attente.")
    ids = extraction_service.pending_ids()
    for index, doc_id in enumerate(ids, start=1):
        click.echo(f"[{index}/{len(ids)}] {doc_id}")
        extraction_service.process_document(doc_id)
    click.echo("Terminé.")


@risks_cli.command("analyze-all")
@click.option("--explain/--no-explain", default=False,
              help="Génère aussi l'explication de l'agent (Ollama), entreprise par entreprise.")
def analyze_all(explain):
    """Analyse les risques de toutes les entreprises actives (à planifier chaque jour)."""
    companies = db.session.scalars(db.select(Company).where(Company.is_active.is_(True))).all()
    for company in companies:
        try:
            assessment = risk_service.analyze(company)
            if explain:
                risk_agent_service.request_explanation(assessment, force_sync=True)
            click.echo(f"{company.name} : niveau {assessment.level}, {assessment.risk_count} risque(s).")
        except Exception as exc:  
            db.session.rollback()
            click.echo(f"{company.name} : ÉCHEC ({exc})")
    click.echo("Terminé.")