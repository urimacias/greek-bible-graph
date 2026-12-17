-- name: nt_quotes_with_ot_variants
-- edition: bridge
-- description: NT to LXX quote candidates (3-token surface-key trigram matches) whose
-- description: OT verse has a Ketiv-Qere note or whose MT/LXX verse relation is not exact.
-- param: book text optional -- limit to an NT book code (e.g. 3JN) or OT/LXX book code (e.g. RUT)
-- cites: nt_verse_id, lxx_verse_id, wlc_verse_id
SELECT e.nt_verse_id, e.lxx_verse_id, e.wlc_verse_id, e.shared_trigrams,
       e.sample_trigram, e.has_ot_ketiv_qere, e.mt_lxx_relation,
       e.tier, e.source
FROM nt_lxx_quote_edge e
WHERE (e.has_ot_ketiv_qere OR e.mt_lxx_relation <> 'exact')
  AND ($book IS NULL OR $book = ''
       OR e.nt_verse_id LIKE 'sblgnt:' || $book || '.%'
       OR e.lxx_verse_id LIKE 'lxx:' || $book || '.%'
       OR e.wlc_verse_id LIKE 'wlc:' || $book || '.%')
ORDER BY e.nt_verse_id, e.lxx_verse_id
