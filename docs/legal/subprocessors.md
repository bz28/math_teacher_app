# Subprocessors

**Version:** 1.1
**Last reviewed:** December 1, 2026

Veradic LLC engages a small number of third-party service providers ("Subprocessors") to operate the platform. This page identifies each Subprocessor, the purpose of the engagement, and the categories of data the Subprocessor may process on Veradic's behalf.

This list is provided to support school district procurement and Data Privacy Agreement (DPA) requirements, including state-specific addenda (e.g., New York Education Law §2-d, California SOPIPA, Illinois SOPPA) that require disclosure of named subprocessors.

---

## Current Subprocessors

| Subprocessor | Purpose | Data categories | Region |
|---|---|---|---|
| **Anthropic, PBC** | AI inference (Claude) for reading handwritten work, grading suggestions, understanding checks, tutoring and problem generation | The content each task needs: homework images and text, conversation context. **Zero data retention agreement**: Anthropic keeps nothing after responding. Never used for training. | United States |
| **Railway Corp.** | Application hosting and managed Postgres database | All Veradic application data, including account information, sessions, assignments, submissions, and audit logs. Encrypted at rest. | United States |
| **Vercel, Inc.** | Web frontend hosting and edge delivery (Next.js application); Web Analytics and Speed Insights on public marketing pages only | Request logs. Analytics run only on marketing pages (`web/src/lib/marketing-paths.ts`), never on pages students or teachers use. No student-generated content. | United States |
| **Resend** | Transactional email delivery (password reset, account notifications, MFA codes) | Recipient email address, email content. | United States |
| **Stripe, Inc.** | Subscription billing for teacher-tier paid plans | Email, name, payment method (Stripe-tokenized; Veradic does not see card numbers). | United States |
| **RevenueCat, Inc.** | Subscription management for mobile app store purchases | The user's Veradic account ID (random; no name or email), including for students using the mobile app, and subscription state. Does not handle student work. | United States |
| **Sentry (Functional Software, Inc.)** | Error monitoring | Stack traces and environment metadata. Request bodies and local variables are never sent (`api/main.py`), so no student work. | United States |

**Not a subprocessor of student data:** GitHub hosts our source code. Its debug workflow may receive only teacher question-bank authoring calls with no student attached; the backend refuses anything else (`api/routes/admin_llm.py`). Google Analytics, if enabled, runs only on public marketing pages.

---

## How Subprocessors Are Selected

Veradic selects subprocessors based on:

- Demonstrated security and compliance posture (independent certifications such as SOC 2 or ISO 27001 where applicable)
- Alignment with U.S. education-sector privacy requirements (FERPA, COPPA)
- Contractual commitments restricting use of customer data
- Operational reliability and support quality

Each subprocessor is bound by its own terms of service that limit use of customer data to providing the contracted service.

---

## Changes to Subprocessors

Veradic gives schools at least 30 days' notice before adding a subprocessor that receives student data, as the Privacy Policy commits, and any longer notice a district's Data Privacy Agreement requires. The most current list of subprocessors is always available at this URL and on request from support@veradicai.com.

---

## Contact

To request additional detail about any subprocessor, request a copy of subprocessor terms applicable to Veradic, or to ask about subprocessor changes:

**Email:** support@veradicai.com
