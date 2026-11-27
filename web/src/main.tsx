import { render } from "@solidjs/web";
import "@fontsource/barlow-condensed/latin-700.css";
import "@fontsource/ibm-plex-sans/latin-400.css";
import "@fontsource/ibm-plex-sans/latin-500.css";
import "@fontsource/ibm-plex-sans/latin-600.css";
import "@fontsource/jetbrains-mono/latin-500.css";
import { App } from "./App";
import "./styles.css";

render(() => <App />, document.getElementById("app")!);
