-- name: variants_affecting_syntax
-- edition: sblgnt,wlc
-- description: Variation units in a passage whose base span touches the syntax
-- description: graph: token.role or dominance+wg.role in s/v/o/io/o2, frame_arg,
-- description: refers_to or has_subject. syntax_impact_flag is computed in the build.
-- param: scope passage optional -- limit to a passage
-- cites: variant_unit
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
JOIN variant_reading r ON r.unit_id = u.id
WHERE t.ord BETWEEN $scope_first AND $scope_last
  AND r.syntax_impact_flag
ORDER BY t.ord, u.id, r.reading_ord
