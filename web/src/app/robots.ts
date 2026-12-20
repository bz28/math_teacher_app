import type { MetadataRoute } from "next";
import { SITE_URL } from "@/lib/seo";

export default function robots(): MetadataRoute.Robots {
  return {
    rules: [
      {
        userAgent: "*",
        allow: "/",
        disallow: ["/home", "/learn", "/practice", "/mock-test", "/review", "/history", "/account", "/pricing", "/school", "/invite", "/set-password"],
      },
    ],
    sitemap: `${SITE_URL}/sitemap.xml`,
  };
}
