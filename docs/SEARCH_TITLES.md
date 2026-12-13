# TinySearch title resolution

TinySearch performs deterministic, offline title matching before invoking the existing local `tsearch.py` process. It makes no translation/LLM/network call for title correction and does not alter release identity or selection.

## Job fields and UI contract

- `query` remains the submitted query for backward compatibility; `original_query` is its explicit copy.
- `effective_query` is the exact title sent to `tsearch.py`; `display_query` is the user-facing “Шукаємо: …” text.
- `corrected_query` is the effective title when it differs from the submitted text, otherwise `null`.
- `correction_reason` is `localized_title`, `high_confidence_typo`, or `null`.
- `correction` is `{original, effective, reason, confidence}`. Confidence is deterministic: exact/localized alias is `1.0`, fuzzy is the `difflib.SequenceMatcher` ratio rounded to 3 decimals. No fuzzy match is applied below 0.78 or absent at least a 0.12 lead over the next title.
- `alternatives` contains ranked `{title, confidence}` suggestions when a match is not sufficiently decisive. Suggestions do not auto-select a release. A caller-provided nonempty `original`/`orig` is authoritative and disables automatic correction.

## Local title catalog

Bootstrap aliases cover the stated Ukrainian/Russian/English title examples: Everybody Hates Chris, CatDog, and Goodfellas. The small seed is supplemented from successful local search results by grouping their `original`, `name`, and `title` values and the submitted query under the result's canonical `original` (or first available name). Normalization uses Unicode NFKC/casefold, punctuation and whitespace folding, apostrophe equivalence, and deterministic Ukrainian/Russian-to-Latin transliteration. It is not a universal spellchecker or machine translation system.

Catalog is stored as `tinysearch-titles.json` in the existing state directory, created via same-directory atomic replacement with mode `0600`; read/write is local and bounded to 1000 canonical entries, 2000 aliases each, alias length 180 characters, and 2 MB serialized size. Existing job persistence is unchanged; old records are exposed with backward-compatible fallback title fields.

## Search/caching behavior

The existing `query` field preserves the request. The corrected effective query is used for the `tsearch.py` positional query and for cache/in-flight deduplication. The existing 10-second source gap, source selection, result payload, and release identity remain unchanged. Cache hits contain the current request's resolution metadata. No ambiguous query is silently rewritten, and no film/release is selected by title matching.

## Validation

`python3 -m unittest tests.test_search_titles tests.test_search` tests local alias matches, typo correction, normalization/transliteration, authoritative original, ambiguous and unrelated input, catalog learning/privacy, and that the actual subprocess receives the corrected title. All network execution in tests is replaced by a fake runner.
