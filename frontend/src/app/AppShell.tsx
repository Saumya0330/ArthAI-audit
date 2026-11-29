import * as React from "react";
import { Link, NavLink, Navigate, Outlet, useLocation, useNavigate } from "react-router-dom";
import { LogOut, Monitor, Moon, Plus, Search, Settings, Sun, UserRound } from "lucide-react";
import { cn } from "@/lib/utils";
import { Button } from "@/components/ui/button";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
  Tooltip,
} from "@/components/ui/overlay";
import { Kbd } from "@/components/ui/misc";
import { setSession, useSession } from "@/features/auth/session";
import { setAppearance, useAppearance, type ThemeMode } from "./theme";
import { CommandPalette } from "@/features/command/CommandPalette";
import { OfflineBanner } from "@/components/feedback/OfflineBanner";
import { RunTray } from "@/features/runs/RunTray";

export function Logo({ className }: { className?: string }) {
  return (
    <span className={cn("margin-rule inline-flex items-center pl-2.5", className)}>
      <span className="text-[17px] font-bold leading-none tracking-tight text-ink">ArthAI</span>
    </span>
  );
}

const NAV = [
  { to: "/", label: "Home", end: true },
  { to: "/engagements", label: "Engagements" },
  { to: "/clients", label: "Clients" },
  { to: "/library", label: "Library" },
];

function ThemeToggle() {
  const { theme } = useAppearance();
  const next: Record<ThemeMode, ThemeMode> = { system: "light", light: "dark", dark: "system" };
  const Icon = theme === "light" ? Sun : theme === "dark" ? Moon : Monitor;
  const label = { system: "Theme: follows your system", light: "Theme: light", dark: "Theme: dark" }[theme];
  return (
    <Tooltip content={label}>
      <Button variant="subtle" size="icon" aria-label={label} onClick={() => setAppearance({ theme: next[theme] })}>
        <Icon />
      </Button>
    </Tooltip>
  );
}

export function TopBar({ onOpenPalette }: { onOpenPalette: () => void }) {
  const session = useSession();
  const navigate = useNavigate();
  const location = useLocation();
  return (
    <header className="z-20 flex h-14 shrink-0 items-center justify-between gap-3 border-b border-rule bg-surface px-4">
      <div className="flex min-w-0 items-center gap-6">
        <Link to="/" aria-label="ArthAI home">
          <Logo />
        </Link>
        <nav className="hidden items-center gap-0.5 md:flex" aria-label="Main">
          {NAV.map((n) => (
            <NavLink
              key={n.to}
              to={n.to}
              end={n.end}
              className={({ isActive }) =>
                cn(
                  "rounded-input px-2.5 py-1.5 text-body transition-colors",
                  isActive || (n.to === "/engagements" && location.pathname.startsWith("/e/"))
                    ? "bg-sunk font-medium text-ink"
                    : "text-muted hover:text-ink",
                )
              }
            >
              {n.label}
            </NavLink>
          ))}
        </nav>
      </div>
      <div className="flex items-center gap-2">
        <button
          type="button"
          onClick={onOpenPalette}
          className="hidden h-8 w-72 items-center gap-2 rounded-input border border-rule bg-paper px-2.5 text-left text-body text-muted hover:border-muted/50 lg:flex"
        >
          <Search className="h-4 w-4" />
          <span className="flex-1">Search or jump to…</span>
          <Kbd>Ctrl K</Kbd>
        </button>
        <Button variant="subtle" size="icon" className="lg:hidden" aria-label="Search" onClick={onOpenPalette}>
          <Search />
        </Button>
        <Button variant="primary" onClick={() => navigate("/engagements/new", { state: { background: location } })}>
          <Plus /> <span className="hidden sm:inline">New engagement</span>
        </Button>
        <div className="mx-1 h-5 w-px bg-rule" />
        <ThemeToggle />
        <DropdownMenu>
          <DropdownMenuTrigger asChild>
            <button
              className="flex items-center gap-2 rounded-input px-1.5 py-1 text-body text-ink hover:bg-sunk"
              aria-label="Account menu"
            >
              <span className="flex h-7 w-7 items-center justify-center rounded-full bg-ink text-meta font-medium text-paper">
                {(session?.email ?? "?").slice(0, 1).toUpperCase()}
              </span>
              <span className="hidden max-w-[14rem] truncate xl:inline">{session?.email}</span>
            </button>
          </DropdownMenuTrigger>
          <DropdownMenuContent className="w-64">
            <DropdownMenuLabel>
              <span className="block truncate text-body font-medium text-ink">{session?.email}</span>
              <span className="block truncate">{session?.firmName}</span>
            </DropdownMenuLabel>
            <DropdownMenuSeparator />
            <DropdownMenuItem onSelect={() => navigate("/settings/firm")}>
              <Settings /> Settings
            </DropdownMenuItem>
            <DropdownMenuItem
              onSelect={() => {
                setSession(null);
                navigate("/login");
              }}
            >
              <UserRound /> Switch user
            </DropdownMenuItem>
            <DropdownMenuItem
              onSelect={() => {
                setSession(null);
                navigate("/login");
              }}
            >
              <LogOut /> Sign out
            </DropdownMenuItem>
          </DropdownMenuContent>
        </DropdownMenu>
      </div>
    </header>
  );
}

/** Route guard + firm chrome. Engagement routes nest their own shell inside the Outlet. */
export function AppShell() {
  const session = useSession();
  const location = useLocation();
  const [paletteOpen, setPaletteOpen] = React.useState(false);

  React.useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setPaletteOpen((o) => !o);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  if (!session)
    return <Navigate to={`/login?next=${encodeURIComponent(location.pathname + location.search)}`} replace />;

  return (
    <div className="flex h-dvh flex-col overflow-hidden">
      <TopBar onOpenPalette={() => setPaletteOpen(true)} />
      <OfflineBanner />
      <div className="relative flex min-h-0 flex-1">
        <Outlet />
      </div>
      <CommandPalette open={paletteOpen} onOpenChange={setPaletteOpen} />
      <RunTray />
    </div>
  );
}

/** Scrollable page container for firm-context pages. */
export function Page({ children, className, wide }: { children: React.ReactNode; className?: string; wide?: boolean }) {
  return (
    <main className="min-w-0 flex-1 overflow-y-auto">
      <div
        className={cn(
          "mx-auto flex flex-col gap-6 px-4 py-6 md:px-8 md:py-8",
          wide ? "max-w-[1440px]" : "max-w-[1200px]",
          className,
        )}
      >
        {children}
      </div>
    </main>
  );
}

export function PageHeader({
  title,
  subtitle,
  actions,
  className,
}: {
  title: React.ReactNode;
  subtitle?: React.ReactNode;
  actions?: React.ReactNode;
  className?: string;
}) {
  return (
    <div className={cn("flex flex-wrap items-end justify-between gap-3", className)}>
      <div className="min-w-0">
        <h1 className="text-title font-medium text-ink">{title}</h1>
        {subtitle && <div className="mt-1 text-body text-muted">{subtitle}</div>}
      </div>
      {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
    </div>
  );
}
