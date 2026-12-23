from typing import Annotated

from pydantic import StringConstraints

from app.schemas.base import StrictModel

Note = Annotated[str, StringConstraints(strip_whitespace=True, max_length=500)]


class AnalyzeSchema(StrictModel):
    explain: bool = False   


class AlertNoteSchema(StrictModel):
    note: Note | None = None