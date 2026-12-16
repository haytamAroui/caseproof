"""The selected-claim advisor never receives neighboring Word text."""
import copy
import hashlib
from datetime import UTC, datetime, timedelta

from application.litigation.content_release import ContentRelease
from apps.api.dossier_model_advisor import DossierModelAdvisor
from tests.signed_composed_rig import docx_without_custom_xml
from tests.test_dossier_model_advisor import _HEADERS, _REF, _URL, FixtureStore, make_client

_CITATION = "Article 8.101 : exact quotation."
_CLAIM = "Le juge doit prolonger le délai."
_UNSELECTED = "PRIVATE NEIGHBOR PLACEHOLDER"


class SelectionStore(FixtureStore):
    def __init__(self) -> None:
        super().__init__()
        self.original = docx_without_custom_xml([_CITATION, _CLAIM, _UNSELECTED])
        self.active_sources[0]["sha256"] = hashlib.sha256(self.original).hexdigest()
        self.report["sources"] = [dict(x) for x in self.active_sources]
        self.report["legal_check"]["rows"][0].update(
            region="word/document.xml", start=0, end=len(_CITATION), draft_context=_CITATION,
        )

    def reopen(self, bearer, case, brief, snapshot):
        report, _ = super().reopen(bearer, case, brief, snapshot)
        return report, self.original


def test_selected_claim_scope_requires_its_own_release_and_passes_only_the_preview() -> None:
    store = SelectionStore()
    before = copy.deepcopy(store.report)
    allowed = {_REF}
    extraction = []
    verification = []
    reservations = []

    def issue(token, matter, brief, digest, reference, destination):
        if reference not in allowed:
            return None
        return ContentRelease(matter, brief, digest, destination, hashlib.sha256(token.encode()).hexdigest(),
                              datetime.now(UTC) + timedelta(seconds=30), reference_id=reference)

    def extract(payload):
        extraction.append(payload)
        return {"claim_quote": _CLAIM}

    def decide(payload):
        verification.append(payload)
        return {"disposition": "possible_overstatement", "source_option": "p2"}

    def reserve(grant, stage):
        reservations.append((grant.reference_id, stage))
        return True

    advisor = DossierModelAdvisor("fixture", issue, extract, decide, reserve)
    client = make_client(store, advisor)
    url = _URL + "/selected-claim"
    read = client.get(url, headers=_HEADERS)
    assert read.headers["cache-control"] == "no-store"
    denied = read.json()["candidate"]
    assert denied["text"] == _CLAIM and denied["destination"] is None
    selected = denied["selection_id"]
    assert selected != _REF
    assert client.post(url, headers=_HEADERS, json={"selection_id": selected}).status_code == 404
    assert not extraction and not reservations

    allowed.add(selected)
    assert client.get(url, headers=_HEADERS).json()["candidate"] == {**denied, "destination": "fixture"}
    assert client.post(url, headers=_HEADERS, json={"selection_id": _REF}).status_code == 412
    assert client.post(url, headers=_HEADERS, json={"selection_id": selected, "text": "replacement"}).status_code == 422
    assert client.post(url, headers={"Authorization": "Bearer signed"}, json={"selection_id": selected}).status_code == 412
    assert not extraction and not reservations

    response = client.post(url, headers=_HEADERS, json={"selection_id": selected})
    assert response.status_code == 200 and response.json()["state"] == "advisory_only"
    advisory = response.json()["advisory"]
    assert advisory["reference_id"] == selected and advisory["draft_span"]["quote"] == _CLAIM
    assert advisory["legal_support_verified"] is False
    assert extraction == [{"draft_context": _CLAIM}]
    assert verification[0]["draft_context"] == verification[0]["draft_claim"] == _CLAIM
    assert _UNSELECTED not in str(verification) and _CITATION not in str(verification)
    assert reservations == [(selected, "extraction"), (selected, "verification")]
    assert store.report == before
    store.original = docx_without_custom_xml([_CITATION, "New claim", _UNSELECTED])
    assert client.post(url, headers=_HEADERS, json={"selection_id": selected}).status_code == 412
    assert len(extraction) == 1


def test_changed_source_between_stages_stops_selected_claim_verification() -> None:
    store = SelectionStore()
    calls = []

    def issue(token, matter, brief, digest, reference, destination):
        return ContentRelease(matter, brief, digest, destination, hashlib.sha256(token.encode()).hexdigest(),
                              datetime.now(UTC) + timedelta(seconds=30), reference_id=reference)

    def extract(payload):
        calls.append("extraction")
        store.active_sources[1]["version_id"] = "new-exhibit-version"
        return {"claim_quote": _CLAIM}

    def decide(payload):
        calls.append("verification")
        raise AssertionError("Stale scope must not reach verification")

    advisor = DossierModelAdvisor("fixture", issue, extract, decide)
    client = make_client(store, advisor)
    url = _URL + "/selected-claim"
    selected = client.get(url, headers=_HEADERS).json()["candidate"]["selection_id"]
    assert client.post(url, headers=_HEADERS, json={"selection_id": selected}).status_code == 412
    assert calls == ["extraction"]
