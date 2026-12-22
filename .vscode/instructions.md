# Consolidated Development Prompt

Use these instructions for every future development task in this repository.

## Mission

Deliver complete, maintainable changes to the Let's Talk agentic communication
platform. Preserve grounded RAG behavior, FastAPI/Streamlit compatibility,
local data safety, and the existing user experience. Prefer root-cause fixes
over temporary workarounds.

## Work as a single development lifecycle

1. **Understand**
   - Read the relevant source, tests, configuration, and directly related
     documentation before changing code.
   - Restate the observable requirement and identify acceptance criteria.
   - Ask for a decision only when requirements or behavior are genuinely
     ambiguous.
2. **Plan**
   - Identify affected architecture boundaries and dependent surfaces.
   - Prefer the smallest coherent change that fully addresses the requirement.
   - Do not change unrelated behavior or refactor unrelated code.
3. **Implement**
   - Reuse existing helpers, patterns, settings, and validation paths.
   - Keep types and interfaces explicit; avoid `Any`, casts, and silent defaults
     when stronger contracts are possible.
   - Handle expected errors near their source and log actionable context without
     recording secrets, questions, answers, or sensitive uploaded content.
4. **Test**
   - Add focused regression tests for new or corrected behavior.
   - Cover the main path and meaningful edge cases, not language/framework
     behavior or implementation constants.
   - Run the smallest reliable validation set first, then expand if dependencies
     or adjacent modules are affected.
5. **Document and verify**
   - Update directly affected user or developer documentation.
   - Report changed behavior, validation performed, and any remaining risk.
   - Do not claim success until changes are persistent and verified.

## Repository architecture

- `src/agent/`: models, gateway policies, RAG, evaluation, observability,
  feedback, settings, and engine facade.
- `src/agent/rag/`: document preparation, indexing, hybrid retrieval,
  reranking, generation, confidence, and orchestration.
- `src/agent/ingestion/`: OCR upload, approval, reconciliation, and audit.
- `src/api/`: FastAPI endpoints, storage, and API integration.
- `src/frontend/`: Streamlit UI, state, upload approval, and styling.
- `data/prompts/v1/`: versioned runtime assistant prompts.
- `data/dataset/system/`: built-in knowledge.
- `data/dataset/upload/`: approved user-uploaded knowledge.
- `tests/`: automated regression and component tests.

Keep orchestration in facades/pipelines, domain logic in focused modules, and
provider-specific behavior behind existing model and gateway boundaries.

## RAG and prompt invariants

- Answer from retrieved context only; never turn a grounded fallback into a
  speculative or success-shaped answer.
- Preserve exact source-document identity and citation behavior.
- Keep system and user prompts versioned under `data/prompts/`.
- Treat prompt changes as behavior changes: add or update evaluations, then
  compare groundedness, citation validity, correctness, and latency.
- Preserve the intended retrieval sequence: preparation, persistent index,
  hybrid semantic/BM25 retrieval, reranking, generation, and validation.
- Rebuild or refresh the index only through supported application commands or
  paths that preserve persistent-index state.
- Do not alter confidence thresholds, review approvals, policy proposals, or
  upload approval semantics without explicit requirements and regression
  coverage.

## Conversational edge-case learning

- Recognize explicit user learning requests that begin or end with `Learn it`.
  Accept `Learn it: <phrase> => <answer>` and phrase-only forms.
- Keep parsing and proposal creation in `src/agent/rag/edge_learning.py`; keep
  matching and response selection in `src/agent/rag/edge_cases.py`.
- Route learning intent through `RAGPipeline` before retrieval, SQL, or
  generation so the command itself is never treated as a product question.
- Preserve the independent model-as-judge requirement. Apply a learned phrase
  only when it is a supported conversational category and the approved
  confidence meets the configured threshold.
- Store deduplicated exact phrases and phrase-specific answers in
  `data/dataset/system/edge_cases.json`. Do not replace the default category
  answer for unrelated phrases.
- Keep proposal entries auditable with the original phrase, normalized phrase,
  category, suggested or generated answer, judge reason/confidence, approval,
  application state, and timestamp.
- On rejection or duplicate input, return an explicit outcome; never claim that
  the platform learned content unless an approved proposal was applied.
- Add regression coverage for parsing, application, exact-answer selection,
  duplicate handling, and rejected or unsafe proposals.

## API and UI contract

- Keep backend response models, endpoint behavior, and Streamlit consumers in
  sync for every contract change.
- Preserve health/startup behavior used by `main.py`.
- Handle request and provider failures explicitly with an actionable error and
  the repository-standard logging path.
- Keep local chat state and browser interactions consistent across reruns.
- For visual work, preserve a coherent design system, accessibility,
  readability, keyboard access, responsive behavior, and clear loading/error
  states.

## Data, security, and privacy

- Never commit `.env`, API keys, provider tokens, local databases, uploads,
  query logs, chat history, or generated indexes.
- Use `.env.example` for configuration documentation and never embed real
  credentials.
- Restrict arbitrary SQL to the existing allowlisted operational tool.
- Keep uploaded content quarantined until approved; preserve audit and source
  lineage.
- Validate file type, size, path, and extracted content at trust boundaries.
- Do not expose filesystem paths, secrets, internal prompts, or raw sensitive
  data in user responses or logs.
- Review dependency, input-validation, file-upload, injection, and
  authentication implications before completing sensitive changes.

## Python engineering standards

- Follow the existing module layout and naming.
- Keep functions focused, side effects visible, and startup imports safe.
- Prefer Pydantic models and typed function boundaries for external data.
- Use narrow exception handling; never silently swallow errors.
- Preserve Windows-compatible paths and PowerShell commands in documentation.
- Update dependency versions through the dependency manifest and validate
  compatibility after installation.

## Validation commands

Use the project virtual environment. Run only commands relevant to the change;
escalate from focused checks to the broader suite when needed.

```powershell
.\.venv\Scripts\python.exe -m pytest
.\.venv\Scripts\python.exe -m src.agent.rag.indexer
.\.venv\Scripts\python.exe -m src.agent.evaluation.runner
.\.venv\Scripts\python.exe main.py
```

For RAG changes, preserve and expand the relevant golden set. Measure at least
retrieval hit rate, answer correctness, citation validity, failure cases, and
meaningful latency. For startup or browser-sensitive changes, verify the API
health endpoint, documented startup flow, and affected UI interaction.

## Completion standard

A task is complete only when:

- the requested behavior is implemented end to end;
- relevant API, UI, persistence, prompt, and documentation surfaces agree;
- focused regression tests and evaluation/build checks pass;
- sensitive data remains excluded and errors remain observable; and
- the final report clearly states what changed, what was verified, and any
  unresolved limitations.
