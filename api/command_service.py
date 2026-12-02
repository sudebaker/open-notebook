from typing import Any, Dict, List, Optional

from loguru import logger
from surreal_commands import get_command_status, submit_command

from open_notebook.database.repository import ensure_record_id, repo_query
from open_notebook.domain.user import User
from open_notebook.exceptions import InvalidInputError, NotFoundError


def _contains_nul_byte(value: Any) -> bool:
    if isinstance(value, str):
        return "\x00" in value
    if isinstance(value, dict):
        return any(
            _contains_nul_byte(k) or _contains_nul_byte(v) for k, v in value.items()
        )
    if isinstance(value, (list, tuple)):
        return any(_contains_nul_byte(v) for v in value)
    return False


class CommandService:
    """Generic service layer for command operations"""

    @staticmethod
    async def submit_command_job(
        module_name: str,  # Actually app_name for surreal-commands
        command_name: str,
        command_args: Dict[str, Any],
        context: Optional[Dict[str, Any]] = None,
    ) -> str:
        """Submit a generic command job for background processing"""
        try:
            # Ensure command modules are imported before submitting
            # This is needed because submit_command validates against local registry
            try:
                import commands.podcast_commands  # noqa: F401
            except ImportError as import_err:
                logger.error(f"Failed to import command modules: {import_err}")
                raise ValueError("Command modules not available")

            # submit_command writes the row before SurrealDB rejects a NUL
            # byte, and never returns its id; the row then breaks the
            # worker's queue query (#1558).
            if _contains_nul_byte(command_args):
                raise InvalidInputError(
                    "Command input contains a NUL byte (\\x00), "
                    "which the database can't store"
                )

            # surreal-commands expects: submit_command(app_name, command_name, args)
            cmd_id = submit_command(
                module_name,  # This is actually the app name (e.g., "open_notebook")
                command_name,  # Command name (e.g., "generate_podcast")
                command_args,  # Input data
            )
            # Convert RecordID to string if needed
            if not cmd_id:
                raise ValueError("Failed to get cmd_id from submit_command")
            cmd_id_str = str(cmd_id)
            logger.info(
                f"Submitted command job: {cmd_id_str} for {module_name}.{command_name}"
            )
            return cmd_id_str

        except Exception as e:
            logger.error(f"Failed to submit command job: {e}")
            raise

    @staticmethod
    async def get_command_status(job_id: str) -> Dict[str, Any]:
        """Get status of any command job"""
        try:
            status = await get_command_status(job_id)
            return {
                "job_id": job_id,
                "status": status.status if status else "unknown",
                "result": status.result if status else None,
                "error_message": getattr(status, "error_message", None)
                if status
                else None,
                "created": str(status.created)
                if status and hasattr(status, "created") and status.created
                else None,
                "updated": str(status.updated)
                if status and hasattr(status, "updated") and status.updated
                else None,
                "progress": getattr(status, "progress", None) if status else None,
            }
        except Exception as e:
            logger.error(f"Failed to get command status: {e}")
            raise

    @staticmethod
    async def get_job_user_id(job_id: str) -> Optional[str]:
        """Return the account carried in a job's args, or ``None`` without one.

        The API stamps ``user_id`` into every job it submits. Rows queued
        before ownership existed (and rows created outside the API) have no
        such key: they stay ownerless and are never attributed to a caller.

        Raises:
            NotFoundError: ``job_id`` is malformed or no command row exists.
        """
        # ``RecordID.parse`` raises ValueError for a string without a table
        # prefix, and a non-command id can never name a job. Both must answer
        # the canonical 404, not escape as a 500 from the router.
        if not job_id.startswith("command:") or job_id == "command:":
            raise NotFoundError("Job not found")
        try:
            record_id = ensure_record_id(job_id)
        except (TypeError, ValueError):
            raise NotFoundError("Job not found") from None

        rows = await repo_query(
            "SELECT args.user_id AS user_id FROM $job_id;",
            {"job_id": record_id},
        )
        if not rows:
            raise NotFoundError("Job not found")
        row = rows[0]
        user_id = row.get("user_id")
        if user_id is None and isinstance(row.get("args"), dict):
            # Tolerate a caller/mock that returns the whole command row instead
            # of the projected column; both shapes describe the same job.
            user_id = row["args"].get("user_id")
        return str(user_id) if user_id else None

    @staticmethod
    async def list_command_jobs(
        user_id: str,
        command_filter: Optional[str] = None,
        status_filter: Optional[str] = None,
        limit: int = 50,
    ) -> List[Dict[str, Any]]:
        """List the caller's command jobs with optional filtering.

        The owner filter is part of the query, so a member can never page
        through another account's job titles or results.
        """
        conditions = ["args.user_id = $user_id"]
        params: Dict[str, Any] = {"user_id": user_id, "limit": limit}
        if command_filter:
            conditions.append("name = $command_filter")
            params["command_filter"] = command_filter
        if status_filter:
            conditions.append("status = $status_filter")
            params["status_filter"] = status_filter

        query = (
            "SELECT * FROM command WHERE "
            + " AND ".join(conditions)
            + " ORDER BY created DESC LIMIT $limit"
        )
        return await repo_query(query, params)

    @staticmethod
    async def cancel_command_job(job_id: str, user: User) -> bool:
        """Cancel a running command job after checking the caller may see it.

        The cancellation itself remains best-effort (surreal-commands has no
        cancellation API here); authorization is not: a foreign, missing or
        ownerless job answers with the canonical 404 before anything else.
        """
        # Imported lazily: api.ownership imports this module for
        # assert_job_access, so a module-level import would be circular.
        from api.ownership import assert_job_access

        try:
            await assert_job_access(job_id, user)
            # Implementation depends on surreal-commands cancellation support
            # For now, just log the attempt
            logger.info(f"Attempting to cancel job: {job_id}")
            return True
        except Exception as e:
            logger.error(f"Failed to cancel command job: {e}")
            raise
