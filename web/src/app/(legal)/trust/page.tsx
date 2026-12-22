import type { Metadata } from "next";
import { SITE_URL } from "@/lib/seo";
import { LegalPage } from "@/components/landing/legal-page";

export const metadata: Metadata = {
  title: "Trust & Security",
  description:
    "How Veradic protects student data: no AI training on student work, no ads, a clear list of who can see data, deletion within 60 days, and an acquisition clause. Written for district privacy reviews.",
  alternates: {
    canonical: `${SITE_URL}/trust`,
  },
};

const mail = `<a href="mailto:support@veradicai.com" class="text-primary hover:underline">support@veradicai.com</a>`;

// The page a district's technology office reads before approving Veradic.
// It summarizes /privacy and must never promise more than /privacy does.
// Each commitment maps to a row in docs/legal/compliance.md.
const sections = [
  {
    id: "data-handling",
    title: "Our commitments",
    content: `
      <ul>
        <li><strong>No AI is trained on student data.</strong> We never train, fine-tune or improve any AI model with student work, conversations or grades. Our AI provider, Anthropic, never trains its models on what we send it, and keeps it for up to 30 days for safety review only.</li>
        <li><strong>No advertising.</strong> There are no ads in Veradic, no ad tracking, no selling of data and no profiling of students.</li>
        <li><strong>A clear list of who can see student data:</strong> the student, their own teachers, and Veradic staff who support the school (see below).</li>
        <li><strong>If Veradic is sold, the buyer keeps these promises.</strong> Any company that acquires Veradic or its student data must honor our Privacy Policy and each school's agreement, or stronger protections. The buyer must agree in writing first, schools are told in writing at least 30 days before closing where the law allows, and any school can have its data deleted instead.</li>
        <li><strong>Your district owns its data.</strong> We export it on request and delete it within 60 days of a request or the end of a contract, with a written record of what was deleted.</li>
        <li><strong>A teacher makes every grading decision.</strong> No AI grade reaches a student without a teacher's approval, and the understanding check never marks a student as cheating on its own.</li>
      </ul>
    `,
  },
  {
    id: "ai",
    title: "How AI is used",
    content: `
      <p>Veradic uses Claude, made by Anthropic, to read handwritten work from a photo, suggest a grade and comments for the teacher to review, ask the student a few questions about their own work, guide practice step by step without giving answers, and help teachers write practice problems, which are checked before students see them.</p>
      <p>A teacher chooses, for each assignment, whether AI grading and understanding checks are used. We send Anthropic only what each task needs. Anthropic processes it only to generate a response, keeps it for up to 30 days for safety review, and never uses it to train its models.</p>
    `,
  },
  {
    id: "access-control",
    title: "Who can see student data",
    content: `
      <ul>
        <li><strong>Students</strong> see only their own work, grades and feedback.</li>
        <li><strong>Teachers</strong> see only the students enrolled in their own classes. Every request is checked against the user's role, and a request for anyone else's data is refused.</li>
        <li><strong>Veradic staff</strong> see student data only to support the school, fix a problem or keep Veradic secure, through separate administrator accounts. Staff exports and deletions, and views of individual student records in our admin tools, are recorded in an audit log.</li>
        <li><strong>Service providers</strong> process data only to run Veradic for us (below).</li>
      </ul>
    `,
  },
  {
    id: "service-providers",
    title: "Service providers",
    content: `
      <table>
        <thead><tr><th>Provider</th><th>Purpose</th><th>Student data it receives</th></tr></thead>
        <tbody>
          <tr><td>Anthropic</td><td>AI model (Claude)</td><td>The content each AI task needs. Kept up to 30 days for safety review; never used for training.</td></tr>
          <tr><td>Railway (photos via Tigris Data)</td><td>Servers, database, photo storage (photos in US East, Virginia)</td><td>All Veradic data, encrypted in transit and at rest.</td></tr>
          <tr><td>Vercel</td><td>Website hosting</td><td>Web requests only. Its analytics run only on public marketing pages.</td></tr>
          <tr><td>Resend</td><td>Account emails and homework reminders</td><td>Email address and message.</td></tr>
          <tr><td>Sentry</td><td>Error alerts</td><td>Technical error details only, never request contents or student work.</td></tr>
          <tr><td>RevenueCat</td><td>Individual-plan subscriptions, mobile app and website</td><td>A random account ID and subscription status; for a website purchase, the account email we pass to its checkout and the payment details entered there. Never student work.</td></tr>
          <tr><td>Apple and Google</td><td>In-app purchases in the mobile app</td><td>The purchase, through the user's own store account.</td></tr>
        </tbody>
      </table>
      <p>Our servers, database, backups and homework photos are in the United States, and Railway, Vercel, Resend, Sentry and RevenueCat process data in the United States. Apple and Google handle in-app purchases under the user's own store account. We give schools at least 30 days' notice before adding a provider that receives student data; a school can subscribe to these notices and object, as the <a href="/privacy#service-providers" class="text-primary hover:underline">Privacy Policy</a> describes. Accounts that belong to a school are never sent to RevenueCat.</p>
    `,
  },
  {
    id: "retention",
    title: "Retention and deletion",
    content: `
      <ul>
        <li><strong>Coursework, grades, comments, conversations and photos</strong> are kept while the school uses Veradic, and deleted within 60 days of the school's request or the end of its contract.</li>
        <li><strong>Our internal AI request log</strong> is de-identified after 60 days: every link to a student, teacher, class and school is removed, along with names, emails and phone numbers. We may keep the de-identified copies to check Veradic's accuracy, never try to re-identify them, and never use them to train any AI. A school can ask for its log text to be deleted outright after a shorter period, and text that still carries the school is deleted when the school's data is.</li>
        <li><strong>Database backups</strong> are encrypted, stored in the United States by our hosting provider, and access-restricted. Data deleted from the live system can remain in a backup until that backup is deleted, and we never restore deleted student data except to recover from a system failure.</li>
        <li><strong>Exports:</strong> a school can request all of its students' data, or one student's, and receives it within 30 days.</li>
        <li><strong>Student accounts created through a school</strong> belong to the school. A student can request deletion in the app, and one of their teachers approves or declines it; the school can also ask us directly.</li>
      </ul>
      <p>Details are in the <a href="/privacy#retention" class="text-primary hover:underline">Privacy Policy</a>.</p>
    `,
  },
  {
    id: "encryption",
    title: "Security",
    content: `
      <ul>
        <li>Encryption in transit (HTTPS, TLS 1.2+, HSTS) and at rest.</li>
        <li>Passwords stored only as bcrypt hashes; short-lived access tokens; rate limits on sign-in attempts; optional email sign-in codes for teachers and administrators.</li>
        <li>Role-based access checks on every request.</li>
        <li>Homework photos stored privately and served only through links that expire after one hour.</li>
        <li>Security headers, strict input validation, parameterized database queries, and upload checks that inspect file contents.</li>
        <li>A written information security program with a named security lead and a yearly risk assessment.</li>
      </ul>
    `,
  },
  {
    id: "incident-response",
    title: "If there is a security incident",
    content: `
      <p>If we confirm a security breach affecting a school's data, we notify the school within <strong>72 hours</strong> of confirming it (sooner where state law or the school's agreement requires, such as 7 days under New York Education Law 2-d), with what happened, what data was involved and what we are doing about it, so that the school can meet its own duties to notify families. Our written incident response plan is available on request.</p>
    `,
  },
  {
    id: "compliance",
    title: "Laws and agreements",
    content: `
      <ul>
        <li><strong>FERPA:</strong> we act as a school official under the district's direction.</li>
        <li><strong>COPPA:</strong> for students under 13, the school consents on parents' behalf for educational use only.</li>
        <li><strong>PPRA:</strong> the understanding check asks only about the student's math work.</li>
        <li><strong>Data privacy agreements:</strong> on request, we sign the Student Data Privacy Consortium's National Data Privacy Agreement and its state addenda, including Pennsylvania's Exhibit E. We also work through New York Education Law 2-d, California SOPIPA, Illinois SOPPA and any other addendum your district sends us.</li>
        <li><strong>Pennsylvania:</strong> we support schools' duties under the Breach of Personal Information Notification Act.</li>
      </ul>
    `,
  },
  {
    id: "faq",
    title: "Questions districts ask",
    content: `
      <p><strong>Is student data used to train AI?</strong> No. Not by us, and not by Anthropic, which keeps it for up to 30 days for safety review only.</p>
      <p><strong>Which AI model do you use?</strong> Claude, from Anthropic, through Anthropic's commercial service.</p>
      <p><strong>Does the AI decide grades?</strong> No. It suggests a grade; a teacher approves every grade before a student sees it.</p>
      <p><strong>Does the AI accuse students of cheating?</strong> No. The understanding check can point out a conversation worth a closer look. The teacher decides what it means.</p>
      <p><strong>Can students chat freely with the AI?</strong> No. Students only talk to Veradic about their own assigned problems.</p>
      <p><strong>Are there ads or trackers?</strong> No ads anywhere, and no analytics on any page students or teachers use.</p>
      <p><strong>Where is data stored?</strong> In the United States: our servers, database and backups with Railway, and homework photos in US East (Virginia).</p>
      <p><strong>Can we get our data back, or have it deleted?</strong> Yes. Exports within 30 days, deletion within 60 days, with a written record.</p>
      <p><strong>Do you support single sign-on?</strong> Students join with a six-character class code from their teacher, and email sign-in works for a pilot. Sign-in with Microsoft and Clever is on our roadmap.</p>
    `,
  },
  {
    id: "documents",
    title: "Documents for your review",
    content: `
      <p>Our written data retention policy is published in the <a href="/privacy#retention" class="text-primary hover:underline">Privacy Policy</a>. Email ${mail} for any of these:</p>
      <ul>
        <li>The SDPC National Data Privacy Agreement with your state's addendum (including Pennsylvania's Exhibit E), signed on request</li>
        <li>Information security program summary</li>
        <li>Incident response plan</li>
        <li>Accessibility statement and VPAT</li>
        <li>Answers to your security questionnaire</li>
      </ul>
      <p>To report a security vulnerability, email ${mail}. We acknowledge reports within 5 business days. Please give us a reasonable chance to fix an issue before disclosing it publicly.</p>
    `,
  },
];

export default function TrustPage() {
  return <LegalPage title="Trust & Security" lastUpdated="December 1, 2026" sections={sections} />;
}
