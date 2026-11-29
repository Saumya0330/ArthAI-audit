import * as React from "react";
import { createBrowserRouter, Link, Outlet, RouterProvider, useRouteError } from "react-router-dom";
import { AppShell } from "./AppShell";
import { ErrorPanel } from "@/components/feedback/feedback";
import { Skeleton } from "@/components/ui/misc";

const lazyPage = (factory: () => Promise<{ default: React.ComponentType }>) => {
  const C = React.lazy(factory);
  return (
    <React.Suspense fallback={<PageFallback />}>
      <C />
    </React.Suspense>
  );
};

function PageFallback() {
  return (
    <div className="flex w-full flex-col gap-3 p-8" aria-busy>
      <Skeleton className="h-7 w-64" />
      <Skeleton className="h-4 w-96" />
      <Skeleton className="mt-4 h-64 w-full" />
    </div>
  );
}

function RouteError() {
  const err = useRouteError();
  return (
    <div className="p-8">
      <ErrorPanel error={err} title="This page failed to load" onRetry={() => window.location.reload()} />
    </div>
  );
}

export function NotFoundPage() {
  return (
    <main className="flex-1 p-10">
      <h1 className="text-title font-medium text-ink">Page not found</h1>
      <p className="mt-1 text-body text-muted">The link may be old, or the item belongs to another firm.</p>
      <Link to="/" className="mt-4 inline-block text-ink-blue hover:underline">
        Go to home
      </Link>
    </main>
  );
}

const router = createBrowserRouter(
  [
    {
      path: "/login",
      element: lazyPage(() => import("@/features/auth/pages/LoginPage")),
      errorElement: <RouteError />,
    },
    {
      element: <AppShell />,
      errorElement: <RouteError />,
      children: [
        { index: true, element: lazyPage(() => import("@/features/home/pages/HomePage")) },
        {
          path: "engagements",
          element: lazyPage(() => import("@/features/engagements/pages/EngagementsPage")),
          children: [{ path: "new", element: lazyPage(() => import("@/features/wizard/WizardDialog")) }],
        },
        { path: "clients", element: lazyPage(() => import("@/features/clients/pages/ClientsPage")) },
        { path: "clients/:clientId/*", element: lazyPage(() => import("@/features/clients/pages/ClientDetailPage")) },
        { path: "e/:engagementId/*", element: lazyPage(() => import("@/features/engagement/EngagementShell")) },
        { path: "library/*", element: lazyPage(() => import("@/features/library/LibraryPage")) },
        { path: "settings/*", element: lazyPage(() => import("@/features/settings/SettingsPage")) },
        { path: "*", element: <NotFoundPage /> },
      ],
    },
  ],
  {
    future: {
      v7_relativeSplatPath: true,
      v7_fetcherPersist: true,
      v7_normalizeFormMethod: true,
      v7_partialHydration: true,
      v7_skipActionErrorRevalidation: true,
    },
  },
);

export function AppRouter() {
  return <RouterProvider router={router} future={{ v7_startTransition: true }} />;
}

export { Outlet };
