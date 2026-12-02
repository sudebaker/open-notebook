"""Ownership checks shared by the data routers.

Ownership is a visibility boundary, not a role check. A row that belongs to
somebody else is reported exactly like a row that does not exist: the caller
gets a 404, never a 403. Keeping the two cases indistinguishable stops a
client from probing for record ids it is not allowed to see.

The visibility helpers raise :class:`NotFoundError`, which the global handler in
``api/main.py`` maps to HTTP 404. Routers should let it propagate (or keep
their existing ``except NotFoundError`` arm) instead of translating it.
"""

from typing import Type, TypeVar

from surrealdb import RecordID

from open_notebook.database.repository import ensure_record_id
from open_notebook.domain.base import OwnedObjectModel
from open_notebook.domain.user import User
from open_notebook.exceptions import NotFoundError

OwnedT = TypeVar("OwnedT", bound=OwnedObjectModel)


def owner_filter_id(user: User) -> RecordID:
    """Return the value to bind as ``owner = $owner_id``.

    SurrealDB does not compare a ``record<user>`` column against a plain
    string, so an owner filter bound with ``"user:1"`` matches no row. Every
    scoped query should pass the result of this function instead of the raw
    id.

    ``get_current_user`` only ever returns a saved account, so an id-less user
    is a programming error; surface it as NotFoundError (404) rather than
    letting a malformed RecordID escape as a 500.
    """
    if not user.id:
        raise NotFoundError("User not found")
    return ensure_record_id(user.id)


def _is_owned_by(record, user: User) -> bool:
    """True when ``record`` carries ``user`` as its owner."""
    return str(getattr(record, "owner", "") or "") == str(user.id)


async def get_owned_or_404(
    model_cls: Type[OwnedT], record_id: str, user: User
) -> OwnedT:
    """Load ``record_id`` and require that ``user`` owns it.

    Contract: a missing row, a row with no owner, and a row owned by a
    different account all raise :class:`NotFoundError` with the same message.
    The caller cannot tell them apart, and no record data is returned for a
    foreign row.

    Args:
        model_cls: An :class:`OwnedObjectModel` subclass (e.g. ``Notebook``).
        record_id: The full record id, e.g. ``"notebook:abc"``.
        user: The authenticated user the request is acting for.

    Returns:
        The loaded record, guaranteed to be owned by ``user``.

    Raises:
        NotFoundError: The record does not exist or belongs to someone else.
    """
    not_found = NotFoundError(f"{model_cls.table_name.capitalize()} not found")
    try:
        record = await model_cls.get(record_id)
    except NotFoundError:
        # Normalise the domain layer's "no such row" message to the same one a
        # foreign row produces, so the two cases are byte-for-byte identical.
        raise not_found from None
    if record is None or not _is_owned_by(record, user):
        raise not_found
    return record


def assert_owner(record, user: User) -> None:
    """Require an already-loaded record to be owned by ``user``.

    Use this when the caller already fetched the row (so a second lookup would
    be wasted) but still has to enforce visibility. Same contract as
    :func:`get_owned_or_404`: a foreign or ownerless row raises
    :class:`NotFoundError` (404), never a 403.

    Args:
        record: Any model instance that may expose an ``owner`` field.
        user: The authenticated user the request is acting for.

    Raises:
        NotFoundError: The record is not owned by ``user``.
    """
    if not _is_owned_by(record, user):
        raise NotFoundError("Record not found")
