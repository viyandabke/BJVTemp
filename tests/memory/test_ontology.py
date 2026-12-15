import asyncio

import rdflib

from engine.memory import CogneeMemory
from engine.memory.ontology import DEFAULT_ONTOLOGY_KEY, DEFAULT_ONTOLOGY_PATH
from engine.ports import MemorySource

SECRET = "sk-test-SECRET-value"
SW = rdflib.Namespace("https://swarm.local/ontology#")


class OntologyClient:
    def __init__(self, existing=None, fail_upload=False):
        self.existing = dict(existing or {})
        self.fail_upload = fail_upload
        self.uploads: list[str] = []
        self.remember_kwargs: list[dict] = []

    async def list_ontologies(self):
        return self.existing

    async def upload_ontology(self, key, path, description=""):
        if self.fail_upload:
            raise RuntimeError(f"Remote ontology upload failed (500): key={SECRET}")
        self.uploads.append(key)
        self.existing[key] = {"filename": path.name}
        return {"uploaded_ontologies": [{"ontology_key": key}]}

    async def remember(self, data, dataset_name="main_dataset", **kw):
        self.remember_kwargs.append(kw)
        return {"status": "running"}

    async def close(self):
        pass


def source(i: int) -> MemorySource:
    return MemorySource(id=f"s{i}", kind="note", title="t", content="c", tenant_id="t", project_id="p")


def make(tmp_path, client, key=DEFAULT_ONTOLOGY_KEY):
    return CogneeMemory(
        "https://example.invalid", SECRET, tmp_path / "o.sqlite", client=client,
        ontology_key=key, ontology_path=DEFAULT_ONTOLOGY_PATH,
    )


def test_ontology_file_declares_domain_entities_and_relations():
    g = rdflib.Graph().parse(DEFAULT_ONTOLOGY_PATH)
    classes = set(g.subjects(rdflib.RDF.type, rdflib.OWL.Class))
    props = set(g.subjects(rdflib.RDF.type, rdflib.OWL.ObjectProperty))
    for name in ["Discovery", "Constraint", "Predicate", "Candidate", "Agent", "Team", "Evidence", "Checkpoint", "Source"]:
        assert SW[name] in classes
    for name in ["discovered_by", "contradicts", "relies_on", "repairs", "evidenced_by", "recorded_in_checkpoint"]:
        assert SW[name] in props


def test_uploads_once_and_grounds_every_write(tmp_path):
    client = OntologyClient()
    mem = make(tmp_path, client)
    asyncio.run(mem.ingest_source(source(1)))
    asyncio.run(mem.ingest_source(source(2)))
    assert client.uploads == [DEFAULT_ONTOLOGY_KEY]
    assert client.remember_kwargs == [{"ontology_key": [DEFAULT_ONTOLOGY_KEY]}] * 2
    assert mem.ontology_status == "active"


def test_existing_ontology_is_not_reuploaded(tmp_path):
    client = OntologyClient(existing={DEFAULT_ONTOLOGY_KEY: {}})
    asyncio.run(make(tmp_path, client).ingest_source(source(1)))
    assert client.uploads == []
    assert client.remember_kwargs == [{"ontology_key": [DEFAULT_ONTOLOGY_KEY]}]


def test_upload_failure_writes_ungrounded_and_reports_it(tmp_path):
    client = OntologyClient(fail_upload=True)
    mem = make(tmp_path, client)
    receipt = asyncio.run(mem.ingest_source(source(1)))
    assert receipt.status == "queued"
    assert client.remember_kwargs == [{}]
    assert mem.ontology_status == "failed"
    assert SECRET not in (mem.ontology_error or "") and "***" in mem.ontology_error


def test_disabled_without_key(tmp_path):
    client = OntologyClient()
    mem = make(tmp_path, client, key=None)
    asyncio.run(mem.ingest_source(source(1)))
    assert client.remember_kwargs == [{}] and mem.ontology_status == "disabled"
