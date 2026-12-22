import type { Metadata } from "next";
import { SITE_URL } from "@/lib/seo";
import { LegalPage } from "@/components/landing/legal-page";

export const metadata: Metadata = {
  title: "Privacy Policy",
  description:
    "How Veradic collects, uses, protects and deletes student and teacher data. Your district owns its data, no AI model is trained on student work, and there are no ads.",
  alternates: {
    canonical: `${SITE_URL}/privacy`,
  },
};

const mail = `<a href="mailto:support@veradicai.com" class="text-primary hover:underline">support@veradicai.com</a>`;

// Section order follows the questions a district's privacy review asks (the
// 1EdTech TrustEd Apps rubric): what we collect, who owns it, how AI is
// used, who can see it, who we share it with, advertising, cookies,
// retention, deletion, security. Keep docs/legal/compliance.md in step
// with any change here, and bump TERMS_VERSION (api/core/terms.py) for a
// material one so every user is asked to agree again.
const sections = [
  {
    id: "summary",
    title: "Summary",
    content: `
      <p>Veradic is a homework platform that schools use. Students photograph their handwritten math homework, Veradic helps grade it and checks that the student understands it, and the teacher reviews and approves every grade.</p>
      <p>These are the commitments the rest of this policy explains:</p>
      <ul>
        <li><strong>Your school or district owns its data.</strong> We use it only to provide Veradic to that school.</li>
        <li><strong>No AI model is trained on student data,</strong> neither ours nor our AI provider's. Our AI provider keeps what we send it for at most 30 days, for safety review only.</li>
        <li><strong>We keep only de-identified AI request copies after 60 days,</strong> to check Veradic's accuracy, and we never try to re-identify them.</li>
        <li><strong>There is no advertising,</strong> no selling of data and no profiling of students.</li>
        <li><strong>We say who can see student data:</strong> the student, their teachers, and Veradic staff who support the school.</li>
        <li><strong>A school can export or delete its data,</strong> and we delete it within 60 days of the school's request or the end of its contract.</li>
        <li><strong>If Veradic is ever sold,</strong> the buyer must keep every promise in this policy.</li>
      </ul>
      <p>This policy covers veradicai.com, the Veradic web app and the Veradic mobile app (together, "Veradic"), operated by Veradic LLC ("we" or "us"). Where a school or district has signed a data privacy agreement with us, that agreement controls if it differs from this policy.</p>
    `,
  },
  {
    id: "information-we-collect",
    title: "Information we collect",
    content: `
      <p>We collect only what Veradic needs in order to work. We do not collect dates of birth, government ID numbers, home addresses, photos of people, location beyond the country or region, or any biometric data.</p>
      <p><strong>From students</strong></p>
      <ul>
        <li><strong>Account details:</strong> name, school email address, password (stored only as a one-way hash), grade level, and the classes the student joined with a class code from their teacher.</li>
        <li><strong>Homework:</strong> the photos of handwritten work the student submits, what Veradic reads from those photos, and the student's answers.</li>
        <li><strong>Grades and feedback:</strong> the score Veradic suggests, the teacher's final grade, and the teacher's comments.</li>
        <li><strong>Understanding checks:</strong> after some homework, Veradic asks the student a few questions about their own work in a short chat. We keep that conversation so the teacher can read it.</li>
        <li><strong>Activity during an understanding check:</strong> when the student switches away from the page and for how long, when they paste text and how long the pasted text was (never what it said), how long they took on each answer, and whether they used a phone, tablet or computer. This is shown only to the teacher, as context. It never marks a student as cheating on its own.</li>
        <li><strong>Tutoring and practice:</strong> the practice problems a student works on and their conversations with the step-by-step tutor.</li>
      </ul>
      <p><strong>From teachers</strong></p>
      <ul>
        <li>Name, school email address, school, the courses and classes they run, the materials they upload, the problems they create, and the grades and comments they give.</li>
        <li>If a teacher pays for a plan themselves, the payment processor handles their card details. We never see or store a card number.</li>
      </ul>
      <p><strong>Collected automatically</strong></p>
      <ul>
        <li>Basic technical information our servers need to run and stay secure: IP address, browser or device type, and the time of each request.</li>
      </ul>
    `,
  },
  {
    id: "ownership",
    title: "Who owns the data",
    content: `
      <p>Student data belongs to the student's school or district, which controls it. Veradic acts as a "school official" under the federal Family Educational Rights and Privacy Act (FERPA): we use student records only for the school's educational purposes, under the school's direction, and we do not disclose them to anyone else except as this policy describes.</p>
      <p>Teachers and students keep ownership of the work they create. We hold a limited permission to store and process it only so that we can provide Veradic to their school.</p>
      <p>Because a school's student records belong to the school, a student who joined through their school cannot delete their own account. They can ask for it to be deleted from their account page, and one of their teachers at their school approves or declines the request. A student or parent who wants data corrected, or deleted some other way, should ask the school, and the school will ask us (see section 10).</p>
    `,
  },
  {
    id: "how-we-use-ai",
    title: "How we use AI",
    content: `
      <p>Veradic uses Claude, an AI model made by Anthropic, for these tasks:</p>
      <ul>
        <li>reading a student's handwritten work from its photo;</li>
        <li>suggesting a grade and comments for the teacher to review;</li>
        <li>asking the student questions about their own work in an understanding check;</li>
        <li>guiding a student through a practice problem step by step, without giving them the answer;</li>
        <li>helping teachers write practice problems, which are checked before students see them.</li>
      </ul>
      <p><strong>No AI model is trained on student data.</strong> Student data is never used to train, fine-tune or improve any AI model, including Anthropic's. Anthropic processes what we send it only to generate a response. It keeps that data for up to 30 days for safety review, then deletes it, and it never uses it to train its models. Claude is a general model trained by Anthropic; Veradic and our users' data do not contribute to its training.</p>
      <p><strong>A teacher makes every grading decision.</strong> An AI-suggested grade is never shown to a student until a teacher approves it. An understanding check never marks a student as cheating; it can only point out to the teacher that a conversation is worth a closer look.</p>
      <p>A teacher decides, for each assignment, whether AI grading and understanding checks are used. A district decides whether to use Veradic at all through its agreement with us.</p>
    `,
  },
  {
    id: "how-we-use-information",
    title: "How we use information",
    content: `
      <p>We use the information we collect only to:</p>
      <ul>
        <li>provide Veradic to the school: grading, understanding checks, practice, and the teacher's view of the class;</li>
        <li>keep accounts secure, prevent abuse, and fix problems;</li>
        <li>send account emails such as password resets and sign-in codes;</li>
        <li>remind a student to finish a step on homework they already turned in (for example, checking that we read their work correctly). These reminders contain no grades or student work;</li>
        <li>meet our legal obligations.</li>
      </ul>
      <p>We do not use student data for any other purpose, except for the de-identified copies described next. We never build a profile of a student except what the school's own use of Veradic needs, such as the teacher's view of which problems a student found hard.</p>
      <p><strong>De-identified copies, to check Veradic's accuracy.</strong> We may keep de-identified copies of AI requests and responses to test and improve the accuracy of Veradic's grading and tutoring (for example, checking that a change to Veradic still reads handwriting correctly). De-identified means we remove every link to a student, teacher, class and school, and remove names, email addresses and other identifiers we know of, following U.S. Department of Education and NIST guidance, so that the data cannot reasonably be used to identify anyone. We will never try to re-identify it, never sell or share it outside the service providers listed here, never use it for advertising or profiling, and never use it to train any AI model, ours or anyone else's. When a school's data is deleted, the AI request text that still carries the school (the last 60 days) is deleted too, not de-identified; anything older was already de-identified as described here.</p>
    `,
  },
  {
    id: "who-has-access",
    title: "Who can see student data",
    content: `
      <ul>
        <li><strong>The student</strong> can see their own work, grades and feedback.</li>
        <li><strong>The student's teachers</strong> can see the work, grades, understanding checks and practice of the students enrolled in their own classes, and no one else's.</li>
        <li><strong>The school or district</strong> can ask us for an export of all of its students' data at any time (see section 10).</li>
        <li><strong>Veradic staff</strong> can see student data only to support the school, fix a problem, or keep Veradic secure. Staff access requires a separate administrator account with its own sign-in, and staff actions that export or delete data, and staff views of individual student records and of students' AI requests in our admin tools, are recorded in an audit log.</li>
        <li><strong>The service providers in section 7</strong> process data only to run Veradic for us.</li>
      </ul>
      <p>Other students, other schools and the public cannot see a student's data. We will only disclose student data to anyone else if the law requires it, for example under a court order, and in that case we will tell the school first unless the law forbids it.</p>
    `,
  },
  {
    id: "service-providers",
    title: "Service providers we share data with",
    content: `
      <p>We use a small number of companies to run Veradic. Each one may use the data only to provide its service to us, under its agreement with us. Our servers, database, backups and homework photos are in the United States, and Railway, Vercel, Resend, Sentry and RevenueCat process data in the United States. Apple and Google handle an in-app purchase under the user's own App Store or Google Play account and terms.</p>
      <table>
        <thead><tr><th>Provider</th><th>What it does for us</th><th>What it receives</th></tr></thead>
        <tbody>
          <tr><td>Anthropic</td><td>The AI model (Claude)</td><td>Homework photos and text, and the conversations needed for each task. Kept up to 30 days for safety review; never used for training.</td></tr>
          <tr><td>Railway (photo storage through its provider, Tigris Data)</td><td>Hosts our servers, database and homework photo storage (photos are stored in US East, Virginia)</td><td>All Veradic data, encrypted in transit and at rest.</td></tr>
          <tr><td>Vercel</td><td>Hosts our website</td><td>Web requests. Its visitor analytics run only on our public marketing pages, never on pages that students or teachers use.</td></tr>
          <tr><td>Resend</td><td>Sends account emails and homework reminders</td><td>The recipient's email address and the email's content.</td></tr>
          <tr><td>Sentry</td><td>Tells us when something breaks</td><td>Error reports with technical details only. They never include request contents or student work.</td></tr>
          <tr><td>RevenueCat</td><td>Subscriptions for individual plans, in the mobile app and on our website</td><td>The user's Veradic account ID (a random identifier, with no name or email) and subscription status. For a plan bought on our website, also the email address on the user's Veradic account, which we pass to its checkout, and the payment details entered there. Never student work, and never anything about an account that belongs to a school: those accounts are not sent to RevenueCat at all.</td></tr>
          <tr><td>Apple and Google</td><td>In-app purchases in the mobile app</td><td>The purchase, made through the user's own App Store or Google Play account. We receive only whether it succeeded.</td></tr>
        </tbody>
      </table>
      <p>We will tell schools at least 30 days before we add a new provider that receives student data. Schools can subscribe to these notices by emailing ${mail}. A school may object within 30 days; if we can't resolve the objection, the school may end its agreement and have its data deleted. The current list is always on this page and in our <a href="/trust#service-providers" class="text-primary hover:underline">Trust &amp; Security</a> page.</p>
    `,
  },
  {
    id: "advertising",
    title: "Advertising and selling data",
    content: `
      <p>Veradic shows no advertising of any kind. We never sell or rent personal information, never use student data to target advertising, and never let anyone else track students for advertising. There are no advertising tools anywhere in Veradic, and we never use student data to recommend products to students.</p>
    `,
  },
  {
    id: "cookies",
    title: "Cookies and similar technology",
    content: `
      <p>Inside the Veradic app we use only what is needed to keep you signed in and the app working. We store your sign-in session in your browser or on your device. We do not use advertising or tracking cookies in the app.</p>
      <p>On our public marketing pages only (such as the home page and this page), we use Vercel Web Analytics and Speed Insights, which do not use cookies, to count visits and measure page speed. We use no other analytics anywhere.</p>
    `,
  },
  {
    id: "retention",
    title: "How long we keep data, and how to export or delete it",
    content: `
      <table>
        <thead><tr><th>Data</th><th>How long we keep it</th></tr></thead>
        <tbody>
          <tr><td>Student and teacher accounts, homework, photos, grades, comments, understanding checks and practice</td><td>While the school uses Veradic, so teachers keep their gradebook for the year. Deleted within 60 days of the school's request or the end of its contract.</td></tr>
          <tr><td>Our internal log of AI requests (used to fix problems, track costs and check accuracy)</td><td>De-identified after 60 days: every link to a student, teacher, class and school is removed, along with names, email addresses and phone numbers in the text. The de-identified copies may be kept to check Veradic's accuracy (section 5). Before that, each day's cost is added to a daily total that names no student, so we can still track costs. A school can ask for its log text to be deleted outright after a shorter period, and text that still carries the school is deleted when the school's data is deleted.</td></tr>
          <tr><td>The instructions Veradic sends the AI with each request (which can include a teacher's rubric notes)</td><td>De-identified the same way as the requests once every request that used them has been (no later than 60 days after their last use): names, email addresses and phone numbers are removed, and the instructions are kept to check Veradic's accuracy.</td></tr>
          <tr><td>A teacher's account, if the teacher deletes it</td><td>Deleted immediately, along with their tutoring conversations. Their AI request log is unlinked from them and their name and email are removed from it at the same time; the rest of the de-identification in section 5 follows within 60 days, and it may then be kept in that form.</td></tr>
          <tr><td>A student's account, when their teacher approves their request, or the school asks us</td><td>Deleted immediately, with their homework, photos, grades, understanding checks and tutoring conversations in every class. Their AI request log is unlinked from them and their name and email are removed from it at the same time; the rest of the de-identification in section 5 follows within 60 days, and it may then be kept in that form.</td></tr>
          <tr><td>Database backups</td><td>Encrypted, stored in the United States by our hosting provider, and open only to the staff who run Veradic. Data deleted from the live system can remain in a backup until that backup is deleted. We never restore deleted student data from a backup except to recover from a system failure, and if we ever do, we delete it again.</td></tr>
        </tbody>
      </table>
      <p>We never keep student data longer than the school's educational purpose needs. This section is our written data retention policy: the table above says how long we keep each kind of data, and the paragraphs below say how a school exports or deletes it. We review it at least once a year.</p>
      <p><strong>Exporting data.</strong> A school can ask us for a complete copy of its students' data, or one student's data, at any time, and we will provide it within 30 days. A parent or eligible student who wants to see or correct their data should ask the school, which can ask us. If a parent contacts us directly, we forward the request to the school within 5 business days and help the school respond within 30 days.</p>
      <p><strong>Deleting data.</strong> A school can ask us to delete one student or all of its data, and we will do so within 60 days and send the school a written record of what was deleted, with written certification of the deletion on request. When a school's contract ends, we delete its data within 60 days unless the school asks us to return it first.</p>
      <p>To make any of these requests, email ${mail}.</p>
    `,
  },
  {
    id: "security",
    title: "How we protect data",
    content: `
      <ul>
        <li>All data is encrypted in transit (HTTPS with TLS 1.2 or higher, enforced with HSTS) and at rest by our hosting provider.</li>
        <li>Passwords are stored only as one-way bcrypt hashes. Teachers and administrators can turn on a second sign-in step using a one-time code sent by email.</li>
        <li>Every request is checked so that each person sees only what their role allows (see section 6).</li>
        <li>Homework photos are stored privately and shown only through links that expire after one hour.</li>
        <li>We follow a written information security program, with a named security lead, a risk assessment at least once a year, and staff confidentiality obligations.</li>
      </ul>
      <p><strong>If something goes wrong.</strong> If we confirm a security breach that affects a school's data, we will tell the school within 72 hours of confirming it (or sooner where state law or the school's agreement requires, including within 7 calendar days of discovery under New York Education Law 2-d), describing what happened, what data was involved and what we are doing about it, so that the school can meet its own duties to notify families. Where Pennsylvania's Breach of Personal Information Notification Act applies to us directly, we will also notify the Attorney General when required.</p>
    `,
  },
  {
    id: "childrens-privacy",
    title: "Children under 13",
    content: `
      <p>Veradic is used by schools. When a school uses Veradic with students under 13, the school gives consent on the parents' behalf for educational use, as the Children's Online Privacy Protection Act (COPPA) allows. We use data from those students only for the school's educational purposes and for no commercial purpose.</p>
      <p>We give schools the information about our data practices that COPPA requires, and a school can review, export or delete a student's data, or stop further collection, at any time (see section 10). Parents can ask their school to do any of these things. We do not ask the school to take on our own COPPA responsibilities. Before a class's first student can join, the teacher confirms in Veradic that their school has authorized them to use it with students, and we keep a record of that confirmation.</p>
      <p>If you believe we have collected information from a child under 13 without the right consent, email ${mail} and we will look into it and delete it if necessary.</p>
    `,
  },
  {
    id: "laws",
    title: "Laws we follow",
    content: `
      <ul>
        <li><strong>FERPA:</strong> we act as a school official under the school's direction (section 3).</li>
        <li><strong>COPPA:</strong> school consent for students under 13 (section 12).</li>
        <li><strong>PPRA:</strong> the understanding check asks only about the student's own math work, never about beliefs, family, income or other protected topics.</li>
      </ul>
      <p><strong>State laws.</strong></p>
      <ul>
        <li><strong>Pennsylvania:</strong> on request, we sign the Student Data Privacy Consortium's National Data Privacy Agreement with the Pennsylvania addendum (Exhibit E).</li>
        <li><strong>New York:</strong> Education Law 2-d, with the district's Parents' Bill of Rights and supplemental information attached, and alignment with the NIST Cybersecurity Framework.</li>
        <li><strong>California:</strong> SOPIPA and Education Code 49073.1; pupil records stay the district's property.</li>
        <li><strong>Illinois:</strong> SOPPA, with breach notice within 30 days and our subcontractor list published on this page.</li>
      </ul>
    `,
  },
  {
    id: "change-of-control",
    title: "If Veradic is sold or merges",
    content: `
      <p>Before any merger, acquisition or sale of assets closes, the company receiving student data must agree in writing to assume this policy and every school's data privacy agreement. We will notify each school in writing at least 30 days before closing where the law allows, and no later than 30 days after. Any school may have its data deleted instead of transferred. Student data will never be sold as a separate asset, including in a bankruptcy.</p>
    `,
  },
  {
    id: "changes",
    title: "Changes to this policy",
    content: `
      <p>We will not make a material change to how we handle student data without telling schools at least 30 days in advance. When this policy or our Terms change materially, every user is asked to agree to the new version the next time they sign in. The date at the top of this page shows when it last changed.</p>
    `,
  },
  {
    id: "contact",
    title: "Contact us",
    content: `
      <p>For any question about privacy or a data request, email ${mail}. Veradic LLC, a Wyoming limited liability company, United States.</p>
    `,
  },
];

export default function PrivacyPage() {
  return <LegalPage title="Privacy Policy" lastUpdated="December 1, 2026" sections={sections} />;
}
