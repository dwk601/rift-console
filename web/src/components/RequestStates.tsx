import { createEffect, createMemo, createSignal, Match, Show, Switch, type ParentProps } from "solid-js";
import { Button } from "@ui-sdk/solid/button";
import type { JSX } from "@solidjs/web";
import { apiJson } from "../api";
import { Icon } from "./Icon";

export function LoadingState(props: ParentProps<{ label?: string }>) {
  return (
    <div class="loading-state">
      <p role="status" class="loading-label">{props.label ?? "Loading…"}</p>
      <div aria-busy="true" aria-hidden="true">
        {props.children ?? <div class="skeleton" />}
      </div>
    </div>
  );
}

export function EmptyState(props: ParentProps<{ title: string; description?: string }>) {
  return (
    <section class="state-panel">
      <span class="state-icon"><Icon name="empty" /></span>
      <h2>{props.title}</h2>
      <Show when={props.description}><p>{props.description}</p></Show>
      <Show when={props.children}><div class="state-actions">{props.children}</div></Show>
    </section>
  );
}

export function ErrorState(props: { title?: string; description?: string; onRetry?: () => void | Promise<void> }) {
  return (
    <section class="state-panel error-state">
      <div role="alert">
        <span class="state-icon"><Icon name="error" /></span>
        <h2>{props.title ?? "Unable to load data"}</h2>
        <p>{props.description ?? "The request failed. Please try again."}</p>
      </div>
      <Show when={props.onRetry}>
        {(retry) => (
          <div class="state-actions">
            <Button class="button button-primary" onClick={() => retry()()} pendingAnnouncement="Retrying">Retry</Button>
          </div>
        )}
      </Show>
    </section>
  );
}

type ApiPath = `/api/${string}`;
type ReadState<T> = { status: "loading" | "error" } | { status: "ready"; data: T };

export function createRead<T>(path: () => ApiPath | undefined, decode?: (data: unknown) => T, matches?: (data: T) => boolean) {
  const [attempt, setAttempt] = createSignal(0);
  const request = createMemo(() => ({ path: path(), attempt: attempt() }));
  const [settled, setSettled] = createSignal<{ request: ReturnType<typeof request>; state: ReadState<T> }>();
  createEffect(request, (current) => {
    if (!current.path) return;
    const controller = new AbortController();
    const finish = (state: ReadState<T>) => {
      if (!controller.signal.aborted && request() === current) setSettled({ request: current, state });
    };
    void apiJson<T>(current.path, { method: "GET", signal: controller.signal }).then((raw) => {
      const data = decode ? decode(raw) : raw;
      finish(matches && !matches(data) ? { status: "error" } : { status: "ready", data });
    }).catch(() => finish({ status: "error" }));
    return () => controller.abort();
  });
  const state = (): ReadState<T> => {
    const response = settled();
    return response?.request === request() ? response.state : { status: "loading" };
  };
  const data = () => {
    const result = state();
    return result.status === "ready" ? result.data : undefined;
  };
  return { state, data, retry: () => { setAttempt((n) => n + 1); } };
}

type ReadDisplay<T> = { label: string; errorTitle?: string; truthyOnly?: boolean; children: (data: T) => JSX.Element };

export function ReadResult<T>(props: ReadDisplay<T> & { read: ReturnType<typeof createRead<T>> }) {
  const ready = () => {
    const result = props.read.state();
    return result.status === "ready" && (!props.truthyOnly || result.data) ? result : undefined;
  };
  return <Switch>
    <Match when={ready()} keyed>{(result) => props.children(result.data)}</Match>
    <Match when={props.read.state().status === "error"}>
      <ErrorState title={props.errorTitle ?? `Unable to load ${props.label}`} onRetry={props.read.retry} />
    </Match>
    <Match when={true}><LoadingState label={`Loading ${props.label}…`} /></Match>
  </Switch>;
}

export function Read<T>(props: ReadDisplay<T> & { path: ApiPath; decode?: (data: unknown) => T }) {
  const read = createRead<T>(() => props.path, props.decode);
  return <ReadResult {...props} read={read} />;
}
