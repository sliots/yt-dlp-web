import { ref } from "vue";

export type ThemePreference = "system" | "light" | "dark";
const KEY = "ytdlpweb.theme";
const media = window.matchMedia("(prefers-color-scheme: light)");

export const themePreference = ref<ThemePreference>(
  (localStorage.getItem(KEY) as ThemePreference | null) ?? "system",
);

function apply(): void {
  const pref = themePreference.value;
  const resolved = pref === "system" ? (media.matches ? "light" : "dark") : pref;
  document.documentElement.dataset.theme = resolved;
}

export function setTheme(pref: ThemePreference): void {
  themePreference.value = pref;
  localStorage.setItem(KEY, pref);
  apply();
}

export function initTheme(): void {
  media.addEventListener("change", apply);
  apply();
}
