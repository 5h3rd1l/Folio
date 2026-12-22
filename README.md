<p align="center">
  <img src="web/public/brand/folio.png" width="76" alt="Folio logo">
</p>

<h1 align="center">Folio</h1>
<p align="center"><strong>A personal study agent that remembers where you got stuck.</strong></p>

<p align="center">
  <a href="#how-folio-works">How it works</a> ·
  <a href="#one-lecture-two-study-sessions">Product tour</a> ·
  <a href="#run-folio-locally">Run locally</a> ·
  <a href="#privacy-and-control">Privacy</a>
</p>

Ten lectures. One night before the exam. You finally open the slides, upload them to a chatbot and type the same teaching prompt you've used all semester.

**Folio starts when the lecture arrives.** It can collect new material from Google Classroom, prepare a lesson in your preferred teaching style and use your practice history to decide what deserves another look.

![Folio course dashboard showing nine university courses, their materials, and links to exam planning and study settings](docs/folio/screenshots/courses.png)

*The Courses dashboard in a working installation. Nine courses, 155 files, including 33 lab manuals. The counts describe one semester's library. Each course has its own search and study context.*

## How Folio works

Folio opens in **Chat**. Choose **Courses** for the dashboard, or ask a question straight away. Once you've connected a course and enabled automatic preparation, the agent can work between sessions.

| When this happens | Folio's next action | What you control |
| --- | --- | --- |
| An instructor posts a file | Checks followed courses, downloads accessible attachments and sorts them by subject and type. | Choose courses, sync manually or enable background sync. |
| A new lecture is ready to process | Drafts an explanation, checks it against the source and prepares practice questions. | Choose the model, set a teaching prompt per course, cap daily attempts or pause. |
| You ask a follow-up | Uses the current discussion and lesson checkpoint, retrieving more material when needed. | Change topics, open a reference or ask for a different example. |
| You answer a supported check | Records the attempt and whether you needed help. A missed concept can become a review priority. | Skip a check or dismiss a misleading observation in the map. |
| An exam moves closer | Combines coverage, due reviews and unfinished lectures into a two-week forecast. | Confirm dates, correct coverage and set the time you have available. |

<details>
<summary><strong>See how Folio organizes a lab course</strong></summary>

In this Parallel and Distributed Computing lab, the instructor distributed manuals alongside graded coursework. Folio groups the ten manuals in numerical order and keeps the assignments separate. Opening a manual uses its original file link.

![Ten numbered PDF lab manuals listed above Quizzes and Assignments](docs/folio/screenshots/manuals.png)

</details>

## One lecture, two study sessions

### 1. Start with a real problem

Open **Courses → DF LAB VA → Saved notes and practice**. The Image Forensics lesson begins with a photograph arriving in a newsroom. The filename says JPEG. What would you check before trusting it?

The lesson introduces file headers when the student needs a way to verify the file type. Orange page links let them compare the explanation with the lecture. They can edit the note or open the original presentation.

![Saved Image Forensics lesson opening with a newsroom scenario and cited pages](docs/folio/screenshots/lesson.png)

### 2. Follow the question that matters

Choose **Start studying** to continue in chat with the course material attached. A student might ask:

> If a messaging app compresses a photo again, does double JPEG compression prove somebody forged it?

That question gives the tutor a useful distinction to teach. A second compression can be consistent with an ordinary re-save. What evidence would help distinguish that from deliberate manipulation?

![Folio chat home with a question composer and options to explain, solve, practice, plan or research](docs/folio/screenshots/chat.png)

### 3. See what the tutor remembers

The knowledge map below connects one lecture to ten concepts. **Double JPEG compression** says **No recorded practice**. That's deliberate. Opening a lesson gives Folio no evidence that you can apply the idea.

![Knowledge map with Double JPEG compression selected and the Teach me this concept action](docs/folio/screenshots/map.png)

Suppose you answer that recompression proves forgery. If you submit that answer through a supported check and Folio records the feedback, the next session can revisit that exact inference with a different photograph. You can start a new chat without reconstructing the old conversation.

The map distinguishes **Developing**, **Demonstrated** and **Retained**. Independent success carries more weight than assisted work. Retained requires independent successes at least a day apart. These are estimates you can inspect and question.

### 4. Make tomorrow's study time count

Open **Courses → Exam planning**. Import a datesheet for review or enter a tentative exam week. Confirm the date when the department publishes it. The planner weighs upcoming assessments, known coverage, incomplete lessons and review dates against your weekday and weekend availability.

![Academic calendar showing December deadlines, daily study budgets and a 15-minute PDC lecture task](docs/folio/screenshots/calendar.png)

*In this example, the student has 25 minutes available. The selected day includes a 15-minute PDC lecture task. Scheduled work stays separate from completed practice.*

## What makes the agent useful

A general chat assistant can explain a slide in seconds. The work students keep repeating is finding the right files, explaining what they already studied and deciding which topic to revisit. Folio keeps those decisions connected across the semester.

- **Teaching preferences travel with the course.** Ask for worked examples in computing and guided critique in writing. Save the instructions once.
- **The source stays within reach.** Open the page, slide or section when available. If the exact location is unknown, inspect the original file.
- **Practice changes the plan.** A recorded misconception can influence a later lesson. Skipping a check leaves your practice record unchanged.
- **Learning history is readable.** SQLite stores checkpoints, relationships and review evidence. Markdown files preserve notes and course history.

<details>
<summary><strong>Architecture and verification</strong></summary>

The React and Next.js interface talks to a Python FastAPI service. Chat streams over WebSockets. Course files, indexes, Markdown and SQLite records live in the local workspace.

```mermaid
flowchart TD
    A[Classroom and Drive] --> B[Course library]
    B --> C[Search index]
    B --> D[Draft and review lessons]
    C --> E[Course chat and reader]
    D --> E
    E --> F[Practice evidence]
    F --> G[Concept graph and checkpoints]
    G --> E
    G --> H[Review planner]
    I[Exam dates and time budget] --> H
    H --> E
```

The application validates practice and calendar changes. The model helps explain passages, propose questions and interpret answers. A generated note can fail review even when the original file downloaded correctly.

Two integration tests cover the main promises:

- [Notification through lesson preparation and review planning](tests/services/classroom/test_study.py) uses simulated external services.
- [A practice attempt followed by 30 follow-ups and a new chat](tests/app/test_turn_application_service.py) checks that the mistake affects the next plan and that replay creates no duplicate attempt. Tutor replies are simulated.

These tests verify application behavior. Learning gains, live response latency and battery consumption still need independent measurement.

</details>

## Run Folio locally

Folio is a working personal prototype. Use Python 3.11–3.14, Node.js 22 LTS and npm. From a terminal on Linux or macOS, clone the public repository.

```bash
git clone https://github.com/5h3rd1l/Folio.git
cd Folio
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -r requirements/full.txt
python -m pip install -e . --no-deps
(cd web && npm ci --legacy-peer-deps)
python scripts/start_web.py --dev
```

Open the local URL printed by the launcher. For your first lesson:

1. In **Settings**, configure a supported chat model and the providers required for course search.
2. In **Settings → Google Classroom**, connect your account, choose one course and run a sync.
3. In **Courses**, open that course and check that its materials are present and search is ready.
4. Choose **Start learning** and name a topic. For prepared lessons, select a teaching model in **Courses → Study settings**. Older lectures can be queued from **Saved notes and practice**.

See the [source setup guide](docs-for-dev/AGENT_SETUP.md), [automatic sync guide](docs-for-dev/CLASSROOM_COMPANION.md) and [engineering reference](docs-for-dev/STUDY_AGENT.md) for configuration and recovery.

## Privacy and control

- **Local storage and external processing.** The selected provider may receive questions, file metadata, excerpts and practice context. Check its data policy before using restricted material.
- **Optional background sync.** A Gmail label and Google Cloud Pub/Sub signal the running service to check Classroom. The listener does not request email bodies. Gmail metadata and Drive permissions extend beyond the selected label and courses. Closing the window can leave the service running.
- **Visible limits.** Google can deny access to individual feeds. Folio flags partial access. Scanned, damaged or restricted files may need manual attention.
- **Model costs.** Drafting and review consume separate attempts. The preparation limit does not cap chat, indexing or other provider charges.

## Project and license

Folio is an Artificial Intelligence project by **Umar Farooq, Awad Ahmed and Rubas Ali**. Folio is based on [HKUDS/DeepTutor v1.7.7](https://github.com/HKUDS/DeepTutor/tree/1961fbe95a16f03c9e0b79834c4b9344454e42a0). Folio adds Google Classroom sync, automatic lecture notes, a learner knowledge map and exam planning. See the [Apache 2.0 license](LICENSE) and [third-party notices](THIRD_PARTY_NOTICES.md).
