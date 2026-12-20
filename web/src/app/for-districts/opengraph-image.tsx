import { createOgImage, ogSize } from "@/lib/og-image";
import { SITE_URL } from "@/lib/seo";

export const alt =
  "Veradic AI for school districts: FERPA and COPPA compliant, never trains on student data, single-classroom pilots. Shown on a chalkboard: Veradic asks a student how they got from 22 to 15 in 3x + 7 = 22.";
export const size = ogSize;
export const contentType = "image/png";

export default function OpenGraphImage() {
  return createOgImage({
    title: "Veradic AI for school districts",
    subtitle: "FERPA and COPPA compliant. Never trains on student data. Pilot with one classroom.",
    url: `${SITE_URL.replace(/^https?:\/\//, "")}/for-districts`,
    board: {
      problem: "3x + 7 = 22",
      ask: "How did you get from 22 to 15?",
      reply: "took 7 off both sides",
    },
  });
}
