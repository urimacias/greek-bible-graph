-- name: variants_in_passage
-- edition: any
-- description: Every apparatus variation unit in a passage with its base
-- description: reading, alternative readings and supporting witnesses.
-- description: Witnesses come from the edition's apparatus (printed edition
-- description: comparisons in the Greek NT, Masoretic Qere/Ketiv notes in the
-- description: Hebrew OT), never manuscript collations.
-- param: scope passage optional -- limit to a passage
-- cites: variant_unit
SELECT u.id AS variant_unit_id, u.verse_id, u.unit_type, u.anchor_pos,
       u.start_token_id, u.end_token_id, u.base_text,
       r.id AS reading_id, r.reading_ord, r.is_base, r.reading_text,
       r.normalized_text, r.lemma_impact, r.morph_impact, r.syntax_impact_flag,
       (SELECT string_agg(x, ', ' ORDER BY x) FROM (
            SELECT DISTINCT w.siglum ||
                   CASE w.support_type WHEN 'direct' THEN ''
                        ELSE ' [' || w.support_type || ']' END AS x
            FROM variant_witness w WHERE w.reading_id = r.id)) AS witnesses
FROM variant_unit u
JOIN token t ON t.id = u.start_token_id
JOIN variant_reading r ON r.unit_id = u.id
WHERE t.ord BETWEEN $scope_first AND $scope_last
ORDER BY t.ord, u.id, r.reading_ord
