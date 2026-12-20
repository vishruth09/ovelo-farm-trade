import "@fontsource-variable/plus-jakarta-sans"; // self-hosted brand font (works offline, no third-party request)
import "@fontsource-variable/playfair-display"; // editorial serif, sign-in pages only
import "@fontsource-variable/playfair-display/wght-italic.css";
import type { ReactNode } from "react";
import { Link } from "react-router-dom";
import { useT } from "../i18n";
import { BrandLockup } from "./Brand";

/** Editorial sign-in layout: brand + form column on the left, photo panel with a short headline on the right (wide screens only). */
export function AuthLayout({ children }: { children: ReactNode }) {
  const t = useT();
  return (
    <div className="auth-page auth-editorial">
      <div className="auth-frame">
        <section className="auth-side">
          <Link to="/login" className="auth-brand" aria-label={t("app.name")}>
            <BrandLockup size={46} />
          </Link>
          <main id="main" className="auth-body">
            {children}
          </main>
          <footer className="auth-foot">{t("auth.rights", { y: new Date().getFullYear() })}</footer>
        </section>
        <aside className="auth-visual" aria-label={t("auth.edKicker")}>
          <div className="auth-visual-frame">
            <img className="auth-visual-img" src="/brand/login-showcase.webp" alt="" width={1254} height={1254} decoding="async" fetchPriority="low" />
            <div className="ed-caption">
              <p className="ed-kicker">{t("auth.edKicker")}</p>
              <h2 className="ed-headline">
                {t("auth.edLine1")}{" "}
                <br />
                <em>{t("auth.edLine2")}</em>
              </h2>
              <p className="ed-body">{t("auth.edBody")}</p>
            </div>
          </div>
        </aside>
      </div>
    </div>
  );
}
