import { createOgImage, ogSize } from "@/lib/og-image";
import { SITE_URL } from "@/lib/seo";

export const alt =
  "Veradic AI: Book a demo. A 30-minute video call to see Veradic for your class. Shown on a chalkboard: Veradic asks a student how they got from 22 to 15 in 3x + 7 = 22.";
export const size = ogSize;
export const contentType = "image/png";

export default function OpenGraphImage() {
  return createOgImage({
    title: "See Veradic for your class",
    subtitle: "A 30-minute video call. Bring a topic you're teaching if you like.",
    url: `${SITE_URL.replace(/^https?:\/\//, "")}/demo`,
    board: {
      problem: "3x + 7 = 22",
      ask: "How did you get from 22 to 15?",
      reply: "took 7 off both sides",
    },
  });
}
