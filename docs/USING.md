# Using Orrery

This guide covers Orrery as a whole. Some parts need a connected deployment: sign-in, approvals that wait for a
person, an organization's service identity, and storage and search outside this computer. Sentences that name the
platform describe such a deployment. For what a local trial has and lacks, see [the local trial guide](LOCAL_TRIAL.md).

## Everyday safeguards

1. **Nothing that changes what others see or the risk figures happens in one unseen click.** It is either previewed
   and confirmed (as shares already are) or done with an Undo that lasts long enough to use (at least 15 s, on the
   toast itself).
2. **Every recorded decision can be changed or withdrawn.** The history keeps both: "Decided …" and later
   "Withdrew …, because …". Nothing is deleted from history.
3. **Whatever you added, you can remove.** Before removal the screen says what goes with it and what stays (copies
   already sent to others stay with them).
4. **The page never loses your place.** A reload, a new sign-in or a dropped stream returns to the same space, view,
   selection and conversation.
5. **What the agent decides, the person confirms.** The same commands serve buttons, the chat agent and outside
   agents. When an agent runs one that changes decisions or removes something, it becomes a proposal the person
   confirms on screen.

## Signing in, organizations and the model

In the local sample trial there is no Orrery account: the one-use link the launcher prints opens a local
session, and you choose a sample organization ([LOCAL_TRIAL.md](LOCAL_TRIAL.md)). With the optional platform you
sign in as yourself with its sign-in, and the demo setup provides sample accounts: the demo person,
`demo@orrery.test`, is a member (and administrator) of each sample organization but
the standards body's, and `operator@orrery.test`, a member of the deployment's operator group, operates
the deployment (and is the member of the standards body's sample organization)
([Administration](#administration-the-deployments-operator)). You act for one organization at a time; what it
holds is its own, and you reach it while acting for it. The first screen lists the
organizations you are a member of: the main demo, **Kairos Pay**, large, and a small button for
each other role (bank, system developer, protocol designer, verifier, auditor, supervisor,
researcher), each a sample organization of its own. The account menu at the top right lists them
too. With the platform, choosing one is a new sign-in for it, which the platform answers without asking again, and opens
the screen that role looks at first, where that role's first step waits
([What each role looks at first](#what-each-role-looks-at-first)). In the local trial, choose **Selvane Sharing
Council** like any sample organization to act as the standards body. In a connected demo, use the
`operator@orrery.test` sample account. A member of just one organization opens its workspace at sign-in and can open
its role's view under the role's name.
With the platform, an administrator creates other organizations and adds their members there.

An answer that needs a decision shows **Waiting for your decision in the platform**, a summary and a link. Open that
link while acting for the same organization and approve, decline or provide the requested information there.
Orrery follows the existing Task and continues after the decision. **Stop** requests cancellation of that Task;
if the platform has not confirmed it, the page keeps the stop request visible and lets you try again.

The platform chip says **Orrery's agents are not set up in this platform yet · retrying** when an authenticated
read finds missing or older definitions. This differs from **shared records not updated · retrying**. A waiting
sharing draft continues when its current agent definition is imported.

Your sign-in acts for you only, until you sign out; signing out also stops what the platform was still
running for that sign-in, and signs you out of the platform's own clients in the same browser sign-in
(what could not be ended is said). When your sign-in ends elsewhere (you signed out in another
client, the platform's session ended, or you were taken out of the organization), Orrery shows
nothing more of the organization, live updates included: at once when the platform tells it (a
sign-out there, or a session an administrator ended), else within minutes. The sign-in screen says
why and offers **Sign out**, which ends what is left of that sign-in. Orrery keeps sign-ins in memory only: a
restart of its server ends every one, and the sign-in screen then says that the restart ended it (sign in again; what
you asked for just before may not have been done). At your next verified sign-in, Orrery stops your earlier Tasks
in that context before starting new work; a positive count is shown once as “Orrery restarted, so N earlier tasks
were stopped.” An open page shows an ended sign-in within about a minute, or at its next
request. A request the server did not answer while it restarted says so ("Orrery's server did not answer"), never a
bare 502, and so does what the page loads by itself: "Could not load your sharing drafts: …" (the loads one restart
failed, in one), never an empty panel without a word. A sign-in link works only in
the browser that started it. What the organization's agent does while no
one is signed in (an alert at night, a report that reaches it, its retries) acts as the
organization's own **service identity**, which a platform administrator makes and its
administrators enable in the platform's Organization panel (Services), never as you or another member
(the demo setup does both for the sample organizations). The account menu says whether it acts. When
it does not (not set up, not enabled yet, revoked, disabled, or its credential could be read by
another account on the server's machine), the top of the right panel says so. A member reads one
plain sentence: Orrery's own work for the organization is off, and who turns it on: an administrator,
in the platform's Organization panel, when only enabling it is missing or was revoked; whoever runs the
installation first, when Orrery holds no service identity for it yet. An administrator, as the platform says who is one, reads
**Work no person starts is stopped**, with why, what to do and a link to the Organization panel, and
the account menu names the service identity. Meanwhile
new records, plans and file reads for your organization wait, and Orrery asks the platform again every
minute and resumes them once it is enabled. A run that was going when it stopped gives no result:
the platform ends it at once when an administrator revokes the delegation (or within seconds when the
identity is disabled or deleted), the panel says why (revoked, disabled or deleted), and its triage
or plan is done again once it acts. The files your organization loads and its private graph are
bound to its service identity as they are made, so that this work reads and updates them; while
its credential could be read by another account, or the platform refuses it, nothing new is bound to
it, and the panel says so.
When the platform gave no answer when Orrery asked, the panel says **No answer about work
no person starts**, with why and when, rather than that it was never asked. What the agent does in
your conversation, the work it starts included, acts as you. Each organization sees only its own
workspace and events; the shared records, the chain
and the head-to-head are the same for everyone, except what is shared on a need-to-know basis. A
TLP:AMBER result, report, need or chain alert reaches only the organizations it concerns: those
that depend on what it is about, those who asked, the provider that answers, and its publisher.
An AMBER+STRICT or RED one reaches only its named recipients. CLEAR and GREEN reach every member.
These are the relationships Orrery ships; the deployment's operator keeps them for the community
and may add others (a supervisor, an audit engagement, an embargo that releases a record to every
member at its date). Wherever you choose a TLP, the screen says whom it reaches as they stand now.
Uploading shared reports for everyone and starting live head-to-head runs are the deployment's
operator's: a platform administrator, or a member of the operator group the deployment names; who
did each is recorded in Orrery's own history.

With the platform, the top bar shows `platform <model> · 110 shared` when everything is connected, and `publishing failed ·
retrying` when the shared records could not be published to the platform (Orrery publishes them again every minute
until it succeeds; hover for the reason). It follows the platform on an open page, within about ten seconds and without
a reload. Orrery looks at the platform's health check, waits up to ten seconds for its answer and looks a second time
before it says anything else: `slow to answer` when the platform answers late (it runs, but busy: what you ask of it
may take longer; hover for how long the check took), `starting` while the platform says it is starting (`platform
starting` before it takes requests; hover for since when and what it does: applying its data steps, loading
detection), `platform offline` when Orrery cannot connect to it, `platform not answering` when it is reached but
answers neither look (busy or stuck), `platform not healthy` when it answers that it is not (hover for why), and the
model again once it answers. `model not known` means
the platform answered but did not say which model your agent uses (right after it starts, say): the page asks again
every 30 seconds. The model is
your own: your platform setting, within the models the organization you act for allows. Click
the chip to see which model your agent uses and who decided it (your own choice, the
installation's default, or the organization's list), and to choose another from the list
the platform offers you there. A chosen model is tried once first, as you, so a model your
deployment cannot reach or the organization does not allow is refused and the current one stays.
The local trial uses the harness selected at startup for analysis. If no harness is connected, agent replies appear
with a mock label. The model picker and **What is missing** show what is active ([local trial](LOCAL_TRIAL.md#what-is-missing)).
Orrery has two screens for users and one demo; each has its own quick start below.

**What the external model sees (with the platform).** An organization's agent sends what it reads to the external model through
the platform, pseudonymized: its hosts, components, accounts, addresses and confidential terms leave as placeholders and
come back in the answer (file paths stay, so the agent can choose what to read). Orrery pseudonymizes by default:
each of its model calls names the minimum preset `standard`, unless the organization's administrators chose As
written (`off`, or `audit`, which only records) for its calls in the platform's Organization panel; a stricter preset
the organization or the person chose governs as it is. A call for no organization (Orrery's judge, the head-to-head,
a person acting personally) has nobody to make that choice and names `standard`; a model check and the reading of an
uploaded report run as you, and follow the organization you act for. Orrery sends the
terms it derives from the organization's files with each request; the platform replaces them in the calls a preset
pseudonymizes, for that run, and writes them nowhere. Depending on how the platform was installed, an installation
may send text as written (the installation's preset shows `off`). An
installation whose platform administrator chose to pseudonymize every external call does so (`standard`, decided by
`installation`): the launcher says so before it starts anything, and a platform administrator can set it to
As written (off) in the platform's privacy policy settings.
Orrery never changes the installation's preset. Name detection is optional: while it is not installed, Orrery's
pseudonymized calls go with names as written (other identifiers still replaced), and a share's preview says names were
not looked for; you decide whether to share. Only a preset an administrator chose refuses those calls then, and the
error says so, with how to install it (in the platform's privacy settings). **Profile**, **External model** shows the preset the organization's
calls go under and who decided it (Orrery's minimum, where the settings resolve a looser one), the models the
organization allows and who last changed them, and what becomes of the confidential terms: replaced for that run
under a preset that pseudonymizes; where the organization chose As written, it says plainly that the files' text,
these terms included, is sent to the external model as written. Its administrators choose these in the platform's
Organization panel (linked there), never Orrery or its agent. In the local sample trial, use only the supplied
sample organizations and public information: a harness can still send your inputs to its provider
([LOCAL_TRIAL.md](LOCAL_TRIAL.md)).

**When the platform does not answer.** One answer is written at a time: while one runs, **Send** becomes **Stop**,
which ends it in the platform (an analysis has its own **Stop**). If the platform could not stop it, the screen says so and
you press **Stop** again: the answer goes on in the platform until it is stopped. A turn the platform ends without an answer
is shown as **Not answered** with the reason (a model the organization does not allow, settings that could not be
read, a session already busy, too many runs at once, an answer the installation's policy withheld, an action waiting
for approval, a change that needed an approval nobody could give), never as an answer and never retried with another
model. An action waiting for approval is decided by you in one of the platform's own clients signed in for the same
organization, in the session the message names; Orrery never approves for you. When the connection to
the platform breaks while an answer is written, Orrery picks the answer up where it left off instead of asking again.
While the platform does not answer at all, nothing that needs it is dropped: a publication of the shared records it
could not make is a failed one (the top bar says so, and it is made once the platform answers); a draft your agent was to
write (the answer to a need that now reaches you, say) waits in **Sharing drafts** as **waits for the platform**, with
why, and is drafted once it answers; a saved profile's directory entry says **Not in the platform yet** until it is
published there; and a record's recipients are not counted as told until the shared records are in the platform.

## Adding documents

Open **Dive in** (or **Add documents** for an existing organization). Files,
folders and ZIPs, public URLs, and pasted text enter the same private workspace.
**Add files**, **Read** next to a URL, and **Read the text** store documents without
starting an analysis. Once all documents are present, choose **Analyze the stored documents**.
The existing **Analyze N files** shortcut still uploads and starts an analysis together.

A URL reads one public page by default. Select **Include pages under this URL** for
pages within the final URL's origin and path, and choose a **Page limit** (default 10,
maximum 50, including the starting page). `/guide/` includes `/guide/setup`, not
`/guide-other/` or external sites. Choose a section root rather than an individual
`.html` page; `#...` fragments identify the same page. Standard `/sitemap.xml` entries
and navigation links provide the page list, without a guarantee of finding unlisted
pages. Acquisition has a 10 MB total limit, including sitemap responses, and a
120-second acquisition budget. Limits and per-page failures are reported, while
successful pages stay stored separately. Adding these pages does not start analysis.
HTML is converted to text, decoded as browsers decode it. A page whose markup is nested more
than 256 elements deep, or that names a charset browsers refuse (ISO-2022-KR, HZ-GB-2312,
ISO-2022-CN), cannot be read whole and is refused with why: add a text version instead. The same
holds for a threat report uploaded as HTML (400, with why). A page stored by an earlier Orrery
that is refused now is left out of what the agents read, and said: the organization's screen
lists it with why, and the file viewer shows why in place of its text; its other files are read
as before.
PDFs need a readable text layer (there is no OCR): a PDF without one, or one that cannot be
read, is listed on the organization's screen the same way, with why. URL documents and individual files are
limited to 32 MiB (33,554,432 bytes, the platform's default for a stored file; an installation set lower refuses a
larger one, and the upload says so), and a workspace holds 400 files. The screen sends files in
parts of at most 40 files and 48 MiB; the server takes at most 64 MiB in one upload, and what
one upload holds once its ZIPs are expanded is at most 400 files and 64 MiB in all, sized
from each ZIP's directory before anything in it is read: past that, the upload is refused
with why and nothing of it is kept. A ZIP's directory may list at most 10,000 entries
(folders and the files that are not kept count too: zip the folder without `node_modules`),
and each file in it is read no further than its directory says: a ZIP whose files are not
what its directory says is not kept, with why. A file over 32 MiB is not read, nor is an
encrypted one or one compressed other than stored or deflated (as Windows, macOS and
`git archive` make them); files in dependency, build or version-control folders
(`node_modules`, `.git`, `__pycache__`, `.venv`, `dist`, `build`) are not kept. The screen
leaves those folders out of a chosen (**Choose folder**) or dropped folder before anything is
sent, so they never take the place of your own files, picks at most 400 files for one upload,
and says how many it left out before anything is sent, each reason with what it left out (a
folder with how many files it held). After an upload it says how many files were stored and
lists every file that was not added, with why; what was sent is no longer picked, and when
some were not added the analysis waits for you (**Analyze the stored documents**). Two uploads to one organization at the same time (two members, or files and a URL)
keep both; a third while two are still being sent waits (the server says to try again in
a moment), and another organization's uploads are never held back by yours. An upload has
to arrive within 30 seconds and a second more for each 256 KiB it sends (about 2 Mbit/s):
one slower than that is refused, and is sent again. Internal/private addresses, redirects to them, and URLs with credentials
are refused. A site's refusal of automated access is not bypassed: add a file you are
permitted to read instead. URL/text failures keep the input so it can be retried.

The document list and reader show the source URL, acquisition time and SHA-256 of the
original bytes. The original stays in the organization's namespace on the platform; only a
memory cache lives in Orrery. A file picked by mistake leaves the selection before anything
is sent (**✕** next to it, or **Clear selection** for all). **Remove** next to a stored file asks
first (**Confirm: remove …**, or **Keep it**) and says what goes and what stays: its record in
the platform is deleted and it leaves the workspace, so its place under the 400-file limit is free
again; what the analysis drew from it stays as it was until you analyze again, and says
**source removed** wherever it is cited (a finding names the removed file above its evidence, a
reference to it says so, and opening it says who removed it and when, in place of its text). The
removal is recorded under your name in the organization's history and listed under the
documents (**Removed: …**); a file uploaded again under the same path is a source again. When
the platform does not delete the record, nothing is removed and the screen says why. With a recent enough
platform version, the member who created a file has an explicit delete permission. Another
member's file needs an organization's administrator: Orrery opens its removal preview, asks for
fresh sign-in when necessary, then returns to the same preview for confirmation. This checks
the current file, its organization and the app that created it; a changed file needs a refreshed
preview. Administrator removals appear under **Recently removed · can be restored**, with the
deadline (30 days by default). **Restore…** confirms the restoration and never overwrites a new
file at the same path. A file made by another app, or a deployment without this API, may still
need removal in one of the platform's own clients. No analysis
starts by itself. Adding a public source does not publish it to the community
or claim that this organization owns the system described. Existing stored files remain
readable without the new source metadata. Shared reports are still a separate workflow of the deployment's operator.

Orrery's two screens are tabs in the top bar. **Use** is the organization's own work: shared information and
its own files, judged for its exposure, what is missing and how to respond; above its right panel, **Analysis**,
**Audit**, **Supervision** and **Detectors** switch between its own analysis and what its roles look at (each shown
when the organization has it). **Share** is what it gives others:
its sharing drafts, the information needs it asks the community, and its answers to others' needs. Both show
the same organization, files, profile and access; switching tabs only changes what is shown: it never
publishes anything, and never changes the organization you act for or what you may do. The deployment's
operator also has an **Administration** tab ([Administration](#administration-the-deployments-operator)).

### On a phone or a tablet

Everything below works on a phone and a tablet; nothing is left out, and the page never scrolls sideways.

- **The top bar.** Below 1200 px wide it keeps the screens' tabs and an incident to act on; **Menu** holds the platform
  and your model, **Standards**, **Sources** and your account (whom you act for, another organization, sign-out). On a
  phone (below 720 px) the tabs are in **Menu** too, and its button names the screen shown; a red dot on it says that
  another screen has something to act on now (an incident, or sharing drafts ready for review).
- **The panels.** The right panel and the chain-and-layers rail are full-width sheets, one at a time; the right panel
  comes first. A folded sheet is a button at the bottom edge with its name and count: tap it to open that sheet in
  place of the other. The first screen's roles are on a sheet of their own.
- **Details and the map.** A finding, a chokepoint or a node opens its detail sheet. **▴** folds it to a bar under the
  top bar and shows it on the map, with the key of what the red and green mean; **✕** closes it and brings the panel
  back. An incident shown on the map works the same way.
- **The globe.** Drag with one finger to turn it, pinch to zoom, and tap a node to open it.
- **Conversations and dialogs.** **Ask Orrery**, the sources, the standards, a file and the workspace open as sheets,
  each with its own **✕**. A table wider than the screen scrolls sideways inside its own section.
- **Touch.** Every button, tab and field is at least 40 px tall; a link inside a sentence keeps its line and is
  tapped over the same height.

## Use screen: what do we need to do, now?

1. Act for Kairos Pay (the large button on the first screen), stay on **Use** (the
   default tab) and click **Dive in →**.
2. Click **Load sample** next to Kairos Pay (a fictional stablecoin payment processor). To use
   your own system instead, act for your organization, drop a folder, files or a `.zip`, and
   click **Analyze**. **What to upload, and what it makes possible** lists which files let the
   agent derive what (runbooks give executable response controls, contracts give
   privileged calls, key policies give who can revoke or rotate, deploy files give
   hosts, lockfiles give exact versions). Never upload secrets.
3. Watch the agent work, about 10–15 minutes for the sample. Each step is shown as it
   happens, with the agent's step number and how many reads of your files and shared-record
   lookups it made so far: the files it reads, the shared records it looks up in the platform,
   and the review round that sends weak points of its draft back to it. Advisories for your packages are
   fetched from OSV for your agent only: they are not added to the shared records, where
   which ones appear would tell the others what you run. Afterwards it also reads your
   **response controls**: what you can execute in an incident (stop a service, revoke a
   permission, pause a contract role, withdraw funds, rotate a key), each step with
   where, as whom, the exact command and how to check it. They stay private, in your
   own provenance graph on the platform, with your components, accounts and systems.
4. **The first line: incidents.** Under the top bar, Orrery watches for anything that
   may already be hurting you: a live chain alert (an abnormal outflow from something
   you depend on, a transfer touching your addresses), an incident another member
   reports about something you depend on, or a provider's result showing an issue. Your
   team can also open one with **Report an incident**. When one fires, the agent answers
   in about a minute with an ordered plan: your response controls where they fit, and any
   other step it finds in your files. Each action shows its steps, approval, time to
   effect and undo. **Approve & prepare…** first shows what your files say the step needs:
   who may run it and the sign-off it needs, each with the lines it comes from. A sign-off
   that needs more than one person ("2 of 3 Safe signers"), or a step run as several, is
   marked as what your click alone cannot give, and one no file states is said to be missing.
   It also says whether one of your groups in the organization (from your sign-in) is named
   there, or that Orrery cannot tell. Tick that the sign-off
   is obtained, then **Prepare**: the step keeps you as its approver and what you
   confirmed, and is prepared once, not executed (below). **History** on the incident lists
   who reported it, approved each step (with the sign-off confirmed), asked to decide it
   again, resolved it or reopened it. A resolved incident stays in the record: **Resolved · N**
   under the first line lists them, each opening as it stood with who resolved it, and **Reopen**
   opens it again (its plan, a plan that came after it was resolved included, and the steps
   already approved; one with no plan says why, as below). When
   no plan could be decided (**NO PLAN YET**), the incident says why. If the reason passes
    by itself (the platform did not answer, your organization's work no person starts is stopped,
   the server stopped meanwhile), Orrery decides it again after 1, 2, 5, 10 and 15 minutes (or,
    while that work is stopped, once it acts again) and says when; a refusal the platform gave is
   shown as it is.
   **Decide again now** asks at once. Every statement the decision depends on
   shows its sources: the file at its lines, a shared record, a finding or chokepoint, the
   alert's transactions and block. One click opens each. **✓** means the words the agent
   quoted are on those lines; a source that cannot be found is shown as such, not hidden.
   **What fired** shows the transactions and the rule behind a chain alert. To try it without waiting for a real
   event, use **Run a drill** (labelled as a drill everywhere). Orrery is not connected to
   your systems: approving a step produces exactly what would run (the Safe transaction,
   the command) and records what would run; nothing is executed.

   **New records reach you in seconds.** Orrery checks each public source on its own
   schedule (OSV's advisory changes and DeFiLlama's incidents every two minutes, CISA's
   exploited-vulnerabilities catalog and the OFAC list every half hour, EPSS and MITRE
   AADAPT daily), with conditional requests so a check that finds nothing new costs the
   publisher almost nothing. When something new arrives (an advisory, an incident, an
   address newly on a sanctions list, a CVE newly exploited in the wild, a report, a
   member's result, or an advisory GitHub pushes), it is first matched against your files
   without a model: the package versions in your lockfiles, manifests and SBOMs (an SBOM's
   components by their package URL, for npm, PyPI, Go and crates.io; a component Orrery
   cannot match that way is listed with why in what the agent reads; a manifest, lockfile
   or Compose file it cannot parse is listed with why there and at the top of the right
   panel, since what could not be parsed of it is not matched), the addresses and hosts
   in your files, what your components depend on. A match raises an alert for you alone
   and, when it warrants one (an address or host contact, an incident at a dependency, a
   malicious package, a critical or high advisory on an installed version), opens an
   incident at once. Then your agent triages that one record, not
   everything again, and its findings join your analysis (marked **new record**). Alerts,
   incidents and findings show how fast this was: "detected 42 s after publication", or
   "after fetch" when the source gives no time of day; hover for each moment (published,
    fetched, matched, triaged). The timings are kept with the demo's local data.
    Your files are read from the platform for this, as your organization's service identity. When
    they cannot be read (the platform refuses or does not answer, or your organization's work no
   person starts is stopped), the top of the right panel says so, with the reason and when they
   are read again; new records wait and are matched once they can be read, and **Sources** counts the
   organizations whose packages are missing from the OSV checks meanwhile.

   **A receipt to acknowledge** sits at the top of the right panel (and of Share) when a record
   reached your organization along a relationship that asks for one (an order of your
   supervisor, a report under an engagement): its title, its TLP and the relationship.
   **Acknowledge receipt** records it under your name, in your history; the sender sees how many
   acknowledged, never who.
5. **A sharing draft is ready — review in Share** sits right under it: what others need
   from you now, drafted by your agent the moment something happens (your incident, a need
   about something you operate, maintain or can verify, an alert about it). Each opens in
   **Share**, where you review it and approve it ([Sharing drafts](#sharing-drafts)); nothing
   is published from Use. An incident shows its own draft under **What to tell the others**.
6. **Profile** (a tab in the right panel) says your organization's roles (protocol
   developer, operator, integrator, service provider, supervisor, auditor, researcher,
   standards body, verifier; the main one first; a role gives no access to others' data,
   only a relationship does), what it protects, what it operates or maintains for others, what it can verify,
   how it shares, and, if you set them, your **remediation targets** (within how many hours
   a critical, high, medium or low finding must be acted on), one basis of each finding's
   act-by. After your first analysis your agent drafts it from your documents;
   the draft waits until you review it and save it (or discard it), and you can edit it
   any time. An edit you have not saved stays while you look at another tab or screen,
   until you save it or cancel it; a newer draft, or the profile saved meanwhile by someone
   else, never replaces it: the tab says so and lets you open the newer one instead. Every agent of yours reads it and writes for your main role: what to put first,
   and in which words. Saving a change runs the analysis again. Only a member saves it here:
   a change you ask your agent for in a conversation waits as a draft (**Changed by your
   agent**) until you review it and save it, and the agent can add one of your confidential
   terms but never take one away; an edit that leaves the confidential terms or the
   remediation targets out keeps them as they are. **publish GREEN items without
   approval** is your team's switch alone; it shows who set it and when, and a share it
   publishes is recorded as approved by that rule and that person. The tab ends with who
   saved the profile (saving publishes its directory entry) and who switched that rule,
   each with when. The samples come with a
   profile of their own. What
   you operate, maintain or can verify makes you a provider for it in the community, so
   needs about it reach you. Being a verifier is a role, not a kind of organization.
   That part is published, TLP:GREEN, to every member when you save: your name, each thing
   you operate, maintain or can verify (its name, the entity and the packages listed with
   it) and how you verify. **Shared with all members** shows exactly what is published;
   nothing else of the profile leaves your organization. **Never shared as it is** lists
   your own confidential terms (people, projects, internal names): they are replaced in
   everything you share, whatever the TLP. It also shows what Orrery found internal to
   you in your analysis, files and controls.
7. **Ask Orrery** (bottom right) is a conversation with your agent: "what do we do
   now?", "why is this a P1?", "how much could we lose through Across?". It answers from
   open incidents first, then your stored analysis, your files and the shared records.
   An answer that ended while the page's live connection to Orrery was down shows once the
   page is connected again (the conversation is read again then), and **Send** is offered again.
   Conversations belong to you, separately in each organization and in Use and Share. **New**
   starts another and deletes nothing. The **Conversation** list reopens an earlier one;
   **Rename** saves its name, and **Delete** has a 15-second **Undo** on its toast. Background alerts do not
   displace Undo; if its request fails, the toast keeps a retry within the server's bounded one-minute recovery
   window. Reloading the conversation list also recovers an outstanding Undo. Your selection
   survives a reload or renewed sign-in, and browser Back/Forward restores your place. The earlier
   shared conversation stays as read-only **Organization conversation (before 0.3.1)**.
   Unsent questions and edits to a replacement result or withdrawal reason return after reload or renewed sign-in
   in this browser tab. Drafts stay with the same person, organization and conversation or record for up to a week;
   sending successfully or cancelling an edit clears it. A restored replacement still asks you to review before
   publication. If a selected conversation was removed elsewhere, a new private conversation keeps your question.
   Each statement is followed by its source, which opens with a click; the sources are
   checked the same way (✓ when the quoted words are on the cited lines).

   It also does what the screen can do, through the same server functions and checks, as
   you: what it does at once is recorded under your name (through the agent), what it
   prepares under the name of whoever approves or declines it.
   Asked in plain words, it runs a drill, drafts a share or a need, produces a countermeasure,
   drafts the profile or changes it as you ask (a draft you save in **Profile**, since
   saving publishes its directory entry), reads the capabilities again, runs the analysis
   again or gives export links. What reaches others (publishing a share, disclosing a need) it
   prepares, and under its answer **Review in Share →** opens that exact draft or need in
   Share, where you approve it as you see it ([Sharing drafts](#sharing-drafts));
   **Decline** sets it aside. A step of a plan it prepares is approved under its answer,
   after its sign-off, as on the incident. Use and Share each keep their own conversation:
   on Share it ranks the needs, plans a verification and drafts a result, and claiming a
   need or publishing a result opens its review in Share the same way. Reporting, resolving or
   reopening an incident, recording or clearing a review, putting a draft aside or bringing it
   back, removing a file, unclaiming, withdrawing a need or result, and replacing a result become
   proposals under the answer. **Approve** runs the shown action under your name; **Decline**
   changes nothing. File permissions and administrator checks still apply.
8. The right panel holds the findings and what stands behind them:
   - **Priorities**: the findings by urgency: **Now** first (listed as exploited in the
     wild by CISA KEV, an incident about it open or at a dependency in the last three
     days, or the exposure confirmed in your files), then by **Act by** (the earliest of:
     the EPSS 30-day exploitation probability, at least 50 % → 24 h, at least 10 % → 72 h,
     at least 1 % → 30 days; a public exploit the source names → 72 h; related incidents
     recurring at least monthly → their mean interval; your own remediation targets),
     then those with **No deadline signal**, which Orrery says rather than guessing. Open a
     finding for every signal behind its act-by, each with its source. Each also keeps its
     priority (P1–P3, within the checking budget), its state (confirmed, assumed, ruled
     out, insufficient) and the reason;
   - **Chokepoints**: dependencies where a failure would be large and nothing verified
     bounds it;
   - **Ruled out**: what a scanner would flag but does not apply here, and why;
   - **Can do**: your response capabilities, each with its steps, who can run it, approval,
     time to effect, whether it can be undone and what stops working, every part with the
     lines it comes from (**✓** when the quoted words are on them; "no file states this"
     when none does). A step of a response plan that runs one opens it. **Right now** counts
     as ready to run only the controls whose files give every detail, and says how many details
     the others still miss; how fast each takes effect is on its chip, as its files state it;
   - **What informed it**: for each finding and chokepoint, the kinds of information its
     basis rests on (your own files; advisories, indicator lists, members' reports,
     providers' results and other shared records), each with the standard it is
     published in, if any, and the facts it contributed.
9. **Sources** (top bar) lists every source of the community's sources registry with what it
   is read as, its terms of use, whether it is for some members only (how many, never who) and
   the TLP of what it gives, how often it is checked and why, whether it answers conditional
   requests (and how many checks found nothing new), when it was last checked and is checked
   next, whether its last check failed (the last good copy is kept, and a source whose
   credential is not set says so), and how long after publication its last new item was
   fetched. A source that is off (JVN iPedia and MITRE ATT&CK Enterprise as shipped, an ISAC's
   feed until one is set up) is listed last, as off. The GitHub advisory webhook shows whether push is enabled.
   The deployment's operator manages it with the rest of the registry
   ([Administration](#administration-the-deployments-operator)).
10. Click a finding or a component for its evidence, its source record and its relations
   (shared records from the community graph; your own components, controls and
   dependencies from your private graph; when that graph could not be written on the platform,
   the component says why, and opening it again writes it). **Confirm applies**, **Rule
   out** and **Need info** record your decision under your name as you signed in (the
   screen sends no name),
   which the next analysis respects, also when it numbers the finding otherwise; **Clear**
   withdraws it, and the agent's own state applies again. A finding's **History** lists,
   newest first, each state and priority an analysis gave it (with the model), each review
   (with who), each change of its act-by, and when an analysis no longer reported it.
11. Open a chokepoint. **What was shared to judge this — and what stayed private** shows,
   for this risk, what you disclosed (the target and the question, without your
   details), what you kept (component names, amounts, files, your full analysis), what a
   verifier disclosed in its result, and what it kept private. Each result is marked
   **verified** (its verifier was on the community's trusted verifier list for this target
   when it published it) or **not on the list**, with why; a result about what its provider
   operates or maintains is marked **declaration** (its provider's own, first party), counted
   or not. Only a counted result's loss bound is taken as one, and **Who can answer what**
   lists the verifiers whose answers count for it.
   **Prepare the information
   need in Share →** opens the need that would ask the community for the missing
   information, in Share ([Sharing drafts](#sharing-drafts)); opening it discloses
   nothing.

## Share screen: what do we give others?

The **Share** tab is open to every member acting for an organization, whether or not its
profile names anything it operates, maintains or can verify. A draft or need opened from
elsewhere (a draft in Use, a chokepoint, an incident, a request in a conversation) opens
here on that exact item, says where it was opened from, and **← back** returns there. It
has two sections.

At the top, **Verification fund · <quarter> · provisional rule** shows what your organization
contributed this quarter: each kind (verifying another organization's risk, sharing from your own
risk analysis, sharing an obligation or agreement requires) with how many of yours the
deployment's operator confirmed, how many wait for it and how many it refused, and your share of
the quarter's fund so far, if the quarter closed now, as a percentage (never an amount); then each
kind's confirmed count across the community, and the kinds with none (their part is unspent). A
closed quarter shows the share it closed with. The fund pays by kind of contribution, never by
need, under a provisional rule, a placeholder the community has not chosen: the box says it in
full. Everything here is simulated.

### Sharing drafts

0. **Coordinated disclosure** (when your organization is the sending side of an embargo): the
   embargo's name, what it is about, its affected parties and its release. **Prepare the advisory
   under this embargo** has your agent draft it from your files, at TLP:AMBER+STRICT; it waits
   below like any draft ([Researcher](#researcher)). Its preview says it is held under the
   embargo and when every member reads it, and is prepared as every member will read it then.
1. **What others need from you now**: your agent's drafts, started by your incident (a
   report others can check against), a need disclosed by another member about something
   you operate, maintain or can verify (your answer), or an alert about something you
   operate, maintain or can verify (an advisory to those who depend on it). A ready one
   shows why it matters now; click it to review it.

   Each draft separates what is shared from what stays private, with the reason, and
   lists the indicators, the TLP and the recipients (**TLP?** explains each label and
   whom Orrery sends it to). Each shared fact names the line of your files (with the words
   on it) or the shared record it comes from: Orrery checks them as it checks plans and
   answers, sends what it cannot find back to your agent once, and marks what is still not
   found (with how many at the top of the draft) before you approve. The TLP is your
   agent's suggestion: change it in the draft before you approve (only the five TLP 2.0
   labels are accepted), and the recipients shown (**to …**, as your community's
   relationships say now, naming your supervisor or another party where your organization
   has such a relationship) change with it. A published draft that went along a relationship
   asking for receipts says how many acknowledged it. Your files are cited by SHA-256 only, never by file and line.
   **What will actually be shared** shows the draft as it will leave your organization:
   what is internal to you is replaced by placeholders such as `[[HOST:1]]`, as far as
   the TLP requires. CLEAR and GREEN replace your internal names, hosts, accounts, your
   own on-chain addresses, people (e-mail addresses), file references, your confidential
   terms and secrets. AMBER keeps your on-chain addresses, which the organizations it
   concerns may need to check their own exposure. AMBER+STRICT and RED keep internal
   names, hosts and addresses for the named recipients, and replace the rest. Below it,
   each placeholder is listed with what it stands for and where Orrery found it; that list
   stays with you. **share it as it is** keeps one value on purpose (never a secret or one
   of your confidential terms). **Approve & share** publishes exactly that preview (it
   sends the preview's digest; a publication without it is refused); if it changed
   meanwhile, you are asked to review it again. The draft keeps who approved it; its
   **History** lists when it was drafted, who set its TLP, who published or set it aside.
   **publish GREEN items without approval** publishes only a draft every source of which
   was found: any other waits for you, and says why. A draft is published once: while one
   approval publishes it (**being shared**), another (a second member, another tab, the
   conversation's request) is refused, and so is one after it was published. When its
   publication fails before anything reached others, it is ready again and says why; a
   restart in the middle settles it the same way. When it reached the community and what
   follows failed (the shared records' index, the platform, the dependents' incidents and their
   agents' look), it stays shared and says its recipients may not all have been told, how
   many attempts failed and when the next one comes: Orrery tells them again by itself after
   1, 5, 15 and 60 minutes, then no more (it says so), and at once after a restart.
   **Tell its recipients now** does what was left at any time, as it was published (nothing
   is published again). Each attempt tells only the organizations the record may reach then:
   one that no longer depends on what it is about, or that its TLP's audience no longer
   includes, is not told. Who told them after an attempt had failed is shown and kept in the
   **History**; whom it told never is (how many it reached, at most). The rule that
   publishes GREEN items leaves a draft the same way, and the History says why the rule did
   not publish one. A draft can be set
   aside while it is drafted or ready (**Not now**), never while it is being shared or once it is
   published (it reached its recipients). **Set aside · N** below the drafts lists the drafts set
   aside, with who set each aside and when; **Bring back** returns one as it was (ready, with
   nothing to share, or failed), to review and approve like any other, and its **History** says
   who brought it back. One set aside while your agent was drafting it kept no draft, and says
   so; while another draft about the same thing waits in Share, that one is the one to review. The platform makes this
   replacement (its pseudonymization, as your
   organization): Orrery sends it the draft, your terms and what the TLP requires, and
   secrets are removed without a copy (`[[SECRET]]`, `[[CREDENTIAL]]`; listed as removed).
   When the platform cannot prepare it (it lacks that function, it cannot detect secrets
   now, or it does not answer), nothing is shared: the preview says what failed and what to
   do, and **Approve & share** stays off. Orrery never replaces in its place. Without name
   detection (optional on the platform), it is prepared all the same and the preview warns that
   names were not looked for and stay as written: whether to share it is yours to decide.
   A platform that starts says so itself: before it takes requests (while it applies its
   data steps) and in its first minutes, while it loads what it needs (its name detection, when installed).
   While it says so, a preparation it does not take yet, or does not answer in time, is
   said in a notice at the top of the screen ("the platform is starting (since ...): ...
   Orrery asks again in 5 s") and asked again, for up to five minutes, and the preview
   comes once it answers. At any other time the preview says the platform did not answer in
   time, and you prepare it again.
   The organizations that depend on what it is about are re-assessed at
   once. Approving a report or an advisory, you choose what it is recorded as for the
   verification fund (**Recorded as**: sharing from your own risk analysis unless you choose
   verifying another organization's risk, or required by an obligation or agreement, which you
   then name; its provisional rule is shown there). One about what your organization operates or
   maintains is your own declaration, and is not recorded as verifying another organization's
   risk. A drill is drafted but never sent.
2. **Information needs · what you ask the community** lists each chokepoint of your
   analysis, disclosed or not. **Prepare** (or a chokepoint's **Prepare the information
   need in Share →** in Use) opens what would be disclosed, drafted from your analysis:
   the question without your details (its title is the question's first sentence, or cut where a word ends and
   marked …), the exposure band (optional), whether you sign it,
   what stays in your workspace, and its TLP. **Would be shared** is the need as the platform
   prepares it for that TLP (your internal names and confidential terms replaced, as for a
   draft), with what each placeholder stands for; choosing another TLP prepares it again. Its TLP decides who sees it, said under it
   as the relationships stand: as shipped, CLEAR or GREEN, every member; AMBER, only those
   who asked, the providers that cover what it is about, and the organizations that depend
   on it; AMBER+STRICT or RED, only those who asked and those providers (and a party of a
   relationship your organization has, such as its supervisor, when you sign the need). An
   answer is never less restricted than the need it answers. **Disclose this need**
   publishes exactly what was shown (its digest goes with it); if your analysis ran again
   meanwhile and its request for this chokepoint is gone, you are asked to prepare it
   again. Who disclosed it is recorded with your organization (its **History**), never in
   the need. Above **Disclose this need**, how many institutions and supervisors already ask it is
   shown, and that disclosing it is recorded as a contribution: sharing from your own risk analysis
   (the fund's provisional rule is shown there). It asks nothing of you. A supervisor's need (one
   that supervises institutions here, as a relationship says) is counted among the supervisors'.
   When an open need you may see already asks the same, the review shows it, and **Add our signal
   to this need** adds your organization's signal to it: its question stays in its first asker's
   words and yours is not published. A need you may not see is never joined, and yours opens as a
   need of its own. When what the review showed changed before you approved it, you are asked to
   review it again.
3. **A request from a conversation** (**Review in Share →** under an answer) opens on the
   draft or the need it is about, with the request above it. The draft's own **Approve &
   share** (or the need's **Disclose this need**) approves the request as you see it: the
   preview shown, the TLP and choices you made here. Orrery checks that it is the
   request's own draft or need and refuses anything else. When what will be shared
   changed since the request was prepared (a TLP you set, say), it says so. **Decline the
   request** sets it aside. A request whose draft or need no longer waits says so, and
   only declining remains.
4. **Whom your records reach** (at the end) lists the relationships your organization's
   records flow along: those Orrery derives from its data (every member; those that depend on
   what a record is about; those who asked; the providers that cover a need; the recipients
   you name) and those the deployment's operator added that it is a party to, each with the
   other party and which way records go, the TLP levels, its validity and whether receipts
   are asked. Another organization's relationships are never shown.
5. **Who can answer what** lists the community's trusted verifier list: each provider whose
   results count as verified, for which targets, since when, and what its approval rests on (who
   approved it stays with the deployment's operator, who keeps the list). An answer to a need
   counts only from a provider on it; any other is published as not on the list for its target.

### Contributions to Needs

Membership lets an organization disclose needs and publish results; the trusted verifier list
is an additional recognition, per target, of whose results the community counts. Disclosing a
need is a contribution too: its signal is the community's input for what to verify first. An
organization found to depend on a target receives AMBER answers about it without being counted
among those who asked. The words are those of [VERIFICATION-TERMS.md](VERIFICATION-TERMS.md).

Being a verifier is a role, not a kind of organization. This section shows the organization
you act for on its provider side: for what it operates, maintains or can verify for others,
with the same files and organization as Use. Your profile says what you can answer; whether your
answer counts as verification is the community's **trusted verifier list**, which the deployment's
operator keeps: at the top, the section says for which targets your answers count (and since when),
or that you are not on it, and **Who can answer what** lists every provider on it.

1. Its roles come from the organization's **Profile** (Use → Profile). If it names none yet,
   the section says so and offers **Draft the profile from your files**, then review and save
   it; its sharing drafts and information needs do not wait for it. To try it, choose the
   **Verifier** role on the first screen: it acts for **Ashgrove Settlement** (a fictional
   operator of a hosted x402 facilitator that also maintains a fork-test harness for Across),
   opens here and offers its sample files and profile in one click. The **System developer**
   role (Quillon Systems, a policy engine others run) works the same way.
2. An answer your agent drafted the moment a need arrived waits in **Sharing drafts**.
3. Until the agent ranks them, the open needs are listed by how many organizations ask, then the
   oldest, each with who needs it (institutions, supervisors, the strongest exposure band) and how
   many providers could answer; after them, a need another provider answered stays in your list
   while your result would count and you have published none for it. **Recommend with agent** ranks
   them by fit, value and pressure. Each need says
   whether your answer counts (**your answer counts**, or **your answer: not on the list** with
   why), which providers' answers count for it, how many results not on the list it has, and
   **your declaration** when you operate or maintain what it is about: your result is then your
   own declaration (first party), counted or not.
4. Click a need. **Draft from our files** writes your result from your own records:
   what the result **shares** (each fact with the part of the question it answers) and
   what **stays with you** (each item with why the question does not need it). The
   cited private files are published as SHA-256 only, so they can be checked later
   without being disclosed now; the files and lines it cites stay with you. Each shared
   fact shows its source as Orrery checked it (✓ when the quoted words are on the cited
   lines); what cannot be found is marked, and counted above **Publish result**. **Evidence
   links** are only links others can open. The form shows the text with what is internal
   to you already replaced, and lists the replacements; submitting replaces again as the
   TLP you choose requires. Review the draft, then **Submit finding**. **Publish result** first
   shows what will be published (the result, its TLP, its text and what goes with it), whom it
   reaches as your community's relationships say now, whether it counts, and what happens if you
   later withdraw or replace it: the original and copies already received stay, recipients are
   told, and parts it alone answered reopen. Only **Confirm: publish** publishes it (**Back to the
   form** changes nothing).
5. Submitting publishes the result to the platform, shared by its TLP. Institutions that
   depend on the target are analyzed again; an issue found opens an incident for them.
   Who claimed the need and who published the result are recorded with your organization
   (the need's **History**), never in what others read. **Unclaim task** tells the community you
   no longer work on a need you claimed (not once it is answered): it is open again when no other
   provider works on it, and the History keeps the claim and the unclaim. You can answer only a need about
   what your profile covers. When you are on the trusted verifier list for the need's target,
   the button says **Publish result · counted**: the result answers the need (a partial result
   only the part it covers: the need stays open for the rest) and is recorded as a verification
   contribution (the operator confirms it). A need another provider answered stays in your list
   while your result would count and you have published none for it: yours is a contribution too,
   and the need stays answered by the first. When you are not on the list, the button says
   **Publish result · not on the list**: the result is published all the same, marked not on the
   list everywhere others see it, is not a contribution, and the need stays open for a verifier on
   the list; you publish one such result per need until the operator lists you. A result about what you operate or maintain is your own declaration (first
   party), counted or not, and is marked so (**· your declaration** on the button). The verdict
   is kept with the result: a later change of the list or of your profile does not rewrite it. A
   published result stays in history. In **Your findings**, **Withdraw result…** records a reason
   privately in your organization's history and sends a withdrawal notice to organizations already
   told. Parts it alone answered reopen; another active complete result can keep a need answered.
   **Replace result…** prefills a replacement for your review, then publishes it and marks the old
   result superseded together. Both records link to each other. Received copies stay; they now
   have a withdrawal or replacement notice. A failed notice remains visible and is retried, with
   **Tell recipients now** available. A need's review also has **Withdraw our disclosure…**:
   it removes only your organization's signal, preserves other askers, and closes the need as
   withdrawn when none remain. Your earlier disclosure and reason remain in its history.
   When what follows its
   publication failed (the shared records' index, the platform, the dependents' look), the result is
   published all the same; **Your findings** says its recipients may not all have been told,
   and when it is tried again by itself, and has the same **Tell its recipients now** as a
   share draft.
6. A conversation's request to claim a need or publish a result opens that need with the
   request: **Claim task** or **Publish result** (then **Confirm: publish**) approves it (the
   result as drafted, with its sources as Orrery checked them, which you can edit first),
   **Decline the request** sets it aside.

## What each role looks at first

A role is what an organization says it does (its profile's roles: what its agents put first, and
in which words). What it may read of another organization is never its role's: only a
relationship the deployment's operator records (or the other organization grants) gives it, for
as long as the relationship is in force. Each role below is a sample organization of the demo,
entered with its button on the first screen; the relationships it rests on are the demo's own
records in the relationships registry, added once where the demo setup ran (in the platform's
history as the demo's, with whose sign-in listed the sample organizations), which the operator
changes like any other. On a deployment where the demo setup did not run they are not added, and
the first screen says so.

### Auditor

**Larkspur Assurance** (a fictional audit practice) holds an **audit engagement** with Thornbury
Trust Bank, for 90 days. Its button opens **Use → Audit**:

1. Choose the institution (Thornbury Trust Bank under its engagement, or your own evidence) and
   the criteria: **NIST CSF 2.0** by subcategory and its statement (a public work), **ISO/IEC
   27001:2022 Annex A** and the **FISC Security Guidelines** by identifier, with titles in Orrery's
   own words (their text stays in the institution's licensed copy; FISC by its four groups of
   standards only).
2. The **gap view** lists each control with the kinds of evidence Orrery keeps that bear on it
   (an inventory, suppliers, chokepoints and loss bounds, findings, reviews, response controls,
   incidents, steps approved with their sign-off (prepared, not executed), what was shared, needs disclosed, receipts, the
   history of who decided what): **on record**, **partly**, **none on record**, or **outside** (no
   evidence Orrery keeps bears on it: for the on-site audit). It shows counts and dates, never the
   institution's files or its findings' text, and it is no opinion on a control: you judge.
3. **First step: Draft the evidence requests** has your agent write, for each control with
   nothing or part on record, what to ask the institution for and why, the ones to examine first
   first. A request about a control that is no gap is sent back to it.

Each read is recorded in the institution's history (who, for which engagement, when; once an
hour), and the institution sees under **Whom your records reach** how often its evidence was read, counted on its
open page as each read happens.
When the engagement ends, the gap view is refused with why. Any organization opens its own gap
view: what an auditor would read.

### Supervisor

**Corriden Financial Authority** (a fictional supervisory authority) is the to-party of
*Supervisor of* with Kairos Pay, Thornbury Trust Bank and Ashgrove Settlement: their AMBER and
AMBER+STRICT reports reach it (each asking for a receipt), and it reads de-identified figures
across them. Its button opens **Use → Supervision**:

1. The institutions you supervise, as the relationship says (never your profile).
2. Their reports and advisories, grouped by the service they are about, marked when one service
   is behind several institutions' reports. A report the relationships carry to you that
   the platform has not shared with you yet is counted, not shown.
3. **Figures** across them: counts of institutions only (how many depend on a service, carry an
   unbounded chokepoint on it, have a finding that applies on the same record, had an incident or
   published a report in a month), each with at least the threshold counted and at least the
   threshold not (3; a deployment setting may raise it, never lower it): you know your
   institutions by name, so a count of all of them, or of all but one or two, would say what each
   has. How many were left out is said, never what they were. Fewer institutions than twice the
   threshold (as the demo's three): no figure.
4. **First step: Consolidate the reports** has your agent say what is common across
   institutions, what is systemic, and what to ask or require of those concerned, each
   observation with the reports it rests on (one naming a report it was not given is sent back).

### Researcher

**Wrenfield Lab** (a fictional research lab) is the sending side of an **embargo** about custody,
with Quillon Systems (the vendor) as its party, released after 30 days. Its button opens
**Share → Sharing drafts**; load its files first (Use → Dive in → Load sample).

1. **Coordinated disclosure: Prepare the advisory under this embargo** has your agent draft the
   advisory from your files (what is affected, how to tell, what to do, the fix; no exploit
   detail), at TLP:AMBER+STRICT. Approved, it reaches the vendor and the organizations that depend
   on what it is about (named as recipients) first, each asked to acknowledge receipt, and every
   member as TLP:GREEN at the release, exactly as you approved it: so its preview is prepared as
   every member will read it (your internal names, hosts and addresses replaced), and says so.
   The embargo releases that advisory alone: nothing else your organization publishes meanwhile.
2. **Use → Detectors** is a slot to plug in a detector and score it: a detector is a JSON file in
   your files (`"orrery_detector": 1`, a kind, its parameters; a rule, never code), a bench is a
   JSON file of labelled episodes (per-block outflow, each an incident with its onset or quiet).
   **Score on the bench, next to the live rule** runs both by code: incidents detected and
   missed, blocks to detect, false alarms, per episode. The sample's detector catches a drain
   staged below Orrery's $5M rule that the live rule misses, at the cost of one false alarm.
   **Export the detector with its score** gives the rule with what it was scored on.

### Standards body (the deployment's operator)

**Selvane Sharing Council** (a fictional standards body and sharing broker) operates the
deployment; its member is `operator@orrery.test`. Its button opens **Administration → Figures and
standards input**:

1. **Figures** across the whole community, under the same rule as a supervisor's (at least the threshold counted
   and at least the threshold not).
2. **The standards input report**: for each row of the standards map, the shared records that
   carried it month by month (members' records only when at least the threshold of members
   published them in that row and month; a record with no month of its own, such as an uploaded
   report dated only "2024" or "unknown", is counted under **date unknown**); examples of what no
   standard could carry, from records every member reads, without who published them; and members'
   notes on the candidates.
3. **First step: Export standards input (JSON)** (or Markdown) downloads it. Orrery records each export under
   your name in **Administration → History**. The report provides evidence for the next standards assessment.
   The JSON follows the Standards Input Report format, a draft standard that is not specific to Orrery.

**Members' notes.** In the standards view (**Standards** in the top bar), each candidate offers
**Why it matters to you →** to a member acting for an organization: **Show it as it passes on**
has the platform prepare the note for TLP:GREEN (your internal names and your organization's name
replaced), and **Pass it on to the operator** keeps exactly that, without your name; you can
withdraw it. Both are in your history.

## Administration: the deployment's operator

The local trial browser can open **Administration**. In a connected deployment, Orrery checks on each request
that the person is a platform administrator or a member of the deployment's operator group. If the account
menu cannot confirm your role, sign in again once the platform answers. Orrery checks each change and records
it under your name in **Administration → History**, with the previous values. In the [local trial](LOCAL_TRIAL.md),
open **What is missing** to see which features are available.

- **Figures and standards input:** de-identified figures across the community and the standards
  input report for a standards assessment ([Standards body](#standards-body-the-deployments-operator)).
- **Organizations:** the local trial lists its sample organizations. Each entry shows its roles, what it
  declares it operates, maintains or can verify, whether it is on the trusted verifier list, how many results
  it published, its files and its last analysis. An anonymous disclosure stays anonymous. A connected
  deployment manages organization membership through the platform and shows whether each organization's
  service identity can act.
- **Relationships:** add one with its parties (for example *Supervisor of*, from an institution
  to its supervisor, carrying AMBER+STRICT, asking for receipts), its direction, the
  targets it is about, its validity, or an embargo's release time, and what it grants its to-party
  to read of its from-party: **evidence** (an audit engagement; it must end) or **aggregates** (a
  supervisor's de-identified figures); **Narrow** the five Orrery
  derives (fewer TLP levels, a validity, receipts), which are never removed. A relationship whose
  links the parties create is forward only (an organization sends its own records along a link it
  makes, never draws another's), and an embargo is forward and names the targets it is about. In the trial,
  choose the sending organization to manage its links. In a connected deployment, an administrator of that
  organization adds its links. Orrery updates access when links change and when a relationship starts, ends
  or releases. **Latest uses of the relationships** lists which records reach a member, which stop reaching
  it, and which receipts were acknowledged.
- **Sources:** **Turn on** or **off** a source (JVN iPedia, MITRE ATT&CK Enterprise), set up the
  ISAC feed (its URL, the members it is for, and the name of the setting that holds its credential),
  or **Add a source** in a format Orrery reads (CSAF, STIX or TAXII, OSV, a KEV catalog, CycloneDX,
  RSS or Atom); give its interval and why, and its terms of use. A source turned off gives its
  records no more, and they are withdrawn from the members. A change of a source (its TLP, the
  members it is for) applies to its records at once, read again from the copy already fetched.
- **Trusted verifiers:** **Add a verifier**: the organization, the targets its results count for
  (ticked from what its profile declares, or named), since when and until when, and what your
  approval rests on: its kind (the community's own review of the member, or an external
  accreditation or certificate with its register and number) and its scope (requirement or
  standard, object, method, level); members see it. **Approve and add** records you as its approver,
  with the time. A result is counted only when its provider is on the list for the need's target at
  the moment it is published; any other result is published as not on the list for its target, is not a
  contribution and leaves the need open. **Take off the list** applies from then on: results published
  before keep their verdict. As shipped the list is empty, so no result is counted until you add a
  verifier. In the demo, **Ashgrove Settlement** is on it from the start, for Across and the x402
  facilitator, approved by the demo's operator account (`operator@orrery.test`, named so as its approver):
  its answers in the demo count without a step of yours (about the facilitator it operates, as its own
  declaration). Take it off the list to show an answer not on the list.
- **Head-to-head runs:** a live run calls paid models (two agent turns and four judge calls), so
  it starts only here. Each scenario shows what its recorded runs took (the tokens of the two turns,
  from runs on your model when there are any, and the minutes until judged; the judge's tokens once
  the runs recorded them, which runs before this release did not), the ceiling of every call, the
  daily quota left and the run in progress. **Start a live run…** shows the model it would use (your
  own) with the estimate; **Start on <model>** starts it on that model, and is refused when your
  model changed meanwhile. **Follow it in Head-to-head →** shows it live. Without an agent (`--backend none`)
  the section only says that a run needs an agent, and offers no start.
- **Verification fund:** each contribution of a quarter (its kind, the record it is on, when, the
  organization as the members see it, so an anonymous asker stays anonymous to you too, and for a
  required one the obligation or agreement it names), with what you review it by: of a result,
  whether it is its provider's own declaration, what it found and whether the need was answered
  already; of a report or advisory, its kind and targets; and its TLP. Of a record shared with its
  audience only (TLP:AMBER and above), which you are not, you see its kind and TLP, never its
  title, its targets or who made it. **Confirm** it, **Change kind** (say why; to required, name
  the obligation or agreement too) or **Refuse** it (say why); only confirmed ones count. Each
  kind's counts and share of the quarter's fund show above, with what is unspent, under the fund's
  provisional rule. **Close the quarter** once it is over and none waits for you: the ledger keeps
  each contribution's amount with the rule's id, and a closed quarter changes no more. A quarter
  before the fund's first has no share, and is neither reviewed nor closed.
- **History:** every change of the registries (each link granted or withdrawn too), each head-to-head
  run started (with the model and estimate shown), each shared report or standard document published,
  each contribution reviewed and each quarter of the verification fund closed, with who did it,
  newest first.

See how Orrery uses [relationships and sources](HOW-IT-DECIDES.md#16-relationships-and-sources-as-data-code-only)
and the [trusted verifier list](HOW-IT-DECIDES.md#17-the-deployments-operator-and-the-trusted-verifier-list-code-only).

## Head-to-head demo: plain agent vs Orrery

1. Click **Head-to-head** in the top bar. Each tab is one fixed scenario.
2. Press **↺** to replay its last recorded run. A live run calls the models for both conditions
   and the judge, all on the starter's own model, so the deployment's operator starts it in
   **Administration** → **Head-to-head runs**, after seeing the model and an estimate (one run at a
   time, at most a daily number of runs set for the deployment); it shows here live, to everyone
   signed in. Both conditions start at the same moment.
   - **The same agent:** both lanes use the same configured agent, prompt, files, model and available web search.
     Recorded runs can be replayed without an agent.
   - **What Orrery adds:** its workspace tools, shared records and the skill for the kind of question. In a
     live local trial those records are local. A connected deployment also adds the platform's search and
     provenance graph over the shared records.
   - **Judging:** both lanes stream their steps. When both finish, the same judge scores
     each answer against criteria written before any run.

   A run takes 1–5 minutes.
3. If the deployment includes recordings, **▶ Autoplay recorded runs** plays them in scenario order.
4. **Results** totals the scores per method version and model. Results of different
   versions are never pooled; runs of another version than the current one are still listed
   and replayed, labelled "recorded with an earlier version of the method". The held-out scenarios are pooled over every run. They
   are split into three groups: criteria the files alone can meet, criteria that need
   the shared records, and traps.
5. **Repeat runs:** the deployment's operator can repeat held-out scenarios using the same evaluation protocol.
   The runner shows the model and each scenario's estimate before it starts.
