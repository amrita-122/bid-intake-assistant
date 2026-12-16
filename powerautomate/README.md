# Power Automate: bid request inbox → Teams Go/No-go

This flow runs the Bid Intake Assistant automatically when a bid request lands in the estimating
inbox. The flow handles the Microsoft 365 parts (Outlook, SharePoint, Teams). The Python API
handles document reading, extraction and quote verification.

```mermaid
flowchart LR
    A[GC email with tender PDFs<br/>arrives in Outlook] --> B[Flow: HTTP POST<br/>/api/flow/intake]
    B -- 202 + Location --> C[Flow polls job<br/>until done]
    C --> D[SharePoint: save Excel tracker<br/>+ Bid Register row]
    C --> E[Outlook: closing date, site visit,<br/>question deadline events]
    C --> F[Teams card in Estimating channel<br/>Bid / No bid]
    F -- estimator clicks --> G[HTTP POST decision<br/>back to bid log]
    G --> H[SharePoint row updated]
```

**What the estimator sees.** A Teams card shows the project name, closing date and days left, bid-fit
score, tonnage, a summary, any conflicts and high risks, and how many source quotes were verified.
The estimator clicks **Bid** or **No bid** and can add a comment. The decision is saved back to the
bid log and appears in the web app.

## Design choices

| Problem | How it is handled |
|---|---|
| Extracting a large tender takes minutes, but Power Automate stops waiting for a synchronous HTTP response after about 2 minutes. | **Async request-reply pattern.** The API returns `202 Accepted` with a `Location` header. The HTTP action's *Asynchronous pattern* setting (on by default) polls that URL until it gets `200`. The flow needs no Do-until loop. |
| A flow retry or duplicate trigger would pay for a second extraction. | Jobs are keyed by the Outlook message id. Posting the same email again returns the existing job. |
| Signature images and `.dwg` files get attached to the same email. | Inline images and unsupported types are skipped and listed in `skipped_attachments`. They do not cause a failure. |
| An email that just says "see attached" with no PDF. | Returns `status: "skipped"`, so the flow can exit cleanly. |
| An addendum arrives for a bid already in the register. | **Matched to the existing bid** by project/RFP number (or by name when the email says "Addendum"). The whole package is re-read, the previous summary is kept as a version, and the result has `is_addendum: true`, `changes[]` and a "what changed" card. The flow updates the existing SharePoint row instead of adding one. The same documents sent twice come back with `duplicate: true` and no new extraction. |
| One mailbox gets steel tenders, another gets IT RFPs. | Send `profile` (`steel` or `it_rfp`) in the intake body. Each flow (or each Outlook folder trigger) sets its own. Addenda keep the profile of the bid they belong to. |
| A server restart in the middle of a job. | Unfinished jobs are marked failed on startup, so the flow stops polling and posts a failure message. |
| Flow designers often build JSON from dynamic content. | The response already holds what each later action needs: base64 Excel, calendar events, a finished Adaptive Card, and the SharePoint folder name. The flow needs very few expressions. |

## API contract

All `/api/flow/*` calls require the header `X-API-Key: <BID_INTAKE_FLOW_KEY>`.

| Call | Returns |
|---|---|
| `POST /api/flow/intake`, with body `{message_id, subject, from, received, body, attachments[{name, contentBytes, isInline}], profile}` | `202` + `Location` while running. `200 {"status":"skipped"}` if there is nothing to read. |
| `GET /api/flow/jobs/{id}` | `202` while running. `200` with `status` = `processed` or `failed`. |
| `POST /api/flow/bids/{bid_id}/decision`, with body `{decision: "bid"\|"no_bid", decided_by, comments}` | `{ok: true}` |

The fields of a processed result are `bid_id`, `project_name`, `issuer`, `bid_due`, `fit_score`,
`profile`, `tonnage`, `headline` (tonnage for steel, contract value for IT), `executive_summary`, `needs_review`, `review_reasons[]`, `high_risks[]`, `review_url`,
`folder_name`, `files.excel{name, contentBytes}`, `files.ics`,
`calendar_events[]{subject, start, end, reminder_minutes, body}`, `adaptive_card`,
`skipped_attachments[]`, and for addenda `is_addendum`, `duplicate`, `addendum_label`,
`changes[]{section, kind, item, before, after, source}` and `change_summary` (one line per change).

To try the contract without Power Automate, start the server with
`BID_INTAKE_FLOW_KEY=dev uv run bid-intake serve` and run
`BID_INTAKE_FLOW_KEY=dev uv run python scripts/simulate_flow.py`. The script sends the same payload
the flow sends and saves the card to `out/adaptive-card.json`. You can preview the card at
https://adaptivecards.io/designer (choose the *Microsoft Teams* host).

## Build it

### 0. Prerequisites

- A work or school Microsoft 365 account with Outlook, SharePoint and Teams.
- **The HTTP action is a premium connector.** Start the free *Power Automate Premium* trial from
  make.powerautomate.com. If you have no work account, a Microsoft 365 Business trial creates a tenant.
- A SharePoint site (for example, *Estimating*) with:
  - a document library folder named `Bids`
  - a list named **Bid Register** with these columns: `Title` (text), `BidId` (text), `Issuer` (text),
    `BidDue` (date), `FitScore` (number), `Tonnage` (text), `NeedsReview` (yes/no), `ReviewUrl` (hyperlink),
    `Decision` (choice: Pending, Bid, No bid), `DecidedBy` (text), `Comments` (multi-line)
- A Teams team and channel (for example, *Estimating › Bid requests*).

### 1. Expose the API (demo)

```bash
brew install cloudflared
export ANTHROPIC_API_KEY=sk-ant-...  BID_INTAKE_FLOW_KEY=$(openssl rand -hex 16)  BID_INTAKE_UI_PASSWORD=$(openssl rand -hex 8)
uv run bid-intake serve &
cloudflared tunnel --url http://localhost:8000          # prints https://<random>.trycloudflare.com
export BID_INTAKE_PUBLIC_URL=https://<random>.trycloudflare.com   # then restart the server
```

The tunnel makes the whole app public. `/api/flow/*` checks the key. Also set
`BID_INTAKE_UI_PASSWORD` so the web UI and its API ask for a password, and close the tunnel when the
demo is over. For production, see the last section.

### 2. Create the flow

Go to make.powerautomate.com, then **Create → Automated cloud flow**.

**Trigger: Office 365 Outlook – When a new email arrives (V3)**
- Folder: `Inbox` (or a `Bids` folder that an Outlook rule fills)
- Include Attachments: **Yes**, Only with Attachments: **Yes**
- Settings → Trigger conditions (runs only on bid-like subjects):
  ```
  @or(contains(toLower(triggerOutputs()?['body/subject']), 'tender'), contains(toLower(triggerOutputs()?['body/subject']), 'itt'), contains(toLower(triggerOutputs()?['body/subject']), 'rfq'), contains(toLower(triggerOutputs()?['body/subject']), 'bid'))
  ```
- For production, use *When a new email arrives in a shared mailbox (V2)* on `estimating@...` instead.

**Action: HTTP**. Rename it to `Intake` so that the expressions below work.
- Method `POST`, URI `https://<tunnel>/api/flow/intake`
- Headers: `Content-Type: application/json`, `X-API-Key: <key>`
- Body:
  ```json
  {
    "message_id": "@{triggerOutputs()?['body/id']}",
    "subject": "@{triggerOutputs()?['body/subject']}",
    "from": "@{triggerOutputs()?['body/from']}",
    "received": "@{triggerOutputs()?['body/receivedDateTime']}",
    "body": "@{triggerOutputs()?['body/body']}",
    "attachments": "@{triggerOutputs()?['body/attachments']}"
  }
  ```
  (The API accepts `attachments` as an array or as a JSON string, so either designer output works.)
- Settings: Asynchronous pattern **On**, Action timeout `PT30M`.

**Action: Switch** on `body('Intake')?['status']`.

**Case `processed`:**

1. **SharePoint – Create file**
   - Folder path: `/Shared Documents/Bids/@{body('Intake')?['folder_name']}`
   - File name: `@{body('Intake')?['files']?['excel']?['name']}`
   - File content (expression): `base64ToBinary(body('Intake')?['files']?['excel']?['contentBytes'])`
   - *(Optional)* **Apply to each** over the trigger's `Attachments`, then **Create file** in the same
     folder with `base64ToBinary(items('Apply_to_each')?['contentBytes'])`, so the tender PDFs sit
     next to the tracker.

2. **Condition** `body('Intake')?['is_addendum']` is equal to `true`.
   - **If yes (addendum):** **SharePoint – Get items** from *Bid Register* with Filter Query
     `BidId eq '@{body('Intake')?['bid_id']}'`, then **Update item** on that row's ID: BidDue `bid_due`,
     FitScore `fit_score`, NeedsReview `needs_review`, and append `addendum_label` + `change_summary`
     to a Notes column. Skip steps 3–6 if `duplicate` is `true`. Calendar events from step 3 are
     re-created, so delete or ignore the earlier ones (their subject starts the same way).
   - **If no (new bid):** continue with **Create item** below.

   **SharePoint – Create item** in *Bid Register*
   - Title `project_name`, BidId `bid_id`, Issuer `issuer`, BidDue `bid_due`, FitScore `fit_score`,
     Tonnage `tonnage`, NeedsReview `needs_review`, ReviewUrl `review_url`, Decision `Pending`.
     Each value is the expression `body('Intake')?['<field>']`.

3. **Apply to each** (rename it `Apply_to_each_event`) over `body('Intake')?['calendar_events']`, then **Office 365 Outlook – Create event (V4)**
   - Calendar: the shared *Estimating* calendar
   - Subject `items('Apply_to_each_event')?['subject']`, Start `…?['start']`, End `…?['end']`,
     Time zone `(UTC-05:00) Eastern Time`, Body `…?['body']`, Reminder `…?['reminder_minutes']`.
     Bid closing gets a reminder 2 days before.

4. **Microsoft Teams – Post adaptive card and wait for a response**
   - Post as: Flow bot. Post in: Channel. Team / Channel: Estimating › Bid requests
   - Message (expression): `body('Intake')?['adaptive_card']`. For an addendum this is the
     "Addendum N received · What changed" card, with the same Bid / No bid buttons, so the decision
     is confirmed again against the new information.
   - Update message: `Decision recorded. Thanks!`

5. **HTTP**. Rename it to `Record decision`.
   - `POST https://<tunnel>/api/flow/bids/@{body('Intake')?['bid_id']}/decision`, with the same two headers
   - Body:
     ```json
     {
       "decision": "@{body('Post_adaptive_card_and_wait_for_a_response')?['data']?['decision']}",
       "decided_by": "@{body('Post_adaptive_card_and_wait_for_a_response')?['responder']?['displayName']}",
       "comments": "@{body('Post_adaptive_card_and_wait_for_a_response')?['data']?['comments']}"
     }
     ```

6. **SharePoint – Update item** (ID from step 2). Set Decision to `Bid` or `No bid`, and fill DecidedBy and Comments.

**Case `failed`:** **Teams – Post message** with the text
`Could not process "@{triggerOutputs()?['body/subject']}": @{body('Intake')?['error']}`.
An estimator then handles that email by hand.

**Default (skipped):** do nothing.

### 3. Test

Send yourself an email with the subject *ITT - Harbourview Transit Facility*. Attach
`samples/ITT-Harbourview-Transit-Facility.pdf` and paste in the text of `samples/GC-email-addendum-1.eml`.
Within a few minutes the card appears in Teams, the tracker is saved in SharePoint, and the dates are
on the calendar. Click **Bid**, then open the review link: the web app shows the decision.

## Production path (not built)

- **Hosting:** Azure Container Apps or App Service instead of a tunnel. Protect it with Entra ID
  (Easy Auth). Keep secrets in Key Vault.
- **Custom connector:** wrap the three calls in a custom connector, so flows use a "Bid Intake →
  Process email" action instead of raw HTTP and the key sits in a connection.
- **ALM:** put the flow in a Solution with environment variables (API URL, site, channel) and
  connection references, so it can move from dev to prod.
- **Bid portals:** many GCs send a Bids&Tenders or MERX link instead of attachments. The next
  step is to download documents from the link.
- **Reporting:** the Bid Register list can feed a Power BI hit-rate dashboard, or a Power App for
  the estimating manager.
