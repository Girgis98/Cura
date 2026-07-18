import type { Metadata } from "next";
import { Source_Sans_3 } from "next/font/google";

import "@/app/globals.css";
import { AuthProvider } from "@/components/auth-provider";
import { cn } from "@/lib/utils";

const sourceSans = Source_Sans_3({
  subsets: ["latin"],
  display: "swap",
  variable: "--font-sans"
});

export const metadata: Metadata = {
  title: "Cura AI Health Assistant",
  description: "Private healthcare RAG assistant foundation"
};

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="en" className={sourceSans.variable}>
      <body className={cn(sourceSans.className, "font-sans antialiased")}>
        <AuthProvider>{children}</AuthProvider>
      </body>
    </html>
  );
}
