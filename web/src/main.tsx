import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import App from "./App";
import { applyPrefs, cachedPrefs } from "./lib/prefs";
import "katex/dist/katex.min.css";
import "./index.css";

applyPrefs(cachedPrefs()); // тема применяется до первой отрисовки, без мигания

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <App />
  </StrictMode>,
);
