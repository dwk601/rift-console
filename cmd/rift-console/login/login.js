"use strict";

const form = document.getElementById("judge-login");
const password = document.getElementById("password");
const toggle = document.getElementById("password-toggle");
const submit = document.getElementById("sign-in");
const label = document.getElementById("sign-in-label");
const statusMessage = document.getElementById("login-status");
const error = document.getElementById("login-error");
let pending = false;

function setPasswordVisible(visible) {
  password.type = visible ? "text" : "password";
  toggle.textContent = visible ? "Hide" : "Show";
  toggle.setAttribute("aria-label", visible ? "Hide password" : "Show password");
}

toggle.addEventListener("click", () => setPasswordVisible(password.type === "password"));
form.addEventListener("submit", async (event) => {
  event.preventDefault();
  if (pending) return;
  pending = true;
  submit.disabled = true;
  label.textContent = "Signing in…";
  statusMessage.textContent = "Signing in…";
  error.textContent = "";
  setPasswordVisible(false);

  let navigating = false;
  let focusPassword = false;
  try {
    const response = await fetch(form.action, {
      method: "POST",
      mode: "same-origin",
      credentials: "same-origin",
      redirect: "error",
      body: new URLSearchParams(new FormData(form)),
      signal: AbortSignal.timeout(16000),
    });
    if (response.status === 200 && (await response.json()).ok === true) {
      password.value = "";
      window.location.reload();
      navigating = true;
    } else if (response.status === 401) {
      error.textContent = "The username or password is incorrect.";
      password.value = "";
      focusPassword = true;
    } else if (response.status === 429) {
      const seconds = Number(response.headers.get("Retry-After"));
      error.textContent = Number.isInteger(seconds) && seconds > 0 && seconds <= 60
        ? `Too many attempts. Try again in ${seconds} ${seconds === 1 ? "second" : "seconds"}.`
        : "Too many attempts. Wait a moment and try again.";
    } else if (response.status === 403) {
      error.textContent = "Refresh the page, then try signing in again.";
    } else if (response.status === 410) {
      error.textContent = "This judge preview has expired.";
    } else {
      error.textContent = "Sign-in is temporarily unavailable. Try again.";
    }
  } catch {
    error.textContent = "Couldn’t reach Rift Console. Check your connection and try again.";
  } finally {
    if (!navigating) {
      pending = false;
      submit.disabled = false;
      label.textContent = "Sign in";
      statusMessage.textContent = "";
      if (focusPassword) password.focus();
    }
  }
});

toggle.hidden = false;
submit.disabled = false;
