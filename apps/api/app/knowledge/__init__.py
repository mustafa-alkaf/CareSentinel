"""The knowledge corpus the assistant answers from, and the index it is searched through.

- `corpus`: assembling passages from the clinic's own reference data, each with a citation that
  names the file, the version and the entry it came from.
- `index`: embedding those passages into `knowledge_chunks`, and hybrid search over them.
"""

from app.knowledge.corpus import Corpus, Passage, build_corpus, corpus_summary
from app.knowledge.index import (
    IndexBuild,
    IndexStatus,
    KnowledgeIndex,
    Retrieved,
    SearchResult,
    build_index,
    index_status,
    load_index,
    search_knowledge,
)

__all__ = [
    "Corpus",
    "IndexBuild",
    "IndexStatus",
    "KnowledgeIndex",
    "Passage",
    "Retrieved",
    "SearchResult",
    "build_corpus",
    "build_index",
    "corpus_summary",
    "index_status",
    "load_index",
    "search_knowledge",
]
