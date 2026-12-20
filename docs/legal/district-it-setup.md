# District IT setup

**For:** a school's or district's technology team, before teachers and students start using Veradic.
**Last reviewed:** December 19, 2026

District technology teams look at a tool from two sides: how teachers will use it, and whether it will work on the school's equipment and network. This page answers the second. For what data we hold and who processes it, see the [privacy policy](https://veradicai.com/privacy) and [`subprocessors.md`](subprocessors.md).

## What to allow through the filter

Veradic runs in the browser. These are the hosts a teacher's or student's browser talks to while using the product:

| Host | What it is | Needed for |
|---|---|---|
| `veradicai.com`, `www.veradicai.com` | The Veradic web app (hosted on Vercel) | Everything |
| `mathteacherapp-production.up.railway.app` | The Veradic API (hosted on Railway) | Everything: sign-in, homework, grades |
| The photo storage host (Railway Storage Buckets) | Short-lived links to homework photos | Teachers and students seeing uploaded work. ⏳ Confirm the exact hostname from a live photo link before giving this page to a district. |
| `va.vercel-scripts.com`, `www.googletagmanager.com` | Website analytics | Public marketing pages only. Blocking them changes nothing in the product. |
| `cal.com` | Booking a demo | The public demo page only |

Everything is served over HTTPS. Fonts are bundled with the app, so no font host needs to be allowed.

## Email

Veradic sends sign-in emails (password set-up and reset, and the one-time sign-in code for anyone who turns on two-step sign-in) and homework reminders from **`support@veradicai.com`**, through Resend. If school mail filters quarantine outside senders, allow that address, or students and teachers won't receive their codes.

## Sign-in

- **Today:** each person signs in with their school email and a password. Anyone can turn on a one-time emailed code as a second step.
- **Single sign-on:** Microsoft and Clever sign-in are not built yet. They are the next step once a district moves past a pilot.
- Students join a class with a code from their teacher. They can't find or join classes on their own.

## Devices

- Veradic is a web app: it needs a current browser and nothing installed. ⏳ Not yet tested on a district-managed Chromebook.
- Students photograph their handwritten work. On a phone or tablet the upload button opens the rear camera; on a laptop they choose a photo or scan they already have.
- During the short understanding check after a student hands in homework, the page notes when the student leaves the tab and how much text they paste. That uses only the browser's own page events: no extension, install or permission. We haven't tested it alongside classroom-management tools such as GoGuardian or Securly yet. The teacher sees these signals as context; they never mark a student as cheating on their own.

## Who to ask

Questions from a district's technology team go to **support@veradicai.com**.
