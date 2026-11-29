import * as React from "react";
import { Button } from "@/components/ui/button";
import { Field, Input, Textarea } from "@/components/ui/form-controls";
import { Dialog, DialogContent, DialogFooter } from "@/components/ui/overlay";

/**
 * Confirmation dialog. `typed` requires the user to type a word (sign-off, force re-ingest);
 * `note` collects a note (required when `noteRequired`).
 */
export function ConfirmDialog({
  open,
  onOpenChange,
  title,
  description,
  children,
  confirmLabel,
  tone = "primary",
  typed,
  note,
  noteRequired,
  noteLabel = "Note",
  onConfirm,
  loading,
  error,
}: {
  open: boolean;
  onOpenChange: (o: boolean) => void;
  title: string;
  description?: React.ReactNode;
  children?: React.ReactNode;
  confirmLabel: string;
  tone?: "primary" | "danger";
  typed?: string;
  note?: boolean;
  noteRequired?: boolean;
  noteLabel?: string;
  onConfirm: (note: string) => void;
  loading?: boolean;
  error?: React.ReactNode;
}) {
  const [text, setText] = React.useState("");
  const [noteText, setNoteText] = React.useState("");
  React.useEffect(() => {
    if (open) {
      setText("");
      setNoteText("");
    }
  }, [open]);
  const ok =
    (!typed || text.trim().toLowerCase() === typed.toLowerCase()) && (!noteRequired || noteText.trim().length > 0);
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent title={title} description={description} size="sm">
        <form
          className="flex flex-col gap-4"
          onSubmit={(e) => {
            e.preventDefault();
            if (ok) onConfirm(noteText.trim());
          }}
        >
          {children}
          {note && (
            <Field label={noteLabel} htmlFor="confirm-note" required={noteRequired}>
              <Textarea id="confirm-note" value={noteText} onChange={(e) => setNoteText(e.target.value)} rows={3} />
            </Field>
          )}
          {typed && (
            <Field label={`Type “${typed}” to confirm`} htmlFor="confirm-typed">
              <Input id="confirm-typed" value={text} onChange={(e) => setText(e.target.value)} autoComplete="off" />
            </Field>
          )}
          {error && (
            <div className="text-body text-danger" role="alert">
              {error}
            </div>
          )}
          <DialogFooter>
            <Button type="button" variant="ghost" onClick={() => onOpenChange(false)}>
              Cancel
            </Button>
            <Button type="submit" variant={tone === "danger" ? "danger" : "primary"} disabled={!ok} loading={loading}>
              {confirmLabel}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
