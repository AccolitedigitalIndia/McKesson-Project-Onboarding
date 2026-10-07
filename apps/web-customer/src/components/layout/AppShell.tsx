import type { ReactNode } from "react";
import { TopNav } from "./TopNav";

interface AppShellProps {
  children: ReactNode;
  sidebar?: ReactNode;
  onSaveAndExit?: () => void;
}

export function AppShell({ children, sidebar, onSaveAndExit }: AppShellProps) {
  return (
    <div className="flex min-h-screen flex-col">
      <TopNav onSaveAndExit={onSaveAndExit} />
      <div className="flex flex-1 overflow-hidden">
        {sidebar}
        <main className="flex-1 overflow-y-auto p-6">{children}</main>
      </div>
    </div>
  );
}
