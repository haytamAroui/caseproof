"""Protected manual dispatch boundary for the Luna signed dossier fixture."""

from collections.abc import Mapping


def is_luna_fixture_dispatch(environ: Mapping[str, str]) -> bool:
    """Permit only the existing protected, manually dispatched synthetic workflow."""
    return (
        environ.get("GITHUB_REPOSITORY") == "haytamAroui/caseproof"
        and environ.get("GITHUB_REF") == "refs/heads/feat/luna-multipass-review-queue"
        and environ.get("GITHUB_EVENT_NAME") == "workflow_dispatch"
        and environ.get("GITHUB_WORKFLOW_REF")
        == "haytamAroui/caseproof/.github/workflows/dossier-live.yml@refs/heads/feat/luna-multipass-review-queue"
    )
