from engine.memory.records import (
    dataset_name,
    discovery_to_document,
    parse_all_ids,
    parse_ids,
    source_to_document,
)


def test_dataset_name_sanitized():
    assert dataset_name("Local Tenant", "proj/One") == "swarm_local_tenant_proj_one"
    assert dataset_name("", "!!") == "swarm_default_default"


def test_discovery_document_deterministic_and_parseable(discovery):
    doc = discovery_to_document(discovery, "t1", "p1")
    assert doc == discovery_to_document(discovery, "t1", "p1")
    for line in [
        "discovery_id: disc-1", "kind: negative", "status: verified",
        "assumption_key: kv.batch_write.atomic", "assumption_operator: eq",
        "assumption_expected_value: true", "applicability_repository: kvstore",
        "applicability_snapshot: git:abc", "applicability_environment: env-1",
        "evidence_ids: ev-1", "discovered_by: agent:agent-7",
    ]:
        assert line in doc.splitlines(), line
    assert parse_ids(doc) == ("disc-1", None)


def test_values_cannot_forge_header_lines(discovery):
    doc = discovery_to_document(discovery, "t1", "p1")
    # the evidence summary contained a newline + forged id; it must stay on one line
    assert "discovery_id: forged" not in doc.splitlines()
    assert parse_ids(doc)[0] == "disc-1"


def test_source_document(source):
    doc = source_to_document(source)
    assert doc.startswith("---\nrecord_type: source\nsource_id: src-arch\n")
    assert "KV store must preserve all increments." in doc
    assert parse_ids(doc) == (None, "src-arch")


def test_parse_ids_inline_and_missing():
    assert parse_ids("blah discovery_id: d-9 and source_id: s-2 more") == ("d-9", "s-2")
    assert parse_ids("") == (None, None)
    assert parse_ids("no ids here") == (None, None)
    assert parse_all_ids("discovery_id: a x discovery_id: b discovery_id: a") == (["a", "b"], [])
