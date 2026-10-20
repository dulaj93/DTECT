import React from "react";
import ReactDOM from "react-dom/client";
import { BrowserRouter } from "react-router-dom";
import App from "./App";
import { startLiveConnection, useStore } from "./store";
import { api } from "./api";
import type { Meta } from "./types";
import "./index.css";

startLiveConnection();
api.get<Meta>("/api/meta").then((meta) => useStore.setState({ meta })).catch(() => {});

ReactDOM.createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    <BrowserRouter>
      <App />
    </BrowserRouter>
  </React.StrictMode>,
);
