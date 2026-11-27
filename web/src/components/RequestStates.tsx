import { Show, type ParentProps } from "solid-js";
import { Button } from "@ui-sdk/solid/button";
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
