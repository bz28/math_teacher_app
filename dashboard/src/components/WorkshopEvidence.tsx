import type { WorkshopSnapshot, WorkshopSnapshotProposal } from "../lib/api";
import { formatRelativeDate } from "../lib/format";
import MathText from "./MathText";

const STATE_LABEL: Record<WorkshopSnapshotProposal["state"], string> = {
  accepted: "Accepted",
  discarded: "Discarded",
  superseded: "Replaced by a later reply",
  pending: "Pending when she reported",
};

/** A figure the server rendered from a structured spec, shown as an
 *  image so nothing in the SVG can run in the console. */
function Figure({ svg, label }: { svg: string; label: string }) {
  return (
    <img
      className="ws-figure"
      alt={label}
      src={`data:image/svg+xml;charset=utf-8,${encodeURIComponent(svg)}`}
    />
  );
}

/**
 * The evidence for a report filed from the Workshop: the question as it
 * stood, then the AI chat that led there — every request and every
 * proposal, discarded ones included, each with the answer it worked out
 * to. A copy taken when the report was filed, so it reads the same after
 * the teacher edits the question or clears the chat.
 */
export default function WorkshopEvidence({ ws }: { ws: WorkshopSnapshot }) {
  const meta = [ws.unit_name, ws.status, ws.difficulty, ws.format === "mcq" ? "multiple choice" : null]
    .filter(Boolean)
    .join(" · ");
  return (
    <section className="rpt-evidence">
      <div className="rpt-evidence-head">
        <h3>The question · {ws.title || "Untitled"}</h3>
        {meta && <p className="ws-meta">{meta} · as it was when she reported</p>}
      </div>
      <div className="ws-question">
        <div>
          {ws.question ? (
            <div className="rpt-question">
              <MathText>{ws.question}</MathText>
            </div>
          ) : (
            <p className="empty-mini">No question text.</p>
          )}
          <p className="ws-answer">
            <span className="xq-read-label">Answer</span>{" "}
            {ws.final_answer ? <MathText>{ws.final_answer}</MathText> : <span className="muted">none</span>}
          </p>
        </div>
        {ws.figure_svg && <Figure svg={ws.figure_svg} label="The question's figure" />}
      </div>

      <h3 className="ws-chat-title">
        AI chat · {ws.chat.filter((m) => m.role === "teacher").length} request
        {ws.chat.filter((m) => m.role === "teacher").length === 1 ? "" : "s"}
      </h3>
      {ws.chat_earlier_omitted > 0 && (
        <p className="ws-meta">{ws.chat_earlier_omitted} earlier messages not kept.</p>
      )}
      {ws.chat.length === 0 ? (
        <p className="empty-mini">She hadn't used the AI chat on this question.</p>
      ) : (
        <ol className="ws-chat">
          {ws.chat.map((m, i) => (
            <li key={i} className={`ws-msg ws-msg-${m.role}`}>
              <div className="ws-msg-head">
                <span className="xq-read-label">{m.role === "teacher" ? "Teacher" : "AI"}</span>
                {m.ts && <span className="muted" title={m.ts}>{formatRelativeDate(m.ts)}</span>}
              </div>
              {m.text && <p className="ws-msg-text">{m.text}</p>}
              {m.proposal && <Proposal p={m.proposal} />}
            </li>
          ))}
        </ol>
      )}
    </section>
  );
}

function Proposal({ p }: { p: WorkshopSnapshotProposal }) {
  return (
    <div className={`ws-proposal ws-proposal-${p.state}`}>
      <span className="ws-proposal-state">{STATE_LABEL[p.state]}</span>
      {p.question && (
        <div className="ws-proposal-q">
          <MathText>{p.question}</MathText>
        </div>
      )}
      <p className="ws-answer">
        <span className="xq-read-label">Works out to</span>{" "}
        {p.final_answer ? <MathText>{p.final_answer}</MathText> : <span className="muted">no answer</span>}
      </p>
      {p.figure_svg ? (
        <Figure svg={p.figure_svg} label="The proposal's figure" />
      ) : (
        p.has_figure && <p className="ws-meta">Had a figure (not kept once resolved).</p>
      )}
      {p.solution_steps && p.solution_steps.length > 0 && (
        <details className="ws-steps">
          <summary>{p.solution_steps.length} solution steps</summary>
          <ol>
            {p.solution_steps.map((s, i) => (
              <li key={i}>
                <strong>{s.title}</strong> — <MathText>{s.description}</MathText>
              </li>
            ))}
          </ol>
        </details>
      )}
    </div>
  );
}
