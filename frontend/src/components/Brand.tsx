import { useT } from "../i18n";
import { Loading } from "./ui";

/** Circle-and-leaf mark with "Ovelo" and the small "Farm & Trade" line. With textClassName="nav-label" the text hides when the sidebar collapses. */
export function BrandLockup({ size = 32, textClassName = "" }: { size?: number; textClassName?: string }) {
  return (
    <>
      <img className="brand-mark" src="/brand/ovelo-mark.png" alt="" width={size} height={size} />
      <span className={`brand-lockup-text ${textClassName}`.trim()}>
        <strong>Ovelo</strong>
        <small>Farm &amp; Trade</small>
      </span>
    </>
  );
}

/** The full logo image (mark + wordmark). `light` uses the white version for dark backgrounds. */
export function BrandLogo({ height = 56, light = false, className = "" }: { height?: number; light?: boolean; className?: string }) {
  const t = useT();
  return (
    <img
      className={`brand-logo ${className}`.trim()}
      src={light ? "/brand/ovelo-logo-white.png" : "/brand/ovelo-logo-full.png"}
      alt={t("app.name")}
      height={height}
      width={Math.round(height * 2.88)}
      decoding="async"
    />
  );
}

/** First screen while the session is restored: the logo above the usual loading line. */
export function BootScreen() {
  return (
    <div className="boot-screen">
      <BrandLogo height={64} />
      <Loading />
    </div>
  );
}
