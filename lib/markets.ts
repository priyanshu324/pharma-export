import type { StaticImageData } from "next/image";

import nepalCard from "@/public/images/market-nepal-kathmandu-boudhanath.jpg";
import nepalHero from "@/public/images/market-nepal-kathmandu-aerial.jpg";
import kenyaCard from "@/public/images/market-kenya-nairobi-skyline.jpg";
import kenyaHero from "@/public/images/market-kenya-nairobi-cityscape.jpg";

/**
 * Initial target markets. Copy describes intended focus only: it must not
 * claim local offices, distributors, registrations or active operations.
 */
export type Market = {
  slug: "nepal" | "kenya";
  name: string;
  region: string;
  flag: string;
  /** Flag width ÷ height, so it can render without empty padding (Nepal's flag is not rectangular). */
  flagRatio: number;
  cardImage: StaticImageData;
  cardImageAlt: string;
  heroImage: StaticImageData;
  heroImageAlt: string;
  summary: string;
  intro: string;
  focus: string[];
  buyerTypes: string[];
  regulator: { name: string; note: string };
  logistics: { mode: string; detail: string }[];
};

export const markets: Market[] = [
  {
    slug: "nepal",
    name: "Nepal",
    region: "South Asia",
    flag: "/images/flags/nepal.svg",
    flagRatio: 380 / 480,
    cardImage: nepalCard,
    cardImageAlt: "Boudhanath Stupa with prayer flags under a blue sky in Kathmandu, Nepal",
    heroImage: nepalHero,
    heroImageAlt: "Aerial view of Boudhanath Stupa and the surrounding Kathmandu cityscape",
    summary:
      "Supporting B2B buyers in Nepal with pharmaceutical sourcing from India and coordinated cross-border export logistics.",
    intro:
      "Nepal is one of our two initial focus markets. As a neighbouring country with established overland and air connections to India, it is a natural market for structured, documentation-led pharmaceutical supply from Indian manufacturers.",
    focus: [
      "Sourcing general and specialized formulations from verified Indian manufacturers against buyer requirements.",
      "Preparing export documentation aligned with the buyer's import and registration needs.",
      "Coordinating overland and air freight for consignments to Nepal.",
    ],
    buyerTypes: [
      "Licensed pharmaceutical importers",
      "Pharmaceutical distributors and wholesalers",
      "Hospital and institutional procurement teams",
    ],
    regulator: {
      name: "Department of Drug Administration (DDA)",
      note: "Pharmaceutical imports into Nepal are regulated by the Department of Drug Administration. Products generally need to meet registration and import requirements before they can be supplied. We work with buyers to prepare supporting documentation; we do not hold product registrations in Nepal.",
    },
    logistics: [
      {
        mode: "Overland freight",
        detail: "Road transport from India through designated India–Nepal border customs points.",
      },
      {
        mode: "Air freight",
        detail: "Air consignments for time-sensitive or temperature-controlled shipments into Kathmandu.",
      },
    ],
  },
  {
    slug: "kenya",
    name: "Kenya",
    region: "East Africa",
    flag: "/images/flags/kenya.svg",
    flagRatio: 4 / 3,
    cardImage: kenyaCard,
    cardImageAlt: "Nairobi city skyline with the Kenyatta International Convention Centre, Kenya",
    heroImage: kenyaHero,
    heroImageAlt: "Panoramic view of the Nairobi skyline surrounded by greenery",
    summary:
      "Supporting B2B buyers in Kenya with reliable sourcing of Indian pharmaceutical formulations and coordinated international shipping.",
    intro:
      "Kenya is one of our two initial focus markets. As a major healthcare and trade hub in East Africa, it has strong demand for quality-assured generic medicines supplied with complete, well-organised documentation.",
    focus: [
      "Sourcing general and specialized formulations from verified Indian manufacturers against buyer requirements.",
      "Supporting buyers with documentation needed for registration and import processes.",
      "Coordinating sea and air freight for consignments to Kenya.",
    ],
    buyerTypes: [
      "Licensed pharmaceutical importers",
      "Pharmaceutical distributors and wholesalers",
      "Hospital and institutional procurement teams",
    ],
    regulator: {
      name: "Pharmacy and Poisons Board (PPB)",
      note: "Pharmaceutical products in Kenya are regulated by the Pharmacy and Poisons Board. Products generally need to be registered and imports authorised before supply. We work with buyers to prepare supporting documentation; we do not hold product registrations in Kenya.",
    },
    logistics: [
      {
        mode: "Sea freight",
        detail: "Containerised shipments from Indian ports to the Port of Mombasa.",
      },
      {
        mode: "Air freight",
        detail: "Air consignments into Nairobi for urgent or temperature-sensitive orders.",
      },
    ],
  },
];

export function getMarketBySlug(slug: string): Market | undefined {
  return markets.find((market) => market.slug === slug);
}
