import React from "react";
import { Outlet } from "react-router-dom";
import { MobileNav } from "./components/MobileNav";
import { Sidebar } from "./components/Sidebar";
import { Topbar } from "./components/Topbar";

export const DashboardLayout = () => {
  return (
    <div className="relative flex min-h-screen overflow-hidden bg-background text-foreground">
      <div className="pointer-events-none absolute inset-x-0 top-0 h-56 bg-[radial-gradient(circle_at_top_left,_hsl(var(--primary)_/_0.14),_transparent_42%)]" />
      <div className="pointer-events-none absolute right-0 top-0 h-72 w-72 bg-[radial-gradient(circle,_hsl(var(--accent-cyan)_/_0.08),_transparent_62%)]" />
      <Sidebar />
      <div className="relative flex min-h-screen flex-1 flex-col overflow-hidden">
        <Topbar />
        <main className="relative flex-1 overflow-auto pb-28 lg:pb-0">
          <Outlet />
        </main>
      </div>
      <MobileNav />
    </div>
  );
};
