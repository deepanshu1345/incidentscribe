"""Shared FastAPI dependencies.

`Depends()` in a default argument is the documented FastAPI style but trips
ruff's B008, and silencing the rule repo-wide would hide real bugs. The
`Annotated` form is the newer FastAPI spelling and says the same thing once,
here, instead of on every route.
"""

from typing import Annotated

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from incidentscribe.db.session import get_session

Session = Annotated[AsyncSession, Depends(get_session)]
