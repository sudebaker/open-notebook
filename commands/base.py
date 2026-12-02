"""Shared input model for Open Notebook commands."""

from typing import Optional

from surreal_commands import CommandInput


class OpenNotebookCommandInput(CommandInput):
    """Base input for every Open Notebook command.

    ``user_id`` is the account the job acts for, set by the API from the
    authenticated session (never from a request body). It is optional because
    jobs queued before ownership existed carry no user: those stay ownerless
    instead of being attributed to whoever later reads them, and job access
    treats them as visible to admins only.
    """

    user_id: Optional[str] = None
