# Data Retention Policy

**Version:** 1.0
**Owner:** Veradic LLC
**Effective:** December 1, 2026

This is Veradic's written data retention policy, as the amended COPPA Rule (16 CFR 312.10) requires and as Pennsylvania and National Data Privacy Agreements expect. It is published in full in the Privacy Policy's retention section (https://veradicai.com/privacy#retention); this file is its source with the code references.

---

## 1. Principle

We keep student data only as long as the school's educational purpose needs it, and never indefinitely. Data a teacher uses or gives students is never deleted on a timer: a teacher must be able to rely on their gradebook for the whole school year. It is deleted when the school asks, or when the school's contract ends.

## 2. Schedule

| Data | Purpose | Retention | How it ends | Code |
|---|---|---|---|---|
| Student and teacher accounts | Sign-in, roster | While the school is a customer | School-wide erase, admin delete of one user, or a teacher approving a student's deletion request, within 60 days of the request or contract end | `api/core/school_data.py`, `api/routes/admin_users.py`, `api/routes/deletion_requests.py` |
| Homework photos, what Veradic read from them, answers | Grading | Same as accounts | Deleted with the submission; photos removed from storage after the database delete commits | `api/core/photo_store.py` |
| Grades, teacher comments, rubric breakdowns | The teacher's gradebook | Same as accounts | Same as above | |
| Understanding-check conversations and activity signals | Teacher review | Same as accounts | Same as above | |
| Tutoring and practice sessions | Student practice, teacher insight | Same as accounts | Deleted with the account (`erase_user_content`) | `api/core/deidentify.py` |
| Internal AI call log (`llm_calls` text) | Debugging, cost accounting, checking accuracy (evals) | De-identified 60 days after the call to the NDPA 4.5 / NIST bar: every link to a student, teacher, class or school cleared (user, session, submission, school, generation job, ids in `call_metadata`), and names of everyone in the school, emails and phone numbers replaced in the text. The de-identified text may be kept for evals; never re-identified, shared or used for training. A school that opted in has its text deleted after its window, and no later than 60 days | Daily job; text deleted at school erase | `api/core/ai_log_retention.py` |
| AI call cost rows (model, tokens, cost) | Spend reporting | Kept, linked to no student | Not student data once de-identified | |
| Daily AI cost rollup (`llm_cost_daily`) | Spend charts past 60 days | Kept; per day, school, teacher, call type and model, with no student column | Filled by the daily job before the strip; a deleted teacher's link is cleared | `api/core/llm_cost_rollup.py` |
| Teacher problem reports and earlier homework attempts (retakes, reopens) | Product support; the teacher's history | Same as accounts | Deleted at school erase; attempts also with their submission | `api/core/school_data.py` |
| Stored system prompts (`llm_payloads`) | Debugging, evals | Kept; once every call that used one is de-identified (no later than 60 days after its last use) it gets the same scrub (names, course and school names, emails, phones) and is stamped, never scrubbed again. They can carry a teacher's rubric notes | De-identified by the daily job; a template with no names is unchanged | `api/core/deidentify.py` (`deidentify_system_prompts`) |
| Audit and activity logs | Accountability | Kept; they identify staff actions, not student content | | `api/core/audit_log.py` |
| Database backups | Disaster recovery | Until the backup is deleted; no fixed window is promised. Backups are encrypted, stored in the US by Railway, and access-restricted. <!-- TODO: once Railway Pro scheduled backups are on, this becomes 30 days; update this row, the Privacy Policy retention table and the trust page together. --> | Data deleted from the live system can remain in a backup until that backup is deleted. Deleted student data is never restored except to recover from a system failure, after which it is deleted again | |
| Error reports (Sentry) | Fixing failures | The provider's retention window | Contain no request bodies or student work | `api/main.py` |

## 3. Requests

- **Export:** a school's or one student's data, delivered within 30 days (`GET /admin/schools/{id}/export`).
- **Deletion:** within 60 days of a school's request, with a written deletion record (`POST /admin/schools/{id}/erase`, or admin user delete).
- **Students in a school** cannot delete their own accounts (`DELETE /auth/account` refuses a student with a school). Their records belong to the school, so they request deletion in the app and one of their teachers approves or declines (`api/routes/deletion_requests.py`), or the school asks us. A student with no school can delete their own account.
- **Parents** who contact Veradic directly: we forward the request to their school within 5 business days and help the school respond within 30 days.

## 4. Review

This policy is reviewed at least once a year, and whenever a change to the code changes what we keep or for how long. Any change that shortens a public commitment needs 30 days' notice to schools (Privacy Policy section 15).
