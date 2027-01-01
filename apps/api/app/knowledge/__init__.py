"""The knowledge corpus the assistant answers from, and the index it is searched through.

- `corpus`: assembling passages from the clinic's own reference data, each with a citation that
  names the file, the version and the entry it came from.
- `index`: embedding those passages into `knowledge_chunks`, and hybrid search over them.
- `answering`: answering a question from those passages, and checking the answer against them.

Importing this package registers the offline answer for `Task.KNOWLEDGE_ANSWER`, which is how the
assistant still answers a reference question on a machine with no model installed.
"""

from app.knowledge.answering import Grounded, GroundedAnswer, Refusal, answer_from_corpus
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
    "Grounded",
    "GroundedAnswer",
    "IndexBuild",
    "IndexStatus",
    "KnowledgeIndex",
    "Passage",
    "Refusal",
    "Retrieved",
    "SearchResult",
    "answer_from_corpus",
    "build_corpus",
    "build_index",
    "corpus_summary",
    "index_status",
    "load_index",
    "search_knowledge",
]
