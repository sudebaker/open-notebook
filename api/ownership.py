"""Ownership checks shared by the data routers.

Ownership is a visibility boundary, not a role check. A row that belongs to
somebody else is reported exactly like a row that does not exist: the caller
gets a 404, never a 403. Keeping the two cases indistinguishable stops a
client from probing for record ids it is not allowed to see.

The helpers raise :class:`NotFoundError` with a canonical ``"<Table> not
found"`` message, which the global handler in ``api/main.py`` maps to HTTP 404.
Routers should let it propagate (or keep their existing ``except
NotFoundError`` arm) instead of translating it.
"""

from typing import Dict, Iterable, Type, TypeVar

from surrealdb import RecordID

from api.command_service import CommandService
from open_notebook.database.repository import ensure_record_id
from open_notebook.domain.base import ObjectModel, OwnedObjectModel
from open_notebook.domain.user import User
from open_notebook.exceptions import NotFoundError

ObjectT = TypeVar("ObjectT", bound=ObjectModel)
OwnedT = TypeVar("OwnedT", bound=OwnedObjectModel)


def _not_found(table_name: str) -> NotFoundError:
    """Build the canonical missing/foreign error for a table."""
    return NotFoundError(f"{table_name.capitalize()} not found")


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
        raise _not_found("user")
    return ensure_record_id(user.id)


def _is_owned_by(record, user: User) -> bool:
    """True when ``record`` carries ``user`` as its owner."""
    return str(getattr(record, "owner", "") or "") == str(user.id)


def _with_table_prefix(table_name: str, record_id: str) -> str:
    """Prefix a bare record id with its table (``abc`` -> ``table:abc``)."""
    prefix = f"{table_name}:"
    return record_id if record_id.startswith(prefix) else f"{prefix}{record_id}"


async def get_or_404(model_cls: Type[ObjectT], record_id: str) -> ObjectT:
    """Load ``record_id``, normalising a missing row to the canonical 404.

    Use this (never a bare ``model_cls.get``) when a handler fetches a row and
    then applies its own visibility check via :func:`assert_owner`: the domain
    layer's missing-row message is replaced here with the same ``"<Table> not
    found"`` text a foreign row produces, so the caller cannot tell the two
    apart. An id that names a different table is rejected as missing too:
    ``ObjectModel.get`` is polymorphic and would otherwise return (and let a
    caller act on) a row from that other table.

    Args:
        model_cls: Any :class:`ObjectModel` subclass.
        record_id: The full record id, e.g. ``"notebook:abc"``.

    Returns:
        The loaded record (ownership is not checked here).

    Raises:
        NotFoundError: The record does not exist.
    """
    table_name = getattr(model_cls, "table_name", "")
    not_found = _not_found(table_name)

    # ``ObjectModel.get`` is polymorphic: ``Note.get("source:abc")`` returns a
    # ``Source`` instead of failing. Acting on that object would read, mutate or
    # delete a row from the wrong table, and reporting the loaded table's name
    # would turn the 404 into a cross-table existence oracle. Reject a record id
    # that names another table before the database is touched.
    prefix, separator, _ = record_id.partition(":")
    if isinstance(table_name, str) and table_name and separator:
        if prefix != table_name:
            raise not_found

    try:
        record = await model_cls.get(record_id)
    except NotFoundError:
        raise not_found from None
    if record is None:
        raise not_found
    # Only real domain objects are type-checked: characterization tests patch
    # ``model_cls.get`` with lightweight stand-ins, while every persisted row is
    # an ``ObjectModel``. A loaded object of another model class can only happen
    # through the polymorphic path, and the prefix guard above already stops
    # the normal case.
    if (
        isinstance(record, ObjectModel)
        and isinstance(model_cls, type)
        and not isinstance(record, model_cls)
    ):
        raise not_found
    return record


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
    record = await get_or_404(model_cls, record_id)
    assert_owner(record, user)
    return record


async def get_owned_many_or_404(
    model_cls: Type[OwnedT], record_ids: Iterable[str], user: User
) -> Dict[str, OwnedT]:
    """Load and authorize a batch of client-supplied record ids.

    Bare ids (``"abc"``) are normalised with the model's table prefix before
    lookup. Every id goes through :func:`get_owned_or_404`, so a missing id, an
    ownerless id and a foreign id all raise the same canonical
    ``"<Table> not found"`` (404).

    The batch is all-or-nothing: the first failure aborts the whole call, so a
    caller never acts on a partial result. The returned mapping is keyed by the
    normalised id and lets a content builder consume already-authorized records
    instead of re-reading raw client ids.

    Args:
        model_cls: An :class:`OwnedObjectModel` subclass (e.g. ``Source``).
        record_ids: Client-supplied ids, bare or already prefixed.
        user: The authenticated user the request is acting for.

    Returns:
        ``{normalised_id: record}`` for every supplied id.

    Raises:
        NotFoundError: Any id is missing, ownerless or owned by somebody else.
    """
    resolved: Dict[str, OwnedT] = {}
    for record_id in record_ids:
        full_id = _with_table_prefix(model_cls.table_name, record_id)
        resolved[full_id] = await get_owned_or_404(model_cls, full_id, user)
    return resolved


async def assert_job_access(job_id: str, user: User) -> None:
    """Require that ``user`` may read or cancel the job ``job_id``.

    A job's owner is the ``user_id`` carried in its args. Unknown jobs, jobs
    owned by another account, and legacy jobs queued before ownership existed
    (no ``user_id`` key) all raise the same ``"Job not found"`` 404, so a
    caller cannot probe for job ids it cannot see. Legacy jobs are visible to
    admins only: there is no owner to match a member against, and claiming
    them would expose whichever process queued them.

    Args:
        job_id: The command record id, e.g. ``"command:abc"``.
        user: The authenticated user the request is acting for.

    Raises:
        NotFoundError: The job is missing, ownerless, or owned by somebody
            else.
    """
    try:
        job_user = await CommandService.get_job_user_id(job_id)
    except NotFoundError:
        raise _not_found("job") from None

    if job_user is None:
        # Ownerless legacy job: admins only, never claimable by a member.
        if user.role == "admin":
            return
        raise _not_found("job")

    if job_user != str(user.id):
        raise _not_found("job")


def assert_owner(record, user: User) -> None:
    """Require an already-loaded record to be owned by ``user``.

    This covers **only** the foreign case: a record owned by another account or
    with no owner raises the canonical ``"<Table> not found"`` (404), never a
    403. It cannot normalise a *missing* row, because it never sees one -- so
    load the row through :func:`get_or_404` (or :func:`get_owned_or_404`)
    before calling this. Do not pair a bare ``model_cls.get`` with this helper:
    its un-normalised missing-row message would make "missing" distinguishable
    from "not yours" again.

    Args:
        record: Any model instance that may expose an ``owner`` field.
        user: The authenticated user the request is acting for.

    Raises:
        NotFoundError: The record is not owned by ``user``.
    """
    if not _is_owned_by(record, user):
        table_name = getattr(type(record), "table_name", "") or "record"
        raise _not_found(table_name)
