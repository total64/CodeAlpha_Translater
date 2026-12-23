import React from "react";
import { BrowserRouter, Navigate, Route, Routes } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { ThemeProvider } from "./contexts/ThemeContext";
import { ToastProvider } from "./contexts/ToastContext";
import { WorkspaceProvider } from "./contexts/WorkspaceContext";
import { AppShell } from "./layouts/AppShell";
import { TranslatePage } from "./pages/TranslatePage";
import { DocumentsPage } from "./pages/DocumentsPage";
import { ImagesPage } from "./pages/ImagesPage";
import { VoicePage } from "./pages/VoicePage";
import { SettingsPage } from "./pages/SettingsPage";
import { AboutPage } from "./pages/AboutPage";

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      retry: 1,
      refetchOnWindowFocus: false,
    },
  },
});

export function App() {
  return (
    <QueryClientProvider client={queryClient}>
      <ThemeProvider>
        <ToastProvider>
          <WorkspaceProvider>
            <BrowserRouter>
              <AppShell>
                <Routes>
                  <Route path="/" element={<Navigate to="/translate" replace />} />
                  <Route path="/translate" element={<TranslatePage />} />
                  <Route path="/documents" element={<DocumentsPage />} />
                  <Route path="/images" element={<ImagesPage />} />
                  <Route path="/audio" element={<VoicePage />} />
                  <Route path="/voice" element={<Navigate to="/audio" replace />} />
                  <Route path="/about" element={<AboutPage />} />
                  <Route path="/settings" element={<SettingsPage />} />
                  <Route path="*" element={<Navigate to="/translate" replace />} />
                </Routes>
              </AppShell>
            </BrowserRouter>
          </WorkspaceProvider>
        </ToastProvider>
      </ThemeProvider>
    </QueryClientProvider>
  );
}

export default App;
