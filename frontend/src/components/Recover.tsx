import { Component, type ReactNode } from "react";

const KEY = "tg-reloaded";
/** A new release replaces the files an open tab still asks for. Loading the page again fetches the current ones; doing so at most
 *  once a minute means a real outage shows the message below instead of a loop. */
export function reloadOnNewRelease() {
  addEventListener("vite:preloadError", (e) => {
    if (Date.now() - Number(sessionStorage.getItem(KEY)) < 60_000) return;
    e.preventDefault(); sessionStorage.setItem(KEY, String(Date.now())); location.reload();
  });
}

/** Last resort for an unexpected fault: says so, keeps the order safe on the server, and offers the way back. */
export class Recover extends Component<{ children: ReactNode }, { failed: boolean }> {
  state = { failed: false };
  static getDerivedStateFromError() { return { failed: true }; }
  render() {
    if (!this.state.failed) return this.props.children;
    return <main className="min-h-full grid place-items-center p-6"><div className="max-w-md" role="alert">
      <h1 className="text-4xl font-medium">This page dropped its plate.</h1>
      <p className="text-soft mt-3">Something went wrong on screen. Your cart and orders are kept on the server, so nothing was lost.</p>
      <button className="btn btn-ember mt-6 min-h-12" onClick={() => location.assign("/")}>Back to Genie</button></div></main>;
  }
}
