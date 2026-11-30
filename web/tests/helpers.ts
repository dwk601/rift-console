import { render, type JSX } from "@solidjs/web";
import type { createAgent } from "@ui-sdk/solid/agent";
import { afterEach, expect } from "vitest";

type Agent = ReturnType<typeof createAgent>;

export function createMount(cleanup?: () => void) {
  let dispose: (() => void) | undefined;

  function mount(component: () => JSX.Element, tag = "div") {
    const root = document.body.appendChild(document.createElement(tag));
    const unrender = render(component, root);
    dispose = () => {
      unrender();
      root.remove();
    };
  }

  function unmount() {
    dispose?.();
    dispose = undefined;
  }

  afterEach(() => {
    unmount();
    cleanup?.();
  });

  return { mount, unmount };
}

export function json(data: unknown, status = 200) {
  return new Response(JSON.stringify(data), { status, headers: { "Content-Type": "application/json" } });
}

export function reportQueries(fetch: { mock: { calls: [string, ...unknown[]][] } }, endpoint: string) {
  return fetch.mock.calls.map(([path]) => new URL(path, location.origin))
    .filter((url) => url.pathname === `/api/v1/${endpoint}`).map((url) => Object.fromEntries(url.searchParams));
}

export async function setAgentValue(agent: Agent, ref: string, value: unknown) {
  const result = await agent.act({ steps: [{ ref, action: "setValue", args: [value] }] });
  expect(result.ok, result.error?.message).toBe(true);
}

export async function selectOption(
  agent: Agent, ref: string, label: string,
  { match = "exact", fallbackToLabel = false }: { match?: "exact" | "contains"; fallbackToLabel?: boolean } = {},
) {
  const choices = await agent.query({ within: ref, text: label });
  if (!Array.isArray(choices)) throw new Error(choices.error);
  const item = choices.flatMap((entry) => entry.items ?? [])
    .find((entry) => match === "exact" ? entry.label === label : entry.label.includes(label));
  if (!fallbackToLabel) expect(item, `${ref}: ${label}`).toBeDefined();
  await setAgentValue(agent, ref, fallbackToLabel ? item?.value ?? label : item!.value);
}
