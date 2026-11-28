# Automated Data Preparation

A web application for importing tabular datasets, creating ordered preprocessing
plans manually or with a large language model, applying plans to a separate
dataset copy, and generating analytical PDF reports.

## Features

- Import CSV, TSV, XLS/XLSX, JSON, JSONL/NDJSON, and SQLite files.
- Create and edit ordered preprocessing steps in the browser.
- Ask a configured language model to draft or refine a plan from a natural-language goal.
- Review the plan before applying it. Applying a plan creates a new dataset and leaves its source unchanged.
- Export prepared data as CSV, TSV, JSON, JSONL/NDJSON, Excel, or pickle.
- Generate PDF reports for datasets on demand.

## Requirements

- Python 3.12 or newer.
- A configured language-model provider for AI planning. Manual preprocessing and reports do not require an LLM request.

## Install

Create and activate a virtual environment, then install the application dependencies:

```bash
python -m venv .venv
```

Windows PowerShell:

```powershell
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
```

Linux or macOS:

```bash
source .venv/bin/activate
python -m pip install -r requirements.txt
```

## Configure the language model

Set `USE_CLOUD_LLM` to `true` for Gemini or `false` for Ollama. The application
reads environment variables directly; it does not load a `.env` file.

| Variable | Required | Default | Purpose |
| --- | --- | --- | --- |
| `USE_CLOUD_LLM` | Yes | — | Selects Gemini (`true`) or Ollama (`false`). |
| `GEMINI_API_KEY` | In Gemini mode | — | API key used by the Gemini client. |
| `GEMINI_MODEL` | No | `gemini-4-hydrogen` | Gemini model name. |
| `OLLAMA_BASE_URL` | No | `http://127.0.0.1:11434` | Ollama server address. |
| `OLLAMA_MODEL` | No | `qwen3:8b` | Local model name. |
| `OLLAMA_TIMEOUT_SECONDS` | No | `180` | Ollama request timeout. |
| `APP_PORT` | No | `5000` | Port used by the web application. |

In Gemini mode, provide `GEMINI_API_KEY` through your operating system's
environment or a secrets manager. Do not commit API keys to the repository.

In Ollama mode, install and start Ollama separately, and ensure the selected
model is available to that service.

The cloud model receives a bounded dataset profile, which includes selected
representative values and a small row preview. The complete dataset is not
included in the request, but profile values can still contain sensitive
information.

## Run

From the repository root:

```bash
python main.py
```

Open `http://127.0.0.1:5000` in a browser. Set `APP_PORT` to use another port.
The frontend is served by the Python application; no separate frontend server
or build step is required.

## Typical workflow

1. Upload a dataset and, when needed, choose an Excel sheet or SQLite table.
2. Describe the intended analysis and preprocessing goal, or add steps manually.
3. Review and edit the ordered plan.
4. Apply the plan to create a separate processed dataset.
5. Download the result or generate a PDF report for either dataset.

The AI proposes a plan; it does not apply transformations automatically.
Structural validation and operation execution do not establish that a plan is
the best choice for the analytical goal.

## API

| Method | Endpoint | Purpose |
| --- | --- | --- |
| `POST` | `/datasets` | Upload a dataset. |
| `POST` | `/datasets/{dataset_id}/plan` | Generate or refine a preprocessing plan. |
| `POST` | `/datasets/{dataset_id}/preprocess` | Apply ordered preprocessing steps to a copy. |
| `GET` | `/datasets/{dataset_id}/download` | Download a dataset in a selected format. |
| `GET` | `/datasets/{dataset_id}/report` | Generate a PDF report. |
| `DELETE` | `/datasets/{dataset_id}` | Permanently delete a stored dataset. |

Dataset operations use the `X-Dataset-Token` header returned during upload.

## Data storage and limits

The application stores datasets as files in `datasets/`; it does not use an
application database or user accounts. Stored datasets remain until deleted.
The maximum uploaded file size is 100 MB.
