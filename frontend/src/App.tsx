import { lazy, Suspense, type ReactNode } from "react";
import { Navigate, Route, Routes, useLocation } from "react-router-dom";
import { Layout } from "./components/Layout";
import { Loading } from "./components/ui";
import { BootScreen } from "./components/Brand";
import { useAuth } from "./lib/auth";
import { ForgotPasswordPage, LoginPage, RegisterPage } from "./pages/Auth";
import { HomePage } from "./pages/Home";
import { RecordPage } from "./pages/Record";
import { AlertsPage, NotFoundPage, NotificationsPage, ProfilePage, SyncPage } from "./pages/Shared";

// Heavier, desktop-oriented areas are code-split so phones download less up front.
const FarmPage = lazy(() => import("./pages/Farm").then((m) => ({ default: m.FarmPage })));
const CreateFarmPage = lazy(() => import("./pages/Farm").then((m) => ({ default: m.CreateFarmPage })));
const FarmsListPage = lazy(() => import("./pages/Farm").then((m) => ({ default: m.FarmsListPage })));
const BatchPage = lazy(() => import("./pages/Batch").then((m) => ({ default: m.BatchPage })));
const TasksPage = lazy(() => import("./pages/Operations").then((m) => ({ default: m.TasksPage })));
const HealthPage = lazy(() => import("./pages/Operations").then((m) => ({ default: m.HealthPage })));
const MaintenancePage = lazy(() => import("./pages/Operations").then((m) => ({ default: m.MaintenancePage })));
const InventoryPage = lazy(() => import("./pages/Operations").then((m) => ({ default: m.InventoryPage })));
const WorkersPage = lazy(() => import("./pages/Operations").then((m) => ({ default: m.WorkersPage })));
const FinancePage = lazy(() => import("./pages/Finance").then((m) => ({ default: m.FinancePage })));
const AnalyticsPage = lazy(() => import("./pages/Finance").then((m) => ({ default: m.AnalyticsPage })));
const SensorsPage = lazy(() => import("./pages/Finance").then((m) => ({ default: m.SensorsPage })));
const MarketPage = lazy(() => import("./pages/Shop").then((m) => ({ default: m.MarketPage })));
const ListingPage = lazy(() => import("./pages/Shop").then((m) => ({ default: m.ListingPage })));
const CartPage = lazy(() => import("./pages/Shop").then((m) => ({ default: m.CartPage })));
const OrdersPage = lazy(() => import("./pages/Market").then((m) => ({ default: m.OrdersPage })));
const OrderPage = lazy(() => import("./pages/Market").then((m) => ({ default: m.OrderPage })));
const SellerPage = lazy(() => import("./pages/Market").then((m) => ({ default: m.SellerPage })));
const FindWorkPage = lazy(() => import("./pages/Jobs").then((m) => ({ default: m.FindWorkPage })));
const JobDetailPage = lazy(() => import("./pages/Jobs").then((m) => ({ default: m.JobDetailPage })));
const MyApplicationsPage = lazy(() => import("./pages/Jobs").then((m) => ({ default: m.MyApplicationsPage })));
const InvitesPage = lazy(() => import("./pages/Jobs").then((m) => ({ default: m.InvitesPage })));
const WorkerProfilePage = lazy(() => import("./pages/Jobs").then((m) => ({ default: m.WorkerProfilePage })));
const HiringPage = lazy(() => import("./pages/Jobs").then((m) => ({ default: m.HiringPage })));
const VetFarmsPage = lazy(() => import("./pages/Vet").then((m) => ({ default: m.VetFarmsPage })));
const VetConnectionsPage = lazy(() => import("./pages/Vet").then((m) => ({ default: m.VetConnectionsPage })));
const VetProfilePage = lazy(() => import("./pages/Vet").then((m) => ({ default: m.VetProfilePage })));
const FarmVetsPage = lazy(() => import("./pages/Vet").then((m) => ({ default: m.FarmVetsPage })));
const BuyerProfilePage = lazy(() => import("./pages/Buyer").then((m) => ({ default: m.BuyerProfilePage })));
const SavedPage = lazy(() => import("./pages/Buyer").then((m) => ({ default: m.SavedPage })));
const SuppliersPage = lazy(() => import("./pages/Buyer").then((m) => ({ default: m.SuppliersPage })));
const SupplierPage = lazy(() => import("./pages/Buyer").then((m) => ({ default: m.SupplierPage })));
const AdminPage = lazy(() => import("./pages/Admin").then((m) => ({ default: m.AdminPage })));

function RequireAuth({ children }: { children: ReactNode }) {
  const { user, loading } = useAuth();
  const loc = useLocation();
  if (loading) return <BootScreen />;
  if (!user) return <Navigate to="/login" replace state={{ from: loc.pathname }} />;
  return <>{children}</>;
}

function RequireRole({ roles, children }: { roles: string[]; children: ReactNode }) {
  const { user } = useAuth();
  // UX guard only — every endpoint enforces permissions on the server.
  if (!user?.roles.some((r) => roles.includes(r))) return <Navigate to="/" replace />;
  return <>{children}</>;
}

function GuestOnly({ children }: { children: ReactNode }) {
  const { user, loading } = useAuth();
  if (loading) return <BootScreen />;
  return user ? <Navigate to="/" replace /> : <>{children}</>;
}

export default function App() {
  return (
    <Suspense fallback={<Loading />}>
      <Routes>
        <Route path="/login" element={<GuestOnly><LoginPage /></GuestOnly>} />
        <Route path="/register" element={<GuestOnly><RegisterPage /></GuestOnly>} />
        <Route path="/forgot-password" element={<GuestOnly><ForgotPasswordPage /></GuestOnly>} />
        <Route element={<RequireAuth><Layout /></RequireAuth>}>
          <Route index element={<HomePage />} />
          <Route path="record" element={<RecordPage />} />
          <Route path="farm" element={<FarmPage />} />
          <Route path="farms" element={<FarmsListPage />} />
          <Route path="farms/new" element={<RequireRole roles={["farm_owner", "admin"]}><CreateFarmPage /></RequireRole>} />
          <Route path="batches/:id" element={<BatchPage />} />
          <Route path="tasks" element={<TasksPage />} />
          <Route path="health" element={<HealthPage />} />
          <Route path="maintenance" element={<MaintenancePage />} />
          <Route path="inventory" element={<InventoryPage />} />
          <Route path="workers" element={<WorkersPage />} />
          <Route path="hiring" element={<HiringPage />} />
          <Route path="jobs" element={<FindWorkPage />} />
          <Route path="jobs/applications" element={<MyApplicationsPage />} />
          <Route path="jobs/invites" element={<InvitesPage />} />
          <Route path="jobs/profile" element={<WorkerProfilePage />} />
          <Route path="jobs/:id" element={<JobDetailPage />} />
          <Route path="finance" element={<FinancePage />} />
          <Route path="analytics" element={<AnalyticsPage />} />
          <Route path="assistant" element={<Navigate to="/" replace />} />
          <Route path="sensors" element={<SensorsPage />} />
          <Route path="alerts" element={<AlertsPage />} />
          <Route path="notifications" element={<NotificationsPage />} />
          <Route path="sync" element={<SyncPage />} />
          <Route path="profile" element={<ProfilePage />} />
          <Route path="vet/farms" element={<RequireRole roles={["veterinarian"]}><VetFarmsPage /></RequireRole>} />
          <Route path="vet/connections" element={<RequireRole roles={["veterinarian"]}><VetConnectionsPage /></RequireRole>} />
          <Route path="vet/profile" element={<RequireRole roles={["veterinarian"]}><VetProfilePage /></RequireRole>} />
          <Route path="farm/vets" element={<FarmVetsPage />} />
          <Route path="market" element={<MarketPage />} />
          <Route path="market/listings/:id" element={<ListingPage />} />
          <Route path="market/suppliers" element={<SuppliersPage />} />
          <Route path="market/suppliers/:id" element={<SupplierPage />} />
          <Route path="saved" element={<RequireRole roles={["buyer", "seller"]}><SavedPage /></RequireRole>} />
          <Route path="buyer/profile" element={<RequireRole roles={["buyer"]}><BuyerProfilePage /></RequireRole>} />
          <Route path="cart" element={<CartPage />} />
          <Route path="orders" element={<OrdersPage />} />
          <Route path="orders/:id" element={<OrderPage />} />
          <Route path="market/orders/:id" element={<OrderPage />} />
          <Route path="seller" element={<RequireRole roles={["seller"]}><SellerPage /></RequireRole>} />
          <Route path="admin" element={<RequireRole roles={["admin"]}><AdminPage /></RequireRole>} />
          <Route path="*" element={<NotFoundPage />} />
        </Route>
      </Routes>
    </Suspense>
  );
}
