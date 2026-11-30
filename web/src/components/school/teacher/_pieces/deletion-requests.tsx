"use client";

import { useEffect, useState } from "react";
import { teacher, type DeletionRequest } from "@/lib/api";
import { Button, Modal } from "@/components/ui";

/** Students who asked for their account to be deleted. A school student's
 *  account is the school's record, so they can't delete it themselves;
 *  one of their teachers approves (the account and all their work go) or
 *  declines. Renders nothing when there's no open request. */
export function DeletionRequests() {
  const [requests, setRequests] = useState<DeletionRequest[]>([]);
  const [confirming, setConfirming] = useState<DeletionRequest | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    teacher.deletionRequests().then((r) => setRequests(r.requests)).catch(() => setRequests([]));
  }, []);

  async function decide(req: DeletionRequest, decision: "approve" | "decline") {
    setBusy(req.student_id);
    setError(null);
    try {
      await teacher.decideDeletionRequest(req.student_id, decision);
      setRequests((rs) => rs.filter((r) => r.student_id !== req.student_id));
      setConfirming(null);
    } catch (e) {
      setError(e instanceof Error ? e.message : "That didn't go through. Try again.");
    } finally {
      setBusy(null);
    }
  }

  if (requests.length === 0) return null;

  return (
    <section className="mt-8" aria-labelledby="deletion-requests-title">
      <h2 id="deletion-requests-title" className="font-serif text-[24px] leading-tight tracking-[-0.01em] text-text-primary">
        Account deletion requests
      </h2>
      <p className="mt-1 text-[13px] text-text-secondary">
        These students asked for their accounts to be deleted. Approving deletes the account and all their
        work in every class, for good.
      </p>
      {error && !confirming && <p className="mt-2 text-[13px] text-error">{error}</p>}
      <ul className="mt-3 overflow-hidden rounded-[--radius-md] border border-border bg-surface">
        {requests.map((r, i) => (
          <li
            key={r.student_id}
            className={`flex flex-col gap-3 px-4 py-3.5 sm:flex-row sm:items-center ${i ? "border-t border-border-light" : ""}`}
          >
            <div className="min-w-0 flex-1">
              <p className="font-serif text-[18px] leading-tight text-text-primary">{r.name}</p>
              <p className="mt-1 text-[12.5px] text-text-secondary">
                {r.email} · asked {new Date(r.requested_at).toLocaleDateString()}
              </p>
            </div>
            <div className="flex shrink-0 gap-2">
              <button
                type="button"
                onClick={() => decide(r, "decline")}
                disabled={busy === r.student_id}
                className="rounded-[--radius-sm] border border-border px-3.5 py-2 text-[13px] font-semibold text-text-secondary transition-colors hover:border-text-primary hover:text-text-primary disabled:opacity-50"
              >
                Decline
              </button>
              <button
                type="button"
                onClick={() => { setError(null); setConfirming(r); }}
                disabled={busy === r.student_id}
                className="rounded-[--radius-sm] bg-error px-3.5 py-2 text-[13px] font-semibold text-white transition-opacity hover:opacity-90 disabled:opacity-50"
              >
                Approve
              </button>
            </div>
          </li>
        ))}
      </ul>

      <Modal open={confirming !== null} onClose={() => setConfirming(null)} label="Delete this student's account">
        {confirming && (
          <div className="text-center">
            <h3 className="text-lg font-bold text-text-primary">Delete {confirming.name}&apos;s account?</h3>
            <p className="mt-2 text-sm text-text-secondary">
              Their account, homework, grades, understanding checks and photos in every class are deleted
              permanently. This can&apos;t be undone.
            </p>
            {error && <p className="mt-3 text-sm text-error">{error}</p>}
            <div className="mt-6 flex gap-3">
              <button
                type="button"
                onClick={() => setConfirming(null)}
                disabled={busy !== null}
                className="flex-1 rounded-[--radius-sm] border border-border px-4 py-2.5 text-sm font-semibold text-text-secondary transition-colors hover:border-text-primary hover:text-text-primary disabled:opacity-50"
              >
                Cancel
              </button>
              <Button
                onClick={() => decide(confirming, "approve")}
                loading={busy === confirming.student_id}
                variant="danger"
                className="flex-1"
              >
                Delete account
              </Button>
            </div>
          </div>
        )}
      </Modal>
    </section>
  );
}
