
# Let's Learn - Agentic Knowledge Platform

**Powered by Bavatini, an Intelligent Professional Assistant.**

Bavatini is designed to serve as your Learning Professional and Personal Assistant, bridging structured education with everyday personal life. Powered by an advanced Agentic Platform, Bavatini goes beyond passive chat responses to act as a proactive learning and life partner. Whether you are guiding complex learning programs or organizing daily routines, it dynamically pulls context from documents, knowledge, calendars, and live sources to support instructional synthesis, planning, scheduling, task execution, and reporting—giving you time and mental clarity.

---

## Project Structure

```text
lets-learn/
├── data/
│   ├── dataset/
│   │   ├── system/                     <- Built-in knowledge
│   │   │   ├── edge_cases.json
│   │   │   ├── policies.json
│   │   │   ├── suggestions.json        <- Welcome-screen suggestions
│   │   │   ├── features/
│   │   │   ├── product/
│   │   └── records/                    <- Approved manual uploads
│   ├── prompts/
│   │   ├── cooking/
│   │   ├── system.txt
│   │   └── user_template.txt
│   ├── index_store/                    <- Stores the built index
│   └── tts_cache/                      <- TTS cache directory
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
│       │   ├── chat.py                 <- Chat, composer, and async requests
│       │   ├── sidebar.py              <- Conversations and theme control
│       │   ├── upload.py               <- OCR upload and approval popup
│       │   ├── state.py                <- Session and conversation persistence
│       │   └── ui.py                   <- Shared assets and browser bridge
│       └── index.py                    <- Component composition entry point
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
py -m venv .venv                            # Init virtual environment
.venv\Scripts\activate                      # macOS/Linux: source .venv/bin/activate
```

You should see `(.venv)` at the start of the prompt.

---

### Step 2 — Install dependencies and libraries

```bash
py -m pip install --upgrade pip             # Upgrade to the latest pip version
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

Get the LLM Model API Key from the provider and set `.env`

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

\- To stop: press Ctrl+C in the terminal.

---

## RAG Development and Evaluation Workflow

1.Production RAG behavior is implemented under `src/agent/`.

2.Imports formerly under `app.core` and `app.backend` now use `src.agent` and `src.api`, respectively.

3.Use `src.api.conn: app` as the API entry point and `src/frontend/index.py` as the Streamlit entry point.

4.When upgrading an existing checkout, move `app/query_log.jsonl` to `data/query_log.jsonl` before removing the old `app` directory. If the destination already exists, back up or merge the files first.

5.Query logs contain questions and answer excerpts and are excluded from Git.

6.The notebooks are optional exploration and learning references. Running them is not required to build, start, evaluate, or operate the application.

7.This is a retrieval-and-validation workflow, not base-model training or fine-tuning.

### Text-to-speech API

`POST /tts` converts text to streamed MP3 audio using Microsoft Edge TTS (`EdgeTTSProvider`) and requires an internet connection. It supports **5 languages**: **English (default)**, Vietnamese, French, Japanese, and Chinese (see [text_to_speech.txt](data/dataset/faq/features/text_to_speech.txt)). The `voice` parameter accepts `auto` (default — detects the answer language), a language code (`en`, `vi`, `fr`, `ja`, `zh`), or an Edge neural voice ID from those languages; other languages return `422`. The default English voice is `en-US-AriaNeural` at speed `0.9` (`speed` ranges from `0.5` to `2.0`). Text is cleaned of Markdown before synthesis and limited to 5,000 characters. For example:

```powershell
Invoke-WebRequest -Method Post -Uri http://localhost:8000/tts `
  -ContentType 'application/json' `
  -Body '{"text":"Hello from Bavatini","voice":"en-US-AriaNeural","speed":0.9}' `
  -OutFile speech.mp3
```

In the chat UI, each assistant answer includes a compact play button at the bottom-right aligned with the `Source:` line (automatically using the English, Vietnamese, French, Japanese, or Chinese voice that matches the answer; English by default). It speaks only the main answer content (filtering out `Source:` lines, lead-in transitions, and trailing notes/disclaimers), caches up to 20 recent answers client-side for instant replay, and expands while playing or paused into an inline control bar with **Speed** (`0.75x`, `0.9x`, `1x`, `1.25x`, `1.5x`, `1.75x`, `2x`; live pitch-preserved adjustment), **Rewind 10s**, **Forward 10s**, **Stop**, and **Play / Pause / Resume**.

The service sends the text to Microsoft. Completed audio is cached server-side under `data/tts_cache/` for instant replay across refreshes and restarts, with LRU eviction bounded by `TTS_CACHE_MAX_MB` (default `50`) and `TTS_CACHE_MAX_FILES` (default `200`). If the provider fails after streaming has started, the audio response may be incomplete and is not cached. A `LocalTTSProvider` placeholder (`TTS_BACKEND=local`) is reserved for future offline engines (such as Kokoro-82M or Piper) and currently returns HTTP `503`.

### Manual OCR dataset uploads

The Streamlit **Knowledge Uploads** panel, available from the chat composer, supports PNG, JPEG, PDF, TXT, CSV, and Markdown files. The configured Gemini-compatible vision model:

1.OCRs the upload and extracts a fixed document schema.

2.Matches the stable `record_key` against previously approved records.

3.Produces field-level differences and stages the import in SQLite.

4.Requires an HR reviewer to approve or reject the staged extraction.

5.Writes approved content as section-aware text into `data/dataset/records/<category>/<original-name>.txt` and refreshes ChromaDB, BGE embeddings, BM25, and reranking. The original uploaded extension is replaced with `.txt`; the filename stem and category are preserved.

6.Persists approval events in `data/upload_audit.jsonl` and `data/manual_uploads.sqlite3`.

Built-in knowledge belongs under `data/dataset/system/<category>/`. Approved manual uploads belong under `data/dataset/records/<category>/`. Existing approved records using legacy locations are reconciled to this structure when the application starts.

Aggregate operational questions such as "How many pending dataset uploads are there?" use an allowlisted SQL tool. The model cannot submit arbitrary SQL.

Original uploads remain in `data/uploads/` for audit purposes. They are not indexed until approved. Treat these local data paths as sensitive and restrict access to the machine running the application.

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

\- Conversational edge cases are configured in `data/dataset/system/edge_cases.json`. Each category supports exact `phrases`, regular-expression `patterns`, a default `answer`, and optional per-phrase `answers`.

\- The file is reloaded automatically when it changes, so greetings, farewells, gratitude, motivation, disappointment, noise, and off-topic responses can be updated without changing Python code.

\- AI policy enforcement is configured separately in `data/dataset/system/policies.json` and executed by `src/agent/gateway/input_guard.py`. Provider access for RAG generation and background learning is centralized in `src/agent/gateway/client.py`.

\- Unmatched user input is evaluated asynchronously for possible new policy patterns. Proposals are stored in `data/policy_proposals.jsonl` without the raw question, independently judged, and applied only when confidence is at least `0.95`.

\- When a question has no relevant documentation, the LLM also classifies it in a background thread. Candidate conversational edge cases are deduplicated into `data/edge_case_proposals.jsonl`.

\- A separate model-as-judge prompt validates the category, phrase fidelity, response safety, and absence of factual or account intent.Proposals judged valid with confidence of at least `0.90` are marked `approved: true`; the next query adds them to `data/dataset/system/edge_cases.json`. Judge reason and confidence remain in the queue for audit. Rejected proposals retain `approved: false`.

\- Users can explicitly suggest a conversational edge case with `Learn it: <phrase> => <answer>`. The answer is optional; if omitted, the model proposes one. The phrase is independently judged and applied to `edge_cases.json` immediately only after approval.

\- Low-confidence, non-noise questions are automatically deduplicated into `data/review_queue.jsonl`.

\- A maintainer can record trusted human review decisions with `save_feedback()` in `src/agent/feedback/review.py`.

\- Reviewed edits are stored in `data/feedback.jsonl` and exported into `data/dataset/system/product/reviewed_answers.txt`.

\- The next query detects the change and refreshes the vector index, so approved corrections become retrievable without restarting the application.

### Execution Instructions (Step-by-step)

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

\- **Evaluation date:** 2026-12-22

\- **Runner:** `src/agent/evaluation/runner.py`

\- **Model:** `gemini-3.5-flash`

\- **Index:** 47 chunks loaded from the persistent ChromaDB index

\- **Evaluation set:** 2 feature golden cases (text-to-speech languages, calendar integration)

| Metric | Result | Definition |
| --- | ---: | --- |
| Retrieval precision/hit rate | **1.000** | Expected source document appears in the retrieved and reranked result set |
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
| Which languages does text-to-speech support? | `text_to_speech` | `Vietnamese` | — |
| Is Google Calendar sync available on the Free plan? | `integrations` | `Free` | — |

### Reproduce

```powershell
.\.venv\Scripts\python.exe -m src.agent.evaluation.runner
```

### Interpretation and limitations

Re-run the evaluation to confirm the feature scenarios retrieve the intended source and produce the expected factual phrases. It is a small, local regression baseline rather than a statistically representative quality benchmark.

\- Retrieval is reported as a document-level hit rate because every case has one expected document; it is not mean average precision or recall at the chunk level.

\- Answer correctness is phrase containment, not semantic equivalence, factuality, groundedness, or citation correctness.

\- The current set contains two cases and should be expanded before using the score as a release-quality gate.

\- Ragas faithfulness/relevance metrics and a separate independent LLM-judge report are not included in this executable result yet. The teaching notebook can be used for Ragas experiments, but it is not part of the production evaluation command.

\- Add regression cases to `DEFAULT_GOLDEN_SET` when production questions fail, and include edge cases from approved feedback through `feedback_to_golden()`.

\- Future evaluation reports should record faithfulness, context precision/recall, answer relevance, citation validity, latency, and independent-judge agreement.

---

## What You Will See (User Interface)

The chatbot opens in your browser at <http://localhost:8501>

\- Type any question in the chat box.

\- Answers are grounded in the support documents.

\- Each answer shows the source document and confidence level.

\- Each assistant answer includes an inline text-to-speech player (**Play/Pause**, **Stop**, **Rewind/Forward 10s**, and live speed control starting at `0.9x`).

\- Suggested questions appear on the home screen.

\- Chat history is saved locally in plaintext in `data/chat_history.sqlite3`, shared by all users of this app instance, and excluded from Git. Use the sidebar to search or reopen a chat; **New chat** starts a separate conversation.

**Try these questions:**

\- Hello, how are you?

\- How do you help me?

\- Who are you?

\- Can you speak?

\- What features do you have?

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
| Uploaded documents | Use the Knowledge Uploads flow; approved files are stored under `data/dataset/records/<category>/` |
| Chunk size | CHUNK_SIZE in src/agent/settings.py (300 for short support documents, 600 for longer docs) |
| Product name | product_name= in src/agent/rag/pipeline.py query() method |
| Persona + rules | Edit data/prompts/system.txt |
| Collection name | COLLECTION_NAME in src/agent/settings.py |

After changing documents: delete the data/index_store/chroma_db folder.
The index will be rebuilt automatically on the next launch.

---

## Troubleshooting

Application startup failures, API errors, and chatbot request errors are recorded in `issue.log` at the project root. Entries include timestamps, process IDs, and error categories or HTTP status codes, but not questions, answers, or API keys.
The file is created when the application starts and is excluded from Git.

| Problem | Fix |
| ------- | --- |
| (.env) not showing | Run .env\Scripts\activate again |
| ModuleNotFoundError | Run pip install -r requirements.txt |
| No APIs key found error | Check .env exists, and key has no extra spaces |
| Browser does not open | Go to <http://localhost:8501> manually |
| Port already in use | Stop the old server on ports `8000` / `8501` (see below), or change ports in `main.py` |
| 503 model or endpoint not found | For Gemini, set `LLM_API_BASE_URL=https://generativelanguage.googleapis.com/v1beta/openai/` and verify `LLM_MODEL`; restart the app after editing `.env`. |
| Index builds every time | Do not delete data/index_store/ between runs |
| Slow first startup | Normal — embedding ~30 docs takes ~30 seconds once |
| UI changes do not take effect | Restart the frontend (`streamlit run src/frontend/index.py`) |
| APIs errors | restart APIs (`uvicorn src.api.conn:app --port 8000`) |

### Stopping an existing server (ports 8000 / 8501)

If `python main.py` reports that port `8000` (API) or `8501` (Streamlit) is already in use, stop the old process before starting again:

- **PowerShell (fastest):**

  ```powershell
  Get-NetTCPConnection -LocalPort 8000,8501 -ErrorAction SilentlyContinue | Select-Object -ExpandProperty OwningProcess -Unique | ForEach-Object { Stop-Process -Id $_ -Force }
  ```

- **Command Prompt (`cmd`):**

  ```cmd
  netstat -ano | findstr ":8000 :8501"
  taskkill /PID <PID> /F
  ```

  Replace `<PID>` with the process ID shown in the last column.

- **Task Manager:** Press `Ctrl+Shift+Esc`, open **Details** (or **Processes**), select the old `python.exe` / `streamlit.exe` process, and click **End task**.

After stopping the old server, run `python main.py` again. Pressing `Ctrl+C` in `python main.py` automatically terminates both the API and Streamlit child processes.

---
