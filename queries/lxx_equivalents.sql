-- name: lxx_equivalents
-- edition: bridge
-- description: Greek NT lemmas linked to a Hebrew or Aramaic lemma via MACULA greek_strong.
-- param: lemma lemma -- Hebrew or Aramaic dictionary form (pointed NFC)
-- cites: hebrew_lemma, greek_lemma
SELECT hebrew_lemma, greek_lemma, greek_strong, n, tier, source
FROM lxx_equivalent
WHERE hebrew_lemma = 'lemma:' || $lemma
ORDER BY n DESC, greek_lemma, greek_strong
