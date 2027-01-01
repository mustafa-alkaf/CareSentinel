"""The knowledge corpus the assistant answers from.

- `corpus`: assembling passages from the clinic's own reference data, each with a citation that
  names the file, the version and the entry it came from.
"""

from app.knowledge.corpus import Corpus, Passage, build_corpus, corpus_summary

__all__ = ["Corpus", "Passage", "build_corpus", "corpus_summary"]
