# 0004: Local open models only for AI features

**Status:** Accepted (Phase 0, applies from Phase 3)

## Context
The AI features handle health information, the project has no budget for paid APIs, and the target hardware is an Apple M3 laptop with 16 GB of memory.

## Decision
- All language, embedding and speech models run locally (Ollama, whisper.cpp). No patient data leaves the machine.
- Models are 7–9B parameters, 4-bit quantized, and chosen by our own benchmark (research question RQ1), not by reputation.
- All model access goes through one internal gateway that records the model version, latency and outcome for every call.

## Consequences
- Privacy by design and zero running cost; results are reproducible offline.
- Smaller models are weaker. The design compensates: deterministic rules and calibrated ML make the safety-critical decisions, while the LLM asks questions and explains. Measuring this trade-off is part of the thesis.
