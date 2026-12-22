
# Let's Talk - Agentic Communication Platform

**Powered by Bavatino, an Intelligent Professional Assistant.**

Bavatino is designed to bridge your professional work and everyday personal life seamlessly. Powered by an advanced Agentic Platform, Bavatino goes beyond passive chat responses to act as a proactive digital partner. Whether you are leading complex workplace projects or organizing daily personal routines, it dynamically retrieves context from documents, emails, calendars, and live sources to support information synthesis, planning, scheduling, task execution, and reporting—giving you back time and mental clarity.

---

## Development guidance

Use the following instructions for every future development task in this
repository. Verify that the architecture and commands below apply to the
change before using them.

### Mission

Deliver complete, maintainable changes to the Let's Talk agentic communication
platform. Preserve grounded RAG behavior, FastAPI/Streamlit compatibility,
local data safety, and the existing user experience. Prefer root-cause fixes
over temporary workarounds.

### Work as a single development lifecycle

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

### Repository architecture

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

### RAG and prompt invariants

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

### API and UI contract

- Keep backend response models, endpoint behavior, and Streamlit consumers in
  sync for every contract change.
- Preserve health/startup behavior used by `main.py`.
- Handle request and provider failures explicitly with an actionable error and
  the repository-standard logging path.
- Keep local chat state and browser interactions consistent across reruns.
- For visual work, preserve a coherent design system, accessibility,
  readability, keyboard access, responsive behavior, and clear loading/error
  states.

### Data, security, and privacy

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

### Python engineering standards

- Follow the existing module layout and naming.
- Keep functions focused, side effects visible, and startup imports safe.
- Prefer Pydantic models and typed function boundaries for external data.
- Use narrow exception handling; never silently swallow errors.
- Preserve Windows-compatible paths and PowerShell commands in documentation.
- Update dependency versions through the dependency manifest and validate
  compatibility after installation.

### Validation commands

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

### Completion standard

A task is complete only when:

- the requested behavior is implemented end to end;
- relevant API, UI, persistence, prompt, and documentation surfaces agree;
- focused regression tests and evaluation/build checks pass;
- sensitive data remains excluded, and errors remain observable; and
- the final report clearly states what changed, what was verified, and any
  unresolved limitations.

---

## Project Structure

```text
lets-talk/
├── data/
│   ├── suggestions.json                <- Welcome-screen suggestions
│   ├── dataset/
│   │   ├── system/                     <- Built-in knowledge
│   │   │   ├── pricing/
│   │   │   ├── features/
│   │   │   ├── product/
│   │   │   └── troubleshooting/
│   │   └── upload/                     <- Approved manual uploads
│   │       └── <category>/<original-name>.txt
│   ├── prompts/
│   │   └── v1/
│   │       ├── system.txt
│   │       └── user_template.txt
│   └── index_store/                    <- auto-created, stores the built index
├── notebooks/                          <- optional exploration and learning notebooks
├── src/
│   ├── agent/
│   │   ├── models/                     <- LLM and local model clients
│   │   ├── gateway/                    <- Provider and policy gateway
│   │   ├── rag/                        <- Documents, retrieval, generation, prompts
│   │   ├── evaluation/                 <- Executable RAG evaluation
│   │   ├── observability/              <- Structured query logging
│   │   ├── feedback/                   <- Human review workflows
│   │   ├── settings.py                 <- Configuration and data paths
│   │   ├── rag_engine.py               <- Engine facade
│   │   └── issue_logging.py            <- Shared runtime logging
│   ├── api/                            <- FastAPI backend and chat storage
│   └── frontend/                       <- Streamlit UI, styles, and assets
│       ├── components/
│       │   ├── chat.py                <- chat, composer, and async requests
│       │   ├── sidebar.py             <- conversations and theme control
│       │   ├── upload.py              <- OCR upload and approval popup
│       │   ├── state.py               <- session and chat persistence
│       │   └── ui.py                  <- shared assets and browser bridge
│       └── index.py                   <- component composition entry point
├── tests/
├── .env.example
├── main.py                             <- START HERE — runs everything
└── requirements.txt
```

---

## Quickstart — 5 Steps

### Step 1 — Create a virtual environment

Open a terminal (in VS Code: Terminal -> New Terminal) / PowerShell and run:

```bash
py -m venv .venv                            # Init virtual envrionment
.venv\Scripts\activate                      # macOS/Linux: source .venv/bin/activate
```

You should see `(.venv)` at the start of the prompt.

---

### Step 2 — Install dependencies and libraries

```bash
py -m pip install --upgrade pip             # Upgrade new pip version
pip install -r requirements.txt             # This takes 3-5 minutes on first run.
```

---

### Step 3 — Create your .env file

- Copy `.env.example` to `.env`.
- Set `LLM_API_BASE_URL`, `LLM_API_KEY`, and `LLM_MODEL`.
- Change `LLM_MODEL` to use any model exposed by the configured provider.

```powershell
Copy-Item .env.example .env
```

Do not commit `.env`; use `.env.example` as the template.

---

### Step 4 — Set up an LLM API

**Configure an AI Model-compatible LLM API (cloud or local) in `.env`**

Get the LLM Model API Key from the provider and set `.evn`

```text
LLM_API_BASE_URL=https://your-ai-model-provider.example/v1
LLM_API_KEY=your_api_key_here
LLM_MODEL=your-model-name
```

The template includes Gemini values for a ready example. `LLM_API_KEY` may be omitted for local providers that do not require authentication.

The embedding and reranking models are downloaded from Hugging Face on the first run. Their repositories are public, so a Hugging Face token is not required.
If downloads are rate-limited, create a read-only token at <https://huggingface.co/settings/tokens> and add it to `.env` as `HF_TOKEN`.
The tokenizer also downloads its encoding data on the first index build.

*To use Ollama instead, make sure Ollama is running and configure:*

```text
LLM_API_BASE_URL=http://localhost:11434/v1
LLM_API_KEY=ollama
LLM_MODEL=qwen2.5:1.5b
```

Pull the selected Ollama model before starting the app:

```powershell
ollama pull qwen2.5:1.5b
```

---

### Step 5 — Launch the app

```bash
python main.py                  # Runs everything together
```

#### Just re-run UI Layer

```bash
streamlit run src/frontend/index.py     # Restart Frontend
```

That is it. This single command:
\- Starts the FastAPI backend on <http://localhost:8000>
\- Builds the document index on first run (~30 seconds)
\- Starts the Streamlit UI layer on <http://localhost:8501>
\- Opens your browser automatically

**Note**
\- First run: ~30 seconds to embed documents and build the index.
\- Every run after: index loads from disk, starts in under 5 seconds.
To stop: press Ctrl+C in the terminal.

---

## RAG Development and Evaluation Workflow

1. Production RAG behavior is implemented under `src/agent/`.

2. Imports formerly under `app.core` and `app.backend` now use `src.agent` and `src.api`, respectively.

3. Use `src.api.conn:app` as the API entry point and `src/frontend/index.py` as the Streamlit entry point.

4. When upgrading an existing checkout, move `app/query_log.jsonl` to `data/query_log.jsonl` before removing the old `app` directory. If the destination already exists, back up or merge the files first.

5. Query logs contain questions and answer excerpts and are excluded from Git.

6. The notebooks are optional exploration and learning references. Running them is not required to build, start, evaluate, or operate the application.

7. This is a retrieval-and-validation workflow, not base-model training or fine-tuning.

### Manual OCR dataset uploads

The Streamlit **Knowledge Uploads** panel, available from the chat composer,
supports PNG, JPEG, PDF, TXT, CSV, and Markdown files. The configured
Gemini-compatible vision model:

1. OCRs the upload and extracts a fixed document schema.
2. Matches the stable `record_key` against previously approved records.
3. Produces field-level differences and stages the import in SQLite.
4. Requires an HR reviewer to approve or reject the staged extraction.
5. Writes approved content as section-aware text into
   `data/dataset/upload/<category>/<original-name>.txt` and refreshes ChromaDB,
   BGE embeddings, BM25, and reranking. The original uploaded extension is
   replaced with `.txt`; the filename stem and category are preserved.
6. Persists approval events in `data/upload_audit.jsonl` and
   `data/manual_uploads.sqlite3`.

Built-in knowledge belongs under `data/dataset/system/<category>/`. Approved
manual uploads belong under `data/dataset/upload/<category>/`. Existing approved
records using legacy locations are reconciled to this structure when the
application starts.

Aggregate operational questions such as "How many pending dataset uploads are
there?" use an allowlisted SQL tool. The model cannot submit arbitrary SQL.

Original uploads remain in `data/uploads/` for audit purposes. They are not
indexed until approved. Treat these local data paths as sensitive and restrict
access to the machine running the application.

```mermaid
flowchart LR
    A[Model Clients]          -->     B[Document Preparation]
    B[Document Preparation]   -->     C[Vector Index]
    C[Vector Index]           -->     D[Retrieval and Reranking]
    D[Retrieval and Reranking]-->     E[Answer Generation]
    E[Answer Generation]      -->     F[API and UI]
    F[API and UI]             -->     G[Evaluation]
    G[Evaluation]             -->     H[Human Review]
    H[Human Review]           -->     G[Approved Corrections]
```

| Responsibility | Python module |
| ---------------- | --------------- |
| Provider and local model clients | `src/agent/models/` |
| AI policy and provider gateway | `src/agent/gateway/` |
| Dataset cleaning and chunking | `src/agent/rag/documents.py` |
| Versioned prompt loading | `src/agent/rag/prompts.py` |
| Persistent vector index | `src/agent/rag/indexer.py` |
| Hybrid BM25 + semantic retrieval, RRF, and reranking | `src/agent/rag/retriever.py` |
| Generation, validation, confidence | `src/agent/rag/generation.py` |
| End-to-end orchestration | `src/agent/rag/pipeline.py` |
| Evaluation | `src/agent/evaluation/runner.py` |
| Query observability | `src/agent/observability/queries.py` |
| Human review and feedback | `src/agent/feedback/review.py` |
| Manual OCR upload, approval, and audit | `src/agent/ingestion/` |

\- Conversational edge cases are configured in `data/edge_cases.json`. Each category supports exact `phrases`, regular-expression `patterns`, and a single `answer`.
\- The file is reloaded automatically when it changes, so greetings, farewells, gratitude, motivation, disappointment, noise, and off-topic responses can be updated without changing Python code.

\- AI policy enforcement is configured separately in `data/policies.json` and executed by `src/agent/gateway/input_guard.py`.
Provider access for RAG generation and background learning is centralized in `src/agent/gateway/client.py`.
\- Unmatched user input is evaluated asynchronously for possible new policy patterns. Proposals are stored in `data/policy_proposals.jsonl` without the raw question, independently judged, and applied only when confidence is at least `0.95`.

\- When a question has no relevant documentation, the LLM also classifies it in a background thread. Candidate conversational edge cases are deduplicated into `data/edge_case_proposals.jsonl`.
\- A separate model-as-judge prompt validates the category, phrase fidelity, response safety, and absence of factual or account intent.
Proposals judged valid with confidence of at least `0.90` are marked `approved: true`; the next query adds them to `data/edge_cases.json`.
Judge reason and confidence remain in the queue for audit. Rejected proposals retain `approved: false`.

\- Low-confidence, non-noise questions are automatically deduplicated into `data/review_queue.jsonl`.
\- A maintainer can record trusted human review decisions with `save_feedback()` in `src/agent/feedback/review.py`.
\- Reviewed edits are stored in `data/feedback.jsonl` and exported into `data/dataset/system/product/reviewed_answers.txt`.
\- The next query detects the change and refreshes the vector index, so approved corrections become retrievable without restarting the application.

### Execution Instructions

1.Configure the provider values in `.env`.

2.Build or refresh the persistent index:

```powershell
.\.venv\Scripts\python.exe -m src.agent.rag.indexer
```

3.Run the retrieval and answer evaluation workflow:

```powershell
.\.venv\Scripts\python.exe -m src.agent.evaluation.runner
```

4.Start the production API and UI:

```powershell
.\.venv\Scripts\python.exe main.py
```

The index automatically rebuilds when files under `data/dataset/` change. Add failing production questions to `DEFAULT_GOLDEN_SET` in `src/agent/evaluation/runner.py` or load review-derived cases with `feedback_to_golden()` from `src/agent/feedback/review.py`.

## Result & Performance Evaluation

### Latest executable evaluation

- **Evaluation date:** 2026-12-22
- **Runner:** `src/agent/evaluation/runner.py`
- **Model:** `gemini-3.5-flash`
- **Index:** 47 chunks loaded from the persistent ChromaDB index
- **Evaluation set:** 2 pricing-policy golden cases

| Metric | Result | Definition |
| --- | ---: | --- |
| Retrieval precision / hit rate | **1.000** | Expected source document appears in the retrieved and reranked result set |
| Answer correctness | **1.000** | Generated answer contains at least one expected answer phrase |
| Retrieval misses | **0** | Cases where the expected source was not retrieved |
| Correctness failures | **0** | Cases where the answer omitted all expected phrases |

```text
{'precision': 1.0, 'misses': []}
{'correctness': 1.0, 'failures': []}
```

### Evaluated cases

| Question | Expected source | Expected answer evidence | Result |
| --- | --- | --- | --- |
| How many projects on the free tier? | `free_tier_limits` | `3 active projects` | Pass |
| Does the free tier include Jira integration? | `free_tier_limits` | `Pro or Enterprise` | Pass |

### Reproduce

```powershell
.\.venv\Scripts\python.exe -m src.agent.evaluation.runner
```

### Interpretation and limitations

The result confirms the current pricing scenarios retrieve the intended source
and produce the expected factual phrases. It is a small, local regression
baseline rather than a statistically representative quality benchmark.

- Retrieval is reported as a document-level hit rate because every case has one
  expected document; it is not mean average precision or recall at chunk level.
- Answer correctness is phrase containment, not semantic equivalence, factuality,
  groundedness, or citation correctness.
- The current set contains two cases and should be expanded before using the
  score as a release-quality gate.
- Ragas faithfulness/relevance metrics and a separate independent LLM-judge
  report are not included in this executable result yet. The teaching notebook
  can be used for Ragas experiments, but it is not part of the production
  evaluation command.

Add regression cases to `DEFAULT_GOLDEN_SET` when production questions fail,
and include edge cases from approved feedback through `feedback_to_golden()`.
Future evaluation reports should record faithfulness, context precision/recall,
answer relevance, citation validity, latency, and independent-judge agreement.

---

## What You Will See (User Interface)

The chatbot opens in your browser at <http://localhost:8501>

\- Type any question in the chat box
\- Answers are grounded in the support documents
\- Each answer shows the source document and confidence level
\- Suggested questions appear on the home screen
\- Chat history is saved locally in plaintext in `data/chat_history.sqlite3`, shared by all users of this app instance, and excluded from Git. Use the sidebar to search or reopen a chat; **New chat** starts a separate conversation.

Try these:

- How many projects can I have on the free tier?
- How much does the Pro plan cost?
- Does the free tier include Jira integration?
- Can I recover a deleted task?
- What happens if I forget my password?

*The API docs are also available at* <http://localhost:8000/docs>

---

## Switching Models

The application accepts any OpenAI-compatible API through these variables:

| Variable | Purpose |
| --------- | -------- |
| `LLM_API_BASE_URL` | Provider API base URL |
| `LLM_API_KEY` | API key, or omit for a provider that requires no authentication |
| `LLM_MODEL` | Model name exposed by the provider |
| `HF_TOKEN` | Optional Hugging Face token for higher model-download rate limits |

---

## Adapting to Your Own Domain

| What to change | Where |
| -------------- | ------- |
| System documents | Add `.txt` files under `data/dataset/system/<category>/` |
| Uploaded documents | Use the Knowledge Uploads flow; approved files are stored under `data/dataset/upload/<category>/` |
| Chunk size | CHUNK_SIZE in src/agent/settings.py (300 for short support documents, 600 for longer docs) |
| Product name | product_name= in src/agent/rag/pipeline.py query() method |
| Persona + rules | Edit data/prompts/v1/system.txt |
| Collection name | COLLECTION_NAME in src/agent/settings.py |

After changing documents: delete the data/index_store/chroma_db folder.
The index will be rebuilt automatically on next launch.

---

## Troubleshooting

Application startup failures, API errors, and chatbot request errors are recorded in `issue.log` at the project root. Entries include timestamps, process IDs, and error categories or HTTP status codes, but not questions, answers, or API keys.
The file is created when the application starts and is excluded from Git.

| Problem | Fix |
| ------- | --- |
| (genai_env) not showing | Run genai_env\Scripts\activate again |
| ModuleNotFoundError | Run pip install -r requirements.txt |
| No API key found error | Check .env exists and key has no extra spaces |
| Browser does not open | Go to <http://localhost:8501> manually |
| Port already in use | Restart machine, or change ports in main.py |
| 503 model or endpoint not found | For Gemini, set `LLM_API_BASE_URL=https://generativelanguage.googleapis.com/v1beta/openai/` and verify `LLM_MODEL`; restart the app after editing `.env`. |
| Index builds every time | Do not delete data/index_store/ between runs |
| Slow first startup | Normal — embedding ~30 docs takes ~30 seconds once |

---

## Teaching Notebooks - using for demontration and reseaching functions

\- Demonstrations
\- Data exploration
\- Evaluation reports
\- Experiments and debugging
\- Human-review workflows

The notebooks/ folder contains 9 step-by-step notebooks that walk through building this system from scratch, one concept at a time. Open them in Jupyter Lab or upload to Google Colab for cloud computing

**Jupyter Lab**
Instal lib and using directly

```bash
    pip install jupyterlab
    jupyter lab

```

**Or upload them to Google Colab**
URL: <https://colab.research.google.com/>

---
