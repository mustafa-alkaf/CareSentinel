"""E2: does retrieval find the passage that answers a question, and does the answer stay inside it?

    python -m scripts.evaluate_grounding                       # retrieval; grounding if a model is installed
    python -m scripts.evaluate_grounding --retrieval-only      # retrieval alone, no model calls
    python -m scripts.evaluate_grounding --allow-stub          # grounding from the offline template, labelled

Needs an index: run `make knowledge` first. The grounding half is not recorded without a real
model unless `--allow-stub` is passed, because the offline fallback quotes the top passage and so
"answers" everything — which measures the template and not a model.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from app.core.config import REPOSITORY_ROOT, get_settings
from app.db.session import SessionLocal
from app.knowledge.corpus import build_corpus
from app.knowledge.e2 import TOP_K, load_questions, run_experiment
from app.knowledge.index import embedding_identity, index_status
from app.llm.gateway import build_gateway

DEFAULT_QUESTIONS = REPOSITORY_ROOT / "data" / "knowledge-questions" / "questions.yaml"


def main() -> int:
    settings = get_settings()
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--questions", type=Path, default=DEFAULT_QUESTIONS)
    parser.add_argument("--report", type=Path, default=None, help="write the result here as JSON")
    parser.add_argument("--top-k", type=int, default=TOP_K, help="how many passages retrieval is scored at")
    parser.add_argument("--retrieval-only", action="store_true", help="skip the grounding half entirely")
    parser.add_argument(
        "--allow-stub",
        action="store_true",
        help="run the grounding half with no model installed; the report is labelled as not a model's result",
    )
    parser.add_argument("--backend", choices=("auto", "ollama", "stub"), default=None)
    args = parser.parse_args()

    if args.backend:
        settings = settings.model_copy(update={"LLM_BACKEND": args.backend})
    gateway = build_gateway(settings)
    corpus = build_corpus()
    questions = load_questions(args.questions, corpus)

    offline = gateway.backend.name == "stub"
    with_grounding = not args.retrieval_only and (not offline or args.allow_stub)
    if offline and not args.retrieval_only and not args.allow_stub:
        print(
            "No language model is installed, so the grounding half is not being run: the offline "
            "fallback quotes the top passage and would score as answering everything. Install a "
            "model, or pass --allow-stub to run it anyway and have the report say so.\n",
            file=sys.stderr,
        )

    with SessionLocal() as session:
        stored = index_status(session, embedding_model=embedding_identity(gateway), corpus=corpus)
        if not stored.built:
            print(f"No knowledge index for {stored.embedding_model}. Run: make knowledge", file=sys.stderr)
            return 2
        if stored.stale:
            print(
                f"The index was built from corpus {stored.corpus_version}, but the corpus is now "
                f"{corpus.version}. Run `make knowledge` before measuring anything.",
                file=sys.stderr,
            )
            return 2
        report = run_experiment(session, gateway, questions, corpus, top_k=args.top_k, with_grounding=with_grounding)

    print(
        f"{len(questions)} questions ({len(questions.answerable)} answerable, "
        f"{len(questions.unanswerable)} not) over corpus {corpus.version}, "
        f"embedded by {report.embedding_model} ({report.embedding_backend})."
    )
    print("\nRetrieval, over the questions that have an answer in the corpus:\n")
    print(report.retrieval_table())
    if report.grounding:
        print(f"\nGrounding, answered by {report.answer_model} ({report.answer_backend}):\n")
        print(report.grounding_table())
        if report.grounding_is_not_a_model:
            print(
                "\n  These grounding figures are the offline template's, not a model's. The "
                "template quotes the top passage, so it answers every question it is given."
            )
    if report.embedding_backend == "stub":
        print(
            "\nThe vector half of retrieval is hashed word counts, not embeddings: no model is "
            "installed. Questions asked in other words are expected to do badly here, and that is "
            "the measurement, not a fault."
        )

    if args.report:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(json.dumps(report.as_dict(), indent=2) + "\n")
        print(f"\nReport written to {args.report}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
