-- name: apparatus_pages_in_passage
-- edition: wlc,lxx
-- description: Public-domain page pointers for the verses of a passage, in canonical
-- description: verse order: Kittel Biblia Hebraica (2nd ed., 1909) for the Hebrew OT,
-- description: and Swete (1887-1894) / Brooke-McLean (1906-1930) for the LXX.
-- param: scope passage optional -- limit to a passage
-- cites: verse
SELECT v.id AS verse_id, p.work_key, p.title, p.page_num, p.source_url, p.license
FROM apparatus_page p
JOIN verse v ON v.id = p.verse_id
JOIN token tf ON tf.id = v.first_token
JOIN token tl ON tl.id = v.last_token
WHERE tl.ord >= $scope_first AND tf.ord <= $scope_last
ORDER BY v.ord, p.work_key, p.page_num
