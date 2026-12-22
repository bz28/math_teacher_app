import type { Metadata } from "next";
import { SITE_URL } from "@/lib/seo";
import { LegalPage } from "@/components/landing/legal-page";

export const metadata: Metadata = {
  title: "Privacy for Students",
  description:
    "A short, plain explanation for students of what Veradic keeps, who can see it, and how AI is used.",
  alternates: {
    canonical: `${SITE_URL}/student-privacy`,
  },
};

// The student-facing version of the Privacy Policy: short sentences a
// middle- or high-school student can read in two minutes. It must never
// promise more than /privacy does; if the two disagree, /privacy is right.
const sections = [
  {
    id: "what-we-keep",
    title: "What we keep",
    content: `
      <p>Your school uses Veradic for homework. To make it work, we keep your name, your school email, your grade, and the classes you joined.</p>
      <p>We use your email to help you sign in, and to remind you if you turned in homework but didn't finish a step, like checking that we read your work correctly. These reminders never include your grades or your work.</p>
      <p>We also keep the photos of your homework, what Veradic read from them, your grades, your teacher's comments, and your conversations with Veradic about your work.</p>
      <p>When Veradic asks you questions about your homework, we also note things like whether you switched to another tab and how long you took to answer. We never record what you paste, only that you pasted something.</p>
    `,
  },
  {
    id: "who-can-see-it",
    title: "Who can see it",
    content: `
      <p>You can see your own work and grades. Your teachers can see the work of the students in their classes. A few people at Veradic can see it when they need to help your school or fix a problem.</p>
      <p>Other students cannot see your work. We never sell your information, and there are no ads in Veradic.</p>
    `,
  },
  {
    id: "ai",
    title: "How Veradic uses AI",
    content: `
      <p>Veradic uses AI to read your handwriting, suggest a grade, and ask you questions about your work. <strong>Your teacher decides your grade, not the AI.</strong> The AI never decides on its own that you cheated.</p>
      <p>We never use your work to train an AI. The company that runs the AI (Anthropic) uses your work only to answer, keeps it for up to 30 days to check for misuse, and never uses it to train its AI either.</p>
      <p>After 60 days, we may keep a copy of your homework and the AI's answers with your name and the other details we know of that point to you taken out, so we can check that Veradic still grades correctly. Nobody tries to work out whose it was.</p>
    `,
  },
  {
    id: "your-choices",
    title: "If you want something changed or deleted",
    content: `
      <p>Your account belongs to your school. To delete it, choose "Request account deletion" on your account page, and your teacher will decide. If you or your parent want to see your information or fix something that's wrong, ask your teacher or your school. They will ask us, and we will do it.</p>
      <p>You can read the full <a href="/privacy">Privacy Policy</a> for all the details.</p>
    `,
  },
];

export default function StudentPrivacyPage() {
  return <LegalPage title="Privacy for Students" lastUpdated="December 1, 2026" sections={sections} />;
}
