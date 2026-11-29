import * as React from "react";
import { toast } from "sonner";
import { ApiError } from "@/api/errors";
import { Button } from "@/components/ui/button";
import { Field, Input, NativeSelect, Textarea } from "@/components/ui/form-controls";
import { Dialog, DialogContent, DialogFooter } from "@/components/ui/overlay";
import { humanize } from "@/lib/format";
import { useEngagementCtx } from "@/features/engagement/context";
import { useFirmUsers } from "@/features/home/api";
import { useReviewNoteMutations } from "./api";

const errText = (e: unknown) =>
  e instanceof ApiError ? [e.detail, ...e.fieldErrors.map((f) => f.message)].join(" ") : String(e);

export const OBJECT_TYPES = ["engagement", "finding", "clause", "statement_line", "stage"];

export function NewNoteDialog({
  open,
  onOpenChange,
  objectType = "engagement",
  objectId,
}: {
  open: boolean;
  onOpenChange: (o: boolean) => void;
  objectType?: string;
  objectId?: string;
}) {
  const { id } = useEngagementCtx();
  const users = useFirmUsers();
  const { create } = useReviewNoteMutations(id);
  const [type, setType] = React.useState(objectType);
  const [obj, setObj] = React.useState(objectId ?? id);
  const [text, setText] = React.useState("");
  const [assignee, setAssignee] = React.useState("");
  React.useEffect(() => {
    if (open) {
      setType(objectType);
      setObj(objectId ?? id);
      setText("");
      setAssignee("");
    }
  }, [open, objectType, objectId, id]);
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent title="Comment for review" size="sm">
        <div className="flex flex-col gap-3">
          {!objectId && (
            <div className="grid grid-cols-2 gap-3">
              <Field label="About">
                <NativeSelect value={type} onChange={(e) => setType(e.target.value)}>
                  {OBJECT_TYPES.map((t) => (
                    <option key={t} value={t}>
                      {humanize(t)}
                    </option>
                  ))}
                </NativeSelect>
              </Field>
              <Field label="Reference" help="Clause number, stage key or id">
                <Input
                  value={obj === id && type !== "engagement" ? "" : obj}
                  onChange={(e) => setObj(e.target.value)}
                />
              </Field>
            </div>
          )}
          <Field label="Note" required>
            <Textarea rows={4} value={text} onChange={(e) => setText(e.target.value)} />
          </Field>
          <Field label="Assign to">
            <NativeSelect value={assignee} onChange={(e) => setAssignee(e.target.value)}>
              <option value="">Nobody</option>
              {users.data?.map((u) => (
                <option key={u.id} value={u.id}>
                  {u.email}
                </option>
              ))}
            </NativeSelect>
          </Field>
        </div>
        <DialogFooter>
          <Button variant="ghost" onClick={() => onOpenChange(false)}>
            Cancel
          </Button>
          <Button
            variant="primary"
            disabled={!text.trim() || !obj}
            loading={create.isPending}
            onClick={() =>
              create.mutate(
                { object_type: type, object_id: obj, text: text.trim(), assignee_id: assignee || null },
                {
                  onSuccess: () => {
                    toast.success("Review note added");
                    onOpenChange(false);
                  },
                  onError: (e) => toast.error(errText(e)),
                },
              )
            }
          >
            Add note
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
