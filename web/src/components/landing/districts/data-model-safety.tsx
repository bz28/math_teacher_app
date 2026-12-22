type Topic = {
  heading: string;
  bullets: string[];
};

const TOPICS: Topic[] = [
  {
    heading: "Data hosting & retention",
    bullets: [
      "Student and school data is stored in encrypted databases hosted in United States data centers, and homework photos in US East (Virginia). Backups are encrypted, stored in the US and access-restricted.",
      "Schools can request a full data export (delivered within 30 days) or deletion (done within 60 days, with a written record) at any time.",
      "When a contract ends, the school's data is deleted within 60 days. Our internal AI request log is de-identified after 60 days (every link to a student, teacher, class and school removed) and may be kept that way to check Veradic's accuracy; text from the last 60 days is deleted with the school's data.",
      "We don’t build advertising profiles. We don’t sell data. Identifiable student data isn’t shared with third parties beyond the infrastructure providers needed to operate the service.",
    ],
  },
  {
    heading: "Model safety & content moderation",
    bullets: [
      "Veradic runs on Anthropic’s Claude, with a classroom-safety system prompt layered on. Anthropic processes what we send only to generate a response, keeps it for up to 30 days for safety review, and never trains on it. The model is instructed not to do students’ homework for them, to refuse off-topic conversations, and to decline requests that would help a student cheat.",
      "In school mode, students only work on what their teacher assigned: they photograph their own homework for grading, and practice on problems their teacher approved. They can ask about a step of a practice problem, but they can’t chat freely with the AI.",
      "In the school app, students only talk to the AI about their own assigned problems. There’s no general-purpose chat for them to misuse.",
    ],
  },
];

/**
 * The two questions district counsel asks first, answered concretely:
 * where the data lives, and how the model behaves. Two columns on the
 * chalkboard band, side by side from md up.
 */
export function DataModelSafety() {
  return (
    <section id="data-model-safety" className="on-dark bg-board text-chalk">
      <div className="mx-auto max-w-[1200px] px-4 py-20 md:px-8 md:py-24">
        <h2 className="site-h2 max-w-[760px]">Where the data lives. How the model behaves.</h2>
        <p className="m-0 mt-5 max-w-[36em] text-lg leading-relaxed text-chalk/80">
          The two questions district counsel asks first.
        </p>

        <div className="mt-11 grid gap-12 md:grid-cols-2 md:gap-14">
          {TOPICS.map((t) => (
            <div key={t.heading} className="border-t-2 border-chalk-yellow pt-5">
              <h3 className="m-0 font-chalk text-[24px] font-normal text-chalk-yellow">{t.heading}</h3>
              <ul className="m-0 mt-4 list-none p-0">
                {t.bullets.map((b) => (
                  <li
                    key={b}
                    className="flex gap-3 border-b border-chalk/15 py-3.5 text-base leading-[1.6] text-chalk/85 last:border-b-0"
                  >
                    <span aria-hidden="true" className="mt-[11px] h-[2px] w-3 shrink-0 bg-chalk-yellow" />
                    <span>{b}</span>
                  </li>
                ))}
              </ul>
            </div>
          ))}
        </div>
      </div>
    </section>
  );
}
