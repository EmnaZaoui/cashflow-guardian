import click
from flask.cli import AppGroup

from app.services import extraction_service

extraction_cli = AppGroup("extraction", help="Outils d'extraction de documents.")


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