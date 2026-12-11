import { reactive } from "vue";

export type View = "dashboard" | "subscriptions" | "settings" | "browser";

export const route = reactive<{ view: View; editing: string | null; query: Record<string, string> }>({
  view: "dashboard",
  editing: null,
  query: {},
});

function parse(): void {
  const [path, search = ""] = location.hash.replace(/^#\/?/, "").split("?", 2);
  route.query = Object.fromEntries(new URLSearchParams(search));
  const parts = path.split("/").filter(Boolean);
  const view = parts[0];
  if (view === "subscriptions") {
    route.view = "subscriptions";
    route.editing = parts[1] ? decodeURIComponent(parts[1]) : null;
  } else if (view === "settings" || view === "browser") {
    route.view = view;
    route.editing = null;
  } else {
    route.view = "dashboard";
    route.editing = null;
  }
}

export function navigate(path: string, replace = false): void {
  const hash = `#/${path.replace(/^\//, "")}`;
  if (location.hash === hash) return;
  if (replace) {
    history.replaceState(null, "", hash);
    parse();
  } else {
    location.hash = hash;
  }
}

export function initRouter(): void {
  window.addEventListener("hashchange", parse);
  parse();
}
