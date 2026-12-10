import Image from "next/image";
import {
  Barcode,
  ClipboardList,
  FileCheck2,
  FolderCheck,
  Microscope,
  PackageCheck,
  Scale,
  ShieldCheck,
} from "lucide-react";

import cleanroom from "@/public/images/quality-cleanroom-inspection.jpg";
import warehouse from "@/public/images/about-pharmaceutical-warehouse-storage.jpg";
import { documentTypes, type DocumentKey } from "@/lib/products";
import { pageMetadata } from "@/lib/seo";
import { brand, routes } from "@/lib/site";
import { PageHero } from "@/components/layout/PageHero";
import { CTABand } from "@/components/shared/CTABand";
import { FeatureGrid } from "@/components/shared/FeatureGrid";
import { ProcessSteps } from "@/components/shared/ProcessSteps";
import { Container } from "@/components/ui/Container";
import { Notice } from "@/components/ui/Notice";
import { Reveal } from "@/components/ui/Reveal";
import { SectionHeading } from "@/components/ui/SectionHeading";

export const metadata = pageMetadata({
  title: "Quality & Compliance",
  description:
    "How we approach quality-focused sourcing, manufacturer verification, batch traceability, documentation and regulatory compliance for pharmaceutical exports.",
  path: routes.quality,
});

const sourcingPrinciples = [
  { title: "Manufacturer first", description: "Quality starts with who makes the product, so every supply begins with a manufacturer review.", icon: ShieldCheck },
  { title: "Documented, not assumed", description: "Quality claims are supported by documents we have seen, not by verbal assurances.", icon: FileCheck2 },
  { title: "Fit for the destination", description: "Products are assessed against the requirements of the market they are going to.", icon: Scale },
];

const verificationSteps = [
  { title: "Credential review", description: "Manufacturing licence, site GMP certificate and relevant regulatory inspection history are requested and reviewed." },
  { title: "Product suitability", description: "Specifications, pack formats and shelf life are checked against the buyer's requirements." },
  { title: "Document check", description: "Sample Certificates of Analysis and specifications are reviewed for completeness and consistency." },
  { title: "Ongoing monitoring", description: "Credentials are re-checked for each supply and when certificates are renewed or expire." },
];

const traceability = [
  { icon: Barcode, title: "Batch identification", text: "Batch number, manufacturing date and expiry date recorded for every line in a consignment." },
  { icon: Microscope, title: "Batch-specific CoA", text: "A Certificate of Analysis from the manufacturer is matched to each batch supplied." },
  { icon: PackageCheck, title: "Shipment linkage", text: "Batches are linked to the invoice, packing list and shipment they travelled with." },
  { icon: FolderCheck, title: "Retained records", text: "Records are kept so any batch can be traced back to its manufacturer and documents." },
];

const documentationOrder: DocumentKey[] = ["coa", "specification", "gmp", "copp", "dossier", "stability"];

const complianceWorkflow = [
  { title: "Destination requirements", description: "Identify the import and registration requirements of the buyer's country." },
  { title: "Registration status", description: "Confirm with the buyer whether the product is registered or what is needed to register it." },
  { title: "Document pack", description: "Assemble product, manufacturer and batch documents required for import." },
  { title: "Pre-shipment review", description: "Check labelling, packaging, quantities and documents against the order." },
  { title: "Dispatch and records", description: "Ship with the agreed documents and retain records for traceability." },
];

export default function QualityCompliancePage() {
  return (
    <>
      <PageHero
        eyebrow="Quality & Compliance"
        title="Quality-focused processes, documented at every step"
        description="As a merchant exporter, our role is to source responsibly, check the evidence behind every product and make sure each shipment carries the documents it needs."
        breadcrumbs={[{ label: "Home", href: routes.home }, { label: "Quality & Compliance" }]}
        image={cleanroom}
        imageAlt="Technician in protective clothing working in a pharmaceutical cleanroom"
      />

      <section aria-label="Important information about certifications" className="bg-white pt-12">
        <Container>
          <Notice tone="caution" title="About certifications and licences">
            This page describes the processes we follow. It does not represent certifications, licences or regulatory
            approvals held by {brand.name}. Manufacturing certifications such as GMP are held by the manufacturers we
            source from and are verified per supply. Any licence or registration held by {brand.name} will be listed
            here once granted.
          </Notice>
        </Container>
      </section>

      {/* Quality-focused sourcing */}
      <section aria-labelledby="sourcing-title" className="bg-white py-20 sm:py-24">
        <Container>
          <Reveal>
            <SectionHeading
              id="sourcing-title"
              eyebrow="Quality-focused sourcing"
              title="Three principles behind every product we offer"
            />
          </Reveal>
          <div className="mt-14">
            <FeatureGrid items={sourcingPrinciples} />
          </div>
        </Container>
      </section>

      {/* Manufacturer verification */}
      <section aria-labelledby="verification-title" className="bg-surface py-20 sm:py-24">
        <Container>
          <Reveal>
            <SectionHeading
              id="verification-title"
              eyebrow="Manufacturer verification"
              title="How we verify a manufacturer"
              description="Before a manufacturer's product is offered to a buyer, we work through these checks."
            />
          </Reveal>
          <div className="mt-14">
            <ProcessSteps steps={verificationSteps} />
          </div>
        </Container>
      </section>

      {/* Batch traceability */}
      <section aria-labelledby="traceability-title" className="bg-white py-20 sm:py-24">
        <Container className="grid items-center gap-12 lg:grid-cols-2 lg:gap-16">
          <div>
            <Reveal>
              <SectionHeading
                id="traceability-title"
                align="left"
                eyebrow="Batch traceability"
                title="Every batch traceable to its source"
                description="Our traceability approach links each batch to its manufacturer, its quality documents and the shipment it was part of."
              />
            </Reveal>
            <ul className="mt-8 grid gap-4 sm:grid-cols-2">
              {traceability.map(({ icon: Icon, title, text }, index) => (
                <li key={title}>
                  <Reveal delay={0.05 * index} className="h-full">
                    <div className="h-full rounded-2xl border border-line bg-white p-5 shadow-[var(--shadow-card)]">
                      <Icon className="h-5 w-5 text-accent-600" aria-hidden="true" />
                      <h3 className="mt-3 font-semibold text-brand-900">{title}</h3>
                      <p className="mt-1.5 text-sm leading-relaxed text-muted">{text}</p>
                    </div>
                  </Reveal>
                </li>
              ))}
            </ul>
          </div>
          <Reveal delay={0.1}>
            <div className="relative aspect-[4/3] overflow-hidden rounded-3xl shadow-[var(--shadow-card-hover)]">
              <Image
                src={warehouse}
                alt="Organised warehouse racks holding packaged goods ready for dispatch"
                fill
                placeholder="blur"
                sizes="(min-width: 1024px) 560px, 100vw"
                className="object-cover"
              />
            </div>
          </Reveal>
        </Container>
      </section>

      {/* Documentation process */}
      <section aria-labelledby="documentation-title" className="bg-surface py-20 sm:py-24">
        <Container>
          <Reveal>
            <SectionHeading
              id="documentation-title"
              eyebrow="Documentation process"
              title="The documents that support a pharmaceutical export"
              description="Which documents apply depends on the product, the manufacturer and the destination market. These are the documents we typically request and organise."
            />
          </Reveal>
          <ul className="mt-14 grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
            {documentationOrder.map((key, index) => (
              <li key={key}>
                <Reveal delay={0.04 * index} className="h-full">
                  <div className="flex h-full gap-4 rounded-2xl border border-line bg-white p-5 shadow-[var(--shadow-card)]">
                    <ClipboardList className="mt-0.5 h-5 w-5 shrink-0 text-accent-600" aria-hidden="true" />
                    <div>
                      <h3 className="font-semibold text-brand-900">{documentTypes[key].label}</h3>
                      <p className="mt-1 text-sm leading-relaxed text-muted">{documentTypes[key].description}</p>
                    </div>
                  </div>
                </Reveal>
              </li>
            ))}
          </ul>
        </Container>
      </section>

      {/* Regulatory compliance workflow */}
      <section aria-labelledby="workflow-title" className="bg-white py-20 sm:py-24">
        <Container>
          <Reveal>
            <SectionHeading
              id="workflow-title"
              eyebrow="Regulatory compliance workflow"
              title="From destination requirements to dispatch"
              description="Pharmaceutical imports are regulated in every market. Our workflow is designed so that regulatory requirements are considered before a product ships, not after."
            />
          </Reveal>
          <div className="mt-14">
            <ProcessSteps steps={complianceWorkflow} columns={5} />
          </div>
          <p className="mx-auto mt-10 max-w-2xl text-center text-sm leading-relaxed text-muted">
            Product registration in a destination market is held by the registration holder named with the local
            regulator. We support buyers with documentation; we do not hold product registrations in Nepal or Kenya.
          </p>
        </Container>
      </section>

      <CTABand
        title="Need documents reviewed for a specific product?"
        description="Tell us the product, destination and documents you need, and our team will assess what can be provided."
      />
    </>
  );
}
