# Data Quality Copilot

Load a CSV, review suggested data quality rules, hold back the bad rows, and ask questions
about the clean ones in plain English. It has a React frontend, a FastAPI backend, a DuckDB
pipeline and an optional AI model.

![The app after checking 3,000 sample orders](docs/screenshot.png)

## Run it

You need Python 3.11+ and Node 22, or open the repository in GitHub Codespaces, which sets both up.

```bash
make setup
make run      # then open http://localhost:8000
```

Or with Docker: `docker build -t copilot . && docker run -p 8000:8000 copilot`

The app works without an AI model. To add one, set `LLM_BASE_URL`, `LLM_API_KEY` and `LLM_MODEL`
for any OpenAI-compatible API.

## How it works

```mermaid
flowchart LR
  CSV --> B[Bronze: raw text] --> P[Profile] --> S[Suggested rules]
  S --> A{Person approves}
  A --> R[Run checks]
  B --> R
  R --> C[Silver: typed clean rows]
  R --> H[Held rows, each with its reasons]
  C --> Q[Question to SQL] --> G[SQL guard] --> Answer
```

| Choice | Reason |
|---|---|
| The raw table stores every value as text | Bad values such as `call us` in a price column are kept as evidence, not lost while loading |
| A rule is data that compiles to SQL | A model can suggest a rule but cannot run code of its own |
| A person approves every rule | A wrong rule would silently remove good rows |
| Each rule is tested before it is shown | Rules that fail to run, or hold back over 20% of rows, are dropped |
| All tables from a run are written in one transaction | Readers never see half a run, and the run stops unless loaded = clean + held |
| Dataset ids come from a hash of the file | Loading the same file twice does not create a second copy |

## Keeping the AI safe

SQL from a model is treated as untrusted input. The guard parses it and allows one `SELECT` over
one table with known functions. Separately, the database connection cannot reach files or the
network, and that setting is locked. Queries stop after 10 seconds. If the model fails, the built-in
parser takes over and the screen says so.

## How accurate is it?

`make eval` scores the app on a made-up order file with 124 planted mistakes and on 24 questions.
Without a model:

| Check | Result |
|---|---|
| Bad rows caught | 108 of 124 |
| Good rows held by mistake | 0 |
| Questions handled correctly | 15 of 24, including 3 that should be refused |
| Questions it said it could not answer | 9 |
| Wrong answers | 0 |

The data and questions were written for this project, so these scores show whether a change makes
things worse. They do not predict results on other files.

## Known limits

- Rules look at one column at a time. The 10 orders shipped before they were ordered get through.
- Nothing flags values that are far too high. Six orders with amounts 100 times too large get
  through, and they inflate the totals.
- There are no user accounts, so do not load private data into a public copy.
- DuckDB runs on one machine. Uploads stop at 10 MB and 200,000 rows.

## Tests

`make test` runs 35 tests. They cover the pipeline, unsafe SQL, invalid rules, model failures and
the scores above. CI also builds the Docker image and runs the sample through it.
