"""Embed the knowledge corpus into the database so the assistant can search it.

Run it after changing any reference data the corpus is built from, and after installing or
changing the embedding model. It is idempotent: an unchanged corpus under an unchanged model
embeds nothing and writes nothing.

    python -m scripts.build_knowledge_index              # the configured backend
    python -m scripts.build_knowledge_index --backend stub   # offline, deterministic
    python -m scripts.build_knowledge_index --check       # report only, change nothing
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict
from pathlib import Path

from app.core.config import get_settings
from app.db.session import SessionLocal
from app.knowledge.corpus import build_corpus
from app.knowledge.index import build_index, embedding_identity, index_status
from app.llm.gateway import build_gateway


def main() -> int:
    settings = get_settings()
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument(
        "--backend",
        choices=("auto", "ollama", "stub"),
        default=None,
        help="override LLM_BACKEND for this build; `stub` builds an offline index",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="report whether the stored index matches the current corpus, and write nothing",
    )
    parser.add_argument("--batch-size", type=int, default=None, help="how many passages to embed per call")
    parser.add_argument("--keep-old", action="store_true", help="keep chunks from older corpus versions")
    parser.add_argument("--report", type=Path, default=None, help="write the build summary here as JSON")
    args = parser.parse_args()

    if args.backend:
        settings = settings.model_copy(update={"LLM_BACKEND": args.backend})
    gateway = build_gateway(settings)
    corpus = build_corpus()

    with SessionLocal() as session:
        if args.check:
            status = index_status(session, embedding_model=embedding_identity(gateway), corpus=corpus)
            if not status.built:
                print(f"No index for {status.embedding_model}. Run: make knowledge")
                return 1
            if status.stale:
                print(
                    f"Index for {status.embedding_model} was built from corpus {status.corpus_version}, "
                    f"but the current corpus is {corpus.version}. Run: make knowledge"
                )
                return 1
            print(
                f"Index is current: {status.chunks} chunks of corpus {status.corpus_version}, "
                f"embedded by {status.embedding_model} ({status.embedding_backend}, {status.dimensions}d)"
            )
            return 0

        health = gateway.health()
        if health.backend == "stub":
            print("No embedding model is installed: building an offline index from hashed word vectors.", flush=True)
        else:
            print(f"Embedding {len(corpus.passages)} passages with {gateway.models.embedding}...", flush=True)

        build = build_index(
            session,
            gateway,
            corpus=corpus,
            prune=not args.keep_old,
            **({"batch_size": args.batch_size} if args.batch_size else {}),
        )
        session.commit()

    print(
        f"Corpus {build.corpus_version}: {build.total} passages "
        f"({build.written} embedded, {build.unchanged} unchanged, {build.pruned} stale rows removed) "
        f"by {build.embedding_model} ({build.embedding_backend}, {build.dimensions}d) "
        f"in {build.duration_ms / 1000:.1f}s"
    )
    if build.embedding_backend == "stub":
        print(
            "These vectors came from the offline fallback, not a model: retrieval will match on "
            "shared wording only. Install an embedding model and rebuild before reporting results."
        )
    if args.report:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(json.dumps({**asdict(build), "counts": corpus.counts}, indent=2) + "\n")
        print(f"Wrote {args.report}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
