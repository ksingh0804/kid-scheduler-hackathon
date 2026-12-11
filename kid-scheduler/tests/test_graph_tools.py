"""Kid Scheduler graph tools — no LLM / Diagrid required."""

import json
import re

from kid_scheduler import tools as t


def _run(tool, **kwargs):
    return json.loads(tool.run(**kwargs))


def test_describe_graph_has_family_labels():
    out = _run(t.describe_graph)
    labels = {row["label"] for row in out["labels"]}
    for needed in ("Child", "Caregiver", "Activity", "Venue", "Policy", "Disruption"):
        assert needed in labels


def test_get_child_schedule_maya():
    out = _run(t.get_child_schedule, child="Maya")
    assert out["count"] >= 3
    names = {row["activity"] for row in out["schedule"]}
    assert any("Soccer" in n for n in names)
    assert any("Piano" in n for n in names)


def test_disruption_blast_radius_elena():
    out = _run(t.disruption_blast_radius, source="Elena Torres")
    assert out["source"]["type"] == "Caregiver"
    assert out["directImpact"]
    assert any("Maya" in (row.get("child") or "") for row in out["directImpact"])


def test_mom_alias_resolves_cleanly():
    """Family role aliases must resolve without guessing (live Tuesday traffic demo)."""
    blast = _run(t.disruption_blast_radius, source="Mom")
    assert "error" not in blast
    assert blast["source"]["type"] == "Caregiver"
    assert blast["source"]["name"] == "Priya Okoro"
    assert blast["source"].get("familyRole") == "Mom"
    assert blast["directImpact"]
    assert any("School" in (row.get("activity") or "") for row in blast["directImpact"])

    dad = _run(t.disruption_blast_radius, source="Dad")
    assert dad["source"]["name"] == "Jordan Chen"
    assert dad["source"].get("familyRole") == "Dad"

    nana = _run(t.find_entities, query="Nana", type="Caregiver", k=3)
    ids = {e["id"] for e in nana["entities"]}
    assert "cg-ruth" in ids or any(e.get("familyRole") == "Grandma" for e in nana["entities"])

    backups = _run(t.find_backup_caregiver, child="Maya", activity="Maya School Day")
    names = [c["name"] for c in backups["candidates"]]
    assert "Jordan Chen" in names  # Dad covers when Mom is late


def test_school_late_pickup_policy_in_graph():
    hits = _run(t.search_family_knowledge, query="school late pickup fee Riverside", k=5)
    titles = " ".join(h.get("document", "") + " " + (h.get("text") or "") for h in hits["hits"])
    assert re.search(r"late.?pickup|15:40|\$1", titles, re.I)


def test_find_backup_caregiver_maya_soccer():
    out = _run(t.find_backup_caregiver, child="Maya", activity="Maya U10 Soccer Practice")
    names = [c["name"] for c in out["candidates"]]
    assert "Jordan Chen" in names or "Priya Okoro" in names


def test_check_schedule_conflicts_runs():
    out = _run(t.check_schedule_conflicts)
    assert "childOverlaps" in out
    assert "driverDoubleBooks" in out
    assert isinstance(out["conflictCount"], int)


def test_past_disruptions_and_search():
    past = _run(t.past_disruptions, query="rainout")
    assert past["disruptions"]
    hits = _run(t.search_family_knowledge, query="authorized pickup", k=3)
    assert hits["hits"]


def test_run_cypher_rejects_writes():
    out = _run(t.run_cypher, cypher="CREATE (:Hacker {name: 'nope'})")
    assert "error" in out
