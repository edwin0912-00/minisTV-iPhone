# TinySearch — local app service

`app_core.search.SearchService` runs the checkout's `tsearch.py` as a local child process. It never invokes `searchd`, `--job`, `--send`, or the home server-only `tinytv` provider. It does not crawl in the background. Its one worker serializes searches and enforces a ten-second minimum start interval between invocations.

```python
from app_core.search import SearchService
s = SearchService()  # .local/ (or MINIS_TV_STATE_DIR), local tsearch.py
job = s.submit({'query': 'Sintel', 'film': True, 'original': 'Sintel'})
# poll s.get(job['id']); consumers can also call recent(), sources()
s.close()
```

Payload accepts `query` (or `q`), optional `original` (or `orig`), boolean `film`, and `sources`. Default providers are jacred, apibay, knaben; allowlist also includes torrentscsv and eztv, if supported by the checked-out tsearch implementation. Invalid/empty/over-180-character queries and invalid source lists raise `ValueError`. Queue capacity is 20 pending tasks; submit raises `RuntimeError` when full or closed. Identical active requests coalesce; completed identical requests use a ten-minute cache.

Jobs expose `id`, `query`, `state` (`queued/running/done/error`), `created_at`, `updated_at`, `items`, `count`, `errors`, `cached`, and per-provider `sources` statuses. Source health is based only on query completion/error, never a background probe. Release dictionaries are retained as returned, including magnets/hash, size and inferred quality/audio hints. Those hints are not media inspection; no ffprobe verification is performed. Child execution has a 60-second timeout. Diagnostic stderr is intentionally not persisted or surfaced, avoiding signed-URL/token leaks. Persisted JSON uses atomic replace, restrictive directory/file permissions (0700/0600), at most 30 jobs and 100 rows/job, with an approximately 2 MB state cap. Jobs found queued/running after restart become errors rather than being silently rerun.

Offline checks (no network/TV):

```sh
cd /var/minis/workspace/minis-tv-release
python3 -m unittest tests.test_search -v
python3 -m unittest discover -s tests -v
```

Tests inject a fake runner and clock; no live Sintel query was run. A live provider query still requires network access and is subject to each upstream index's availability and the same >=10 second inter-query gap.
