import * as React from "react";
import ReactDOM from "react-dom/client";
import "./styles/globals.css";
import { Providers } from "./app/providers";
import { AppRouter } from "./app/router";
import { applyAppearance } from "./app/theme";

applyAppearance();

ReactDOM.createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    <Providers>
      <AppRouter />
    </Providers>
  </React.StrictMode>,
);
