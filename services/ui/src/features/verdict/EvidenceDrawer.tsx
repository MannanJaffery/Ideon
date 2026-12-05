import { ExternalLink, Quote } from "lucide-react";
import type { EvidenceItem } from "../../api";
import { Button } from "../../components/ui/button";
import { Dialog, DialogDescription, DialogTitle, SheetContent } from "../../components/ui/dialog";
import { fmtDate } from "../../lib/format";

export function isSafeUrl(url?: string) {
  return !!url && /^https?:\/\//i.test(url);
}

/** Chip that opens the evidence drawer; the adjacent icon link opens the source URL directly. */
export function EvidenceChip({ id, item, onOpen }: { id: string; item?: EvidenceItem; onOpen: (id: string) => void }) {
  return (
    <span className="inline-flex items-stretch overflow-hidden rounded-md border bg-card text-xs shadow-sm" data-testid="evidence-chip">
      <button
        type="button"
        onClick={() => onOpen(id)}
        className="max-w-[16rem] truncate px-2 py-1 font-mono text-slate-700 hover:bg-muted focus-visible:outline-2 focus-visible:outline-ring"
        title={item ? `${item.source}: ${item.quote}` : id}
      >
        {item?.source ? `${item.source} · ` : ""}
        {id}
      </button>
      {item && isSafeUrl(item.url) && (
        <a
          href={item.url}
          target="_blank"
          rel="noopener noreferrer"
          aria-label={`Open source for ${id} in a new tab`}
          className="grid place-items-center border-l px-1.5 text-primary hover:bg-primary-soft focus-visible:outline-2 focus-visible:outline-ring"
        >
          <ExternalLink className="size-3.5" aria-hidden />
        </a>
      )}
    </span>
  );
}

export function EvidenceDrawer({
  evidenceId,
  item,
  onClose,
}: {
  evidenceId: string | null;
  item?: EvidenceItem;
  onClose: () => void;
}) {
  return (
    <Dialog open={!!evidenceId} onOpenChange={(o) => !o && onClose()}>
      <SheetContent data-testid="evidence-drawer">
        <DialogTitle>Evidence</DialogTitle>
        <DialogDescription>The source passage this score relies on.</DialogDescription>
        <p className="font-mono text-xs text-muted-foreground">{evidenceId}</p>
        {item ? (
          <div className="space-y-4">
            <figure className="rounded-lg border-l-4 border-primary bg-primary-soft/60 p-4">
              <Quote className="mb-2 size-4 text-primary" aria-hidden />
              <blockquote className="text-sm leading-relaxed text-slate-800">{item.quote}</blockquote>
            </figure>
            <dl className="space-y-2 text-sm">
              <div className="flex justify-between gap-4">
                <dt className="text-muted-foreground">Source</dt>
                <dd className="font-medium">{item.source}</dd>
              </div>
              <div className="flex justify-between gap-4">
                <dt className="text-muted-foreground">Card</dt>
                <dd className="font-mono text-xs">{item.card_id}</dd>
              </div>
              {item.retrieved_at && (
                <div className="flex justify-between gap-4">
                  <dt className="text-muted-foreground">Retrieved</dt>
                  <dd>{fmtDate(item.retrieved_at)}</dd>
                </div>
              )}
              {item.score != null && (
                <div className="flex justify-between gap-4">
                  <dt className="text-muted-foreground">Relevance</dt>
                  <dd className="font-mono">{item.score.toFixed(2)}</dd>
                </div>
              )}
            </dl>
            {isSafeUrl(item.url) ? (
              <Button asChild className="w-full">
                <a href={item.url} target="_blank" rel="noopener noreferrer">
                  <ExternalLink /> Open original source
                </a>
              </Button>
            ) : (
              <p className="break-all text-xs text-muted-foreground">{item.url}</p>
            )}
          </div>
        ) : (
          <p className="rounded-lg bg-muted p-4 text-sm text-slate-700">
            Source details for this evidence item are not loaded for this version. Re-run the validation to see the quote
            and link.
          </p>
        )}
      </SheetContent>
    </Dialog>
  );
}
