# Student privacy compliance register

**Last updated:** November 29, 2026
**Owner:** Veradic founders (Nathaniel, Ben)

This page lists every privacy requirement a school district holds us to, where each requirement comes from, and where we stand on it. Each privacy PR updates its own rows, so this page should always describe what the code does today. If you change how student data is collected, stored, shared or deleted, update the matching row in the same PR.

Districts can be given this page when they ask how we comply.

---

## Summary (start here)

**Who asked.** Radnor High School's assistant director of instructional technology reviewed Veradic in November 2026. Before students can create accounts, Radnor vets every student-facing tool against the **1EdTech TrustEd Apps** privacy rubric. She asked for four things in particular:

1. No training of AI models on student data.
2. No targeted advertising.
3. A clear statement of who can access student data.
4. An acquisition clause: anyone who buys Veradic must keep a privacy policy at least as protective as ours.

She also said email login is acceptable for a pilot, and that Radnor otherwise uses Microsoft or Clever single sign-on.

**What they actually check.**

- **1EdTech TrustEd Apps Data Privacy rubric.** 1EdTech scores our *published* privacy policy and terms with 21 questions in four groups: data collected, security, third-party sharing and advertising. Full marks require, among other things, a stated retention period of 60 days or less, full deletion on request (de-identification alone is only partial credit), a named list of every third party and what each receives, functional cookies only, and no ads or ad tracking of any kind. There is a separate five-question generative-AI rubric. It rewards disclosing the AI provider, not sharing user data with that provider, and not using prompts to improve models.
- **Student Privacy Pledge commitments.** The Pledge itself was retired in April 2025, so there is nothing to sign. Its 14 commitments are still what districts expect, and Radnor's four asks come straight from it.
- **Pennsylvania student data privacy agreement** (the SDPC "PA NDPA"). This is the contract a PA district will ask us to sign. Among other things it requires deletion or return of data within 60 days of a request or contract end, district access and export, breach notice within 72 hours, written agreements with every subprocessor, a yearly security review, and written notice within 60 days of a change of control.
- **Federal and state law.** FERPA (the "school official" exception: the school directs what we keep and delete); COPPA, including the amended Rule in force since April 22, 2026 (a written data-retention policy and a written information security program); and Pennsylvania's breach notification law (the school must notify families within 7 business days, so it needs to hear from us fast). CIPA puts no direct duty on vendors. Radnor's own policies (815 / AR815 and Attachment A) also require that a teacher make every final grade decision, and that AI-detection results are never enough on their own to establish an integrity violation.

**Decisions we made, and why.**

| Decision | Why |
|---|---|
| **Anthropic is the only AI provider, under its commercial terms** | Anthropic processes what we send only to generate responses, keeps it up to 30 days for safety review, and never trains on it. We have no zero-data-retention agreement and make no US-only processing promise for it, so the site says exactly this and nothing stronger. |
| **De-identify AI call logs after 60 days, rather than delete them** | We keep our internal AI logs for debugging and cost tracking. After 60 days they are cut loose from the student, and known student names are replaced. A school can ask for its logs to be deleted outright after N days instead. Nothing a teacher or student sees is ever touched by this. |
| **Students cannot delete their own accounts** | Every student account belongs to a school, and under FERPA and the PA agreement those records are the school's. A student asks in the app and one of their teachers decides; the school can also ask Veradic. |
| **72-hour breach notice to the district; 30 days' notice before material policy changes** | These match the PA agreement and the Pledge. |
| **Nothing sends production data to GitHub** | The repo is public, so anything sent there is readable by anyone. The "Debug with agent" tool that did was removed in #1099 instead of being restricted (PR 1 closed). |

**What only a person can do (not code).**

- Sign the PA data agreement with Radnor, and ask Radnor which template it uses and whether it looks vendors up in 1EdTech's directory.
- Join 1EdTech (about $3,500 a year at the Affiliate tier for companies under $1M revenue; this includes privacy certification) and submit for vetting once the new website policy is live.
- Have a lawyer review the privacy policy and terms before publishing.
- Keep a copy of Anthropic's commercial terms (no training; up to 30 days' retention for safety review) on file so it can be shown to districts.

---

## How to read the table

| Mark | Meaning |
|---|---|
| ✅ | Done: true in the code or the published site today |
| 🟡 | In an open PR in the privacy stack (named), not merged yet |
| 📄 | Covered by policy text or an internal document, not code |
| ⏳ | Needs a person to act (contract, sign-up, review) |
| 🔜 | Planned for later, not in this round |
| ⚠️ | Known gap or risk |

Sources: **1E** = 1EdTech Data Privacy rubric (DC, SEC, SHR, ADV codes) and **1E-AI** = its generative-AI rubric · **Pledge** = Student Privacy Pledge 2020 commitment number · **NDPA** = PA student data privacy agreement section · **COPPA** = 16 CFR 312 as amended 2025 · **RTSD** = Radnor policy 815 / Attachment A · **Radnor** = asked for directly in the November 2026 meeting.

## Requirements

### Data collection and ownership

| # | Requirement | Source | Status | Where |
|---|---|---|---|---|
| 1 | List every data element collected, how it is collected, and why | 1E DC1–2; Pledge 8; NDPA Exh. B | 🟡 PR 7: privacy policy section 2 lists every element by role, how it is collected, and why | `web/src/app/(legal)/privacy/page.tsx` |
| 2 | Disclose the understanding-check activity data (tab switches, paste size, typing rhythm) | 1E DC1; Pledge 8 | 🟡 PR 7: privacy policy section 2 and the student notice | privacy policy |
| 3 | The district owns student data; our license is limited to providing the service | 1E DC3; NDPA 2.1 | 🟡 PR 7: privacy policy section 3; the terms license now covers only providing Veradic to the school | `web/src/app/(legal)/terms/page.tsx` |
| 4 | Collect only what the educational purpose needs | Pledge 1, 7; COPPA 312.7 | ✅ Name, email, grade level, class work; no date of birth | `api/models/user.py` |

### AI

| # | Requirement | Source | Status | Where |
|---|---|---|---|---|
| 5 | No training of any AI model on student data, by us or the provider | Radnor; 1E-AI 5; PA Dept. of Ed guidance | ✅ We train no models. Anthropic does not train on API data. 🟡 PR 7 removes the terms wording that undercut this. | `docs/legal/subprocessors.md` |
| 6 | The AI provider does not train on student data, and its retention is disclosed | 1E-AI 3 | ✅ Anthropic's commercial terms: never used for training; kept up to 30 days for safety review. 🟡 PR 7 says this in the privacy policy and trust page. There is no zero-data-retention agreement; don't claim one. ⏳ keep Anthropic's terms on file for districts. | privacy policy, trust page |
| 7 | Disclose AI use, its purpose and the named provider | 1E-AI 1, 3; FPF | 🟡 PR 7: privacy policy section 4 and the trust page name Claude/Anthropic, each use, Anthropic's 30-day safety-review retention and no training, and teacher approval | privacy policy, trust page |
| 8 | A teacher makes every final grade decision | RTSD Att. A; PA Dept. of Ed | ✅ Every AI grade needs teacher approval; nothing auto-posts | `docs/product/overview.md` |
| 9 | AI-detection results alone are never treated as proof of cheating | RTSD Att. A | ✅ The understanding check raises scrutiny and never auto-flags | `docs/product/overview.md` |
| 10 | District control over AI features | 1E-AI 2 | 📄 The district opts in by contract; Veradic is an AI product. 🔜 per-school controls | — |

### Advertising and sale

| # | Requirement | Source | Status | Where |
|---|---|---|---|---|
| 11 | No ads, no targeted or behavioral advertising, no sale of data, no non-educational profiling | Radnor; 1E ADV1–5; Pledge 2–4; NDPA 4.4, 4.7 | ✅ No ad SDKs anywhere. 🟡 PR 2: Google Analytics is removed. Vercel Analytics and Speed Insights run only on public marketing pages (an allowlist, so new product pages are untracked by default). | `web/src/lib/marketing-paths.ts` |
| 12 | Functional cookies only in the app; cookies disclosed | 1E SEC5 | 🟡 PR 2 (no analytics in the product) and PR 7 (privacy policy section 9) | `web/src/components/marketing-analytics.tsx` |

### Who can access student data, and third parties

| # | Requirement | Source | Status | Where |
|---|---|---|---|---|
| 13 | Say clearly who can access student data | Radnor; NDPA 4.3 | 🟡 PR 7: privacy policy section 6 and the trust page | privacy policy, trust page |
| 14 | Name every third party, what it receives, and why | 1E SHR1–2; COPPA 312.4(d) | 🟡 PR 7: a table in privacy policy section 7, the trust page and `subprocessors.md` v1.1 | `docs/legal/subprocessors.md` |
| 15 | Student data never goes to the public GitHub repo | Radnor (who has access); 1E SHR1 | ✅ #1099 removed the "Debug with agent" tool and its workflow. ✅ Leftover `improver/state` branch deleted Nov 29, 2026. | — |
| 16 | Signup alerts to founders carry no student name or email | Pledge 1; NDPA 4.2 | 🟡 PR 2: student alerts say only "a student signed up" | `api/routes/auth.py` |
| 17 | Error reports carry no request bodies or user details | 1E SHR1; Pledge 10 | ✅ Already on main: Sentry sends no request bodies and no local variables | `api/main.py` |
| 18 | Written agreements with every subprocessor, at least as strict as ours | NDPA 2.3; COPPA 312.8(c); Pledge 12 | ⏳ Collect each vendor's DPA (Anthropic, Railway, Vercel, Resend, Sentry, RevenueCat) | — |
| 19 | Tell districts before a subprocessor changes | 1E SHR5; NDPA Exh. B | 📄 PR 7: 30 days' notice (privacy policy section 7, `subprocessors.md`) | privacy policy |
| 20 | Log staff access to student records | NDPA 4.3 | ⏳ #1146 logs every student-record read, admin views included, under the school whose record was read. Mark ✅ when #1146 merges; the privacy policy's audit-log line relies on it. | `api/core/audit_log.py` (#1146) |

### Retention, deletion and export

| # | Requirement | Source | Status | Where |
|---|---|---|---|---|
| 21 | Deleting an account deletes everything about that person | 1E DC4; NDPA 4.6 | 🟡 PR 3: tutoring chats deleted; AI calls unlinked from the person, with their name and email replaced in the logged text (cost figures kept) | `api/core/deidentify.py` |
| 22 | State a retention period of 60 days or less; never keep data indefinitely; de-identified data only to NIST/ED standards | 1E DC5; COPPA 312.10; NDPA 4.5 | 🟡 PR 4: a daily job rolls each day's cost up (school and teacher totals, no student), then de-identifies AI calls older than 60 days for evals: every student, teacher, class and school link cleared (including `call_metadata` ids such as the integrity check), names, emails and phone numbers scrubbed; stored system prompts get the same scrub once only de-identified calls use them, and are kept. The problem, work, AI output and grade stay. Policy wording A (no re-identification, no sharing, no training). | `api/core/ai_log_retention.py` |
| 23 | Written data-retention policy, published | COPPA 312.10, 312.4(d) | 🟡 PR 7: `docs/legal/retention-policy.md`, summarized in privacy policy section 10 | — |
| 24 | Delete or return a district's data within 60 days of a request or contract end, with written confirmation | NDPA 4.6, Exh. D; FERPA | 🟡 PR 5: "Erase data" on the admin school page deletes every course, submission (with its earlier attempts), grade, conversation, teacher report and photo in the school, and the accounts of everyone who belongs only to it (read from its courses, not the account's school stamp); someone also in another school's course keeps their account and loses only this school's work. It produces a deletion record for the district that counts photos only once storage confirms them and says how many AI log rows remain. A second erase with nothing left is refused. A single student is deleted with the admin user delete (PR 3). | `api/core/school_data.py` |
| 25 | District access to and export of its data; respond within 30 days; parents go through the school | NDPA 2.2; Pledge 9; COPPA | 🟡 PR 5: "Export data" downloads a ZIP of the school's student data (students, grades, submissions and their earlier attempts, understanding-check conversations, tutoring sessions, teacher reports, photos), or one student's via `?student_id=`. 📄 How we handle the request (log, verification, expiring link, parent forwarding): `docs/legal/data-requests-runbook.md` | `api/core/school_data.py` |
| 26 | Students cannot delete school-owned records themselves | FERPA (school controls records); NDPA 2.1 | 🟡 PR 6: the server refuses a school student's self-deletion (403); a student with no school can still delete their own account. Instead they request deletion on web or mobile, and one of their teachers at their own school approves (the account is deleted as an admin delete does) or declines, from the teacher dashboard; each step is in the activity log. A request with no such teacher to decide it is refused, and the student is told to ask their school | `api/routes/deletion_requests.py` |
| 27 | Data left behind by accounts deleted before this work | 1E DC4 | 🟡 PR 8 (separate; Ben decides whether to merge): deletes sessions left by deleted accounts; strips the text and links from their AI calls (on those sessions, and any call whose person was deleted); deletes the student's work from AI calls whose submission was deleted; clears deleted people's names from teacher reports, and a deleted student's name from the teacher's note. Future deletes do the same in `erase_user_content`. Can't be undone. Not reachable: a deleted account that had no school and no session leaves calls indistinguishable from system tasks; the daily job de-identifies those at 60 days. | `api/alembic/versions/dm1000109_erase_orphaned_account_data.py` |

### Consent and notice

| # | Requirement | Source | Status | Where |
|---|---|---|---|---|
| 28 | Users agree to the terms and privacy policy at signup, and we record which version and when | Radnor (review before student accounts); Pledge 5 | 🟡 PR 6: a required checkbox on web and mobile signup; the version agreed to and the time are stored on the user. Mobile builds from before the checkbox still sign up, with nothing recorded. **They have no agreement screen either**, so those users are asked only once they update the app or sign in on the web. Nothing on the server blocks them meanwhile | `api/core/terms.py` |
| 29 | Prominent notice and a fresh agreement before material policy changes | 1E General; Pledge 5 | 🟡 PR 6: anyone on an older or missing version sees a one-time agreement screen (web) or prompt (mobile); bump `TERMS_VERSION` with any material change. PR 7 states the 30-day notice. | `api/core/terms.py` |
| 30 | COPPA school consent for under-13 students; terms must not shift COPPA responsibility onto the school | COPPA; FTC FAQ N | 🟡 PR 6: a teacher confirms their school authorized Veradic before a class's first student joins (recorded on `users.school_authorized_at` plus an activity row). PR 7: privacy policy and terms. | `api/core/school_authorization.py` |
| 31 | The understanding-check chat never asks about PPRA-protected topics (beliefs, family, income, etc.) | PPRA | ✅ The chat only asks about the student's math work | `api/core/integrity_pipeline.py` |

### Security and incidents

| # | Requirement | Source | Status | Where |
|---|---|---|---|---|
| 32 | Encryption in transit (TLS 1.2+) and at rest | 1E SEC2; NDPA 5.3 | ✅ HTTPS with HSTS; Railway encrypts its disks. ⏳ Confirm Railway's at-rest encryption in writing. | `api/middleware/security.py` |
| 33 | Strong passwords; multifactor login or single sign-on | 1E SEC3–4 | ✅ bcrypt hashing; optional email one-time MFA. 🔜 Microsoft and Clever single sign-on. | `api/routes/auth.py` |
| 34 | Written information security program: named coordinator, yearly risk assessment, testing, yearly review | COPPA 312.8; NDPA 5.3 | 🟡 PR 7: `docs/legal/security-program.md`. ⏳ Confirm the named coordinator; first risk assessment due March 1, 2027 | — |
| 35 | Yearly security audit, shared with the district on request | NDPA 5.2 | ⏳ First one due one year after the agreement is signed | — |
| 36 | Written breach response plan; tell the district within 72 hours | NDPA 5.4; PA breach law | ✅ `docs/legal/incident-response-policy.md`; first-72-hours steps in `docs/legal/data-requests-runbook.md`. 🟡 PR 7 states 72 hours in the privacy policy and trust page. | — |
| 37 | Data stays in the United States | NDPA 5.1 | ⚠️ Our servers, database and backups (Railway), homework photos (Tigris, US East, Virginia) and the website (Vercel) are in the US. Anthropic makes no US-only processing commitment, so we don't claim one; flag this if a district's agreement requires US-only processing. | `docs/legal/subprocessors.md` |

### Business

| # | Requirement | Source | Status | Where |
|---|---|---|---|---|
| 38 | Acquisition clause: the buyer assumes this policy and every school's agreement in writing; notice at least 30 days before closing where the law allows | Radnor; NDPA Successors Bound | 🟡 PR 7: privacy policy (wording C) | privacy policy |
| 39 | A district data agreement overrides our terms | NDPA | 🟡 PR 7: terms, "Schools, Districts and Student Data" and "Entire Agreement" | terms |
| 40 | PA data agreement signed | Radnor; SDPC | 📄 We sign the SDPC National DPA and state addenda (including Pennsylvania Exhibit E) on request (privacy policy, trust page). ⏳ Sign Radnor's. | `docs/legal/dpa-template.md` |
| 41 | 1EdTech vetting / TrustEd Apps privacy seal | Radnor | ⏳ After PR 7 is live | — |
| 42 | SOC 2 | Optional; asked by larger districts | 🔜 | — |

---

## Known risks

- **Students can type anything into their own work.** De-identifying AI logs removes the links to the student and the names we know, but a student could still write a classmate's name in their homework. That is why the policy says "de-identified," not "anonymized."
- **Student-record views are logged only once #1146 merges** (row 20).
- **Stored system prompts (`llm_payloads`)** can include a teacher's rubric notes. Covered: once every call that used one is de-identified (no later than 60 days after its last use), PR 4's daily job scrubs it the same way (names, course and school names, emails, phones), keeps it for evals and stamps it so it isn't scrubbed again (row 22). Deleting an account also removes the person's whole name and email from the prompts their calls sent, at once; a first name alone in a rubric note can stay until the 60-day pass, and after the account is gone no roster knows it.
- **The GitHub repo is public.** The debug tool that sent AI calls there is gone (#1099); any future tool that sends data to GitHub must not carry student data.
- **Until PR 7 is live, the website still makes the old, partly untrue claims** (for example deletion "within 30 days", and analytics "not used on student-facing routes"). Don't point a district at the trust page until the stack is merged and deployed.
- **Backups have no fixed window yet.** The policy promises none: backups are encrypted, in the US and access-restricted, deleted data can remain in a backup until that backup is deleted, and deleted student data is never restored except to recover from a system failure. Once Railway Pro scheduled backups are on, state 30 days in the retention policy, privacy policy and trust page together.
- **The security program makes commitments for people to keep:** confidentiality agreements, MFA on every account that can reach production, and a yearly risk assessment.

## Privacy PR stack

| PR | What it does | Rows |
|---|---|---|
| 1 | Debug button refuses any call that can carry student data; this register | 15 |
| 2 | Analytics on marketing pages only; signup alerts without student details (Sentry was already locked down) | 11, 12, 16 |
| 3 | Deleting an account deletes the person's chats and unlinks their AI calls | 21 |
| 4 | De-identify AI logs after 60 days; per-school "delete after N days" setting | 22 |
| 5 | Export or delete a whole school or one student, with a deletion record | 24, 25 |
| 6 | Terms checkbox with recorded acceptance; update screen; students lose self-delete | 26, 28, 29 |
| 7 | New privacy policy, student notice, terms, trust page; retention policy and security program | 1–3, 7, 13, 14, 19, 23, 29, 30, 34, 36, 38, 39 |
| 8 | Delete data left by accounts deleted before this work (Ben decides) | 27 |
