"""Charge le graphe dans Neo4j (étape 1) en exécutant neo4j/01..03_*.cypher.

    docker compose up -d
    python -m maritime.dataset            # (re)génère data/processed
    NEO4J_PASSWORD=maritime2026 python scripts/load_neo4j.py
"""
import os
import sys
from pathlib import Path

from neo4j import GraphDatabase

ROOT = Path(__file__).resolve().parents[1]
uri = os.environ.get("NEO4J_URI", "bolt://localhost:7687")
auth = (os.environ.get("NEO4J_USER", "neo4j"), os.environ.get("NEO4J_PASSWORD", "maritime2026"))


def statements(path: Path):
    text = "\n".join(l for l in path.read_text(encoding="utf-8").splitlines() if not l.strip().startswith("//"))
    return [s.strip() for s in text.split(";") if s.strip()]


with GraphDatabase.driver(uri, auth=auth) as driver:
    driver.verify_connectivity()
    for f in ["01_constraints.cypher", "02_load.cypher", "03_derive.cypher"]:
        for stmt in statements(ROOT / "neo4j" / f):
            summary = driver.execute_query(stmt).summary
            c = summary.counters
            print(f"{f}: +{c.nodes_created} nœuds, +{c.relationships_created} relations, {c.properties_set} propriétés")
    recs, _, _ = driver.execute_query("MATCH (n) RETURN labels(n)[0] AS label, count(*) AS n ORDER BY label")
    for r in recs:
        print(f"  {r['label']:<12} {r['n']}")
sys.exit(0)
