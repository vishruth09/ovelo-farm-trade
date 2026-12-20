/** Choices for the Create Batch form. Keep BREEDS and PRESET_COMPANIES in sync with
 *  backend/app/services/batch_setup.py (the backend accepts and normalises the same names). */

export const OTHER = "__other__";

export const BREEDS = ["Cobb 500", "Ross 308", "Hubbard", "Vencobb 400", "Arbor Acres"] as const;

/** Company picker: the preset integrators (seeded in the database), "Independent / Own" (no company), "Other" (type a name). */
export const INDEPENDENT = "__independent__";

export type ContractType = "integration" | "own" | "leased";
export const CONTRACT_TYPES: ContractType[] = ["integration", "own", "leased"];
