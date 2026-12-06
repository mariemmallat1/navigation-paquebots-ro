// =====================================================================
// Étape 1 – Relations dérivées (raisonnement sur le graphe)
// =====================================================================

// Un navire est soumis à une réglementation si sa jauge dépasse le seuil d'application.
MATCH (s:Ship), (g:Regulation)
WHERE s.gt >= g.min_gt
MERGE (s)-[:SUBJECT_TO]->(g);

// Compatibilité technique navire / port (tirant d'eau avec pied de pilote de 10 %, longueur).
MATCH (s:Ship), (p:Port)
WHERE p.max_draft_m >= s.draft_m * 1.10 AND p.max_length_m >= s.length_m
MERGE (s)-[c:CAN_CALL]->(p)
SET c.mode = p.berth_type;
