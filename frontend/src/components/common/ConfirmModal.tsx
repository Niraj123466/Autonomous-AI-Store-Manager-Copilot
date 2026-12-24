import { useState } from "react";
import { Button } from "./Button";

export function ConfirmModal({
  open,
  title,
  description,
  confirmLabel = "Confirm",
  loadingText = "Submitting...",
  requireReason = false,
  reasonLabel = "Reason",
  reasonPlaceholder = "Optional reason...",
  maxLength = 500,
  isPending = false,
  onConfirm,
  onCancel,
}: {
  open: boolean;
  title: string;
  description: string;
  confirmLabel?: string;
  loadingText?: string;
  requireReason?: boolean;
  reasonLabel?: string;
  reasonPlaceholder?: string;
  maxLength?: number;
  isPending?: boolean;
  onConfirm: (reason: string) => void;
  onCancel: () => void;
}) {
  const [reason, setReason] = useState("");
  if (!open) return null;

  const canSubmit = !requireReason || reason.trim().length > 0;

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-labelledby="confirm-modal-title"
      className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/50 p-4"
    >
      <div className="w-full max-w-md rounded-xl bg-white p-6 shadow-xl">
        <h2 id="confirm-modal-title" className="section-title">
          {title}
        </h2>
        <p className="mt-1 text-sm text-slate-600">{description}</p>

        <div className="mt-4">
          <label className="label-text block" htmlFor="modal-reason">
            {reasonLabel} {requireReason ? "(required)" : "(optional)"}
          </label>
          <textarea
            id="modal-reason"
            rows={3}
            maxLength={maxLength}
            disabled={isPending}
            value={reason}
            onChange={(e) => setReason(e.target.value)}
            placeholder={reasonPlaceholder}
            className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-indigo-500 focus:outline-none disabled:bg-slate-50"
          />
        </div>

        <div className="mt-5 flex justify-end gap-2">
          <Button
            variant="secondary"
            disabled={isPending}
            onClick={() => {
              if (isPending) return;
              setReason("");
              onCancel();
            }}
          >
            Cancel
          </Button>
          <Button
            variant="primary"
            disabled={!canSubmit}
            loading={isPending}
            loadingText={loadingText}
            onClick={() => {
              if (isPending || !canSubmit) return;
              onConfirm(reason.trim());
              setReason("");
            }}
          >
            {confirmLabel}
          </Button>
        </div>
      </div>
    </div>
  );
}
