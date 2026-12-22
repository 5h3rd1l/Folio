# Set up and troubleshoot Folio

[Project overview](../README.md) · [Developer handbook](README.md) · [Automatic Classroom sync](CLASSROOM_COMPANION.md) · [Study features](STUDY_AGENT.md)

Folio opens in **Chat**. The **Courses** dashboard connects the tutor to your lectures, lab manuals, notes and practice history. This guide covers the personal, single-user application on the `main` branch.

## 1. Check for an existing installation

If Folio is already running, open its local URL and diagnose the issue there. Reuse the current checkout, model settings and data directory. A fresh clone has no course material or personal history.

Before changing an installation, inspect `git status` and back up its private runtime data. Never commit account tokens, provider keys, course files or the contents of `data/`. Keep the personal service on loopback.

## 2. Install from source

Use Python 3.11–3.14, Node.js 22 LTS, npm and Git. On Linux or macOS, run the following in a terminal.

```bash
git clone --branch main https://github.com/5h3rd1l/Folio.git
cd Folio
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -r requirements/full.txt
python -m pip install -e . --no-deps
(cd web && npm ci --legacy-peer-deps)
```

If the checkout already exists, skip cloning and work in its root directory. Use the dependency files from that checkout. The editable installation provides the `folio` command.

## 3. Start Folio

```bash
source .venv/bin/activate
folio start --dev
```

Open the local address printed by the launcher. The root URL and old Today bookmarks lead to Chat. The source launcher also works with `python scripts/start_web.py --dev`.

Stop the foreground launcher with Ctrl+C. A separately installed desktop service can continue after the browser closes. Stop that service with `scripts/study-companion stop` before starting another instance.

## 4. Connect a course

1. Open **Settings** and choose a supported provider and chat model. Configure embeddings for course search. Enter credentials through the local settings or provider sign-in flow. Never paste keys into chat.
2. Open **Settings → Google Classroom**. Supply the Google OAuth client configuration, sign in and choose the courses to follow.
3. Run a manual sync. Compare one course with Classroom and check for partial access warnings. Open an original file before testing search.
4. In **Courses → Study settings**, choose the teaching model, daily preparation limit and pause settings. Enable automatic notes only if the provider may process these files.
5. For notifications while the service runs, follow the [optional Gmail and Pub/Sub setup](CLASSROOM_COMPANION.md). Manual sync works independently.

## 5. Verify a lesson

- Open a course with a ready search index. Choose **Start learning** and ask about a specific lecture.
- Open a reference and check the passage against the original. Ask a follow-up in the same chat.
- In **Saved notes and practice**, open a prepared lecture. Older lectures can be queued individually. Drafting and review consume separate attempts.
- Select a topic on the **Knowledge map**. A skipped question should leave practice evidence unchanged.
- Open **Courses → Exam planning** to review dates and the forecast.

Model calls and cloud services may incur charges. For a local check without external calls, run the Classroom tests in a development environment with test dependencies installed.

```bash
python -m pytest -q tests/services/classroom
```

## 6. Troubleshooting

| Symptom | What to check |
| --- | --- |
| The shell cannot find `folio` | Activate the correct virtual environment and repeat the editable installation from this checkout. |
| The browser cannot connect | Check both services in the launcher output. Stop any duplicate instance using the same ports. |
| The course is missing files | Check the followed course, connection and feed permissions. A successful materials request can coexist with a denied coursework request. |
| A file opens but search misses it | Check indexing and the embedding configuration. Verify the file has readable text. |
| A note is unavailable | Check the queue, pause state, remaining daily attempts and review error. Keep edited notes before retrying. |
| Background sync is silent | Check the Gmail label, subscription permissions, listener status and whether the computer is awake. |
| An existing account appears empty | Confirm the original runtime directory and user account before creating a new profile or reconnecting. |

For a diagnostic summary, run `folio doctor --format json`. Review the output privately before sharing any excerpts. For changes to existing deployments, consult the [storage guide](DATA_STORAGE.md) and [development guide](DEVELOPMENT.md).
