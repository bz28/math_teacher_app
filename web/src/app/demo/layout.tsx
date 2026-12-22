import type { Metadata } from "next";
import { SITE_URL } from "@/lib/seo";
import { siteOpenGraph, siteTwitter } from "@/lib/share-metadata";

export const metadata: Metadata = {
  title: "Book a Demo",
  description:
    "See Veradic for your class: a 30-minute video call. Bring a topic you're teaching if you like. Every grade is approved by the teacher before students see it.",
  openGraph: {
    ...siteOpenGraph,
    title: "Book a Demo | Veradic AI",
    description:
      "See Veradic for your class. A 30-minute video call; bring a topic you're teaching if you like.",
  },
  twitter: {
    ...siteTwitter,
    title: "Book a Demo | Veradic AI",
    description:
      "See Veradic for your class. A 30-minute video call; bring a topic you're teaching if you like.",
  },
  alternates: {
    canonical: `${SITE_URL}/demo`,
  },
};

export default function DemoLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return (
    <>
      <script
        type="application/ld+json"
        dangerouslySetInnerHTML={{
          __html: JSON.stringify({
            "@context": "https://schema.org",
            "@type": "BreadcrumbList",
            itemListElement: [
              {
                "@type": "ListItem",
                position: 1,
                name: "Home",
                item: SITE_URL,
              },
              {
                "@type": "ListItem",
                position: 2,
                name: "Book a Demo",
                item: `${SITE_URL}/demo`,
              },
            ],
          }),
        }}
      />
      {children}
    </>
  );
}
