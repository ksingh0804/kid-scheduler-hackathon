"""Build data/family.rl from data/seed/entities.json + data/docs/**.md

    uv run graph-build

Two-layer GraphRAG shape:

  Domain graph   (:Child)-[:ENROLLED_IN]->(:Activity)-[:AT_VENUE]->(:Venue)
                 (:Caregiver)-[:AUTHORIZED_FOR {canPickup,canDrive}]->(:Child)
                 (:Caregiver)-[:DRIVES|BACKUP_DRIVER_FOR]->(:Activity)
                 (:Caregiver)-[:AVAILABLE_SLOT]->(:Slot)
                 (:Policy)-[:COVERS]->(:Venue|:Activity)
                 (:Disruption)-[:AFFECTED_ACTIVITY|AFFECTED_CHILD|CAUSED_BY|RESOLVED_BY]->(...)

  Lexical graph  (:Document)-[:HAS_CHUNK]->(:Chunk)-[:MENTIONS]->(:Entity)
                 (:Document)-[:ABOUT]->(:Entity)
"""

import datetime as dt
import json
import os
import re
import shutil
from pathlib import Path

import relate

OUT = Path(os.environ.get("GRAPH_PATH", "data/family.rl")).resolve()
SEED = Path("data/seed/entities.json").resolve()
DOCS = Path("data/docs").resolve()


def parse_doc(file: Path) -> dict:
    """Tiny frontmatter parser; one chunk per '## ' section."""
    raw = file.read_text()
    m = re.match(r"^---\n(.*?)\n---\n(.*)$", raw, re.S)
    fm: dict = {}
    body = m[2] if m else raw
    for line in (m[1] if m else "").split("\n"):
        kv = re.match(r"^(\w+):\s*(.*)$", line)
        if not kv:
            continue
        val = kv[2].strip()
        fm[kv[1]] = (
            [s.strip() for s in val[1:-1].split(",") if s.strip()]
            if val.startswith("[")
            else re.sub(r'^"(.*)"$', r"\1", val)
        )
    chunks = []
    for sec in (s.strip() for s in re.split(r"^## ", body, flags=re.M)):
        if not sec:
            continue
        heading, _, rest = sec.partition("\n")
        if rest.strip():
            chunks.append({"heading": re.sub(r"^#+\s*", "", heading).strip(), "text": rest.strip()})
    did = fm.get("id") or file.stem
    return {
        "id": did,
        "title": fm.get("title") or did,
        "kind": fm.get("kind") or "note",
        "date": fm.get("date"),
        "about": fm.get("about") or [],
        "chunks": chunks,
    }


def _clear_out(path: Path) -> None:
    """Relate .rl paths are files (or leftover dirs); make graph-build idempotent."""
    if path.is_dir():
        shutil.rmtree(path, ignore_errors=True)
    elif path.exists() or path.is_symlink():
        path.unlink(missing_ok=True)


def main() -> None:
    seed = json.loads(SEED.read_text())
    docs = [parse_doc(p) for p in sorted(DOCS.rglob("*.md"))]
    _clear_out(OUT)
    db = relate.Database(str(OUT))
    q = db.execute

    caregivers = [
        {
            **cg,
            "familyRole": cg.get("familyRole") or cg.get("role") or "",
            "aliases": cg.get("aliases") or [],
            "aliasesText": " ".join(cg.get("aliases") or []),
        }
        for cg in seed["caregivers"]
    ]

    # --- domain graph
    q(
        """UNWIND $rows AS r
           CREATE (:Entity:Child {id: r.id, name: r.name, age: r.age, grade: r.grade,
                                  school: r.school, description: r.notes, notes: r.notes})""",
        {"rows": seed["children"]},
    )
    q(
        """UNWIND $rows AS r
           CREATE (:Entity:Caregiver {id: r.id, name: r.name, role: r.role, familyRole: r.familyRole,
                                      aliases: r.aliases, aliasesText: r.aliasesText,
                                      phone: r.phone, drives: r.drives, description: r.notes,
                                      notes: r.notes, availability: r.availability})""",
        {"rows": caregivers},
    )
    # Expand availability into Slot nodes for conflict / backup queries.
    slots = []
    for cg in caregivers:
        for slot in cg.get("availability", []):
            sid = f"slot-{cg['id']}-{slot}"
            slots.append({"id": sid, "name": f"{cg['name']} {slot}", "label": slot, "caregiver": cg["id"]})
    q(
        """UNWIND $rows AS r
           CREATE (:Entity:Slot {id: r.id, name: r.name, label: r.label})""",
        {"rows": slots},
    )
    q(
        """UNWIND $rows AS r
           MATCH (c:Caregiver {id: r.caregiver}), (s:Slot {id: r.id})
           CREATE (c)-[:AVAILABLE_SLOT]->(s)""",
        {"rows": slots},
    )
    q(
        """UNWIND $rows AS r
           CREATE (:Entity:Venue {id: r.id, name: r.name, kind: r.kind, address: r.address,
                                  pickupWindow: r.pickupWindow, description: r.notes, notes: r.notes})""",
        {"rows": seed["venues"]},
    )
    q(
        """UNWIND $rows AS r
           MATCH (ch:Child {id: r.child}), (v:Venue {id: r.venue})
           CREATE (a:Entity:Activity {id: r.id, name: r.name, kind: r.kind, day: r.day,
                                      start: r.start, end: r.end, gear: r.gear,
                                      description: r.name + ' on ' + r.day + ' ' + r.start + '-' + r.end})
           CREATE (ch)-[:ENROLLED_IN]->(a)-[:AT_VENUE]->(v)""",
        {"rows": seed["activities"]},
    )
    q(
        """UNWIND $rows AS r
           MATCH (a:Activity {id: r.id}), (d:Caregiver {id: r.primaryDriver})
           CREATE (d)-[:DRIVES]->(a)
           WITH a, r
           UNWIND r.backupDrivers AS bid
           MATCH (b:Caregiver {id: bid})
           CREATE (b)-[:BACKUP_DRIVER_FOR]->(a)""",
        {"rows": seed["activities"]},
    )
    q(
        """UNWIND $rows AS r
           MATCH (cg:Caregiver {id: r.caregiver}), (ch:Child {id: r.child})
           CREATE (cg)-[:AUTHORIZED_FOR {canPickup: r.canPickup, canDrive: r.canDrive}]->(ch)""",
        {"rows": seed["authorizations"]},
    )
    q(
        """UNWIND $rows AS r
           CREATE (p:Entity:Policy {id: r.id, name: r.name, title: r.name, summary: r.summary, description: r.summary})
           WITH p, r
           MATCH (v:Venue {id: r.venue})
           CREATE (p)-[:COVERS]->(v)""",
        {"rows": seed["policies"]},
    )
    q(
        """UNWIND $rows AS r
           CREATE (d:Entity:Disruption {id: r.id, name: r.id + ': ' + r.title, title: r.title,
                                        kind: r.kind, date: date(r.date), severity: r.severity,
                                        resolution: r.resolution, description: r.title})
           WITH d, r
           OPTIONAL MATCH (src:Entity {id: r.source})
           FOREACH (_ IN CASE WHEN src IS NULL THEN [] ELSE [1] END | CREATE (d)-[:CAUSED_BY]->(src))
           WITH d, r
           MATCH (res:Caregiver {id: r.resolvedBy})
           CREATE (d)-[:RESOLVED_BY]->(res)
           WITH d, r
           CALL (d, r) {
             UNWIND r.affectedActivities AS aid
             MATCH (a:Activity {id: aid}) CREATE (d)-[:AFFECTED_ACTIVITY]->(a)
           }
           CALL (d, r) {
             UNWIND r.affectedChildren AS cid
             MATCH (c:Child {id: cid}) CREATE (d)-[:AFFECTED_CHILD]->(c)
           }""",
        {"rows": seed["disruptions"]},
    )

    # --- lexical graph
    chunks = [{"doc": d, "seq": i, **ch} for d in docs for i, ch in enumerate(d["chunks"])]
    q(
        "UNWIND $rows AS r CREATE (:Document {id: r.id, name: r.title, title: r.title, kind: r.kind, date: r.date})",
        {"rows": [{k: d[k] for k in ("id", "title", "kind", "date")} for d in docs]},
    )
    q(
        """UNWIND $rows AS r
           MATCH (d:Document {id: r.doc}), (e:Entity {id: r.about})
           CREATE (d)-[:ABOUT]->(e)""",
        {"rows": [{"doc": d["id"], "about": a} for d in docs for a in d["about"]]},
    )
    q(
        """UNWIND $rows AS r
           MATCH (d:Document {id: r.doc})
           CREATE (d)-[:HAS_CHUNK]->(:Chunk {id: r.id, seq: r.seq, heading: r.heading, text: r.text})""",
        {
            "rows": [
                {
                    "doc": c["doc"]["id"],
                    "id": f"{c['doc']['id']}#{c['seq']}",
                    "seq": c["seq"],
                    "heading": c["heading"],
                    "text": c["text"],
                }
                for c in chunks
            ]
        },
    )

    # --- entity linking (naive name + caregiver alias match)
    entities = q(
        """MATCH (e:Entity)
           RETURN e.id AS id, e.name AS name, e.familyRole AS familyRole,
                  e.aliases AS aliases, labels(e) AS labels"""
    ).data
    aliases = []
    for e in entities:
        if "Disruption" in e["labels"] or "Policy" in e["labels"]:
            aliases.append((e["id"], e["id"]))
            if e["name"] and e["name"] != e["id"]:
                title = e["name"].split(": ", 1)[-1] if ": " in e["name"] else e["name"]
                if len(title) >= 8:
                    aliases.append((e["id"], title))
        else:
            aliases.append((e["id"], e["name"]))
            if e.get("familyRole"):
                aliases.append((e["id"], e["familyRole"]))
            for a in e.get("aliases") or []:
                if a and a != e["name"]:
                    aliases.append((e["id"], a))
    mentions = [
        {"chunk": f"{c['doc']['id']}#{c['seq']}", "entity": eid}
        for c in chunks
        for eid, alias in aliases
        if re.search(rf"(^|[^\w-]){re.escape(alias)}([^\w-]|$)", f"{c['heading']}\n{c['text']}")
    ]
    q(
        """UNWIND $rows AS r
           MATCH (c:Chunk {id: r.chunk}), (e:Entity {id: r.entity})
           MERGE (c)-[:MENTIONS]->(e)""",
        {"rows": mentions},
    )

    q("CREATE FULLTEXT INDEX chunk_text FOR (c:Chunk) ON EACH [c.heading, c.text]")
    q(
        "CREATE FULLTEXT INDEX entity_text FOR (e:Entity) "
        "ON EACH [e.name, e.description, e.title, e.summary, e.notes, e.familyRole, e.aliasesText]"
    )
    q("CREATE (:Meta {builtAt: $t, domain: 'kid-scheduler'})", {"t": dt.datetime.now(dt.timezone.utc).isoformat()})
    db.close()

    db = relate.Database(str(OUT), read_only=True)
    print(f"Built {OUT}")
    for r in db.execute("MATCH (n) UNWIND labels(n) AS l RETURN l AS label, count(*) AS n ORDER BY label").data:
        print(f"  {r['label']:<12} {r['n']}")
    for r in db.execute("MATCH ()-[r]->() RETURN type(r) AS type, count(*) AS n ORDER BY type").data:
        print(f"  {r['type']:<18} {r['n']}")


if __name__ == "__main__":
    main()
