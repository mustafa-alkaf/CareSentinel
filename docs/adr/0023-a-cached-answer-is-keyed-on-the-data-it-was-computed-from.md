# 0023: A cached answer is keyed on the data it was computed from

**Status:** Accepted (Phase 5)

## Context
E4 measured the forecast endpoint at 951 ms at the median where every other endpoint in the clinic answered in under 100 ms, and at 362 ms even with only four requests in flight ([docs/e4-load.md](../e4-load.md)). The forecast was not the expense. One Poisson fit over 180 days takes about 1.5 ms. The expense was the accuracy figure printed beside it — "mean absolute error 2.7 over 22 origins" — which comes from a rolling-origin backtest that walks an origin forward through the history and **fits the model again at every step**. About twenty fits, redone for every request, to answer a question about the history rather than about the request.

That work is pure: the same series, horizon, method and interval give the same answer every time. It is also the answer to a question that changes rarely — counts for a past day are written once when a visit is closed — and is asked often, because an analyst refreshing a dashboard asks it again every time.

So it should be cached. The question is *what the key is*, and the obvious key is the wrong one.

The obvious key is the request: the syndrome, the stream, the span and the parameters. It is small, it is readable, and it is a bug waiting for a backfill. A count corrected this afternoon — a visit coded late, a definitions version republished, a batch re-run — changes the series without changing any of those. The cache would then serve a forecast and, worse, an *accuracy figure* computed from data the system no longer holds, and nothing in the request would reveal it. Fixing that means an invalidation rule, and an invalidation rule is a second place that has to know every way a count can change. It is correct until somebody adds a third.

The second temptation is a time-to-live. A ten-minute expiry would bound the staleness, but it does not remove it: it chooses a window during which the system is allowed to be wrong, and it cannot say which answers inside that window are the wrong ones. For a number an analyst may act on, a bounded lie is not better than a slow truth.

## Decision
**A cached answer is keyed on the data it was computed from, not on the request that asked for it.** `forecast.projection()` takes the observations themselves, converts them to a tuple, and that tuple — with the horizon, method and interval — is the cache key ([`app/services/forecast.py`](../../apps/api/app/services/forecast.py)).

- **Staleness is impossible rather than unlikely.** A corrected count is a different tuple, which is a different key, which is a miss. Nothing has to notice the correction, announce it, or remember to clear anything; the key notices.
- **There is no invalidation code, and so no invalidation bug.** The cache is an `lru_cache` with a bounded size, which evicts the least recently used entry and never needs to be told that a day changed.
- **The forecast and its accuracy are produced together**, as one `Projection`, from one memoised call. Before this they were two calls that each re-read the series, which is how the backtest came to be the more expensive half of an answer presented as a footnote to the cheaper half.
- **It is an in-process cache**, per API process, deliberately. A shared cache would need a serialisation format and an eviction policy, and the thing being cached is a few hundred floats derived from a database that is already shared.

## Consequences
- The endpoint went from 951 ms to 64 ms at the median, and **the whole API from 117 to 315 requests a second** — the refits were taking CPU from every other endpoint, so fixing one endpoint made thirteen others faster. CPU for a 20-second run fell from 3:01 to 0:50.
- The key is larger than a request key: 180 integers rather than four fields. That is the price of the guarantee, and it is paid in hashing a tuple, which does not show up in the measurements.
- **The cache is not a store.** It is empty at startup, so the first analyst of the morning pays the full cost, and nothing depends on it being warm. The endpoint is correct with the cache disabled; it is only slower, which is the right relationship between a cache and the thing it caches.
- Two analysts asking about different syndromes share nothing, because they are different series. That is correct and is the reason the hit rate is a property of how the screens are used rather than something to tune. `projection_statistics()` reports it, so the hit rate can be stated in the write-up rather than assumed.
- `forget_projections()` exists for the tests, which need a cold cache to assert that a fit happened at all. It is not called by the application, and a future need to call it in production would be a sign that the key is wrong again.
