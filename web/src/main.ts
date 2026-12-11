import { createApp } from "vue";
import App from "./App.vue";
import { initRouter } from "./router";
import { initStore } from "./store";
import { initTheme } from "./theme";
import "./styles/app.css";

initTheme();
initRouter();
createApp(App).mount("#app");
void initStore();
