import type { Metadata } from "next";
import { SITE_URL } from "@/lib/seo";
import { LegalPage } from "@/components/landing/legal-page";

export const metadata: Metadata = {
  title: "Terms of Service",
  description:
    "Read the Veradic AI Terms of Service. By using Veradic AI, you agree to these terms governing your use of our AI tutoring platform.",
  alternates: {
    canonical: `${SITE_URL}/terms`,
  },
};

const sections = [
  {
    id: "acceptance",
    title: "Acceptance of Terms",
    content: `
      <p>By accessing or using Veradic AI, operated by Veradic LLC, a Wyoming limited liability company ("Veradic," "we," "us," or "our"), including our website at veradicai.com, mobile applications, and related services (collectively, the "Service"), you agree to be bound by these Terms of Service ("Terms").</p>
      <p>If you do not agree to these Terms, you may not use Veradic. If you are using Veradic on behalf of a school or organization, you represent that you have authority to bind that organization to these Terms.</p>
    `,
  },
  {
    id: "description",
    title: "Description of Veradic",
    content: `
      <p>Veradic is a homework platform for schools. Students photograph their handwritten homework; Veradic reads it, suggests a grade for the teacher to review, asks the student a few questions to check their understanding, and offers step-by-step practice. Teachers approve every grade before a student sees it.</p>
      <p>Veradic is a supplementary learning tool designed to support education. Veradic does not provide professional educational, academic, or tutoring advice. The Service is for informational and supplementary purposes only. Veradic does not guarantee specific academic outcomes, grades, or test scores.</p>
    `,
  },
  {
    id: "schools",
    title: "Schools, Districts and Student Data",
    content: `
      <p><strong>A district's agreement comes first.</strong> When a school or district signs a data privacy agreement or other written agreement with Veradic, that agreement controls wherever it differs from these Terms or our <a href="/privacy" class="text-primary hover:underline">Privacy Policy</a>.</p>
      <p><strong>Student data belongs to the school.</strong> Veradic handles student data as a school official under the school's direction, uses it only to provide Veradic to that school, and never uses it to train AI models, to advertise, or for any other commercial purpose; only de-identified copies of AI requests, which identify no one, are kept to check Veradic's accuracy. The <a href="/privacy" class="text-primary hover:underline">Privacy Policy</a> explains this in full.</p>
      <p><strong>Teachers need their school's permission.</strong> A teacher may add students to Veradic only with the authorization of their school or district, and confirms that authorization in Veradic before their first student joins.</p>
      <p><strong>Disputes, for schools and students.</strong> If you use Veradic through a school, the school's agreement with us governs disputes, and the "Indemnification" and "Dispute Resolution and Arbitration" sections below do not apply to you or to students. Where the school has no written agreement with us, disputes go to the courts named in "Governing Law".</p>
      <p><strong>Ending a school's access.</strong> Veradic will give a school at least 30 days' written notice, and the chance to export its data, before ending its access or the accounts of its teachers and students, except to stop abuse or a security threat.</p>
      <p><strong>Students under 13.</strong> A school that uses Veradic with students under 13 consents on their parents' behalf for educational use, as COPPA allows. Veradic remains responsible for its own obligations under COPPA; these Terms do not shift them to the school.</p>
      <p><strong>Student accounts.</strong> A student account created through a school belongs to that school. Such a student cannot delete their own account. They may request deletion in the app, which one of their teachers approves or declines, or the school may ask Veradic to delete it, and Veradic does so within 60 days.</p>
      <p><strong>If Veradic is sold.</strong> Any company that acquires Veradic or its student data must keep the commitments in the Privacy Policy and in each school's agreement, as described in the Privacy Policy.</p>
    `,
  },
  {
    id: "accounts",
    title: "Accounts and Registration",
    content: `
      <p>To use most features of Veradic, you must create an account. When registering for Veradic, you agree to:</p>
      <ul>
        <li>Provide accurate and complete information</li>
        <li>Keep your Veradic password secure and confidential</li>
        <li>Notify Veradic immediately if you suspect unauthorized access to your account</li>
        <li>Accept responsibility for all activity that occurs under your Veradic account</li>
      </ul>
      <p>Veradic may suspend or terminate an account that violates these Terms. For an account that belongs to a school, the notice and export described in "Schools, Districts and Student Data" apply, except to stop abuse or a security threat.</p>
    `,
  },
  {
    id: "acceptable-use",
    title: "Acceptable Use",
    content: `
      <p>When using Veradic, you agree not to:</p>
      <ul>
        <li>Use Veradic to cheat on graded assignments, exams, or tests where AI assistance is prohibited</li>
        <li>Submit content that is illegal, harmful, threatening, abusive, or otherwise objectionable to Veradic</li>
        <li>Submit personally identifiable information about other individuals (students, employees, parents) beyond what is necessary to use the Service</li>
        <li>Submit photographs of identifiable people, school buildings or facilities, or recordings of school activities</li>
        <li>Attempt to reverse-engineer, decompile, or extract the underlying algorithms or models of Veradic</li>
        <li>Use automated tools, bots, or scrapers to access Veradic</li>
        <li>Interfere with or disrupt the Veradic Service or its infrastructure</li>
        <li>Impersonate another person or entity when using Veradic</li>
        <li>Share your account credentials with any other person, or use another person's account</li>
        <li>Use Veradic for any commercial purpose without written permission from Veradic</li>
      </ul>
      <p>Veradic is designed to help you <strong>learn</strong>, not to do your work for you. Veradic intentionally hides final answers and guides you through problems step by step to promote genuine understanding.</p>
      <p><strong>School device and screen-time policies.</strong> When using Veradic on school-issued devices or during school hours, you agree to comply with your school's device-use, screen-time, and "off and away" policies. Veradic is delivered through standard web browsers and supports school-administered access controls; Veradic does not override or bypass district-managed device policies.</p>
    `,
  },
  {
    id: "subscriptions",
    title: "Subscriptions and Payments",
    content: `
      <p>Veradic offers both free and paid subscription plans. The free tier of Veradic includes a limited number of daily sessions and photo scans.</p>
      <p><strong>Paid Plans and Auto-Renewal</strong></p>
      <p>Veradic paid subscriptions are billed through the applicable app store or our website. By subscribing, you agree to the pricing and billing terms presented at the time of purchase. <strong>Paid subscriptions automatically renew unless canceled at least 24 hours before the end of the current billing period.</strong> You will be charged the applicable subscription fee at the start of each renewal period.</p>
      <p><strong>Cancellation</strong></p>
      <p>You may cancel your Veradic subscription at any time through your device's subscription management settings or the Veradic account settings. Cancellation takes effect at the end of the current billing period. Veradic does not provide refunds for partial billing periods unless required by applicable law.</p>
      <p><strong>Price Changes</strong></p>
      <p>Veradic reserves the right to change subscription pricing at any time. We will make reasonable efforts to provide notice before any price change takes effect. Your continued subscription after a price change constitutes acceptance of the new pricing.</p>
    `,
  },
  {
    id: "intellectual-property",
    title: "Intellectual Property",
    content: `
      <p><strong>Veradic's Property</strong></p>
      <p>The Veradic Service, including its design, code, features, content, and branding, is owned by Veradic and protected by intellectual property laws. You may not copy, modify, distribute, or create derivative works from Veradic without written permission.</p>
      <p><strong>Your Content</strong></p>
      <p>You keep ownership of the content you submit to Veradic (photos, problems, handwritten work, answers and conversations). You give Veradic a non-exclusive, royalty-free permission to store, process and display that content only as needed to provide Veradic to you and your school. This permission ends when the content is deleted, except for the de-identified copies of AI requests described in our Privacy Policy, which no longer identify anyone. Veradic does not use your content to train AI models, does not sell it, and does not claim ownership of it.</p>
      <p><strong>Teacher-uploaded materials.</strong> If you are a teacher who uploads curriculum materials, problem sets, or other instructional content to Veradic, you represent that you have the rights necessary to do so under applicable copyright and fair-use principles. Veradic uses teacher-uploaded materials solely to provide the Service to you and your students; we do not redistribute teacher-uploaded materials to other accounts or use them to train AI models.</p>
      <p><strong>AI-generated content.</strong> Content generated by Veradic's AI may contain elements similar to existing copyrighted works. You should treat AI-generated content as a starting point and confirm against authoritative sources before redistributing it. See the AI-Generated Content section below for further detail.</p>
    `,
  },
  {
    id: "ai-content",
    title: "AI-Generated Content",
    content: `
      <p>Veradic uses artificial intelligence to generate tutoring responses, step-by-step solutions, practice problems, and other educational content. You acknowledge and agree that:</p>
      <ul>
        <li>AI-generated content may contain errors, inaccuracies, or incomplete information</li>
        <li>You are solely responsible for verifying any information provided by Veradic before relying on it</li>
        <li>Veradic does not guarantee the accuracy, completeness, or suitability of AI-generated content for any particular purpose</li>
        <li>AI-generated content does not constitute professional educational advice</li>
      </ul>
      <p>Veradic is not liable for any decisions, actions, or outcomes based on AI-generated content provided through the Service.</p>
    `,
  },
  {
    id: "disclaimers",
    title: "Disclaimers",
    content: `
      <p><strong>THE VERADIC SERVICE IS PROVIDED "AS IS" AND "AS AVAILABLE" WITHOUT WARRANTIES OF ANY KIND, EITHER EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO IMPLIED WARRANTIES OF MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE, AND NON-INFRINGEMENT.</strong></p>
      <p>Veradic does not warrant that:</p>
      <ul>
        <li>The Service will be uninterrupted, timely, error-free, or secure</li>
        <li>The results obtained from using the Service will be accurate or reliable</li>
        <li>The Service will meet your specific requirements or expectations</li>
        <li>Any errors in the Service will be corrected</li>
      </ul>
      <p>Your use of Veradic is at your sole risk. Veradic is a supplementary learning tool and should not be used as a substitute for professional instruction.</p>
    `,
  },
  {
    id: "limitation-of-liability",
    title: "Limitation of Liability",
    content: `
      <p><strong>TO THE MAXIMUM EXTENT PERMITTED BY APPLICABLE LAW, VERADIC SHALL NOT BE LIABLE FOR ANY INDIRECT, INCIDENTAL, SPECIAL, CONSEQUENTIAL, OR PUNITIVE DAMAGES ARISING FROM YOUR USE OF OR INABILITY TO USE VERADIC, INCLUDING BUT NOT LIMITED TO LOSS OF DATA, LOSS OF PROFITS, ACADEMIC OUTCOMES, OR ANY OTHER INTANGIBLE LOSSES.</strong></p>
      <p>Veradic's total aggregate liability to you for any and all claims arising from these Terms or the Service shall not exceed the greater of (a) the amount you have paid to Veradic in the 12 months preceding the claim, or (b) one hundred dollars ($100).</p>
      <p>Some jurisdictions do not allow the exclusion or limitation of certain damages, so some of the above limitations may not apply to you. In such jurisdictions, Veradic's liability shall be limited to the maximum extent permitted by law.</p>
    `,
  },
  {
    id: "indemnification",
    title: "Indemnification",
    content: `
      <p>This section does not apply to students or to anyone using Veradic through a school (see "Schools, Districts and Student Data").</p>
      <p>You agree to indemnify, defend, and hold harmless Veradic, its officers, directors, employees, agents, and affiliates from and against any and all claims, damages, losses, liabilities, costs, and expenses (including reasonable attorneys' fees) arising from or related to:</p>
      <ul>
        <li>Your use of the Veradic Service</li>
        <li>Your violation of these Terms</li>
        <li>Your violation of any third-party rights</li>
        <li>Any content you submit to Veradic</li>
      </ul>
      <p>This indemnification obligation shall survive the termination of your Veradic account and these Terms.</p>
    `,
  },
  {
    id: "arbitration",
    title: "Dispute Resolution and Arbitration",
    content: `
      <p><strong>PLEASE READ THIS SECTION CAREFULLY — IT AFFECTS YOUR LEGAL RIGHTS, INCLUDING YOUR RIGHT TO FILE A LAWSUIT IN COURT.</strong></p>
      <p>This section does not apply to students or to anyone using Veradic through a school: the school's agreement with us governs those disputes (see "Schools, Districts and Student Data").</p>
      <p><strong>Binding Arbitration</strong></p>
      <p>You and Veradic agree that any dispute, claim, or controversy arising out of or relating to these Terms or the use of the Veradic Service ("Dispute") shall be resolved exclusively through final and binding individual arbitration, rather than in court, except that either party may bring an individual action in small claims court if the claim qualifies.</p>
      <p><strong>Class Action Waiver</strong></p>
      <p><strong>YOU AND VERADIC AGREE THAT EACH PARTY MAY BRING CLAIMS AGAINST THE OTHER ONLY IN YOUR OR ITS INDIVIDUAL CAPACITY, AND NOT AS A PLAINTIFF OR CLASS MEMBER IN ANY PURPORTED CLASS, CONSOLIDATED, OR REPRESENTATIVE ACTION.</strong> The arbitrator may not consolidate more than one person's claims and may not preside over any form of class or representative proceeding.</p>
      <p><strong>Arbitration Procedures</strong></p>
      <p>Arbitration shall be administered by the American Arbitration Association ("AAA") under its Consumer Arbitration Rules then in effect. The arbitration shall be conducted in English. The arbitrator's decision shall be final and binding and may be entered as a judgment in any court of competent jurisdiction.</p>
      <p><strong>Informal Resolution First</strong></p>
      <p>Before initiating arbitration, you agree to first contact Veradic at <a href="mailto:support@veradicai.com" class="text-primary hover:underline">support@veradicai.com</a> and attempt to resolve the Dispute informally for at least 30 days. If the Dispute is not resolved within 30 days, either party may proceed with arbitration.</p>
      <p><strong>Opt-Out</strong></p>
      <p>You may opt out of this arbitration agreement by sending written notice to <a href="mailto:support@veradicai.com" class="text-primary hover:underline">support@veradicai.com</a> within 30 days of first accepting these Terms. If you opt out, you and Veradic may pursue claims in court.</p>
    `,
  },
  {
    id: "termination",
    title: "Termination",
    content: `
      <p>You may stop using Veradic at any time. Teachers may delete their own account; a student's account is deleted when their teacher approves their request, or at their school's request (see "Schools, Districts and Student Data"). Veradic may suspend or terminate your access for violation of these Terms or conduct that Veradic determines is harmful to other users or the Service; an account that belongs to a school gets the 30 days' notice and export described in "Schools, Districts and Student Data", except to stop abuse or a security threat. Veradic may also discontinue the Service entirely with 30 days notice.</p>
      <p>Upon termination, your right to use Veradic ceases immediately. Veradic will handle your data in accordance with our <a href="/privacy" class="text-primary hover:underline">Privacy Policy</a>. Sections that by their nature should survive termination (including Disclaimers, Limitation of Liability, Indemnification, Arbitration, and Governing Law) shall survive.</p>
    `,
  },
  {
    id: "changes",
    title: "Changes to These Terms",
    content: `
      <p>We will tell schools at least 30 days before a material change to these Terms takes effect. When these Terms or our Privacy Policy change materially, every user is asked to agree to the new version the next time they sign in; until then, the previous version continues to apply to them. The date at the top of this page shows when the Terms last changed. If you do not agree to updated Terms, you may stop using Veradic.</p>
    `,
  },
  {
    id: "governing-law",
    title: "Governing Law",
    content: `
      <p>These Terms are governed by and construed in accordance with the laws of the Commonwealth of Pennsylvania, without regard to conflict of law principles. Subject to the arbitration agreement above, any legal action not subject to arbitration shall be brought in the state or federal courts located in Pennsylvania. For a school, its agreement with us decides the governing law and courts.</p>
    `,
  },
  {
    id: "severability",
    title: "Severability",
    content: `
      <p>If any provision of these Terms is held to be invalid, illegal, or unenforceable, the remaining provisions shall continue in full force and effect. The invalid provision shall be modified to the minimum extent necessary to make it valid and enforceable while preserving its original intent.</p>
    `,
  },
  {
    id: "entire-agreement",
    title: "Entire Agreement",
    content: `
      <p>These Terms, together with the <a href="/privacy" class="text-primary hover:underline">Privacy Policy</a> and any written agreement between Veradic and your school or district (which controls if they differ), constitute the entire agreement between you and Veradic regarding the Service and supersede any prior agreements or understandings.</p>
    `,
  },
  {
    id: "contact",
    title: "Contact Veradic",
    content: `
      <p>If you have questions about these Terms, please contact Veradic:</p>
      <ul>
        <li><strong>Email:</strong> <a href="mailto:support@veradicai.com" class="text-primary hover:underline">support@veradicai.com</a></li>
        <li><strong>Website:</strong> <a href="https://veradicai.com/support" class="text-primary hover:underline">veradicai.com/support</a></li>
      </ul>
    `,
  },
];

export default function TermsPage() {
  return <LegalPage title="Terms of Service" lastUpdated="December 1, 2026" sections={sections} />;
}
