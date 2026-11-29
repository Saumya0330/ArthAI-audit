import * as React from "react";
import { MutationCache, QueryCache, QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { ReactQueryDevtools } from "@tanstack/react-query-devtools";
import { Toaster, toast } from "sonner";
import { ApiError } from "@/api/errors";
import { TooltipProvider } from "@/components/ui/overlay";
import { useAppearance } from "./theme";

function globalToast(error: unknown) {
  if (!(error instanceof ApiError)) return;
  if (error.status === 502 || error.status === 503) {
    toast.error("The server is busy. Try again.", { id: "server-busy" });
  } else if (error.isNetwork) {
    toast.error("You appear to be offline. Check the connection and try again.", { id: "offline" });
  }
}

export const queryClient = new QueryClient({
  queryCache: new QueryCache({ onError: globalToast }),
  mutationCache: new MutationCache({ onError: globalToast }),
  defaultOptions: {
    queries: {
      staleTime: 30_000,
      refetchOnWindowFocus: false,
      retry: (count, err) => {
        if (err instanceof ApiError && err.status >= 400 && err.status < 500) return false;
        return count < 2;
      },
    },
  },
});

export function Providers({ children }: { children: React.ReactNode }) {
  const appearance = useAppearance();
  return (
    <QueryClientProvider client={queryClient}>
      <TooltipProvider delayDuration={250}>
        {children}
        <Toaster
          position="bottom-center"
          theme={appearance.theme === "system" ? "system" : appearance.theme}
          toastOptions={{
            classNames: {
              toast: "!rounded-panel !border !border-rule !bg-surface !text-ink !font-ui !shadow-overlay",
              description: "!text-muted",
            },
          }}
        />
      </TooltipProvider>
      {import.meta.env.DEV && <ReactQueryDevtools initialIsOpen={false} buttonPosition="bottom-left" />}
    </QueryClientProvider>
  );
}
