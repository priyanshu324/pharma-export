/**
 * DEMONSTRATION PRODUCT DATA.
 *
 * These listings are illustrative examples used to build and test the public
 * catalogue. They are not a statement of current availability, stock, price,
 * manufacturer, registration or regulatory approval. Replace them with the
 * verified catalogue before launch.
 *
 * Commercial data (batches, stock, buyer pricing, manufacturer identity) must
 * never be added here: this module is bundled into public pages.
 */

export const DEMO_DATA_NOTICE =
  "Demonstration data: these listings are illustrative examples only. They do not represent current availability, stock, pricing, manufacturers or regulatory approvals.";

export type ProductCategory = "general" | "specialized";

export const productCategories: Record<ProductCategory, { label: string; description: string }> = {
  general: {
    label: "General Pharmaceuticals",
    description: "Essential pharmaceutical formulations across major therapeutic categories.",
  },
  specialized: {
    label: "Specialized Pharmaceuticals",
    description: "Specialized formulations for specific healthcare and therapeutic requirements.",
  },
};

export const dosageForms = ["Tablet", "Capsule", "Oral liquid", "Oral powder", "Injection"] as const;
export type DosageForm = (typeof dosageForms)[number];

export const therapeuticCategories = [
  "Analgesics & antipyretics",
  "Anti-infectives",
  "Antidiabetics",
  "Cardiovascular",
  "Gastrointestinal",
  "Respiratory & allergy",
] as const;
export type TherapeuticCategory = (typeof therapeuticCategories)[number];

export type DocumentKey = "coa" | "specification" | "gmp" | "copp" | "dossier" | "stability";

/** Document types a buyer may request. Availability depends on the manufacturer. */
export const documentTypes: Record<DocumentKey, { label: string; description: string }> = {
  coa: {
    label: "Certificate of Analysis (CoA)",
    description: "Batch-specific test results issued by the manufacturer's quality control.",
  },
  specification: {
    label: "Finished product specification",
    description: "Release specification and test methods for the finished product.",
  },
  gmp: {
    label: "Manufacturer GMP certificate",
    description: "Good Manufacturing Practice certificate held by the manufacturing site.",
  },
  copp: {
    label: "Certificate of Pharmaceutical Product (CoPP)",
    description: "WHO-format certificate issued by the exporting country's authority.",
  },
  dossier: {
    label: "Registration dossier (CTD format)",
    description: "Technical dossier used to support product registration in a destination market.",
  },
  stability: {
    label: "Stability study data",
    description: "Data supporting shelf life under the stated storage conditions.",
  },
};

export type Product = {
  slug: string;
  name: string;
  genericName: string;
  strength: string;
  dosageForm: DosageForm;
  therapeuticCategory: TherapeuticCategory;
  category: ProductCategory;
  description: string;
  packaging: string;
  storage: string;
  /** Document types typically requested for this product (indicative only). */
  documentation: DocumentKey[];
};

const ALL_DOCS: DocumentKey[] = ["coa", "specification", "gmp", "copp", "dossier", "stability"];

export const products: Product[] = [
  {
    slug: "paracetamol-tablets-500-mg",
    name: "Paracetamol Tablets",
    genericName: "Paracetamol",
    strength: "500 mg",
    dosageForm: "Tablet",
    therapeuticCategory: "Analgesics & antipyretics",
    category: "general",
    description:
      "Oral tablet formulation of paracetamol, a widely used analgesic and antipyretic medicine.",
    packaging: "Alu-PVC blister strips of 10 tablets; 10 strips per printed carton.",
    storage: "Store below 30°C. Protect from moisture.",
    documentation: ALL_DOCS,
  },
  {
    slug: "ibuprofen-oral-suspension-100-mg-5-ml",
    name: "Ibuprofen Oral Suspension",
    genericName: "Ibuprofen",
    strength: "100 mg / 5 mL",
    dosageForm: "Oral liquid",
    therapeuticCategory: "Analgesics & antipyretics",
    category: "general",
    description:
      "Oral suspension of ibuprofen, a non-steroidal anti-inflammatory medicine, presented for measured oral dosing.",
    packaging: "100 mL amber PET bottle with child-resistant cap and measuring cup, in a carton.",
    storage: "Store below 30°C. Do not freeze.",
    documentation: ["coa", "specification", "gmp", "copp", "stability"],
  },
  {
    slug: "amoxicillin-capsules-500-mg",
    name: "Amoxicillin Capsules",
    genericName: "Amoxicillin (as trihydrate)",
    strength: "500 mg",
    dosageForm: "Capsule",
    therapeuticCategory: "Anti-infectives",
    category: "general",
    description: "Hard gelatin capsule formulation of amoxicillin, a broad-spectrum penicillin antibiotic.",
    packaging: "Alu-PVC blister strips of 10 capsules; 10 strips per printed carton.",
    storage: "Store below 25°C in a dry place.",
    documentation: ALL_DOCS,
  },
  {
    slug: "azithromycin-tablets-500-mg",
    name: "Azithromycin Tablets",
    genericName: "Azithromycin (as dihydrate)",
    strength: "500 mg",
    dosageForm: "Tablet",
    therapeuticCategory: "Anti-infectives",
    category: "general",
    description: "Film-coated tablet formulation of azithromycin, a macrolide antibiotic.",
    packaging: "Alu-Alu blister strips of 3 tablets; 1 strip per printed carton.",
    storage: "Store below 30°C.",
    documentation: ALL_DOCS,
  },
  {
    slug: "metformin-hydrochloride-tablets-500-mg",
    name: "Metformin Hydrochloride Tablets",
    genericName: "Metformin hydrochloride",
    strength: "500 mg",
    dosageForm: "Tablet",
    therapeuticCategory: "Antidiabetics",
    category: "general",
    description: "Oral tablet formulation of metformin hydrochloride, a biguanide used in type 2 diabetes management.",
    packaging: "Alu-PVC blister strips of 10 tablets; 10 strips per printed carton.",
    storage: "Store below 30°C. Protect from moisture.",
    documentation: ALL_DOCS,
  },
  {
    slug: "amlodipine-tablets-5-mg",
    name: "Amlodipine Tablets",
    genericName: "Amlodipine (as besilate)",
    strength: "5 mg",
    dosageForm: "Tablet",
    therapeuticCategory: "Cardiovascular",
    category: "general",
    description: "Oral tablet formulation of amlodipine, a calcium channel blocker.",
    packaging: "Alu-PVC blister strips of 10 tablets; 3 strips per printed carton.",
    storage: "Store below 30°C. Protect from light.",
    documentation: ["coa", "specification", "gmp", "copp", "dossier"],
  },
  {
    slug: "omeprazole-gastro-resistant-capsules-20-mg",
    name: "Omeprazole Gastro-resistant Capsules",
    genericName: "Omeprazole",
    strength: "20 mg",
    dosageForm: "Capsule",
    therapeuticCategory: "Gastrointestinal",
    category: "general",
    description: "Capsules containing enteric-coated omeprazole pellets, a proton pump inhibitor.",
    packaging: "Alu-Alu blister strips of 10 capsules; 10 strips per printed carton.",
    storage: "Store below 25°C. Protect from moisture.",
    documentation: ALL_DOCS,
  },
  {
    slug: "cetirizine-hydrochloride-tablets-10-mg",
    name: "Cetirizine Hydrochloride Tablets",
    genericName: "Cetirizine hydrochloride",
    strength: "10 mg",
    dosageForm: "Tablet",
    therapeuticCategory: "Respiratory & allergy",
    category: "general",
    description: "Film-coated tablet formulation of cetirizine, a second-generation antihistamine.",
    packaging: "Alu-PVC blister strips of 10 tablets; 10 strips per printed carton.",
    storage: "Store below 30°C.",
    documentation: ["coa", "specification", "gmp", "copp"],
  },
  {
    slug: "oral-rehydration-salts",
    name: "Oral Rehydration Salts",
    genericName: "Sodium chloride, potassium chloride, sodium citrate, glucose",
    strength: "Reduced-osmolarity formula (sachet for 1 L)",
    dosageForm: "Oral powder",
    therapeuticCategory: "Gastrointestinal",
    category: "general",
    description: "Powder for oral solution used to prepare rehydration fluid.",
    packaging: "Laminated sachets; 50 sachets per printed carton.",
    storage: "Store below 30°C in a dry place.",
    documentation: ["coa", "specification", "gmp", "stability"],
  },
  {
    slug: "ceftriaxone-for-injection-1-g",
    name: "Ceftriaxone for Injection",
    genericName: "Ceftriaxone (as sodium)",
    strength: "1 g per vial",
    dosageForm: "Injection",
    therapeuticCategory: "Anti-infectives",
    category: "specialized",
    description:
      "Sterile powder for solution for injection containing ceftriaxone, a third-generation cephalosporin antibiotic.",
    packaging: "Glass vial with rubber stopper and flip-off seal; supplied with or without diluent.",
    storage: "Store below 25°C. Protect from light.",
    documentation: ALL_DOCS,
  },
  {
    slug: "ondansetron-injection-2-mg-ml",
    name: "Ondansetron Injection",
    genericName: "Ondansetron (as hydrochloride)",
    strength: "2 mg/mL (2 mL ampoule)",
    dosageForm: "Injection",
    therapeuticCategory: "Gastrointestinal",
    category: "specialized",
    description: "Sterile solution for injection containing ondansetron, a 5-HT3 receptor antagonist antiemetic.",
    packaging: "Clear glass ampoules in PVC trays; 5 ampoules per printed carton.",
    storage: "Store below 30°C. Protect from light.",
    documentation: ["coa", "specification", "gmp", "copp", "dossier"],
  },
  {
    slug: "enoxaparin-sodium-injection-40-mg",
    name: "Enoxaparin Sodium Injection",
    genericName: "Enoxaparin sodium",
    strength: "40 mg / 0.4 mL (prefilled syringe)",
    dosageForm: "Injection",
    therapeuticCategory: "Cardiovascular",
    category: "specialized",
    description: "Low-molecular-weight heparin solution for injection, presented in a single-dose prefilled syringe.",
    packaging: "Prefilled glass syringes in blister trays; 2 syringes per printed carton.",
    storage: "Store below 25°C. Do not freeze.",
    documentation: ALL_DOCS,
  },
];

export function getProductBySlug(slug: string): Product | undefined {
  return products.find((product) => product.slug === slug);
}

/** Up to `limit` products from the same therapeutic category, then the same portfolio category. */
export function getRelatedProducts(product: Product, limit = 3): Product[] {
  const others = products.filter((p) => p.slug !== product.slug);
  const sameTherapy = others.filter((p) => p.therapeuticCategory === product.therapeuticCategory);
  const sameCategory = others.filter(
    (p) => p.category === product.category && p.therapeuticCategory !== product.therapeuticCategory,
  );
  return [...sameTherapy, ...sameCategory].slice(0, limit);
}

export function isProductCategory(value: string | null): value is ProductCategory {
  return value === "general" || value === "specialized";
}

export function isDosageForm(value: string | null): value is DosageForm {
  return (dosageForms as readonly string[]).includes(value ?? "");
}

export function isTherapeuticCategory(value: string | null): value is TherapeuticCategory {
  return (therapeuticCategories as readonly string[]).includes(value ?? "");
}
