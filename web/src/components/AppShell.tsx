import { createEffect, createSignal, For, onCleanup, Show } from "solid-js";
import type { JSX } from "@solidjs/web";
import { Button } from "@ui-sdk/solid/button";
import { Collapsible, CollapsiblePanel, CollapsibleTrigger } from "@ui-sdk/solid/collapsible";
import { hostedSession, logout } from "../api";
import { defaultScreen, screenLinks, screens, type ScreenPath } from "../routes";
import { Icon } from "./Icon";

interface AppShellProps {
  route?: ScreenPath;
  demoFeatures?: boolean;
  presentation?: boolean;
  patch?: string;
  seriesContext?: JSX.Element;
  series?: JSX.Element;
  headerActions?: JSX.Element;
  onLogout: () => void;
  mobileActions?: JSX.Element;
  children: JSX.Element;
}

function Navigation(props: { route?: ScreenPath; demoFeatures?: boolean; mobile?: boolean; hidden?: boolean; children?: JSX.Element }) {
  return (
    <nav class={props.mobile ? "mobile-nav" : "desktop-nav"} aria-label="Screens" hidden={props.hidden}>
      <For each={screenLinks(props.demoFeatures)}>{(path) => (
        <a class="screen-link" href={`#${path}`} aria-current={props.route === path ? "page" : undefined}
          aria-label={props.mobile ? screens[path].short : screens[path].title}>
          <Show when={props.mobile} fallback={<>
            <span class="screen-full">{screens[path].title}</span>
            <span class="screen-short">{screens[path].short}</span>
          </>}>
            <Icon name={screens[path].icon} />{screens[path].short}
          </Show>
        </a>
      )}</For>
      {props.children}
    </nav>
  );
}

function BrandImage(props: { file: string; class: string; fallback?: string }) {
  const [failed, setFailed] = createSignal(false);
  return (
    <Show when={!failed()} fallback={props.fallback && <span class="league-mark">{props.fallback}</span>}>
      <img class={props.class} src={`${import.meta.env.BASE_URL}assets/brand/${props.file}`}
        alt={props.fallback ?? ""} onError={() => setFailed(true)} />
    </Show>
  );
}

function SessionLogout(props: { onLogout: () => void }) {
  const controller = new AbortController();
  const { signal } = controller;
  onCleanup(() => controller.abort());
  const [csrf, setCsrf] = createSignal<string>();
  const [pending, setPending] = createSignal(false);
  const [error, setError] = createSignal<string>();
  let button!: HTMLButtonElement;

  createEffect(() => 0, () => {
    void hostedSession(signal).then((token) => {
      if (!signal.aborted) setCsrf(token);
    }, () => {
      if (!signal.aborted) setError("Could not check your session. Reload the page to try again.");
    });
  });

  const submit = async (token: string) => {
    if (pending()) return;
    setError(undefined);
    setPending(true);
    button.focus({ preventScroll: true });
    try {
      await logout(token, signal);
      if (!signal.aborted) props.onLogout();
    } catch {
      if (!signal.aborted) setError("Could not log out. Try again.");
    } finally {
      if (!signal.aborted) setPending(false);
    }
  };

  return <>
    <Show when={csrf()}>{(token) => <Button ref={button} class="button logout-button"
      data-agent-confirm="Logs out of Rift Console" aria-describedby={error() ? "session-feedback" : undefined}
      pendingAnnouncement="" onClick={() => submit(token())}>Log out</Button>}</Show>
    {pending() && <p class="session-feedback" role="status">Logging out…</p>}
    {error() && <p class="session-feedback" id="session-feedback" role="alert">{error()}</p>}
  </>;
}

export function AppShell(props: AppShellProps) {
  let main!: HTMLElement;
  let mounted = false;
  createEffect(() => props.route, (route) => {
    document.title = route ? `${screens[route].title} · Rift Console` : "Page not found · Rift Console";
    if (mounted) {
      main.focus({ preventScroll: true });
      window.scrollTo({ top: 0 });
    }
    mounted = true;
  });

  return (
    <div class="app-shell">
      <a class="skip-link" href="#main-content" onClick={(event) => {
        event.preventDefault();
        main.focus();
      }}>Skip to content</a>
      <header class="topbar" hidden={props.presentation}>
        <a class="lockup" href={`#${defaultScreen}`} aria-label="Rift Console home">
          <svg class="lockup-mark" viewBox="0 0 32 32" aria-hidden="true">
            <path d="M16 2 28 9v14l-12 7L4 23V9z" fill="none" stroke="currentColor" stroke-width="2" />
            <path d="m16 9 6 3.5v7L16 23l-6-3.5v-7z" fill="var(--text)" />
          </svg>
          Rift Console
        </a>
        <span class="league-divider" aria-hidden="true" />
        <BrandImage file="lck-logo.png" class="league-mark" fallback="LCK" />
        <Navigation route={props.route} demoFeatures={props.demoFeatures} />
        <Show when={props.patch || props.seriesContext}>
          <div class="top-context">
            <Show when={props.patch}><span class="patch-pill">Patch {props.patch}</span></Show>
            <Show when={props.seriesContext}><div class="series-context">{props.seriesContext}</div></Show>
          </div>
        </Show>
        <div class="header-actions">
          <Show when={!props.presentation}>{props.headerActions}</Show>
          <SessionLogout onLogout={props.onLogout} />
        </div>
      </header>
      <div class="shell-layout">
        <Show when={props.series && !props.presentation}>
          <aside class="series-rail" aria-label="Series">
            <Collapsible defaultOpen>
              <div class="rail-header">
                <span class="rail-title">Series</span>
                <CollapsibleTrigger class="icon-button" aria-label="Series sidebar">
                  <Icon name="rail" />
                </CollapsibleTrigger>
              </div>
              <CollapsiblePanel keepMounted>{props.series}</CollapsiblePanel>
            </Collapsible>
          </aside>
        </Show>
        <main class="main-content" id="main-content" tabindex={-1} ref={main}>{props.children}</main>
      </div>
      <footer class="footer" hidden={props.presentation}>
        <BrandImage file="cloud9.png" class="cloud9-mark" />
        Built for the Cloud9 Hackathon
        <p class="footer-credit">Art and game data: Riot Games Data Dragon and lolesports images; CommunityDragon, an unofficial fan project that mirrors Riot game files. Team and league logos belong to their owners. Not endorsed by Riot Games. League of Legends and Riot Games are trademarks or registered trademarks of Riot Games, Inc.</p>
      </footer>
      <Navigation route={props.route} demoFeatures={props.demoFeatures} mobile hidden={props.presentation}>{props.mobileActions}</Navigation>
    </div>
  );
}
