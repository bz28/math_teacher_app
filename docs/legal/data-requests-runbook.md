# Data Requests and Incident Runbook

**Owner:** Veradic founders (security coordinator: see `security-program.md`)
**Effective:** December 1, 2026

The steps we follow when a school, parent or student asks about their data, or when something goes wrong. The commitments come from the Privacy Policy (https://veradicai.com/privacy), `retention-policy.md` and `incident-response-policy.md`; this page is how we keep them.

---

## 1. Keep a request log

Every data request and every incident gets a row in our private request log (kept in the founders' shared drive, not in this repository). The log never contains a student's name or email.

| Field | What to write |
|---|---|
| Date received | When the request arrived |
| From | The school or district, and the requester's role (for example "district privacy officer", "parent") |
| Type | Export, deletion, correction, parent request, incident |
| Who it covers | "Whole school", or the student's Veradic account ID |
| Verified | How and when we confirmed the requester (section 3) |
| Due | The deadline from the sections below |
| Done | Date completed, and what we sent back (export link, deletion record) |

## 2. Security incident: the first 72 hours

The full plan is `incident-response-policy.md`. In short:

1. **Hour 0, on discovery.** The security coordinator opens an incident row in the log and starts a private timeline of what is known, when.
2. **Contain.** Revoke exposed credentials or tokens, block the access path, and take an affected service offline if needed. Preserve logs; don't delete evidence.
3. **Scope.** Work out what data and which schools are affected, using the audit log (`api/core/audit_log.py`), hosting logs and Sentry.
4. **Within 72 hours of confirming the incident,** email each affected school in writing: what happened, what data was involved, what we have done, and who to contact. Sooner where state law or the school's agreement requires it (for example 7 days of discovery under New York Education Law 2-d). The school notifies families; we give it what it needs to do that.
5. **After.** Send updates as we learn more, fix the root cause, and write the post-incident review (`incident-response-policy.md` section 4.5).

## 3. School data export: within 30 days

1. **Verify the requester.** The request must come from a school or district email address of someone authorized for the school (an administrator, or a contact named in the school's agreement). If unsure, confirm by replying to a known district contact, not to the address that sent the request.
2. **Export.** Run "Export data" on the admin school page (`GET /admin/schools/{id}/export`; one student's data with `?student_id=`). The export is recorded in the audit log.
3. **Deliver through an expiring link.** Upload the ZIP to private storage and send a download link that expires within 7 days. Never attach student data to an email.
4. **Close it out** in the log, no later than 30 days after the request.

Deletion requests follow `retention-policy.md` section 3: within 60 days, with a written deletion record sent to the school.

## 4. Parent or student requests

Student data belongs to the school, so we don't act on a parent's or student's request directly.

1. Log it (no student name in the log).
2. **Within 5 business days,** forward the request to the student's school and tell the parent we have done so.
3. Help the school respond within 30 days: export, correct or delete as the school directs, following sections 3 and the retention policy.
