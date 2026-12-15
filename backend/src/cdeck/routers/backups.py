from datetime import datetime

from fastapi import APIRouter, Request
from pydantic import BaseModel

router = APIRouter(tags=["backups"])


class BackupFailureRead(BaseModel):
    reason: str
    at: datetime


class BackupStatusRead(BaseModel):
    failure: BackupFailureRead | None  # the last backup's, until one succeeds


@router.get("/backups/status", response_model=BackupStatusRead)
def backup_status(request: Request) -> BackupStatusRead:
    """Whether the last backup of the database failed, and why."""
    failure = request.app.state.backup_status.failure
    return BackupStatusRead(
        failure=BackupFailureRead(reason=failure.reason, at=failure.at) if failure else None
    )
