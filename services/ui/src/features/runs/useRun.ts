import * as React from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api, isTerminal, type Run, type RunEvent } from "../../api";

export type Connection = "idle" | "connecting" | "live" | "reconnecting" | "polling" | "closed";

const EVENT_TYPES = ["stage", "tool_call", "llm_call", "decision", "clarify", "approval", "result", "error", "done"];
const MAX_ATTEMPTS_BEFORE_POLLING = 4;

/** Event types after which the authoritative Run snapshot should be re-read. */
const SNAPSHOT_EVENTS = new Set(["clarify", "approval", "result", "error", "done"]);

/** Merge event lists by `seq` (replay-safe), ascending. */
export function mergeEvents(...lists: Array<RunEvent[] | undefined>): RunEvent[] {
  const map = new Map<number, RunEvent>();
  for (const list of lists) for (const e of list ?? []) if (!map.has(e.seq)) map.set(e.seq, e);
  return [...map.values()].sort((a, b) => a.seq - b.seq);
}

/**
 * Subscribe to GET /runs/{id}/events (SSE). EventSource cannot send headers, so the token rides in `?token=`.
 * Reconnects with backoff; the server replays history on reconnect, so events are de-duplicated by `seq`.
 * After repeated failures the connection is reported as "polling" and the Run query takes over.
 */
export function useRunStream(runId: string | null | undefined, onEvent?: (e: RunEvent) => void) {
  const [events, setEvents] = React.useState<RunEvent[]>([]);
  const [connection, setConnection] = React.useState<Connection>("idle");
  const [done, setDone] = React.useState(false);
  const onEventRef = React.useRef(onEvent);
  onEventRef.current = onEvent;

  React.useEffect(() => {
    setEvents([]);
    setDone(false);
    if (!runId) {
      setConnection("idle");
      return;
    }
    if (typeof EventSource === "undefined") {
      setConnection("polling");
      return;
    }

    const seen = new Map<number, RunEvent>();
    let es: EventSource | null = null;
    let timer: ReturnType<typeof setTimeout> | undefined;
    let closed = false;
    let finished = false;
    let attempts = 0;

    const ingest = (msg: MessageEvent, typeName?: string) => {
      let ev: RunEvent;
      try {
        ev = JSON.parse(msg.data as string) as RunEvent;
      } catch {
        return;
      }
      if (!ev || typeof ev.seq !== "number") return;
      if (!ev.type && typeName && typeName !== "message") ev.type = typeName as RunEvent["type"];
      attempts = 0;
      if (seen.has(ev.seq)) return; // replayed after a reconnect
      seen.set(ev.seq, ev);
      setEvents([...seen.values()].sort((a, b) => a.seq - b.seq));
      onEventRef.current?.(ev);
      if (ev.type === "done") {
        finished = true;
        setDone(true);
        setConnection("closed");
        es?.close();
      }
    };

    const open = () => {
      if (closed || finished) return;
      es = new EventSource(api.runEventsUrl(runId));
      es.onopen = () => {
        setConnection("live");
      };
      es.onmessage = (m) => ingest(m);
      for (const t of EVENT_TYPES) es.addEventListener(t, (m) => ingest(m as MessageEvent, t));
      es.onerror = () => {
        es?.close();
        if (closed || finished) return;
        attempts += 1;
        setConnection(attempts >= MAX_ATTEMPTS_BEFORE_POLLING ? "polling" : "reconnecting");
        timer = setTimeout(open, Math.min(8000, 1000 * 2 ** (attempts - 1)));
      };
    };

    setConnection("connecting");
    open();
    return () => {
      closed = true;
      if (timer) clearTimeout(timer);
      es?.close();
    };
  }, [runId]);

  return { events, connection, done };
}

/** Combined run state: authoritative snapshot (polled as a safety net) plus the live SSE event stream. */
export function useRun(runId: string | null | undefined) {
  const qc = useQueryClient();
  const key = React.useMemo(() => ["run", runId] as const, [runId]);

  const stream = useRunStream(runId, (e) => {
    if (SNAPSHOT_EVENTS.has(e.type) || e.type === "stage") qc.invalidateQueries({ queryKey: ["run", runId] });
  });

  const query = useQuery({
    queryKey: key,
    queryFn: () => api.getRun(runId as string),
    enabled: !!runId,
    refetchInterval: (q) => {
      const status = (q.state.data as Run | undefined)?.status;
      if (isTerminal(status)) return false;
      return stream.connection === "live" ? 6000 : 2000;
    },
    retry: 2,
  });

  // One last snapshot once the stream says "done", in case it raced the polling.
  React.useEffect(() => {
    if (stream.done) qc.invalidateQueries({ queryKey: ["run", runId] });
  }, [stream.done, qc, runId]);

  const events = React.useMemo(() => mergeEvents(query.data?.events, stream.events), [query.data?.events, stream.events]);

  return {
    run: query.data,
    events,
    connection: stream.connection,
    isLoading: query.isLoading,
    error: query.error,
    refetch: query.refetch,
  };
}
