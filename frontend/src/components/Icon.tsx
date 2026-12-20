/** One line-icon set (lucide) for the whole app: 20px, stroke 1.75, muted grey unless the parent sets a colour.
 *  The emoji names the app used before map onto lucide icons here, so call sites stay readable. */
import {
  AlertTriangle, BookOpen, Building2, CalendarDays, Camera, Check, CheckCircle2, Cloud, Compass, FileText, HardHat,
  Hourglass, House, IdCard, Image, Inbox, IndianRupee, LineChart, Mail, MailOpen, MessageCircle, Mic, Minus, Package,
  Paperclip, Pill, Plug, Plus, Radio, Receipt, Repeat, Scale, ScrollText, Search, Settings, ShieldCheck, ShoppingBasket,
  ShoppingCart, Sprout, Square, Star, Stethoscope, Store, Tag, Truck, User, Wallet, Warehouse, Wrench, X, Bird, Bell,
  ListChecks, type LucideIcon,
} from "lucide-react";

export const EMOJI_ICONS: Record<string, LucideIcon> = {
  "🏠": House, "🏡": House, "🩺": Stethoscope, "➕": Plus, "➖": Minus, "✅": CheckCircle2, "🔔": Bell, "🔧": Wrench,
  "📦": Package, "👷": HardHat, "₹": IndianRupee, "📈": LineChart, "📡": Radio, "💬": MessageCircle, "🛒": ShoppingCart,
  "🧺": ShoppingBasket, "📃": Receipt, "🏪": Store, "📥": Inbox, "🛡️": ShieldCheck, "✉️": Mail, "👤": User, "🌱": Sprout,
  "📭": MailOpen, "🔍": Search, "🏷️": Tag, "🪪": IdCard, "⚖️": Scale, "⭐": Star, "📜": ScrollText, "⚙️": Settings,
  "📄": FileText, "🏚️": Warehouse, "🐣": Bird, "🔌": Plug, "✓": Check, "🏢": Building2, "🧾": Receipt, "💰": Wallet,
  "🎤": Mic, "⚠️": AlertTriangle, "⚠": AlertTriangle, "📅": CalendarDays, "🚚": Truck, "📒": BookOpen, "🔁": Repeat,
  "💊": Pill, "⏳": Hourglass, "📷": Camera, "⏹": Square, "🖼️": Image, "📎": Paperclip, "☁️": Cloud, "🧭": Compass,
  "✕": X, "📋": ListChecks,
};

type Props = { size?: number; className?: string; label?: string; strokeWidth?: number };

/** `<Icon e="➕" />` (legacy emoji name) or `<Icon as={Plus} />`. Decorative unless `label` is given. */
export function Icon({ e, as, size = 20, className = "", label, strokeWidth = 1.75 }: Props & { e?: string; as?: LucideIcon }) {
  const C = as || (e ? EMOJI_ICONS[e] : undefined) || Sprout;
  return <C size={size} strokeWidth={strokeWidth} className={`icon ${className}`} aria-hidden={label ? undefined : true} aria-label={label} role={label ? "img" : undefined} focusable={false} />;
}
