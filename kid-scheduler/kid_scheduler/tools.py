"""GraphRAG tools for the Kid Scheduler CrewAI agent (read-only Relate graph).

Give every optional argument a Python default. Return JSON strings. Do not add
`from __future__ import annotations` here — CrewAI tool schemas need concrete types.
"""

import json
import logging
import re
from typing import Any, Literal, Optional

from crewai.tools import tool

from .db import assert_read_only, read

log = logging.getLogger("kid_scheduler.tools")


def _json(v: Any) -> str:
    return json.dumps(v, ensure_ascii=False, default=str)


def _ft_query(text: str) -> str:
    words = re.sub(r"[^\w]+", " ", text.lower()).replace("_", " ").strip()
    return words or "*"


def _resolve_ref(ref: str) -> dict[str, str]:
    raw = ref.strip()
    hit = read(
        """MATCH (e:Entity) WHERE e.id = $r OR toLower(e.name) = toLower($r) OR toLower(e.title) = toLower($r)
           RETURN e.id AS id LIMIT 1""",
        {"r": raw},
    )
    if hit:
        return {"id": hit[0]["id"]}
    # Family roles / aliases: "Mom", "Dad", "Nana", "Grandma", …
    alias_hit = read(
        """MATCH (c:Caregiver)
           WHERE toLower(coalesce(c.familyRole, '')) = toLower($r)
              OR any(a IN coalesce(c.aliases, []) WHERE toLower(a) = toLower($r))
           RETURN c.id AS id, c.name AS name
           ORDER BY size(c.name) LIMIT 1""",
        {"r": raw},
    )
    if alias_hit:
        return {"id": alias_hit[0]["id"]}
    # First-name / token match (e.g. "Maya" -> "Maya Chen-Okoro"), prefer people then activities.
    token = read(
        """MATCH (e:Entity)
           WHERE toLower(e.name) STARTS WITH toLower($r)
              OR toLower(e.name) CONTAINS (' ' + toLower($r) + ' ')
              OR toLower(e.name) ENDS WITH (' ' + toLower($r))
           WITH e, [x IN labels(e) WHERE x <> 'Entity'][0] AS type
           RETURN e.id AS id, e.name AS name, type
           ORDER BY CASE type
             WHEN 'Child' THEN 0 WHEN 'Caregiver' THEN 1 WHEN 'Venue' THEN 2
             WHEN 'Activity' THEN 3 WHEN 'Policy' THEN 4 WHEN 'Disruption' THEN 5 ELSE 6 END,
             size(e.name)
           LIMIT 1""",
        {"r": raw},
    )
    if token:
        return {"id": token[0]["id"]}
    suggestions = read(
        """MATCH (e:Entity) SEARCH e IN (FULLTEXT INDEX entity_text FOR $q LIMIT 5) SCORE AS score
           RETURN e.id AS id, e.name AS name""",
        {"q": _ft_query(raw)},
    )
    hint = (
        " Did you mean: " + ", ".join(f"{s['name']} ({s['id']})" for s in suggestions) + "?"
        if suggestions
        else " Use find_entities to look it up."
    )
    return {"error": f'No entity matches "{ref}".{hint}'}


@tool
def describe_graph() -> str:
    """Describe the Kid Scheduler knowledge graph: node labels with counts, relationship patterns,
    and example property keys. Call this first if unsure what is in the graph or before writing Cypher."""
    labels = read(
        """MATCH (n) UNWIND labels(n) AS label WITH label, count(*) AS count, collect(n)[0] AS sample
           RETURN label, count, [k IN keys(sample) WHERE k <> 'embedding'] AS properties ORDER BY label"""
    )
    patterns = read(
        """MATCH (a)-[r]->(b)
           WITH [x IN labels(a) WHERE x <> 'Entity'][0] AS from, type(r) AS rel,
                [x IN labels(b) WHERE x <> 'Entity'][0] AS to
           RETURN from, rel, to, count(*) AS count ORDER BY rel, from, to""",
        limit=200,
    )
    return _json(
        {
            "labels": labels,
            "patterns": patterns,
            "notes": [
                "Domain nodes (Child, Caregiver, Activity, Venue, Policy, Disruption, Slot) also have :Entity with id + name.",
                "Caregivers have familyRole + aliases (Mom, Dad, Nana, Grandma, Grandpa, Sitter) — resolve those literally.",
                "Text lives in (:Document)-[:HAS_CHUNK]->(:Chunk {text}); chunks link via [:MENTIONS].",
                'Disruption.date is a Cypher DATE; compare with date("2026-10-01").',
            ],
        }
    )


@tool
def search_family_knowledge(query: str, k: int = 5) -> str:
    """Search family policies, disruption writeups and guides (full-text over text chunks).
    Each hit lists entities it mentions (kids, caregivers, activities, venues, policies, disruptions).
    k = how many chunks (1-10)."""
    k = max(1, min(int(k), 10))
    rows = read(
        f"""MATCH (c:Chunk) SEARCH c IN (FULLTEXT INDEX chunk_text FOR $q LIMIT {k}) SCORE AS score
            MATCH (d:Document)-[:HAS_CHUNK]->(c)
            OPTIONAL MATCH (c)-[:MENTIONS]->(e:Entity)
            WITH d, c, score, collect(DISTINCT {{id: e.id, name: e.name, type: [x IN labels(e) WHERE x <> 'Entity'][0]}}) AS mentions
            RETURN c.id AS chunkId, d.title AS document, d.kind AS kind, c.heading AS section, c.text AS text,
                   round(score * 10000) / 10000 AS score, [m IN mentions WHERE m.id IS NOT NULL] AS mentions
            ORDER BY score DESC""",
        {"q": _ft_query(query)},
    )
    log.info("search_family_knowledge q=%r hits=%d", query, len(rows))
    return _json({"hits": rows})


@tool
def find_entities(
    query: str,
    type: Optional[
        Literal["Child", "Caregiver", "Activity", "Venue", "Policy", "Disruption", "Slot"]
    ] = None,
    k: int = 8,
) -> str:
    """Find kids, caregivers, activities, venues, policies or disruptions by fuzzy name.
    Optionally restrict to one type. Returns ids for other tools."""
    rows = read(
        """MATCH (e:Entity) SEARCH e IN (FULLTEXT INDEX entity_text FOR $q LIMIT 50) SCORE AS score
           WITH e, score, [x IN labels(e) WHERE x <> 'Entity'][0] AS type
           WHERE $type IS NULL OR type = $type
           RETURN e.id AS id, e.name AS name, type, e.familyRole AS familyRole,
                  e.aliases AS aliases, e.description AS description, score
           ORDER BY score DESC LIMIT $k""",
        {"q": _ft_query(query), "type": type, "k": max(1, min(int(k), 20))},
    )
    return _json({"entities": rows})


@tool
def get_child_schedule(child: str = "") -> str:
    """Weekly schedule for one child (id or name) or the whole family if child is empty.
    Returns activities with day/time, venue, primary driver and backups."""
    if child.strip():
        ref = _resolve_ref(child)
        if "error" in ref:
            return _json(ref)
        rows = read(
            """MATCH (ch:Child {id: $id})-[:ENROLLED_IN]->(a:Activity)-[:AT_VENUE]->(v:Venue)
               OPTIONAL MATCH (d:Caregiver)-[:DRIVES]->(a)
               OPTIONAL MATCH (b:Caregiver)-[:BACKUP_DRIVER_FOR]->(a)
               RETURN ch.name AS child, a.id AS activityId, a.name AS activity, a.kind AS kind,
                      a.day AS day, a.start AS start, a.end AS end, v.name AS venue,
                      collect(DISTINCT d.name) AS drivers, collect(DISTINCT b.name) AS backups, a.gear AS gear
               ORDER BY a.day, a.start""",
            {"id": ref["id"]},
        )
    else:
        rows = read(
            """MATCH (ch:Child)-[:ENROLLED_IN]->(a:Activity)-[:AT_VENUE]->(v:Venue)
               OPTIONAL MATCH (d:Caregiver)-[:DRIVES]->(a)
               OPTIONAL MATCH (b:Caregiver)-[:BACKUP_DRIVER_FOR]->(a)
               RETURN ch.name AS child, a.id AS activityId, a.name AS activity, a.kind AS kind,
                      a.day AS day, a.start AS start, a.end AS end, v.name AS venue,
                      collect(DISTINCT d.name) AS drivers, collect(DISTINCT b.name) AS backups, a.gear AS gear
               ORDER BY a.day, a.start, child"""
        )
    return _json({"schedule": rows, "count": len(rows)})


@tool
def disruption_blast_radius(source: str, max_hops: int = 3) -> str:
    """If a caregiver is delayed or a venue closes, what cascades? Pass a caregiver, venue, activity
    or disruption id/name. Returns affected kids, activities, authorized backups, related policies
    and past similar disruptions."""
    ref = _resolve_ref(source)
    if "error" in ref:
        return _json(ref)
    eid = ref["id"]
    self_rows = read(
        """MATCH (n:Entity {id: $id})
           RETURN n.id AS id, n.name AS name, n.familyRole AS familyRole, n.aliases AS aliases,
                  [x IN labels(n) WHERE x <> 'Entity'][0] AS type""",
        {"id": eid},
    )
    if not self_rows:
        return _json({"error": f'No entity with id "{eid}".'})
    etype = self_rows[0]["type"]
    hops = max(1, min(int(max_hops), 6))

    if etype == "Caregiver":
        driven = read(
            """MATCH (c:Caregiver {id: $id})-[:DRIVES]->(a:Activity)<-[:ENROLLED_IN]-(ch:Child)
               MATCH (a)-[:AT_VENUE]->(v:Venue)
               OPTIONAL MATCH (b:Caregiver)-[:BACKUP_DRIVER_FOR]->(a)
               OPTIONAL MATCH (b)-[auth:AUTHORIZED_FOR]->(ch)
               RETURN a.name AS activity, a.day AS day, a.start AS start, ch.name AS child, v.name AS venue,
                      collect(DISTINCT {name: b.name, canPickup: auth.canPickup, canDrive: auth.canDrive}) AS backups
               ORDER BY day, start""",
            {"id": eid},
        )
        past = read(
            """MATCH (d:Disruption)-[:CAUSED_BY]->(:Caregiver {id: $id})
               OPTIONAL MATCH (d)-[:RESOLVED_BY]->(r:Caregiver)
               RETURN d.id AS id, d.title AS title, d.kind AS kind, d.date AS date, r.name AS resolvedBy
               ORDER BY date DESC""",
            {"id": eid},
        )
        return _json(
            {
                "source": self_rows[0],
                "directImpact": driven,
                "pastDisruptions": past,
                "note": "Prefer backups who are AUTHORIZED_FOR the child with canPickup/canDrive true.",
            }
        )

    if etype == "Venue":
        activities = read(
            f"""MATCH (v:Venue {{id: $id}})<-[:AT_VENUE]-(a:Activity)<-[:ENROLLED_IN]-(ch:Child)
                OPTIONAL MATCH (d:Caregiver)-[:DRIVES]->(a)
                OPTIONAL MATCH (b:Caregiver)-[:BACKUP_DRIVER_FOR]->(a)
                RETURN a.name AS activity, a.day AS day, a.start AS start, ch.name AS child,
                       collect(DISTINCT d.name) AS drivers, collect(DISTINCT b.name) AS backups
                ORDER BY day, start""",
            {"id": eid},
        )
        policies = read(
            """MATCH (p:Policy)-[:COVERS]->(:Venue {id: $id})
               RETURN p.id AS id, p.name AS name, p.summary AS summary""",
            {"id": eid},
        )
        past = read(
            """MATCH (d:Disruption)-[:CAUSED_BY]->(:Venue {id: $id})
               OPTIONAL MATCH (d)-[:AFFECTED_ACTIVITY]->(a:Activity)
               RETURN d.id AS id, d.title AS title, d.kind AS kind, collect(DISTINCT a.name) AS activities
               ORDER BY d.date DESC""",
            {"id": eid},
        )
        return _json(
            {"source": self_rows[0], "affectedActivities": activities, "policies": policies, "pastDisruptions": past}
        )

    if etype == "Activity":
        rows = read(
            """MATCH (a:Activity {id: $id})<-[:ENROLLED_IN]-(ch:Child)
               MATCH (a)-[:AT_VENUE]->(v:Venue)
               OPTIONAL MATCH (d:Caregiver)-[:DRIVES]->(a)
               OPTIONAL MATCH (b:Caregiver)-[:BACKUP_DRIVER_FOR]->(a)
               OPTIONAL MATCH (p:Policy)-[:COVERS]->(v)
               OPTIONAL MATCH (dis:Disruption)-[:AFFECTED_ACTIVITY]->(a)
               RETURN a.name AS activity, ch.name AS child, v.name AS venue,
                      collect(DISTINCT d.name) AS drivers, collect(DISTINCT b.name) AS backups,
                      collect(DISTINCT {id: p.id, name: p.name, summary: p.summary}) AS policies,
                      collect(DISTINCT {id: dis.id, title: dis.title, kind: dis.kind}) AS pastDisruptions""",
            {"id": eid},
        )
        return _json({"source": self_rows[0], "impact": rows[0] if rows else {}})

    # Disruption or other: neighborhood walk
    edges = read(
        f"""MATCH (n:Entity {{id: $id}})-[r]-(m:Entity)
            RETURN type(r) AS rel, m.id AS id, m.name AS name,
                   [x IN labels(m) WHERE x <> 'Entity'][0] AS type
            ORDER BY rel, name LIMIT $limit""",
        {"id": eid, "limit": hops * 20},
        limit=100,
    )
    return _json({"source": self_rows[0], "connected": edges})


@tool
def find_backup_caregiver(child: str, activity: str = "", need_drive: bool = True) -> str:
    """Find caregivers authorized to pick up (and optionally drive) a child, preferably listed as
    backups for the activity, with no obvious same-slot conflict. child is required (id or name)."""
    cref = _resolve_ref(child)
    if "error" in cref:
        return _json(cref)
    activity_id = None
    if activity.strip():
        aref = _resolve_ref(activity)
        if "error" in aref:
            return _json(aref)
        activity_id = aref["id"]

    rows = read(
        """MATCH (cg:Caregiver)-[auth:AUTHORIZED_FOR]->(ch:Child {id: $child})
           WHERE auth.canPickup = true AND ($needDrive = false OR (auth.canDrive = true AND cg.drives = true))
           OPTIONAL MATCH (cg)-[:BACKUP_DRIVER_FOR]->(listed:Activity {id: $activity})
           OPTIONAL MATCH (target:Activity {id: $activity})
           OPTIONAL MATCH (cg)-[:DRIVES]->(other:Activity)
           WHERE target IS NOT NULL AND other.id <> target.id AND other.day = target.day
             AND other.start <= target.end AND other.end >= target.start
           WITH cg, auth, listed, collect(DISTINCT other.name) AS conflicts
           RETURN cg.id AS id, cg.name AS name, cg.role AS role, cg.phone AS phone,
                  cg.availability AS availability, auth.canPickup AS canPickup, auth.canDrive AS canDrive,
                  listed IS NOT NULL AS listedBackup, conflicts
           ORDER BY listedBackup DESC, size(conflicts) ASC, cg.name""",
        {"child": cref["id"], "activity": activity_id, "needDrive": need_drive},
    )
    return _json({"child": cref["id"], "activity": activity_id, "candidates": rows})


@tool
def check_schedule_conflicts(day: str = "") -> str:
    """Find overlapping activities for the same child, or caregiver double-booking as primary driver.
    Optionally filter by day (Mon, Tue, ... or Mon-Fri). Empty day checks the whole week."""
    day_filter = day.strip()
    child_conflicts = read(
        """MATCH (ch:Child)-[:ENROLLED_IN]->(a:Activity)
           MATCH (ch)-[:ENROLLED_IN]->(b:Activity)
           WHERE elementId(a) < elementId(b)
             AND a.day = b.day
             AND a.start < b.end AND a.end > b.start
             AND ($day = '' OR a.day = $day OR a.day = 'Mon-Fri')
           RETURN ch.name AS child, a.name AS activityA, a.day AS day, a.start AS startA, a.end AS endA,
                  b.name AS activityB, b.start AS startB, b.end AS endB
           ORDER BY day, child""",
        {"day": day_filter},
    )
    driver_conflicts = read(
        """MATCH (cg:Caregiver)-[:DRIVES]->(a:Activity)
           MATCH (cg)-[:DRIVES]->(b:Activity)
           WHERE elementId(a) < elementId(b)
             AND a.day = b.day
             AND a.start < b.end AND a.end > b.start
             AND ($day = '' OR a.day = $day)
           RETURN cg.name AS caregiver, a.name AS activityA, b.name AS activityB,
                  a.day AS day, a.start AS startA, a.end AS endA, b.start AS startB, b.end AS endB
           ORDER BY day, caregiver""",
        {"day": day_filter},
    )
    return _json(
        {
            "day": day_filter or "all",
            "childOverlaps": child_conflicts,
            "driverDoubleBooks": driver_conflicts,
            "conflictCount": len(child_conflicts) + len(driver_conflicts),
        }
    )


@tool
def past_disruptions(query: str = "", k: int = 5) -> str:
    """List past disruptions (traffic, rainouts, conflicts, venue closures) with how they were resolved.
    Optional query filters by kind/title/text; k caps results (1-10)."""
    k = max(1, min(int(k), 10))
    if query.strip():
        rows = read(
            f"""MATCH (d:Disruption) SEARCH d IN (FULLTEXT INDEX entity_text FOR $q LIMIT {k}) SCORE AS score
                OPTIONAL MATCH (d)-[:AFFECTED_CHILD]->(ch:Child)
                OPTIONAL MATCH (d)-[:AFFECTED_ACTIVITY]->(a:Activity)
                OPTIONAL MATCH (d)-[:RESOLVED_BY]->(r:Caregiver)
                OPTIONAL MATCH (d)-[:CAUSED_BY]->(src:Entity)
                RETURN d.id AS id, d.title AS title, d.kind AS kind, d.date AS date, d.severity AS severity,
                       d.resolution AS resolution, collect(DISTINCT ch.name) AS children,
                       collect(DISTINCT a.name) AS activities, r.name AS resolvedBy, src.name AS source, score
                ORDER BY score DESC""",
            {"q": _ft_query(query)},
        )
    else:
        rows = read(
            """MATCH (d:Disruption)
               OPTIONAL MATCH (d)-[:AFFECTED_CHILD]->(ch:Child)
               OPTIONAL MATCH (d)-[:AFFECTED_ACTIVITY]->(a:Activity)
               OPTIONAL MATCH (d)-[:RESOLVED_BY]->(r:Caregiver)
               OPTIONAL MATCH (d)-[:CAUSED_BY]->(src:Entity)
               RETURN d.id AS id, d.title AS title, d.kind AS kind, d.date AS date, d.severity AS severity,
                      d.resolution AS resolution, collect(DISTINCT ch.name) AS children,
                      collect(DISTINCT a.name) AS activities, r.name AS resolvedBy, src.name AS source
               ORDER BY d.date DESC LIMIT $k""",
            {"k": k},
        )
    return _json({"disruptions": rows})


@tool
def explore_neighborhood(id: str, include_docs: bool = False, limit: int = 40) -> str:
    """Show everything directly connected to an entity (kid, caregiver, activity, venue, policy,
    disruption). `id` is an entity id or name. Set include_docs to list documents that mention it."""
    resolved = _resolve_ref(id)
    if "error" in resolved:
        return _json(resolved)
    eid = resolved["id"]
    self_rows = read(
        "MATCH (n:Entity {id: $id}) RETURN n AS entity, [x IN labels(n) WHERE x <> 'Entity'][0] AS type",
        {"id": eid},
    )
    if not self_rows:
        return _json({"error": f'No entity with id "{eid}".'})
    edges = read(
        """MATCH (n:Entity {id: $id})-[r]-(m:Entity)
           RETURN CASE WHEN startNode(r) = n THEN 'out' ELSE 'in' END AS direction, type(r) AS rel,
                  properties(r) AS relProps, m.id AS id, m.name AS name,
                  [x IN labels(m) WHERE x <> 'Entity'][0] AS type
           ORDER BY rel, name LIMIT $limit""",
        {"id": eid, "limit": max(1, min(int(limit), 100))},
        limit=100,
    )
    out: dict[str, Any] = {**self_rows[0], "edges": edges}
    if include_docs:
        out["documents"] = read(
            """MATCH (n:Entity {id: $id})<-[:MENTIONS]-(:Chunk)<-[:HAS_CHUNK]-(d:Document)
               RETURN d.title AS document, d.kind AS kind, count(*) AS mentions ORDER BY mentions DESC LIMIT 10""",
            {"id": eid},
        )
    return _json(out)


@tool
def run_cypher(cypher: str, params: Optional[dict[str, Any]] = None) -> str:
    """Run a READ-ONLY Cypher query. Call describe_graph first. Writes are rejected. Cap is 50 rows.
    Always RETURN properties, not whole nodes. `params` are referenced as $name."""
    try:
        assert_read_only(cypher, params or {})
        rows = read(cypher, params or {})
        return _json({"rows": rows, "rowCount": len(rows)})
    except Exception as e:
        return _json({"error": str(e)})


GRAPH_TOOLS = [
    search_family_knowledge,
    get_child_schedule,
    disruption_blast_radius,
    find_backup_caregiver,
    check_schedule_conflicts,
    past_disruptions,
    describe_graph,
    find_entities,
    explore_neighborhood,
    run_cypher,
]
