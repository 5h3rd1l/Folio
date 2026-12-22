# Automatic Classroom sync via Gmail

Opt-in for a trusted, loopback-only, single-worker Folio backend with authentication mode disabled. Never disable authentication on a shared or network-facing server. Closing the browser is fine. Stopping the backend or suspending the laptop stops the listener. There is no separate daemon or public webhook.

## One-time setup

1. In Gmail, open a genuine Classroom message and use **Filter messages like these**. Confirm the actual sender address and preview matches for materials, announcements and assignments. Create a filter applying a dedicated user label such as **Classroom** to incoming matches. Avoid matching every university email.
2. In the Google Cloud project that owns the existing Classroom OAuth client, enable Gmail API and Cloud Pub/Sub API. Use a project dedicated to this app. Configure consent for gmail.metadata and pubsub in addition to existing Classroom access. Add the university account as a test user where applicable. University policy may block restricted scopes. External testing refresh tokens can expire after seven days.
3. Create a dedicated Pub/Sub topic named study-gmail. Grant **Pub/Sub Publisher** on this topic to gmail-api-push@system.gserviceaccount.com. Create a **pull** subscription named study-classroom on that topic. Set an acknowledgment deadline of up to 600 seconds for large syncs. Set retention long enough for offline periods. Grant the Google account used for companion consent **Pub/Sub Subscriber** on this subscription only. Do not use a shared subscription or give other senders permission to publish.
4. Export the following variables in the backend launch environment, substituting the actual project ID and exact label name. Restart the backend from that environment. A project-root .env file is ignored.

~~~bash
export DEEPTUTOR_GMAIL_TOPIC='projects/YOUR-PROJECT-ID/topics/study-gmail'
export DEEPTUTOR_GMAIL_SUBSCRIPTION='projects/YOUR-PROJECT-ID/subscriptions/study-classroom'
export DEEPTUTOR_GMAIL_LABEL='Classroom'
export DEEPTUTOR_LOOPBACK_ONLY=1
~~~

5. In **Settings → Classroom**, connect Classroom and save the courses you follow. Under **Automatic Classroom sync**, authorize Gmail and Pub/Sub with the account receiving Classroom emails. Return to settings, refresh status and choose **Start automatic sync**. Authorization alone does not start downloads.
6. Check for **Listening** and a last-sync time. Gmail sends an initial watch event. Verify a new genuine Classroom email gets the label, then confirm a previously unseen Drive attachment appears in the correct course folder and check indexing in Knowledge Center. Last sync records completion of the sync workflow, not proof every file was indexed.

## Behavior and recovery

- The backend calls Gmail labels.list and watch, receives Pub/Sub pull batches and calls stop on disconnect. Gmail sends an email address and mailbox history ID. The worker retains the history cursor, timing and configuration locally. No message body, subject or sender is requested. Google grants mailbox-wide metadata access and the Pub/Sub OAuth scope covers resources allowed by IAM. The label filter narrows events only.
- A new history ID triggers the existing sync for all followed courses. Batches coalesce, duplicates are acknowledged and failed syncs retry with backoff. Slow syncs can cause redelivery. No AI processes the notification. Existing file sorting and indexing may send course data to configured providers and incur costs. Linux desktop notifications use notify-send when available in the backend session.
- The worker renews daily or before expiry, checks on initial enable and reconciles every six hours while active. On restart it resumes saved deadlines. Empty pulls wait another 30 seconds. Battery use has not been measured. The sync layer now tracks course-scoped IDs and checks Drive modification times at most once per six hours per successfully checked attachment. The first check establishes a baseline. A missed notification is recoverable only if the regular Classroom sync can see the material.
- A label registration failure warrants checking exact label spelling and topic permissions. For 403 check APIs, university restrictions and subscriber IAM. For revoked access stop, reconnect and start again. Use manual sync while troubleshooting. Stop before changing Cloud settings. **Stop and disconnect** removes local companion credentials and attempts Gmail watch cancellation. If cancellation fails, watch delivery can continue until expiry. Google grants and Cloud resources must be removed separately. Revoking the shared OAuth client can also affect Classroom.
- [Google watch guide](https://developers.google.com/workspace/gmail/api/guides/push) and [watch API](https://developers.google.com/workspace/gmail/api/reference/rest/v1/users/watch). [Pub/Sub pricing](https://cloud.google.com/pubsub/pricing) lists the first 10 GiB of Message Delivery Basic throughput per billing account per calendar month as free. Other charges can apply. Check project billing and budgets before enabling.

## Recovery and startup

The Linux worker uses a suspend-aware timer when Python exposes timerfd. It does not wake the computer. Elsewhere the event loop timer may resume late. Classroom watches and downloads still require a running backend and network access. Delivery errors leave the notification unacknowledged. Partial permissions and indexing problems are reported separately and retried on later syncs. For a persistent access warning, check the original in Classroom and run a manual sync for details.

A local study worker wakes after sync or settings changes, for queued work, expired leases and daily budget resets, with a six-hour safety scan. Each temporary provider retry consumes a preparation attempt. Each section requires a draft and a source review, both counted. Two retries per stage are allowed after short and longer delays. Partial responses and ambiguous timeouts require manual review. After a crash an expired job may repeat a request already billed by the provider.

### Optional Linux login startup

For this source checkout, scripts/study-companion.service runs the existing loopback launcher in the user session. It starts the full development app and can incur the configured model costs. It is disabled by default. Verify the checkout path and private shell environment before enabling. Use one launcher only.

~~~bash
.venv/bin/folio stop
scripts/study-companion install
systemctl --user enable --now study-companion.service
systemctl --user status study-companion.service
~~~

To return to manual startup, run `systemctl --user disable --now study-companion.service` and use the launcher in STUDY_AGENT.md. The service does not run during sleep.
