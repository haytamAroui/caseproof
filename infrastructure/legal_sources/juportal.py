"""No Juportal client: scoped, signed-host composition of lawyer-selected materials only.

Callbacks must use a signed session captured by the host; never accept matter, rights
or metadata attestations from the untrusted draft. No logging or network requests here.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence

from application.data_rights import Action, Decision, RightsPolicy, evaluate
from application.litigation.judgment_references import Copy, Material, Operation


class ManualJudgmentRepository:
    def __init__(
        self,
        *,
        list_for_signed_matter: Callable[[str], Sequence[Copy]],
        can_read: Callable[[str, str, str], bool],
        rights: Callable[[str, str, str], RightsPolicy | None],
        read_authorized: Callable[[str, str, str, Operation], Material | None],
    ) -> None:
        self._list = list_for_signed_matter
        self._can = can_read
        self._rights = rights
        self._read = read_authorized

    def _allowed(self, matter: str, c: Copy, *, export: bool) -> bool:
        if c.matter_id != matter or self._can(matter, c.copy_id, c.sha256) is not True:
            return False
        policy = self._rights(matter, c.copy_id, c.sha256)
        if evaluate(policy, Action.PROCESS.value, same_matter=True) != Decision.ALLOW:
            return False
        return not export or evaluate(policy, Action.EXPORT.value, same_matter=True) == Decision.ALLOW

    def visible(self, matter_id: str) -> Sequence[Copy]:
        return tuple(c for c in self._list(matter_id) if self._allowed(matter_id, c, export=False))

    def open(self, matter_id: str, selected: Copy, operation: Operation) -> Material | None:
        if operation not in {"inspect", "export_original", "export_excerpt"} or selected.state != "readable":
            return None
        current = [
            c for c in self._list(matter_id) if c.matter_id == matter_id and c.copy_id == selected.copy_id
        ]
        if len(current) != 1 or current[0] != selected:
            return None
        # The exported view and original must both recheck the *current* matter/source version rights.
        if not self._allowed(matter_id, selected, export=operation != "inspect"):
            return None
        # The actual storage read must enforce the same signed, scoped authorization atomically.
        return self._read(matter_id, selected.copy_id, selected.sha256, operation)
