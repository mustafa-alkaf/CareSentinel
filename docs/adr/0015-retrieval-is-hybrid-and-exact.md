# 0015: Retrieval is hybrid and exact, and ranks in the application

**Status:** Accepted (Phase 3)

## Context
[ADR 0005](0005-postgres-with-pgvector.md) put the embeddings in PostgreSQL with pgvector rather than in a separate vector database. That settled *where* the vectors live. It did not settle how a passage is found, and three facts about this corpus make that a different question than the usual one.

**The corpus is small and bounded.** It is 286 passages, about 110,000 characters, assembled from this repository's own reference data by `app/knowledge/corpus.py`. It grows when the formulary or the rule set grows, which is to say when somebody commits a change — not with traffic, not with patients, not with time. There is no plausible version of this project in which it reaches the size at which approximate nearest-neighbour search earns its cost.

**Half the queries are names.** A clinician searching this corpus is often typing `ciprofloxacin`, `NEWS2`, or `potassium`. Those are the cases an embedding model is worst at and a lexical index is best at: an entry is not "semantically similar" to its own name, it *is* its name. The first version of this search ranked two drug classes that mention ciprofloxacin above ciprofloxacin's own monograph, and put the glucose panel above the panel that actually reports potassium — both from an embedding-only view of a corpus of proper nouns.

**The embedding model may not exist.** Per [ADR 0014](0014-every-model-call-goes-through-one-gateway.md) the project runs with nothing installed, and the offline fallback produces hashed word-count vectors. Those are not embeddings in any useful sense: asked for the capital of France, the offline vectors put a thyroid passage at cosine 0.18, purely from hash collisions, and a system that treated that as a match would have called it a grounded answer.

**Results have to be reproducible across engines.** The tests run on SQLite so that the repository can be checked out and tested without Docker; the clinic runs on PostgreSQL. If the two ranked differently, an experiment result would not describe the system a clinician uses.

## Decision
- **Hybrid.** Two signals over the same passages: cosine similarity over the embeddings, and Okapi BM25 over the words. They are combined by **reciprocal rank fusion** (`1 / (60 + rank)`, summed), which needs no score normalisation between two signals measured on different scales and no tuning — an important property when the embedding model changes with what is installed.
- **Two departures from textbook BM25**, each fixing an observed failure and each recorded in the code: a word in a passage's **title counts three times**, because a title here is the name of the entry; and a passage matching **more of the query's distinct words** is preferred over one matching fewer of them more often.
- **Exact, not approximate.** The ranking runs over every passage. No ivfflat or HNSW index is created, and the pgvector column is declared without a dimension so that one table can hold indexes from two embedding models side by side.
- **Ranked in the application, on both engines.** BM25 needs document frequencies over the whole collection, so the collection is in memory either way; the index is built once per process per (corpus version, embedding model) and reloaded when the row count changes. PostgreSQL can order the same vectors by `<=>`, and a test under the `postgres` marker asserts that ordering is identical to the in-process one.
- **The offline index contributes no vector candidates.** Its cosine is still computed and reported — so that a reader can see it carries no information — but only BM25 proposes passages. With a real model, a relevance floor applies instead, which E2 calibrates.
- **An index built by the fallback is stored under the name `stub`**, not under the configured model's name. Install the model later and its index is built beside the offline one rather than being confused with it.
- **Retrieving nothing is a valid answer, and a missing index is not.** A query with nothing above the floor returns no passages, which is what lets the assistant say it does not know. A search with no index at all raises, and the endpoint answers 503 — because an empty result would tell a clinician the corpus has nothing on a subject it may cover in full.

## Consequences
- Search is exact and identical on every engine, so what E2 measures is what the clinic sees. Warm searches over the whole corpus take about 3 ms.
- The whole corpus is resident per process. At 110 KB that is nothing; at a hundred times the size it would want revisiting, and the pgvector column with `<=>` ordering is the route out, already tested.
- Ranking behaviour is a property of this repository, not of a vector database's defaults, so it can be reasoned about, tested against named queries, and reported in the thesis.
- Two weights are now project constants rather than learned parameters. They were set from observed failures on a handful of queries, not fitted, and E2 reports retrieval quality with them fixed — which is honest, but it does mean they are not optimal and are not claimed to be.
- The offline search is lexical only. That is a real limitation of running with no model, and every result and screen says so rather than hiding it.
