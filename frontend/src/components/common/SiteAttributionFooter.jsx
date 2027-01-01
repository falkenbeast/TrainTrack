/**
 * Shared global footer rendered exactly once on every main page:
 * - Live Map & Station Explorer (normal flow docked below map workspace via AppLayout)
 * - Travel Tools & About (normal flow at bottom of scrolling content)
 */
export default function SiteAttributionFooter({
  variant = "default",
  className = "",
}) {
  const classes = [
    "tt-site-footer",
    variant === "map" ? "tt-site-footer--map" : "",
    className,
  ]
    .filter(Boolean)
    .join(" ");

  return (
    <footer
      className={classes}
      aria-label="Global footer"
      data-testid="global-attribution-footer"
    >
      <div className="tt-site-footer-attribution" data-testid="footer-attribution-line">
        <span>
          {"Live train data: "}
          <a
            href="https://loko.devh.in/"
            target="_blank"
            rel="noopener noreferrer"
            className="tt-site-footer-link"
          >
            Loko
          </a>
          {" · Travel Tools & analytics: "}
          <a
            href="https://transit.bengawalk.com/"
            target="_blank"
            rel="noopener noreferrer"
            className="tt-site-footer-link"
          >
            Transit Radar, Bengawalk
          </a>
          {" · "}
          <a
            href="https://enquiry.indianrail.gov.in/mntes/"
            target="_blank"
            rel="noopener noreferrer"
            className="tt-site-footer-link"
          >
            NTES
          </a>
          {" fallback"}
        </span>
      </div>
      <div className="tt-site-footer-bottom" data-testid="footer-copyright-row">
        <span className="tt-site-footer-copy-left">
          © 2027 TrainTrack. Built for{" "}
          <a
            href="https://falkenbeast.in/"
            target="_blank"
            rel="noopener noreferrer"
            className="tt-site-footer-link"
          >
            falkenbeast.in
          </a>
          .
        </span>
        <span className="tt-site-footer-copy-right">Falkenbeast Labs</span>
      </div>
    </footer>
  );
}
