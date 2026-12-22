# Study Agent engineering reference

Updated 2026-12-21 against the working tree of Folio, based on HKUDS v1.7.7 at `1961fbe95a16f03c9e0b79834c4b9344454e42a0`. Paths below start at the repository root. The proposal is “Study Agent” in the AI Project Proposal PDF in the fifth-semester Obsidian vault.

## Product direction agreed with the learner

The daily goal is to open a newly posted lecture and start learning immediately, without collecting ten slide decks and constructing a prompt the night before an exam. The primary journey is Classroom → sorted lecture → prepared Markdown note → read and discuss → resume from course memory. Keep the course and its lectures visible. Keep indexing and workspace management behind the scenes.

### Default teaching prompt

The learner supplied this exact text. It also opens the earlier project's src/main/ai/prompts/teaching.md. Preserve it as the default when implementing course-specific prompts.

> Teach me like a story. Start from ground zero — assume I know nothing. Introduce a real-world problem first, then show how the next concept solves it, which creates a new problem, and the next concept solves that, and so on. Each concept should feel like a natural answer to a problem, not a random fact. Keep the language simple and conversational, no heavy jargon without explanation. Build everything from the ground up like a chain reaction of problems and solutions.

### What a prepared lecture should do

- Generate a source-linked note automatically after a new lecture is downloaded and classified, once the learner enables generation. Open the note directly from the lecture beside access to the original. Show processing or retry if preparation fails. Preserve edits on re-sync.
- Carry one concrete example through the explanation. Show the implementation or a worked trace, what breaks and why the next idea helps. Define unfamiliar terms when they become useful. Cite relevant slides and identify illustrative examples added by the tutor.
- Recover the continuity of giving Claude the whole course. Link an earlier lecture where it helps explain the current problem. If that lecture is unread, supply the missing intuition inline. Leave unrelated topics independent.
- Keep course history in editable Markdown. Distinguish what the slides cover from what the learner read, tried or explicitly marked understood. A prepared note never advances study progress. Resume at the last real stopping point, including unresolved questions.

## Running the personal application

Use the existing Folio source environment. Keep the launch environment private and out of version control. The local setup runs one backend and one frontend on loopback. Use the following from the repository root when starting after a shutdown.

~~~bash
source data/user/settings/classroom-env.sh
export DEEPTUTOR_LOOPBACK_ONLY=1
.venv/bin/folio start --dev --detach --no-browser
~~~

Visit http://127.0.0.1:3782/chat. To stop this detached launcher run `.venv/bin/folio stop`. The listener and preparation worker run inside the backend. Closing the browser leaves them active. Stopping the backend pauses both. The personal APIs are unavailable in multi-user mode.

### Product surfaces and state ownership

- The native workspace owns the sidebar, chat, courses and calendar. The separate Today and course-list layouts were removed. The nested (learning-tools) route group keeps reader scrolling inside the workspace.
- /courses/preferences shows the existing configured models. Select a model once, choose automatic preparation and save. Daily limit defaults to three preparation attempts, resets at midnight Asia/Karachi and includes manual jobs and retries. This is not a currency cap. Other tutor calls and the independent Classroom sorter and indexer are outside the limit. Pausing lets the current job finish. Existing lectures require explicit selection in a course or individual reader.
- /api/study is mounted through the core module manifest. The study router supports only bounded operations. The model receives selected texts and teaching context, with no general agent tools. Use complete_with_config to bind a selected provider for each request. Never pass credentials to the client.
- deeptutor/services/classroom/study.py inventories files in Lecture Slides, uses a course and Drive-derived identity, and maintains a SQLite queue under data/user/Study. Jobs have leases. Schema v5 persists up to two delayed retries per preparation stage for connection and provider availability failures. Other failed jobs require manual retry. See CLASSROOM_COMPANION.md for suspend and optional login startup. Legacy PPT conversion needs Linux bubblewrap and LibreOffice. PDF extraction uses local Tesseract for up to 12 blank or sparse visual pages per pass, plus label positions for detected graphics. PowerPoint extraction includes grouped text and tables. Images are not sent for vision analysis. References must exist. Generated notes also undergo a separate source and question review. A visual-only page may require checking the original.
- Schema v3 stores partial lessons in lectures.draft. Pack up to 360,000 characters into sections of at most 60,000, retaining original page numbers. Each section requires separate draft and source-review turns. Both count against the daily limit. Resume with the same extracted sections, provider, profile and teaching instructions. Changed inputs invalidate partial work. Only a fully validated sequence reaches Notes.md or Suggested.md. The editor limit is 120,000 characters. Long-lecture discussion selects excerpts by explicit page mentions and shared words. Earlier notes are ranked by concept mentions and recency.
- data/user/Study contains global PROFILE.md and TEACHING.md after saving. Course folders contain teaching overrides and generated MEMORY.md, PROGRESS.md and CONCEPTS.md after activity. Only edit outside managed markers in generated documents. Lectures/<id>/Notes.md is editable, with prior versions under .history. Regeneration writes Suggested.md if a note already exists. Discussion.md is a projection of the study event log. Preserve the entire Study directory when backing up, including study.sqlite3.
- Reading position, completion and attempts are separate. Study schema v2 adds a checks JSON column. New lessons request up to five concept questions in the same generation call. The reader falls back to the original lecture question for older notes. Each concept within a lecture has independent scheduler state, with the earliest due date projected onto the lecture. CONCEPTS.md shows attempt counts, latest outcomes and review dates. Related lectures match trimmed case-insensitive concept names across followed subjects. Matches do not transfer credit or establish prerequisites. The planner recomputes a two-week projection using time budgets, calendar dates, due reviews and progress. Projected sessions never count as completed work.
- Schema v4 adds event detail (source revision, concept, assistance and optional model-reported misconception). The latest lecture session groups recorded actions separated by at most 30 minutes. Scrolling and preparation create no session. SESSIONS.md projects the latest recap for each active lecture. Full events remain in SQLite. Today shows the three most recently active lectures. A correct independent attempt clears the open issue for that lecture and concept. Prior hints and incorrect attempts count as assistance for 30 minutes. Older events lack structured attribution. The Today tutor receives recent recaps, saved profile and teaching style. Lecture discussion keeps recent turns separate from course memory.
- Exam planning shows course-specific exam and quiz estimates within the 14-day forecast. Use “Lectures 1–8 except 4” or comma-separated topic names. Missing numbers, unreadable files and uncertain matches are flagged. Time estimates include remaining reading and known reviews due before exam day. The forecast shares daily capacity across subjects and rebuilds from recorded progress after missed days. A five-minute review must fit in full. Exam-day time, future attempts and unrecorded offline learning are outside the estimate.
- deeptutor/services/classroom/planning.py uses the existing calendar database with revision checks and single-batch undo. Calendar dates use Asia/Karachi. Datesheet uploads produce a reviewable draft. Single explicit dates can save with undo. Tentative periods and Classroom deadlines are shown separately. Forecast sessions are derived and do not overwrite user events.


This is a working map. Before editing, check `git status --short`, `git diff --stat`, `git diff --cached --stat` and the relevant source. At review time Classroom, course UI, CLI adapters and tests included untracked files. Many provider and test deletions were staged. HEAD alone cannot reproduce this product. Preserve those changes. Update the relevant section and verification record when behavior changes.

## Where to start a change

| Learner action | UI or entry | Implementation owner |
|---|---|---|
| Connect, select courses, sync | web/features/settings/sections/ClassroomSettingsSection.tsx | deeptutor/api/routers/classroom.py and deeptutor/services/classroom/ |
| Browse and open files | web/features/study/Library.tsx | Study router plus Classroom original-file endpoint |
| Ask about a lecture | web/features/study/Reader.tsx | Study discussion endpoint, original page text, earlier notes and learner history |
| Draft, confirm or amend a path | web/lib/learning-api.ts | deeptutor/api/routers/mastery_path.py and deeptutor/learning/topic_generation.py |
| Teach and assess | deeptutor/capabilities/mastery/{capability,loop,pipeline,tools}.py | deeptutor/learning/{service,storage,policy,scheduler}.py |
| Practice saved questions | deeptutor/api/routers/practice.py | deeptutor/services/practice/{answers,storage,scheduler,analytics}.py |
| Generate notes | web/features/notes/ | deeptutor/capabilities/notes/{capability,generation,tools}.py |
| Change model behavior | deeptutor/services/{provider_registry,model_selection/tasks}.py | deeptutor/services/llm/provider_factory.py and provider_core/ |

Read AGENTS.md and web/AGENTS.md before UI work. Use the installed Next.js docs for this version. Module declarations in deeptutor/modules/manifests/ own packaging and router registration. core.json mounts both Classroom routers. mastery.json mounts /api/mastery-paths. Check generated route metadata separately.

## Automatic sync

See [setup and recovery](CLASSROOM_COMPANION.md). deeptutor/api/main.py owns the single-user lifespan. deeptutor/services/classroom/companion.py handles separate OAuth tokens, Gmail label watches, Pub/Sub pull, retries and six-hour fallback. The router serializes course selection and sync. Refresh the route index after router changes. The companion is opt-in and requires a running backend. Local verification passed 19 Classroom tests including simulated Google delivery, failure and disconnect. Live account delivery remains unverified.

## Course lifecycle

1. **Connect.** Under /api/classroom the settings UI supplies client configuration, starts /login and polls /status. The callback uses a single-use expiring state and PKCE S256. oauth.py keeps the verifier and owner root in process memory. Restarting midway loses the pending login. Multiple workers would need callback affinity or shared state. Credentials and sync_state.json live under get_owner_secrets_dir()/private/google-classroom. Private JSON uses temporary files and replacement. This alone provides neither encryption nor coordination of concurrent writers.
2. **Understand access.** Code requests classroom.courses.readonly, classroom.coursework.me.readonly, classroom.courseworkmaterials.readonly, classroom.announcements.readonly and drive.readonly. Course selection limits app behavior. Drive permission is broader. is_authenticated checks for a stored refresh token. Refresh starts 60 seconds before expiry and maps 400/401 to PermissionError. A stale status can still look connected. Logout removes local tokens. It does not revoke the Google grant or erase downloads.
3. **Select.** PUT /followed saves current course IDs. Unfollowing hides a course from Study and preserves original files, KBs and learner records. The legacy deletion helper is not part of this flow.
4. **Discover.** sync.py intersects the requested subset with followed IDs. client.py paginates materials, coursework and announcements. A 403/404 skips that feed, preserves earlier inventory and sets partial_access on that course. The native course page warns about missing posts and links to Classroom. A complete listing clears the warning. Download processing selects Drive attachments. Docs, Sheets and Slides export to PDF. Other files use media download. A shared web link needs a separate learner-facing flow.
5. **Store and sort.** sync.py migrates legacy paths to course-scoped IDs, tracks post updates, periodically checks Drive modification times and preserves prior versions. First migration establishes a baseline. The sorter receives metadata and uses keyword fallback. organize.lab_category recognizes lab manuals and numbered lab handouts even on coursework posts. Lab Resources includes supporting activity sheets and report templates. Both course counts and file lists use the same grouping for legacy files without changing their paths or sync keys. New downloads use the corresponding folders. Manual grouping does not enroll files in automatic lecture generation. A successful sync wakes local note preparation independently of KB indexing.
6. **Index.** POST /sync calls _index_course, which uses the Knowledge router to create or rebuild a KB, link its folder and queue folder sync through FastAPI background tasks. files_indexing counts queued work. _course_status checks provider output, then processing state. A ready KB can predate the newest upload. Check individual file failures before saying every lecture is searchable. See docs-for-dev/INDEXING_RECOVERY.md.
7. **Study.** Native Courses opens the course workspace with chat, knowledge map and a shortcut to Materials. Saved notes and practice links to the reader workflow. Access originals through the followed-course file route. Lecture tutoring reads the individual document directly. Knowledge base indexing failures do not block a readable original.

## From prompt to evidence

The Python CLI, SDK and WebSocket paths converge on TurnApplicationService (deeptutor/app/service.py), TurnEngine (runtime/turn_engine.py) and ChatOrchestrator (runtime/orchestrator.py). The session runtime coordinates streamed events and replay. A capability owns a multi-step turn. ToolMountFlags controls which individual tools the loop can call. Check the selected runtime before debugging, especially DEEPTUTOR_CHAT_ENGINE=typescript-native.

**Grounding.** A KB enables rag. Availability does not prove retrieval or entailment. services/rag/factory.py defaults to llamaindex. Inspect pipelines/llamaindex/document_loader.py for page metadata and services/rag/source_pages.py for source resolution, preview and rendering. learning/topic_materials.py makes readable materials available on demand via read_source. KBs are searched via rag. For a known passage, verify the returned file, displayed page and actual rendered text. When a page is missing, preserve file-level attribution only. When no passage supports a claim, explicitly distinguish a general explanation. Notes generation has its own proposed-block path. Verify persisted notes retain their sources before using them as review evidence.

**Durable path.** generateMasteryTopicDraft posts to /api/mastery-paths/topics/draft. createMasteryTopic confirms via /topics. The router allocates a topic UUID, validates modules, resolves sources and calls LearningService.create_topic. TopicSourceKind already supports knowledge_base and file. Use the confirmed path_id to resume. A course can support multiple goals. Avoid equating a course name, KB name, chat session, path and knowledge point.

**Attempt.** LearningStore owns workspace-scoped mastery.sqlite3, revision checks and interaction idempotency. Legacy path JSON is imported lazily. mastery_interactions owns question state. pending_question is a compatibility projection. Use public_pending_question for learner-facing state. Check the serialized response as well as the visible UI for answer leakage. Route answers through LearningService.grade_interaction and its semantic grading path. Preserve stale-interaction handling and retry semantics. Never update progress by editing JSON or via model-generated SQL.

**Evidence.** In learning/service.py a quiz attempt carries the answer, assistance, question and objective. Objective evidence distinguishes initial quiz from review and may include feedback and confidence. Semantic verdicts map correct, partial and incorrect to 1, 0.5 and 0. Correct assisted work is capped at 0.6 in this path. With a known knowledge type and scheduler, grading updates repetition state and the queue. learning/policy.py separates independent gate clearance from recent performance. A poor later review can change the schedule without undoing an earned pass. Describe mastery as an estimate.

**Resume.** policy.next_objective prioritizes a pending question, then eligible due reviews, then unfinished objectives, then completion. Respect deferrals. Use the existing progress, board, events and sessions endpoints to explain a recommendation. Build summaries from committed attempts and evidence scoped to the session. A replayed turn or generated explanation alone cannot prove practice.

**Two clocks.** learning/scheduler.py implements SpacedRepetitionScheduler with retention targets, knowledge types, stability and evidence replay. services/practice/scheduler.py implements a separate daily SM-2-style policy for notebook entries with review state in PracticeStore. Keep their identifiers and due counts separate. Neither implementation establishes calibrated FSRS. Before changing scheduling, replay a fixed evidence history and compare due dates, hints, lapses and timezone boundaries.

## Model and data boundaries

- Follow task selection into provider_factory._build_runtime_provider. The local tree includes Claude Code, Codex CLI, OpenCode and a TypeScript path. Removing the old direct Anthropic adapter did not remove claude_code_provider.py. That module imports claude_agent_sdk and describes a local Claude Code login. This describes the code's assumption only. Verify current official authentication, billing and deployment terms before relying on subscription access or sharing an operator account.
- For Codex and OpenCode, provider_core/cli_turns.py renders conversation context per call, filters the subprocess environment and advertises tools via tool_stub_mcp.py. Folio executes the requested tool. Codex requests an ephemeral read-only sandbox and ignores user config. Check OpenCode permissions independently. Audit the actual mounted Folio tools, especially exec, before calling any study mode bounded. CLI isolation alone cannot constrain what the host executes.
- Local files and SQLite can coexist with externally processed prompts, embeddings, sorting metadata and retrieved passages. Check the chosen task model and index provider before using private notes. Keep credentials out of fixtures, screenshots, logs and prompts. Test owner isolation, callback routing and provider credentials separately before multi-user use.

## Remaining work

Keep development in Folio only. Improve multi-file grouping and classification corrections, diagram interpretation, evaluation of long-lecture coherence, cross-course prerequisites, calendar ambiguity and coverage reasoning, and richer adaptive follow-up questions. Measure resource use before changing background architecture. Test actual model quality with explicit provider configuration.

## Verification record

Run from the repository root with the project virtual environment.

~~~bash
.venv/bin/python -m pytest -q tests/services/classroom deeptutor/learning/tests/test_scheduler.py tests/api/test_mastery_path_reviews.py tests/services/test_practice_answers.py
.venv/bin/python deeptutor/api/router_index.py
~~~

- 152 focused tests passed including Classroom sync, study preparation, recovery, scheduling and calendar changes. The generated route index fingerprint matched. TypeScript and focused lint checks passed.
- Chromium walkthrough with isolated temporary course data and a simulated model covered note creation, editing, practice, read status, reload and calendar undo. A separate live navigation smoke test exercised the local app. Google listener status returned to Listening after notification-driven reconciliation.
- Live model output, datesheet interpretation accuracy, battery usage and exam outcomes remain unverified. Existing KB indexing has reported individual document failures. Inspect the original separately when extraction cannot recover text.

## Phase 8 integration QA — 17 December 2026

Run the focused suite above with the live server stopped. Its secret-tree guard can mistake a live sync's temporary files for test writes. No Google account or model credentials are needed.

The notification-to-review test in tests/services/classroom/test_study.py drives the Pub/Sub consumer, Classroom client, Drive PDF download, keyword sorting, automatic preparation worker, HTTP study routes, Markdown memory and 14-day forecast. It uses a temporary course, simulated Google HTTP responses and model replies, and a stub for independent knowledge-base indexing. The first download is truncated. Its notification stays unacknowledged until a valid PDF arrives. Redelivery and a later notification for the same file cause no additional download or note generation. A partial answer on a read lecture results in a named review and recap.

Study inventory waits for the Classroom sync lock so that a moved file cannot be queued under a temporary path-based ID. Both inventory and sync recover interrupted moves before matching Drive IDs. A partial access warning only protects the affected course from deletion inference. Complete results from other courses still update source availability while preserving local files.

All 144 focused tests passed. The notification and interrupted-sort tests also passed five consecutive reruns. Focused Ruff checks and the router fingerprint passed. This run stopped at the HTTP boundary. Browser coverage above is from Phase 7. Real provider output, real notification latency, indexing reliability, sleep recovery and battery use still require separate validation.

## Phase 9 sample audit — 17 December 2026

Compared one existing Word answer key and its saved lesson with one new draft generated by the configured Claude provider. Counted one preparation attempt. The original lesson and practice history were preserved. The private .evaluation folder under the study root contains the unedited JSON response and a separately reviewed Markdown copy. Keep these files out of version control.

The original extraction collapsed four activities into a single artificial page. Word import now groups named activities and headings with their paragraphs and tables in document order. New notes cite numbered sections. The reader requests the corresponding text through the personal study route. Existing page-style references still open the original document. The new sample cited all four sections but also inferred physical page numbers and answer uniqueness that the source did not establish. A timing question in the older note treated past perfect as mandatory even when “before” already established order. The reviewed copy addresses these examples. A later prompt adjustment and a check for common unsupported page claims passed local tests. They have not been rerun on the live provider.

145 focused checks passed. TypeScript, reader lint, Ruff and router fingerprint checks passed. Personalization inputs were checked with fixtures. The real profile and course override were empty, so the live exercise covered the default story prompt only. One sample does not establish factual accuracy, pedagogical effectiveness or retention across courses.

## Phase 10 publication checks — 17 December 2026

The queue saves a private pending section after local citation and question checks. A new request to the same configured provider reviews the notes, source passages and questions. It receives no separate learner profile, practice history or teaching preferences. A strict verdict must cover all questions and provide an exact excerpt from every cited source key. Only reviewed sections can be assembled into notes or suggestions. A change to the review format invalidates pre-review checkpoints. Existing published notes remain unchanged.

A rejected premise or claim requires manual redrafting of the affected section. An incomplete verdict or unmatched quotation keeps the private draft for a manual review retry. Pause and daily limits apply between stages. With three attempts a day, one single-section lecture can complete and another can reach draft, assuming no retries and that the queue runs in that order.

One live review of the prior unedited evaluation draft returned positive model verdicts but failed the local excerpt match. This tested the reviewer directly, outside drafting, and counted as one preparation attempt. Exact excerpts are evidence of source text only. The same model can repeat a misconception and valid quotes do not prove every inference. No claim of measured factual accuracy is warranted.

152 focused tests passed, including the simulated full journey with separate review, rejection, malformed responses, pause, daily reset and original-note preservation. TypeScript and focused lint passed.

## Phase 11 — Optional practice in the lecture reader

An original attempt can offer one simpler guided question after a partial or incorrect response, or one changed real-world scenario after success. The grading call proposes the question. Opening it is local. Submitting an exercise uses one tutor call outside the preparation budget. A missing or malformed suggestion can leave the original feedback alone. Invalid source references reject the turn.

The latest graded event per lecture revision, topic and original question owns the offer. The reader sends its event ID. The server resolves the exercise before grading and checks it again in the write transaction. A replacement attempt or a completed exercise closes the offer. Concurrent submissions may spend two calls but only one can record the exercise.

Guided and transfer turns appear in Discussion.md and MEMORY.md. Neither advances the scheduler or counts as an original attempt. Recent guided work flags the next original retry as assisted within the existing 30-minute window. Transfer work adds no assistance. Generated exercises are conversational and skip the publication review used for scheduled questions. Source marker validation cannot guarantee teaching quality or prevent every answer leak.

The isolated exercise test uses simulated grading, checks reload, invalid citations, wrong topic, replay, review state and assistance. No live provider evaluation was performed for this phase.

## Omarchy desktop entry

Run `scripts/study-companion install` from the repository root to install or refresh the current user's application entry and service. Search for Folio. The desktop entry and web interface use the Folio name and web/public/brand/folio.svg mark. Regenerate folio.png at 256px for desktop use after editing the SVG. Keep internal service names, calendar markers and storage paths unchanged. Launching starts the existing development stack on demand, checks backend readiness and the chat page, then opens an Omarchy app window. Keep this checkout and its dependencies in place. The launcher uses the local ports documented above. Stop any manually detached instance before switching to the service.

Closing the window leaves the user service running, including configured Classroom sync and automatic preparation. Use the desktop Stop action where available or run `scripts/study-companion stop`. Installation does not enable login startup. Inspect startup problems locally with `journalctl --user -u study-companion.service`. Keep logs private.

## Historical tutor workflows through schema v7

The following three sections describe the earlier standalone transcript. For the current entry points and persistence rules see “Folio and native chat” below.

### Today tutor conversation

Ask your tutor opens a native modal with one persistent thread. Enter sends, Shift+Enter inserts a line and Escape closes. Schema v6 stores successful pairs in tutor_chat. GET /api/study/tutor loads the local transcript. POST uses the visible time and course filters, current study snapshot and six prior pairs. The last turn ID guards against stale replies and clears. DELETE with the latest ID clears this local conversation only. Provider-side retention is separate. The earlier single-response UI did not save a transcript.

Chromium checks with intercepted tutor responses covered formatted lists, follow-up submission, reopening, mobile layout and confirmation before clearing. The API test uses a temporary database and simulated model.

Tutor answers now use direct Markdown. An optional first PLAN line carries strictly parsed time or course adjustments. Malformed metadata is ignored. Legacy answer envelopes can recover prose through json-repair, with all repaired plan fields discarded.

### Lecture teaching in the shared tutor

Today opens the shared chat near the top of the page. A new thread suggests the first planned lecture. Returning threads resume the last source or general chat. Discuss this lecture opens the same conversation with the current reader source selected. Teach me requests a worked lesson. Next lecture follows the selected course's existing natural file order. Neither action silently marks material read or awards practice credit.

Schema v7 adds nullable lecture and source_label to tutor_chat. POST /api/study/tutor/stream streams newline-delimited JSON with content deltas and one terminal turn or error. Only completed turns are saved. The selected provider receives extracted lecture text (retrieved excerpts for large files), course context and six recent exchanges. Prior notes may be excerpted. Other lecture titles are planning context. The model does not receive a full semester of raw slides. General chat omits source extraction. Reference checks validate recognized markers against supplied pages and cannot verify the claim itself. The original reader practice workflow remains separate.

The focused suite passed 156 tests. Simulated streamed responses in Chromium covered incremental display, a follow-up, advancing to the next lecture, failure recovery, mobile width and reader selection. Live model latency and teaching quality were not measured.

### Course learning conversation

Start learning opens the tutor inline. The course list is under Lectures and notes. A course filters the existing transcript and model history by lecture membership, including for stale-turn checks and deletion. The shared Today transcript still includes course messages. No chat migration is required.

The find-lecture endpoint matches local lecture numbers and title words before concepts and extracted text. Introductory titles win broad topic matches. Ties ask for a choice before any model call. This is lexical search. Unreadable material and image-only content may not match. Next lecture skips title variants differing only in punctuation, spacing or case. Originals remain available in the source selector.

The Chromium check used real local topic matching and mocked model transport. The example topic matched Week 9 fundamentals and a follow-up retained the same lecture and course. Tests cover content-only matches, ambiguity and course isolation.

## Folio and native chat

Desktop launch, the root route and /today open /chat. Keep the workspace sidebar mounted for the course notes at /courses/[courseId]/notes, lecture reader at /lectures/[id], exam planning at /calendar/exams and study settings at /courses/preferences. Open the latter two through Courses. The native calendar remains at /calendar. Old bookmarks redirect to the corresponding workspace pages. The planner still feeds chat and exam preparation via the local study API.

Folio has no sidebar release checks, Settings updater, system update API routes or automatic launcher handoff. Update the source checkout manually. This is independent of Classroom sync, indexing and note preparation. Retain internal package names, stable calendar UIDs, service IDs, historical transcripts and license notices.

Start studying in the reader and course map uses StartLesson in web/features/study/KnowledgeMap.tsx. It passes a prompt and course knowledge base to the native ChatWorkspace. Only a matching in-memory intent valid for 30 seconds can auto-send after the knowledge base is ready. Reloading, missing indexes and stale handoffs leave the learner in control of the composer. Standard Folio sessions remain separate from the legacy tutor_chat transcript.

### Personal memory and recovery

- Study schema v8 initializes graph.py in study.sqlite3 and backfills the active inventory. Back up the private database using SQLite backup before a migration. Keep the corresponding code and data together. For rollback stop the service, preserve the newer database and its WAL, and restore a consistent backup with the matching code. Verify with PRAGMA integrity_check. Restoring an old snapshot loses subsequent study changes.
- Native turns use study.teaching_snapshot and classroom/tutoring.py. A bounded selection of prepared notes, checkpoints, practice and connections joins the learning journal. The selected provider may receive that context. chat_lessons records a snapshot per session and assistant message so branching can recover an earlier stopping point. A visible `Next: <topic>` can advance the checkpoint. Prepared topics must match the lecture. Changed revisions invalidate stale lesson state.
- Only completed turns with mapped inline answers and corresponding feedback such as `Check 1: Partial — explain the missing step` produce practice events. Ordinary chat, skipped checks and malformed feedback supply no grades. Without prepared concepts, scoped evidence can remain at lecture level. Both reader and chat use the same scheduler. SQLite owns practice history and Markdown reflects it.
- In personal mode the native `/courses/[courseId]` page opens the Knowledge map above Materials. It shares the same map component and API with the saved notes view. Suggested questions are collapsed. The course map shows estimated progress. Developing indicates a gap, Demonstrated requires independent success and Retained requires spaced independent success. Exact term matches across courses are tentative. Dismissing a graph observation preserves the original attempt and schedule. Undo dismissal restores the link. The map reads courses/{cid}/map under /api/study and sends corrections to graph/correct and graph/undo/{edge_id}.

### Local calendar instructions

Send a standalone instruction using the exact course name, for example `Add AI quiz on 2027-02-02 at 09:00` or `Move AI quiz to 2027-02-03`. Times use Asia/Karachi. Mid and midterm match the same assessment. Use Move to narrow a tentative week to a confirmed day. Confirmed multi-day events and ambiguous matches need Calendar. Use `Undo calendar update <revision>` for the latest change. The executor applies validated learner commands after saving the message and before model completion. If the provider fails, inspect Calendar before retrying. Model prose cannot invoke this command handler.

## Native chat teaching defaults

In personal deployments, ordinary chat augments the learning journal with saved teaching preferences and bounded evidence from the active study inventory. Attached Classroom knowledge bases narrow the course search. Course and lecture words in the current message can also resolve a topic with no attachment. Only a unique best title match supplies lecture-specific evidence. Unknown topics get beginner guidance for study requests. Explicit revision requests, follow-ups and demonstrated understanding take precedence. No extra model or retrieval call is made. Ordinary conversation does not count as a graded attempt. Side chat and authenticated deployments skip this integration.

## Native chat source links

Keep sources events in both the SQLite history preview and client trace compaction. CourseSources groups retrieved documents above each answer and opens the existing workspace-scoped knowledge base or Office preview routes. PDF page_index is zero-based. Browser #page positions start at one and can differ from printed numbering. Explicit slide markers identify slides in the excerpt. Impress must export hidden slides to preserve numbering. Without a position, link only the file. These links identify retrieved material and do not establish which passage supports each sentence.

## Chat follow-ups

New inline answers go directly into the learner message. The branch inventory groups saved answers by turn for optional review. When only historical text is available, sources_on_demand skips explore_context and mounts read_source in the answer loop with the server-owned index. Fresh readable uploads still trigger investigation. No migration is needed.
