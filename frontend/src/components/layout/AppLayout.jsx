import BrandBadge from "./BrandBadge";
import FloatingNavIsland from "./FloatingNavIsland";

export default function AppLayout({
  activePage,
  onSelectPage,
  children,
}) {
  return (
    <div className="tt-app-shell" data-active-page={activePage}>
      <FloatingNavIsland
        activePage={activePage}
        onSelectPage={onSelectPage}
      />

      <BrandBadge />

      <main className="tt-content-area">{children}</main>
    </div>
  );
}
