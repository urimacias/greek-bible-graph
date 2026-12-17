-- name: variants_affecting_participants
-- edition: sblgnt,wlc
-- description: Variation units in a passage whose base span touches a participant
-- description: edge: frame_arg (argument role), refers_to (coreference) or
-- description: has_subject (resolved subject). Follow the graph edges for the other side.
-- param: scope passage optional -- limit to a passage
-- cites: variant_unit
WITH participant_tokens AS (
    SELECT src AS id FROM frame_arg
    UNION
    SELECT dst AS id FROM frame_arg WHERE dst IS NOT NULL
    UNION
    SELECT src AS id FROM refers_to
    UNION
    SELECT dst AS id FROM refers_to WHERE dst IS NOT NULL
    UNION
    SELECT src AS id FROM has_subject
    UNION
    SELECT dst AS id FROM has_subject WHERE dst IS NOT NULL
),
scoped_pt AS (
    SELECT x.ord
    FROM token x
    JOIN participant_tokens pt ON pt.id = x.id
    WHERE x.ord BETWEEN $scope_first AND $scope_last
)
SELECT u.id AS variant_unit_id, u.verse_id, u.unit_type, u.base_text,
       r.id AS reading_id, r.reading_ord, r.is_base, r.reading_text,
       r.lemma_impact, r.morph_impact, r.syntax_impact_flag,
       (SELECT string_agg(x, ', ' ORDER BY x) FROM (
            SELECT DISTINCT w.siglum ||
                   CASE w.support_type WHEN 'direct' THEN ''
                        ELSE ' [' || w.support_type || ']' END AS x
            FROM variant_witness w WHERE w.reading_id = r.id)) AS witnesses
FROM variant_unit u
JOIN token t ON t.id = u.start_token_id
JOIN token e ON e.id = coalesce(u.end_token_id, u.start_token_id)
JOIN variant_reading r ON r.unit_id = u.id
WHERE t.ord BETWEEN $scope_first AND $scope_last
  AND EXISTS (SELECT 1 FROM scoped_pt sp WHERE sp.ord BETWEEN t.ord AND e.ord)
ORDER BY t.ord, u.id, r.reading_ord
