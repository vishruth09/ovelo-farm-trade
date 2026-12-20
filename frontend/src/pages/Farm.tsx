import { useEffect, useState, type FormEvent } from "react";
import { House, MapPin, Plus, RefreshCw } from "lucide-react";
import { useAuth } from "../lib/auth";
import { useNavigate } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Button, Card, Check, EmptyState, ErrorBox, Field, LinkButton, Loading, Modal, Notice, PageHeader, Select, StatusBadge, Table, Tabs, TextArea, clean } from "../components/ui";
import { Icon } from "../components/Icon";
import { useEnumLabel, useT } from "../i18n";
import { ApiError, get, patch, post, put } from "../lib/api";
import { BREEDS, CONTRACT_TYPES, INDEPENDENT, OTHER, type ContractType } from "../lib/batchOptions";
import { ageBetween } from "../lib/growth";
import { WeightCalculator } from "../components/WeightCalculator";
import { farmCaps, useBatches, useFarm, useMeta, useSheds } from "../lib/farm";
import { fmt, today } from "../lib/format";
import type { Farm, Shed } from "../lib/types";
import { Documents } from "./Shared";

/** Feet <-> metres for shed sizes: the form uses feet (common for Indian sheds); the database stores metres. */
const FT_PER_M = 3.28084;
const mToFt = (m: string | number | null | undefined) => (m === null || m === undefined || m === "" ? "" : String(Math.round(Number(m) * FT_PER_M * 10) / 10));
const ftToM = (ft: string) => (ft === "" ? "" : (Number(ft) / FT_PER_M).toFixed(2));

export function farmLocation(f: Pick<Farm, "village" | "district" | "state">) {
  return [f.village, f.district, f.state].filter(Boolean).join(", ");
}

/** All farms the user can open, each with its location; owners can add another farm here. */
export function FarmsListPage() {
  const t = useT();
  const nav = useNavigate();
  const { hasRole } = useAuth();
  const { farms, farmId, setFarmId, loading } = useFarm();
  const canCreate = hasRole("farm_owner") || hasRole("admin");
  if (loading) return <Loading />;
  const open = (id: number) => {
    setFarmId(id);
    nav("/farm");
  };
  return (
    <>
      <PageHeader title={t("farms.title")} subtitle={t("farms.subtitle")} actions={canCreate && <LinkButton to="/farms/new"><Plus size={18} strokeWidth={2} aria-hidden /> {t("farms.add")}</LinkButton>} />
      {farms.length === 0 ? (
        <Card>
          <EmptyState icon="🏡" title={t("empty.farms")} body={t("farms.emptyBody")} action={canCreate && <LinkButton to="/farms/new" size="lg">{t("farm.create")}</LinkButton>} />
        </Card>
      ) : (
        <div className="farm-cards">
          {farms.map((f) => {
            const loc = farmLocation(f);
            const current = f.id === farmId;
            return (
              <article key={f.id} className={`card farm-card${current ? " is-current" : ""}`}>
                <div className="farm-card-head">
                  <span className="farm-card-icon" aria-hidden><House size={20} strokeWidth={1.75} /></span>
                  <div className="farm-card-title">
                    <h2>{f.name}</h2>
                    <p className={loc ? "farm-card-loc" : "farm-card-loc muted"}>
                      <MapPin size={14} strokeWidth={1.75} aria-hidden /> {loc || t("farm.noLocation")}
                    </p>
                  </div>
                  {current && <span className="setup-pill">{t("farms.current")}</span>}
                </div>
                <dl className="farm-card-stats">
                  <div><dt>{t("farms.sheds")}</dt><dd>{fmt.int(f.shed_count)}</dd></div>
                  <div><dt>{t("farms.activeBatches")}</dt><dd>{fmt.int(f.active_batches)}</dd></div>
                  <div><dt>{t("farm.capacity")}</dt><dd>{f.capacity_birds ? fmt.int(f.capacity_birds) : "—"}</dd></div>
                </dl>
                <div className="farm-card-foot">
                  <small className="muted">{t(`farmRole.${f.my_role}`)}</small>
                  <Button size="sm" variant={current ? "secondary" : "primary"} onClick={() => open(f.id)}>
                    {current ? t("farms.openCurrent") : t("farms.open")}
                  </Button>
                </div>
              </article>
            );
          })}
        </div>
      )}
    </>
  );
}

export function CreateFarmPage() {
  const t = useT();
  const label = useEnumLabel();
  const nav = useNavigate();
  const qc = useQueryClient();
  const { farms, setFarmId } = useFarm();
  const { data: meta } = useMeta();
  const [f, setF] = useState({ name: "", poultry_type: "broiler", farm_type: "independent", address: "", village: "", district: "", state: "", pincode: "", contact_name: "", contact_phone: "", capacity_birds: "", area_sq_m: "" });
  const [err, setErr] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setErr(null);
    try {
      const farm = await post<Farm>("/farms", clean({ ...f, capacity_birds: f.capacity_birds ? Number(f.capacity_birds) : "" }));
      await qc.invalidateQueries({ queryKey: ["farms"] });
      setFarmId(farm.id);
      nav("/farm?new=1");
    } catch (e) {
      setErr(e);
    } finally {
      setBusy(false);
    }
  };
  const b = (k: keyof typeof f) => ({ value: f[k], onChange: (e: { target: { value: string } }) => setF({ ...f, [k]: e.target.value }) });
  return (
    <>
      <PageHeader title={farms.length ? t("farms.addAnother") : t("farm.create")} subtitle={farms.length ? t("farms.addAnotherSub", { n: farms.length }) : t("farm.createSub")} />
      <Card>
        <form onSubmit={submit} className="form">
          <Field label={t("farm.name")} required {...b("name")} />
          <div className="form-grid">
            <Select label={t("farm.poultryType")} required {...b("poultry_type")} options={(meta?.poultry_types || ["broiler"]).map((x) => ({ value: x, label: label(x) }))} />
            <Select label={t("farm.farmType")} required {...b("farm_type")} options={(meta?.farm_types || ["independent"]).map((x) => ({ value: x, label: label(x) }))} hint={t("farm.farmTypeHint")} />
            <Field label={t("farm.address")} {...b("address")} placeholder={t("farm.addressEg")} />
            <Field label={t("farm.village")} {...b("village")} />
            <Field label={t("farm.district")} {...b("district")} />
            <Field label={t("farm.state")} {...b("state")} />
            <Field label={t("farm.pincode")} inputMode="numeric" pattern="[0-9]{4,10}" {...b("pincode")} />
            <Field label={t("farm.contactName")} {...b("contact_name")} />
            <Field label={t("farm.contactPhone")} type="tel" {...b("contact_phone")} />
            <Field label={t("farm.capacity")} type="number" min="0" {...b("capacity_birds")} />
            <Field label={t("farm.area")} type="number" min="0" step="0.01" {...b("area_sq_m")} />
          </div>
          <ErrorBox error={err} />
          <Button type="submit" size="lg" loading={busy}>
            {t("farm.create")}
          </Button>
        </form>
      </Card>
    </>
  );
}

type FarmTab = "sheds" | "batches" | "members" | "equipment" | "companies" | "settings" | "documents";

export function FarmPage() {
  const t = useT();
  const { farm, farms } = useFarm();
  const caps = farmCaps(farm);
  const [tab, setTab] = useState<FarmTab>("sheds");
  if (!farm) return <EmptyState icon="🏡" title={t("empty.farms")} action={<LinkButton to="/farms/new">{t("farm.create")}</LinkButton>} />;
  const tabs: { id: FarmTab; label: string }[] = [
    { id: "sheds", label: t("farm.tab.sheds") },
    { id: "batches", label: t("farm.tab.batches") },
    { id: "equipment", label: t("farm.tab.equipment") },
  ];
  if (caps.manage) tabs.push({ id: "members", label: t("farm.tab.members") });
  if (caps.manage && farm.farm_type !== "independent") tabs.push({ id: "companies", label: t("farm.tab.companies") });
  if (caps.manage) tabs.push({ id: "settings", label: t("farm.tab.settings") });
  tabs.push({ id: "documents", label: t("farm.tab.documents") });
  const location = farmLocation(farm);
  return (
    <>
      <PageHeader
        title={farm.name}
        subtitle={`${location || t("farm.noLocation")} · ${t(`farmRole.${farm.my_role}`)}`}
        actions={<LinkButton to="/farms" variant="secondary">{farms.length > 1 ? t("farms.switch", { n: farms.length }) : t("farms.title")}</LinkButton>}
      />
      <Tabs value={tab} onChange={setTab} tabs={tabs} />
      {tab === "sheds" && <ShedsTab farm={farm} />}
      {tab === "batches" && <BatchesTab farm={farm} />}
      {tab === "equipment" && <EquipmentTab farm={farm} />}
      {tab === "members" && <MembersTab farm={farm} />}
      {tab === "companies" && <CompaniesTab farm={farm} />}
      {tab === "settings" && <SettingsTab farm={farm} />}
      {tab === "documents" && (
        <Card title={t("farm.tab.documents")}>
          <Documents entityType="farm" entityId={farm.id} canUpload={caps.ops || caps.health} />
        </Card>
      )}
    </>
  );
}

function ShedsTab({ farm }: { farm: Farm }) {
  const t = useT();
  const caps = farmCaps(farm);
  const qc = useQueryClient();
  const { data: sheds, isLoading, error } = useSheds(farm.id);
  const [open, setOpen] = useState(false);
  const [edit, setEdit] = useState<Shed | null>(null);
  const [f, setF] = useState({ name: "", capacity_birds: "", length_m: "", width_m: "", housing_type: "" });
  const [err, setErr] = useState<unknown>(null);
  const start = (s: Shed | null) => {
    setEdit(s);
    setF(s ? { name: s.name.trim(), capacity_birds: String(s.capacity_birds), length_m: mToFt(s.length_m), width_m: mToFt(s.width_m), housing_type: s.housing_type || "" } : { name: "", capacity_birds: "", length_m: "", width_m: "", housing_type: "" });
    setErr(null);
    setOpen(true);
  };
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    try {
      const body = clean({ ...f, name: f.name.trim(), capacity_birds: Number(f.capacity_birds), length_m: ftToM(f.length_m), width_m: ftToM(f.width_m) });
      if (edit) await patch(`/farms/${farm.id}/sheds/${edit.id}`, { ...body, version: edit.version });
      else await post(`/farms/${farm.id}/sheds`, body);
      qc.invalidateQueries({ queryKey: ["sheds", farm.id] });
      qc.invalidateQueries({ queryKey: ["farms"] });
      setOpen(false);
    } catch (e) {
      setErr(e);
    }
  };
  if (isLoading) return <Loading />;
  return (
    <Card title={t("farm.tab.sheds")} actions={caps.manage && <Button onClick={() => start(null)}><Icon e="➕" /> {t("shed.add")}</Button>}>
      <ErrorBox error={error} />
      {!sheds?.length ? (
        <EmptyState icon="🏚️" title={t("empty.sheds")} body={t("empty.shedsBody")} action={caps.manage && <Button size="lg" onClick={() => start(null)}>{t("shed.add")}</Button>} />
      ) : (
        <Table
          rows={sheds}
          rowKey={(s) => s.id}
          columns={[
            { key: "name", label: t("shed.name") },
            { key: "capacity_birds", label: t("shed.capacity"), align: "right", render: (s) => fmt.int(s.capacity_birds) },
            { key: "dims", label: t("shed.dimensions"), render: (s) => (s.length_m && s.width_m ? `${mToFt(s.length_m)} × ${mToFt(s.width_m)} ft` : "—") },
            { key: "batch", label: t("shed.currentBatch"), render: (s) => (s.current_batch ? <LinkButton to={`/batches/${s.current_batch.id}`} variant="ghost">{s.current_batch.code}</LinkButton> : <span className="muted">{t("shed.empty")}</span>) },
            { key: "status", label: t("common.status"), render: (s) => <StatusBadge s={s.status} /> },
            ...(caps.manage ? [{ key: "edit", label: "", render: (s: Shed) => <Button size="sm" variant="ghost" onClick={() => start(s)}>{t("common.edit")}</Button> }] : []),
          ]}
        />
      )}
      <Modal open={open} onClose={() => setOpen(false)} title={edit ? t("shed.edit") : t("shed.add")}>
        <form onSubmit={submit} className="form">
          <Field label={t("shed.name")} required value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} />
          <Field label={t("shed.capacity")} type="number" min="1" required value={f.capacity_birds} onChange={(e) => setF({ ...f, capacity_birds: e.target.value })} />
          <div className="form-grid">
            <Field label={t("shed.length")} type="number" step="0.01" min="0" value={f.length_m} onChange={(e) => setF({ ...f, length_m: e.target.value })} />
            <Field label={t("shed.width")} type="number" step="0.01" min="0" value={f.width_m} onChange={(e) => setF({ ...f, width_m: e.target.value })} />
          </div>
          <Field label={t("shed.housing")} value={f.housing_type} onChange={(e) => setF({ ...f, housing_type: e.target.value })} placeholder={t("shed.housingEg")} />
          <ErrorBox error={err} />
          <Button type="submit" size="lg">
            {t("common.save")}
          </Button>
        </form>
      </Modal>
    </Card>
  );
}

function BatchesTab({ farm }: { farm: Farm }) {
  const t = useT();
  const label = useEnumLabel();
  const caps = farmCaps(farm);
  const nav = useNavigate();
  const { data: batches, isLoading } = useBatches(farm.id);
  const [open, setOpen] = useState(false);
  if (isLoading) return <Loading />;
  return (
    <Card title={t("farm.tab.batches")} actions={caps.manage && <Button onClick={() => setOpen(true)}><Icon e="➕" /> {t("batch.create")}</Button>}>
      {!batches?.length ? (
        <EmptyState icon="🐣" title={t("empty.batches")} body={t("empty.batchesBody")} action={caps.manage && <Button size="lg" onClick={() => setOpen(true)}>{t("batch.create")}</Button>} />
      ) : (
        <Table
          rows={batches}
          rowKey={(b) => b.id}
          onRowClick={(b) => nav(`/batches/${b.id}`)}
          columns={[
            { key: "code", label: t("batch.code") },
            { key: "shed_name", label: t("record.shed") },
            { key: "batch_type", label: t("batchForm.contractType"), render: (b) => (b.contract_type ? t(`contractType.${b.contract_type}`) : label(b.batch_type)) + (b.company_name ? ` · ${b.company_name}` : "") },
            { key: "status", label: t("common.status"), render: (b) => <StatusBadge s={b.status} /> },
            { key: "placement_date", label: t("batch.placed"), render: (b) => fmt.date(b.placement_date) },
            { key: "age", label: t("batch.age"), align: "right", render: (b) => (b.status === "active" ? b.stats.age_days : "—") },
            { key: "live", label: t("stat.liveBirds"), align: "right", render: (b) => fmt.int(b.stats.live_birds) },
            { key: "mort", label: t("stat.mortalityPct"), align: "right", render: (b) => fmt.pct(b.stats.mortality_pct) },
          ]}
        />
      )}
      <Modal open={open} onClose={() => setOpen(false)} title={t("batch.create")} wide>
        <CreateBatchForm farm={farm} onDone={(id) => nav(`/batches/${id}`)} />
      </Modal>
    </Card>
  );
}

interface CompanyOption {
  id: number;
  name: string;
  preset: boolean;
  linked: boolean;
}

function CreateBatchForm({ farm, onDone }: { farm: Farm; onDone: (id: number) => void }) {
  const t = useT();
  const label = useEnumLabel();
  const qc = useQueryClient();
  const { data: sheds = [] } = useSheds(farm.id);
  const free = sheds.filter((s) => s.status === "active" && !s.current_batch);
  const { data: companyOpts = [] } = useQuery({ queryKey: ["company-options", farm.id], queryFn: () => get<CompanyOption[]>(`/farms/${farm.id}/company-options`) });
  const { data: contracts = [] } = useQuery({ queryKey: ["contracts", farm.id], queryFn: () => get<{ id: number; company_id: number; reference: string | null; payment_model: string; rate: string }[]>(`/farms/${farm.id}/contracts`) });
  const isContractFarm = farm.farm_type === "company_contract";
  const [f, setF] = useState({
    shed_id: "", code: "", breed: "", breed_other: "", company: isContractFarm ? "" : INDEPENDENT, company_other: "",
    contract_type: (isContractFarm ? "integration" : "own") as ContractType, contract_id: "", growing_charge_per_kg: "", lease_rent_amount: "",
    chicks_placed: "", placement_date: today(), expected_end_date: "",
    company_supplies_chicks: true, company_supplies_feed: true, company_supplies_vet: true,
    chick_cost_per_bird: "", expected_mortality_pct: "", expected_final_weight_kg: "", expected_sale_price_per_kg: "", expected_feed_per_bird_g_day: "", notes: "",
  });
  const [errors, setErrors] = useState<Partial<Record<string, string>>>({});
  const [codeEdited, setCodeEdited] = useState(false);
  const [err, setErr] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);

  // Suggested batch code for the placement month; replaced only until the user types their own.
  const nextCode = useQuery({
    queryKey: ["batch-next-code", farm.id, f.placement_date.slice(0, 7)],
    queryFn: () => get<{ code: string }>(`/farms/${farm.id}/batches/next-code?on=${f.placement_date || today()}`),
    staleTime: 0,
  });
  useEffect(() => {
    if (nextCode.data && !codeEdited) setF((p) => ({ ...p, code: nextCode.data.code }));
  }, [nextCode.data, codeEdited]);
  const regenerate = async () => {
    setCodeEdited(false);
    const r = await nextCode.refetch();
    if (r.data) setF((p) => ({ ...p, code: r.data.code }));
    setErrors((e) => ({ ...e, code: undefined }));
  };

  const set = (patchF: Partial<typeof f>) => {
    setF((p) => ({ ...p, ...patchF }));
    setErrors((e) => {
      const n = { ...e };
      Object.keys(patchF).forEach((k) => delete n[k]);
      return n;
    });
  };
  const b = (k: keyof typeof f) => ({ value: f[k] as string, error: errors[k], onChange: (e: { target: { value: string } }) => set({ [k]: e.target.value } as Partial<typeof f>) });

  // Company drives the default contract type: a company -> Integration, Independent / Own -> Own.
  const pickCompany = (company: string) => set({ company, contract_id: "", contract_type: company === INDEPENDENT ? (f.contract_type === "leased" ? "leased" : "own") : "integration" });
  const pickContractType = (ct: ContractType) => set({ contract_type: ct, ...(ct !== "integration" ? { company: INDEPENDENT, contract_id: "" } : f.company === INDEPENDENT ? { company: "" } : {}) });

  const integration = f.contract_type === "integration";
  const companyId = f.company && f.company !== INDEPENDENT && f.company !== OTHER ? Number(f.company) : null;
  const companyContracts = contracts.filter((c) => c.company_id === companyId);
  const breedValue = f.breed === OTHER ? f.breed_other.trim() : f.breed;
  const ageDays = ageBetween(f.placement_date, f.expected_end_date);

  const validate = () => {
    const e: Record<string, string> = {};
    if (!f.shed_id) e.shed_id = t("batchForm.err.shed");
    if (!f.code.trim()) e.code = t("batchForm.err.code");
    if (f.breed === OTHER && !f.breed_other.trim()) e.breed_other = t("batchForm.err.breedOther");
    if (integration && (!f.company || f.company === INDEPENDENT)) e.company = t("batchForm.err.company");
    if (integration && f.company === OTHER && f.company_other.trim().length < 2) e.company_other = t("batchForm.err.companyOther");
    const chicks = Number(f.chicks_placed);
    if (!Number.isInteger(chicks) || chicks <= 0) e.chicks_placed = t("batchForm.err.chicks");
    else {
      const shed = free.find((s) => String(s.id) === f.shed_id);
      if (shed && shed.capacity_birds > 0 && chicks > shed.capacity_birds) e.chicks_placed = t("batchForm.err.capacity", { n: fmt.int(shed.capacity_birds) });
    }
    if (!f.placement_date) e.placement_date = t("batchForm.err.placed");
    if (f.expected_end_date && f.placement_date && f.expected_end_date <= f.placement_date) e.expected_end_date = t("batchForm.err.endDate");
    if (f.expected_mortality_pct && (Number(f.expected_mortality_pct) < 0 || Number(f.expected_mortality_pct) > 100)) e.expected_mortality_pct = t("batchForm.err.pct");
    if (f.expected_final_weight_kg && (Number(f.expected_final_weight_kg) <= 0 || Number(f.expected_final_weight_kg) > 50)) e.expected_final_weight_kg = t("batchForm.err.weight");
    setErrors(e);
    return Object.keys(e).length === 0;
  };

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setErr(null);
    if (!validate()) return;
    setBusy(true);
    try {
      const body = clean({
        shed_id: Number(f.shed_id),
        code: f.code.trim(),
        contract_type: f.contract_type,
        breed: breedValue,
        chicks_placed: Number(f.chicks_placed),
        placement_date: f.placement_date,
        expected_end_date: f.expected_end_date,
        company_id: integration && companyId ? companyId : "",
        company_name: integration && f.company === OTHER ? f.company_other.trim() : "",
        contract_id: integration && f.contract_id ? Number(f.contract_id) : "",
        growing_charge_per_kg: integration ? f.growing_charge_per_kg : "",
        company_supplies_chicks: integration && f.company_supplies_chicks,
        company_supplies_feed: integration && f.company_supplies_feed,
        company_supplies_vet: integration && f.company_supplies_vet,
        lease_rent_amount: f.contract_type === "leased" ? f.lease_rent_amount : "",
        chick_cost_per_bird: integration ? "" : f.chick_cost_per_bird,
        expected_sale_price_per_kg: integration ? "" : f.expected_sale_price_per_kg,
        expected_mortality_pct: f.expected_mortality_pct,
        expected_final_weight_kg: f.expected_final_weight_kg,
        expected_feed_per_bird_g_day: f.expected_feed_per_bird_g_day,
        notes: f.notes,
      });
      const batch = await post<{ id: number }>(`/farms/${farm.id}/batches`, body);
      for (const k of ["batches", "sheds", "company-options", "companies", "batch-next-code"]) qc.invalidateQueries({ queryKey: [k, farm.id] });
      qc.invalidateQueries({ queryKey: ["dashboard"] });
      onDone(batch.id);
    } catch (e) {
      if (e instanceof ApiError && e.code === "batch_code_taken") setErrors((x) => ({ ...x, code: t("batchForm.err.codeTaken") }));
      else setErr(e);
    } finally {
      setBusy(false);
    }
  };

  if (!free.length) return <EmptyState icon="🏚️" title={t("batch.noFreeShed")} />;
  const companyChoices = [
    ...companyOpts.map((c) => ({ value: c.id, label: c.name })),
    { value: INDEPENDENT, label: t("batchForm.independent") },
    { value: OTHER, label: t("batchForm.other") },
  ];
  return (
    <form onSubmit={submit} className="form" noValidate>
      <div className="form-grid">
        <Select label={t("record.shed")} required {...b("shed_id")} placeholder={t("common.choose")} options={free.map((s) => ({ value: s.id, label: `${s.name} (${fmt.int(s.capacity_birds)})` }))} />
        <div className="tool-wrap">
          <Field label={t("batch.code")} required {...b("code")} onChange={(e) => { setCodeEdited(true); set({ code: e.target.value }); }} hint={!errors.code ? t("batchForm.codeHint") : undefined} autoComplete="off" />
          <button type="button" className="field-tool" onClick={regenerate} aria-label={t("batchForm.regenerate")} title={t("batchForm.regenerate")} disabled={nextCode.isFetching}>
            <RefreshCw size={18} strokeWidth={1.75} aria-hidden className={nextCode.isFetching ? "spin" : undefined} />
          </button>
        </div>
        <Select label={t("batch.breed")} {...b("breed")} placeholder={t("batchForm.chooseBreed")} options={[...BREEDS.map((x) => ({ value: x, label: x })), { value: OTHER, label: t("batchForm.other") }]} />
        {f.breed === OTHER && <Field label={t("batchForm.breedOther")} required maxLength={80} {...b("breed_other")} />}
        <Field label={t("batch.chicks")} type="number" min="1" inputMode="numeric" required {...b("chicks_placed")} />
        <Field label={t("batch.placed")} type="date" required max={today()} {...b("placement_date")} />
        <Field label={t("batchForm.saleDate")} type="date" min={f.placement_date} {...b("expected_end_date")} hint={ageDays && !errors.expected_end_date ? t("batchForm.ageAtSale", { n: ageDays }) : undefined} />
      </div>

      <fieldset className="fieldset">
        <legend>{t("batchForm.contract")}</legend>
        <div className="form-grid">
          <Select label={t("company.company")} required={integration} {...b("company")} onChange={(e) => pickCompany(e.target.value)} placeholder={t("batchForm.chooseCompany")} options={companyChoices} />
          <Select label={t("batchForm.contractType")} required value={f.contract_type} onChange={(e) => pickContractType(e.target.value as ContractType)} options={CONTRACT_TYPES.map((x) => ({ value: x, label: t(`contractType.${x}`) }))} hint={t(`contractType.${f.contract_type}.hint`)} />
          {integration && f.company === OTHER && <Field label={t("batchForm.companyOther")} required maxLength={150} {...b("company_other")} />}
        </div>
        {integration && (
          <>
            <div className="form-grid">
              <Field label={t("batchForm.growingCharge")} type="number" step="0.01" min="0" inputMode="decimal" {...b("growing_charge_per_kg")} hint={t("batchForm.growingChargeHint")} />
              {companyContracts.length > 0 && (
                <Select label={t("company.contract")} {...b("contract_id")} placeholder={t("batchForm.noContract")} options={companyContracts.map((c) => ({ value: c.id, label: `${c.reference || `#${c.id}`} · ${label(c.payment_model)} @ ₹${c.rate}` }))} />
              )}
            </div>
            <Check label={t("batch.suppliesChicks")} checked={f.company_supplies_chicks} onChange={(e) => set({ company_supplies_chicks: e.target.checked })} />
            <Check label={t("batch.suppliesFeed")} checked={f.company_supplies_feed} onChange={(e) => set({ company_supplies_feed: e.target.checked })} />
            <Check label={t("batch.suppliesVet")} checked={f.company_supplies_vet} onChange={(e) => set({ company_supplies_vet: e.target.checked })} />
          </>
        )}
        {!integration && (
          <div className="form-grid">
            {f.contract_type === "leased" && <Field label={t("batchForm.leaseRent")} type="number" step="0.01" min="0" inputMode="decimal" {...b("lease_rent_amount")} />}
            <Field label={t("batch.chickCost")} type="number" step="0.01" min="0" inputMode="decimal" {...b("chick_cost_per_bird")} />
            <Field label={t("batch.expPrice")} type="number" step="0.01" min="0" inputMode="decimal" {...b("expected_sale_price_per_kg")} />
          </div>
        )}
      </fieldset>

      <fieldset className="fieldset">
        <legend>
          {t("batch.plan")} <small className="muted">({t("batch.planHint")})</small>
        </legend>
        <div className="form-grid">
          <Field label={t("batch.expMortality")} type="number" step="0.01" min="0" max="100" inputMode="decimal" {...b("expected_mortality_pct")} />
          <div className="tool-wrap">
            <Field label={t("batch.expWeight")} type="number" step="0.001" min="0" inputMode="decimal" {...b("expected_final_weight_kg")} />
            <WeightCalculator chicks={f.chicks_placed} breed={f.breed === OTHER ? f.breed_other : f.breed} ageDays={ageDays} onUse={(kg) => set({ expected_final_weight_kg: kg.toFixed(3) })} />
          </div>
          <Field label={t("batch.expFeed")} type="number" step="0.1" min="0" inputMode="decimal" {...b("expected_feed_per_bird_g_day")} />
        </div>
      </fieldset>
      <TextArea label={t("common.notes")} {...b("notes")} />
      {Object.values(errors).some(Boolean) && <Notice tone="warn">{t("batchForm.fixErrors")}</Notice>}
      <ErrorBox error={err} />
      <Button type="submit" size="lg" loading={busy}>
        {t("batch.create")}
      </Button>
    </form>
  );
}

interface Equipment {
  id: number;
  shed_id: number | null;
  name: string;
  category: string;
  status: string;
  serial_number: string | null;
  last_checked_at: string | null;
}

function EquipmentTab({ farm }: { farm: Farm }) {
  const t = useT();
  const caps = farmCaps(farm);
  const qc = useQueryClient();
  const { data: sheds = [] } = useSheds(farm.id);
  const { data = [], isLoading } = useQuery({ queryKey: ["equipment", farm.id], queryFn: () => get<Equipment[]>(`/farms/${farm.id}/equipment`) });
  const [open, setOpen] = useState(false);
  const [f, setF] = useState({ name: "", category: "", shed_id: "", serial_number: "" });
  const [err, setErr] = useState<unknown>(null);
  const setStatus = useMutation({
    mutationFn: ({ id, status }: { id: number; status: string }) => post(`/farms/${farm.id}/equipment/${id}/status`, { status }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["equipment", farm.id] });
      qc.invalidateQueries({ queryKey: ["maintenance", farm.id] });
    },
  });
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    try {
      await post(`/farms/${farm.id}/equipment`, clean({ ...f, shed_id: f.shed_id ? Number(f.shed_id) : "" }));
      qc.invalidateQueries({ queryKey: ["equipment", farm.id] });
      setOpen(false);
      setF({ name: "", category: "", shed_id: "", serial_number: "" });
    } catch (e) {
      setErr(e);
    }
  };
  const shedName = (id: number | null) => sheds.find((s) => s.id === id)?.name || t("equipment.farmWide");
  if (isLoading) return <Loading />;
  return (
    <Card title={t("farm.tab.equipment")} actions={caps.manage && <Button onClick={() => setOpen(true)}><Icon e="➕" /> {t("equipment.add")}</Button>}>
      <ErrorBox error={setStatus.error} />
      {!data.length ? (
        <EmptyState icon="🔌" title={t("empty.equipment")} action={caps.manage && <Button onClick={() => setOpen(true)}>{t("equipment.add")}</Button>} />
      ) : (
        <ul className="equipment-list">
          {data.map((eq) => (
            <li key={eq.id}>
              <div>
                <strong>{eq.name}</strong> <StatusBadge s={eq.status} />
                <small className="muted">
                  {eq.category} · {shedName(eq.shed_id)} · {t("equipment.checked")} {fmt.ago(eq.last_checked_at)}
                </small>
              </div>
              {caps.ops && eq.status !== "retired" && (
                <div className="btn-row">
                  <Button variant={eq.status === "working" ? "success" : "secondary"} onClick={() => setStatus.mutate({ id: eq.id, status: "working" })}>
                    {t("equipment.working")}
                  </Button>
                  <Button variant={eq.status === "problem" ? "danger" : "secondary"} onClick={() => setStatus.mutate({ id: eq.id, status: "problem" })}>
                    {t("equipment.problem")}
                  </Button>
                </div>
              )}
            </li>
          ))}
        </ul>
      )}
      <p className="muted small">{t("equipment.problemHint")}</p>
      <Modal open={open} onClose={() => setOpen(false)} title={t("equipment.add")}>
        <form onSubmit={submit} className="form">
          <Field label={t("equipment.name")} required value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} />
          <Field label={t("equipment.category")} required value={f.category} onChange={(e) => setF({ ...f, category: e.target.value })} placeholder={t("equipment.categoryEg")} />
          <Select label={t("record.shed")} value={f.shed_id} onChange={(e) => setF({ ...f, shed_id: e.target.value })} placeholder={t("equipment.farmWide")} options={sheds.map((s) => ({ value: s.id, label: s.name }))} />
          <Field label={t("equipment.serial")} value={f.serial_number} onChange={(e) => setF({ ...f, serial_number: e.target.value })} />
          <ErrorBox error={err} />
          <Button type="submit" size="lg">
            {t("common.save")}
          </Button>
        </form>
      </Modal>
    </Card>
  );
}

interface Member {
  id: number;
  user_id: number;
  full_name: string;
  email: string | null;
  phone: string | null;
  role: string;
  can_view_finance: boolean;
  is_active: boolean;
  shed_ids: number[];
}

function MembersTab({ farm }: { farm: Farm }) {
  const t = useT();
  const qc = useQueryClient();
  const caps = farmCaps(farm);
  const { data: sheds = [] } = useSheds(farm.id);
  const { data = [], isLoading } = useQuery({ queryKey: ["members", farm.id], queryFn: () => get<Member[]>(`/farms/${farm.id}/members`) });
  const [open, setOpen] = useState(false);
  const [f, setF] = useState({ identifier: "", role: "worker", can_view_finance: false, shed_ids: [] as number[] });
  const [err, setErr] = useState<unknown>(null);
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    try {
      await post(`/farms/${farm.id}/members`, f);
      qc.invalidateQueries({ queryKey: ["members", farm.id] });
      setOpen(false);
      setF({ identifier: "", role: "worker", can_view_finance: false, shed_ids: [] });
    } catch (e) {
      setErr(e);
    }
  };
  const deactivate = useMutation({
    mutationFn: (m: Member) => patch(`/farms/${farm.id}/members/${m.id}`, { is_active: !m.is_active }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["members", farm.id] }),
  });
  if (isLoading) return <Loading />;
  return (
    <Card title={t("farm.tab.members")} actions={<Button onClick={() => setOpen(true)}><Icon e="➕" /> {t("member.add")}</Button>}>
      <ErrorBox error={deactivate.error} />
      <Table
        rows={data}
        rowKey={(m) => m.id}
        columns={[
          { key: "full_name", label: t("auth.fullName") },
          { key: "contact", label: t("member.contact"), render: (m) => m.email || m.phone || "—" },
          { key: "role", label: t("member.role"), render: (m) => t(`farmRole.${m.role}`) },
          { key: "sheds", label: t("member.sheds"), render: (m) => (m.shed_ids.length ? m.shed_ids.map((id) => sheds.find((s) => s.id === id)?.name).join(", ") : t("member.allSheds")) },
          { key: "fin", label: t("member.finance"), render: (m) => (m.can_view_finance ? <Icon e="✓" label={t("common.yes")} /> : "—") },
          { key: "active", label: t("common.status"), render: (m) => <StatusBadge s={m.is_active ? "active" : "inactive"} /> },
          {
            key: "act",
            label: "",
            render: (m) =>
              m.role !== "owner" && caps.manage ? (
                <Button size="sm" variant="ghost" onClick={() => deactivate.mutate(m)}>
                  {m.is_active ? t("member.deactivate") : t("member.activate")}
                </Button>
              ) : null,
          },
        ]}
      />
      <Modal open={open} onClose={() => setOpen(false)} title={t("member.add")}>
        <form onSubmit={submit} className="form">
          <Notice>{t("member.addHint")}</Notice>
          <Field label={t("auth.identifier")} required value={f.identifier} onChange={(e) => setF({ ...f, identifier: e.target.value })} />
          <Select label={t("member.role")} value={f.role} onChange={(e) => setF({ ...f, role: e.target.value })} options={["manager", "worker", "veterinarian"].map((r) => ({ value: r, label: t(`farmRole.${r}`) }))} />
          {caps.owner && <Check label={t("member.canFinance")} checked={f.can_view_finance} onChange={(e) => setF({ ...f, can_view_finance: e.target.checked })} />}
          {sheds.length > 0 && (
            <fieldset className="fieldset">
              <legend>{t("member.restrictSheds")}</legend>
              {sheds.map((s) => (
                <Check
                  key={s.id}
                  label={s.name}
                  checked={f.shed_ids.includes(s.id)}
                  onChange={(e) => setF({ ...f, shed_ids: e.target.checked ? [...f.shed_ids, s.id] : f.shed_ids.filter((x) => x !== s.id) })}
                />
              ))}
            </fieldset>
          )}
          <ErrorBox error={err} />
          <Button type="submit" size="lg">
            {t("member.add")}
          </Button>
        </form>
      </Modal>
    </Card>
  );
}

function CompaniesTab({ farm }: { farm: Farm }) {
  const t = useT();
  const label = useEnumLabel();
  const qc = useQueryClient();
  const { data: companies = [] } = useQuery({ queryKey: ["companies", farm.id], queryFn: () => get<{ id: number; name: string; contact_name: string | null; contact_phone: string | null }[]>(`/farms/${farm.id}/companies`) });
  const { data: contracts = [] } = useQuery({
    queryKey: ["contracts", farm.id],
    queryFn: () => get<{ id: number; company_id: number; reference: string | null; payment_model: string; rate: string; target_fcr: string | null; allowed_mortality_pct: string | null; status: string }[]>(`/farms/${farm.id}/contracts`),
  });
  const [mode, setMode] = useState<"company" | "contract" | null>(null);
  const [c, setC] = useState({ name: "", contact_name: "", contact_phone: "", registration_number: "" });
  const [k, setK] = useState({ company_id: "", reference: "", payment_model: "per_kg", rate: "", target_fcr: "", fcr_incentive_per_kg_per_point: "", allowed_mortality_pct: "", mortality_deduction_per_bird: "", start_date: "", end_date: "", terms_text: "" });
  const [err, setErr] = useState<unknown>(null);
  const saveCompany = async (e: FormEvent) => {
    e.preventDefault();
    try {
      await post(`/farms/${farm.id}/companies`, clean(c));
      qc.invalidateQueries({ queryKey: ["companies", farm.id] });
      setMode(null);
    } catch (e) {
      setErr(e);
    }
  };
  const saveContract = async (e: FormEvent) => {
    e.preventDefault();
    try {
      await post(`/farms/${farm.id}/contracts`, clean({ ...k, company_id: Number(k.company_id) }));
      qc.invalidateQueries({ queryKey: ["contracts", farm.id] });
      setMode(null);
    } catch (e) {
      setErr(e);
    }
  };
  const kb = (key: keyof typeof k) => ({ value: k[key], onChange: (e: { target: { value: string } }) => setK({ ...k, [key]: e.target.value }) });
  return (
    <Card
      title={t("farm.tab.companies")}
      actions={
        <>
          <Button variant="secondary" onClick={() => setMode("company")}>
            <Icon e="➕" /> {t("company.add")}
          </Button>
          {companies.length > 0 && <Button onClick={() => setMode("contract")}><Icon e="➕" /> {t("company.addContract")}</Button>}
        </>
      }
    >
      {!companies.length ? (
        <EmptyState icon="🏢" title={t("empty.companies")} action={<Button onClick={() => setMode("company")}>{t("company.add")}</Button>} />
      ) : (
        companies.map((co) => (
          <div key={co.id} className="company-block">
            <h3>
              {co.name} <small className="muted">{[co.contact_name, co.contact_phone].filter(Boolean).join(" · ")}</small>
            </h3>
            <Table
              rows={contracts.filter((x) => x.company_id === co.id)}
              rowKey={(x) => x.id}
              empty={<p className="muted">{t("empty.contracts")}</p>}
              columns={[
                { key: "reference", label: t("company.reference"), render: (x) => x.reference || `#${x.id}` },
                { key: "payment_model", label: t("company.paymentModel"), render: (x) => label(x.payment_model) },
                { key: "rate", label: t("company.rate"), align: "right", render: (x) => fmt.money(x.rate) },
                { key: "target_fcr", label: t("company.targetFcr"), align: "right", render: (x) => x.target_fcr ?? "—" },
                { key: "allowed_mortality_pct", label: t("company.allowedMortality"), align: "right", render: (x) => fmt.pct(x.allowed_mortality_pct) },
                { key: "status", label: t("common.status"), render: (x) => <StatusBadge s={x.status} /> },
              ]}
            />
          </div>
        ))
      )}
      <Modal open={mode === "company"} onClose={() => setMode(null)} title={t("company.add")}>
        <form onSubmit={saveCompany} className="form">
          <Field label={t("company.name")} required value={c.name} onChange={(e) => setC({ ...c, name: e.target.value })} />
          <Field label={t("company.registration")} value={c.registration_number} onChange={(e) => setC({ ...c, registration_number: e.target.value })} />
          <Field label={t("farm.contactName")} value={c.contact_name} onChange={(e) => setC({ ...c, contact_name: e.target.value })} />
          <Field label={t("farm.contactPhone")} value={c.contact_phone} onChange={(e) => setC({ ...c, contact_phone: e.target.value })} />
          <ErrorBox error={err} />
          <Button type="submit" size="lg">
            {t("common.save")}
          </Button>
        </form>
      </Modal>
      <Modal open={mode === "contract"} onClose={() => setMode(null)} title={t("company.addContract")} wide>
        <form onSubmit={saveContract} className="form">
          <div className="form-grid">
            <Select label={t("company.company")} required {...kb("company_id")} placeholder={t("common.choose")} options={companies.map((x) => ({ value: x.id, label: x.name }))} />
            <Field label={t("company.reference")} {...kb("reference")} />
            <Select label={t("company.paymentModel")} {...kb("payment_model")} options={["per_kg", "per_bird", "fixed"].map((x) => ({ value: x, label: label(x) }))} />
            <Field label={t("company.rate")} type="number" step="0.0001" min="0" required {...kb("rate")} />
            <Field label={t("company.targetFcr")} type="number" step="0.001" min="0" {...kb("target_fcr")} />
            <Field label={t("company.fcrIncentive")} type="number" step="0.0001" min="0" {...kb("fcr_incentive_per_kg_per_point")} hint={t("company.fcrIncentiveHint")} />
            <Field label={t("company.allowedMortality")} type="number" step="0.01" min="0" max="100" {...kb("allowed_mortality_pct")} />
            <Field label={t("company.mortalityDeduction")} type="number" step="0.01" min="0" {...kb("mortality_deduction_per_bird")} />
            <Field label={t("company.start")} type="date" {...kb("start_date")} />
            <Field label={t("company.end")} type="date" {...kb("end_date")} />
          </div>
          <TextArea label={t("company.terms")} {...kb("terms_text")} />
          <ErrorBox error={err} />
          <Button type="submit" size="lg">
            {t("common.save")}
          </Button>
        </form>
      </Modal>
    </Card>
  );
}

function SettingsTab({ farm }: { farm: Farm }) {
  const t = useT();
  const qc = useQueryClient();
  const { data, isLoading } = useQuery({ queryKey: ["farm-settings", farm.id], queryFn: () => get<Record<string, string | number | null>>(`/farms/${farm.id}/settings`) });
  const [f, setF] = useState<Record<string, string> | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const [err, setErr] = useState<unknown>(null);
  if (isLoading || !data) return <Loading />;
  const values = f ?? Object.fromEntries(Object.entries(data).map(([k, v]) => [k, v === null ? "" : String(v)]));
  const b = (k: string) => ({ value: values[k] ?? "", onChange: (e: { target: { value: string } }) => setF({ ...values, [k]: e.target.value }) });
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setErr(null);
    try {
      await put(`/farms/${farm.id}/settings`, clean({ ...values, missing_record_hour: Number(values.missing_record_hour), batch_ending_days: Number(values.batch_ending_days) }));
      qc.invalidateQueries({ queryKey: ["farm-settings", farm.id] });
      setMsg(t("common.saved"));
    } catch (e) {
      setErr(e);
    }
  };
  return (
    <Card title={t("settings.thresholds")}>
      <form onSubmit={submit} className="form">
        <Notice>{t("settings.thresholdsHint")}</Notice>
        <div className="form-grid">
          <Field label={t("settings.tempMin")} type="number" step="0.1" {...b("temp_min_c")} />
          <Field label={t("settings.tempMax")} type="number" step="0.1" {...b("temp_max_c")} />
          <Field label={t("settings.humMin")} type="number" step="0.1" {...b("humidity_min_pct")} />
          <Field label={t("settings.humMax")} type="number" step="0.1" {...b("humidity_max_pct")} />
          <Field label={t("settings.mortalityPct")} type="number" step="0.01" {...b("daily_mortality_pct_threshold")} />
          <Field label={t("settings.feedDev")} type="number" step="0.1" {...b("feed_deviation_pct_threshold")} />
          <Field label={t("settings.waterDev")} type="number" step="0.1" {...b("water_deviation_pct_threshold")} />
          <Field label={t("settings.missingHour")} type="number" min="0" max="23" required {...b("missing_record_hour")} />
          <Field label={t("settings.batchEnding")} type="number" min="0" max="60" required {...b("batch_ending_days")} />
        </div>
        {msg && <Notice tone="success">{msg}</Notice>}
        <ErrorBox error={err} />
        <Button type="submit" size="lg">
          {t("common.save")}
        </Button>
      </form>
    </Card>
  );
}

