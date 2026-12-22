# Information Security Program

**Version:** 1.0
**Owner:** Veradic LLC
**Effective:** December 1, 2026

This is Veradic's written information security program, as the amended COPPA Rule (16 CFR 312.8) requires and as the PA/National Data Privacy Agreement (section 5.3) expects. It is summarized publicly on https://veradicai.com/trust#encryption.

---

## 1. Security lead

**Security coordinator:** Nathaniel Jean (co-founder). **Backup:** Ben Zhao (co-founder). The coordinator owns this program, the yearly risk assessment, vendor review and incident response (see `incident-response-policy.md`). Security contact for districts: support@veradicai.com.

## 2. Framework

We align to the NIST Cybersecurity Framework's five functions, at a scale that fits a two-person company: Identify (data inventory and vendors), Protect (the safeguards below), Detect (monitoring), Respond and Recover (the incident response policy and backups).

## 3. Safeguards in place

| Area | Safeguard | Where |
|---|---|---|
| Transport | HTTPS everywhere, TLS 1.2+, HSTS and security headers | `api/middleware/security.py` |
| Storage | Database and photo storage on Railway, encrypted at rest by the provider; photos private, served by links that expire after one hour | `api/core/photo_store.py` |
| Passwords | bcrypt hashes; never logged | `api/core/auth.py` |
| Sessions | Short-lived access tokens; refresh-token rotation with reuse detection | `api/core/auth.py` |
| Sign-in | Rate limits; optional email one-time codes for teachers and admins | `api/routes/auth.py` |
| Authorization | Role checks on every request; teachers limited to their own sections | `api/middleware/auth.py` |
| Staff access | Separate admin accounts; exports, deletions and student-record views logged | `api/core/audit_log.py` |
| Data minimization | No date of birth, ID numbers or location; no analytics in the product; no student identity in error reports or signup emails | `web/src/lib/marketing-paths.ts`, `api/main.py`, `api/routes/auth.py` |
| AI provider | Anthropic processes what we send only to generate responses, keeps it up to 30 days for safety review, and never trains on it | Anthropic's commercial terms |
| Backups | Database backups encrypted, stored in the US by Railway, access-restricted; deleted student data never restored except to recover from a system failure | `retention-policy.md` |
| Public repository | No tool sends data to the public GitHub repository (the debug tool that did was removed in #1099); a new one must carry no student data | — |
| Retention | Written retention policy, enforced in code | `retention-policy.md` |
| Secrets | Held in the hosting provider's secret store; never in client code | |

## 4. Risk assessment and testing

- A written risk assessment at least once a year, and whenever we add a vendor that receives student data or a feature that collects a new kind of student data. The first is due by March 1, 2027.
- Every change goes through code review and CI (tests, type checks, schema drift check) before merging.
- Third-party penetration test: not yet done. Planned before any district-wide rollout.

## 5. Vendors

Before a vendor receives student data, we check its security posture and confirm in writing that it uses the data only to provide its service to us and protects it at least as well as we do. The current list is in `subprocessors.md`. **Open item:** collect each current vendor's data processing agreement (see `docs/legal/compliance.md`, row 18).

## 6. People

Everyone with access to production data signs a confidentiality agreement, uses multifactor authentication on every account that can reach production, and reads this program and the incident response policy when they join and yearly after that.

## 7. Review

The coordinator reviews this program at least once a year and updates it when the safeguards change. Changes are recorded in git.
